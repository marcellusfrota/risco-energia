"""Probabilidade de interrupção relevante numa janela futura, para o produto (D-013, D-021).

Modelos: J1 (LightGBM por janela, o do produto desde o gate F1, D-024) ou H4 (taxa do
circuito ajustada à sazonalidade, convertida para a janela e calibrada por faixas). Regime
operacional: só o que estaria publicado. Não avalia nada: os rótulos da janela prevista não
saem daqui.
"""

import calendar
import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.modeling.baselines import (
    HISTORY_COLUMNS,
    seasonal_base_rate,
    structural_parts,
)
from risco_energia_ce.modeling.horizons import (
    apply_binning,
    fit_binning,
    raw_window_probability,
    window_table,
)
from risco_energia_ce.modeling.ml_models import fit_predict, window_feature_frame
from risco_energia_ce.modeling.panel import HISTORY_DAYS, RECENT_DAYS, history_month_days
from risco_energia_ce.modeling.protocol import HOLDOUT_MONTHS, HoldoutLockedError, training_end

logger = logging.getLogger(__name__)

REGIME = "operacional"
MODELS = ("H4", "J1")
NETWORK_COLUMNS = ("log_uc", "comprimento_km", "envoltoria_km2", "frac_urbano", "n_transformadores")


def next_windows(today: date) -> dict[str, date]:
    """Início da próxima semana ISO inteira e do próximo mês civil inteiro, a partir de hoje.

    Hoje segunda-feira (ou dia 1º) conta: a janela começa hoje.
    """
    week = today + timedelta(days=(7 - today.weekday()) % 7)
    month = today if today.day == 1 else (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    return {"semana": week, "mes": month}


def window_month_days(start: date, horizon: str) -> dict[str, int]:
    """Quantos dias da janela caem em cada mês do ano (colunas `dias_m1`…`dias_m12`)."""
    n = 7 if horizon == "semana" else calendar.monthrange(start.year, start.month)[1]
    counts = {f"dias_m{m}": 0 for m in range(1, 13)}
    for i in range(n):
        counts[f"dias_m{(start + timedelta(days=i)).month}"] += 1
    return counts


def current_history(panel: pd.DataFrame, data_until: date, label: str) -> pd.DataFrame:
    """Histórico de cada circuito nos 365 dias até `data_until`: positivos, dias e dias por mês.

    Mesma definição das colunas operacionais do painel, mas com o corte na última data
    publicada (e não em M−2). Circuito sem dia ativo na janela fica com zero dias.
    """
    pos_col, days_col = HISTORY_COLUMNS[(REGIME, label)]
    d = pd.to_datetime(panel["dia"])
    end = pd.Timestamp(data_until)
    w = panel[(d > end - pd.Timedelta(days=HISTORY_DAYS)) & (d <= end)]
    circuits = pd.Index(sorted(panel["alimentador"].unique()), name="alimentador")
    month_days = (
        w.pivot_table(
            index="alimentador", columns="mes_do_ano", values=label, aggfunc="size", fill_value=0
        )
        .reindex(index=circuits, columns=range(1, 13), fill_value=0)
        .astype("int64")
    )
    out = pd.DataFrame(index=circuits)
    out[pos_col] = w.groupby("alimentador")[label].sum().reindex(circuits, fill_value=0)
    out[days_col] = month_days.sum(axis=1)
    out["meses_historico"] = list(month_days.to_numpy())
    return out


def j1_inputs(panel: pd.DataFrame, data_until: date, start: date) -> pd.DataFrame:
    """Variáveis extras de J1 no corte `data_until`, com as definições do painel (`panel_sql`).

    Dias com qualquer interrupção nos 365 dias; positivos e dias nos últimos 90; positivos e
    dias do mesmo mês do ano anterior ao mês de `start`; rede do circuito; calendário do 1º
    dia da janela.
    """
    d = pd.to_datetime(panel["dia"])
    end = pd.Timestamp(data_until)
    circuits = pd.Index(sorted(panel["alimentador"].unique()), name="alimentador")
    hist = panel[(d > end - pd.Timedelta(days=HISTORY_DAYS)) & (d <= end)]
    hd = pd.to_datetime(hist["dia"])
    recent = hist[hd > end - pd.Timedelta(days=RECENT_DAYS)]
    year_ago = pd.Timestamp(start.replace(day=1)) - pd.DateOffset(months=12)
    same_month = hist[hd.dt.to_period("M").dt.to_timestamp() == year_ago]

    def per_circuit(df: pd.DataFrame, column: str | None) -> pd.Series:
        g = df.groupby("alimentador")
        values = g.size() if column is None else g[column].sum()
        return values.reindex(circuits, fill_value=0).astype("int64")

    out = pd.DataFrame(index=circuits)
    out["op_dias_qualquer"] = per_circuit(hist, "y_qualquer")
    out["op_dias_90"] = per_circuit(recent, None)
    out["op_pos_k100_90"] = per_circuit(recent, "y_k100")
    out["op_dias_mes_ano_ant"] = per_circuit(same_month, None)
    out["op_pos_k100_mes_ano_ant"] = per_circuit(same_month, "y_k100")
    last = panel.sort_values("dia").groupby("alimentador").tail(1).set_index("alimentador")
    for column in NETWORK_COLUMNS:
        out[column] = last[column].reindex(circuits)
    out["mes_do_ano"] = start.month
    out["dia_semana"] = start.isoweekday()
    return out


def forecast_live(
    panel: pd.DataFrame,
    horizon: str,
    start: date,
    data_until: date,
    train_until: date,
    label: str = "y_k100",
    allow_holdout: bool = False,
    model: str = "H4",
) -> pd.DataFrame:
    """Probabilidade de `model` (H4 ou J1), por circuito, para a janela que começa em `start`.

    - Entradas: histórico de 365 dias até `data_until` (a última data publicada).
    - Ajuste (taxa base, fatores do mês e faixas de calibração ou LightGBM): só janelas que
      terminam até `train_until`. Sem `allow_holdout`, `train_until` não pode passar do
      início do holdout: os rótulos do teste final não entram antes da avaliação.
    """
    if model not in MODELS:
        raise ValueError(f"Modelo desconhecido: {model}")
    holdout_start = min(HOLDOUT_MONTHS)
    if train_until > holdout_start and not allow_holdout:
        raise HoldoutLockedError(
            f"Ajuste até {train_until} usaria rótulos do holdout (a partir de {holdout_start})."
        )
    last_day = pd.to_datetime(panel["dia"]).max().date()
    if data_until > last_day:
        raise DataSchemaError(f"O painel só vai até {last_day}; pedido histórico até {data_until}.")
    if start <= data_until:
        raise DataSchemaError(
            f"A janela ({start}) precisa começar depois dos dados ({data_until})."
        )

    windows = window_table(panel, horizon)
    cut = pd.Timestamp(train_until)
    panel_start = pd.to_datetime(panel["dia"]).min().date()
    starts = windows.get("ativo_desde", panel_start)
    month_days = history_month_days(windows["inicio"], REGIME, starts)
    train_w = windows[windows["fim_exclusivo"] <= cut]
    train_daily = panel[pd.to_datetime(panel["dia"]) < cut]
    if train_w.empty:
        raise DataSchemaError(f"Nenhuma janela de {horizon} termina até {train_until}.")

    p0, _, factors = structural_parts(train_daily, train_w, REGIME, label)
    s_train = seasonal_base_rate(
        p0, train_w, REGIME, label, month_days[train_w.index.to_numpy()], factors
    )
    h_train = raw_window_probability(s_train, train_w, factors)
    y_train = train_w[label].to_numpy(np.float64)

    target = current_history(panel, data_until, label)
    for col, n in window_month_days(start, horizon).items():
        target[col] = n
    hist_days = np.stack(target["meses_historico"].to_numpy()).astype(np.int64)
    s_target = seasonal_base_rate(p0, target, REGIME, label, hist_days, factors)
    h_target = raw_window_probability(s_target, target, factors)
    if model == "H4":
        edges, prob = fit_binning(h_train, y_train, float(y_train.mean()))
        probability = apply_binning(h_target, edges, prob)
    else:
        target = target.join(j1_inputs(panel, data_until, start))
        x_train = window_feature_frame(train_w, REGIME, label, p0, h_train)
        x_target = window_feature_frame(target, REGIME, label, p0, h_target)
        probability = fit_predict("M1", x_train, train_w[label], x_target)
    out = pd.DataFrame({"alimentador": target.index.to_numpy(), "probabilidade": probability})
    logger.info(
        "forecast.live model=%s horizon=%s start=%s data_until=%s train_until=%s circuits=%d "
        "mean=%.3f",
        model,
        horizon,
        start,
        data_until,
        train_until,
        len(out),
        float(out["probabilidade"].mean()),
    )
    return out.sort_values("alimentador", ignore_index=True)


def forecast_windows(
    panel: pd.DataFrame,
    horizon: str,
    as_of: date,
    regime: str = "operacional",
    label: str = "y_k100",
    allow_holdout: bool = False,
) -> pd.DataFrame:
    """Probabilidade H4, por circuito, para a janela que começa em `as_of`.

    `as_of` precisa ser o 1º dia da janela (segunda-feira na semana, dia 1 no mês). Por
    padrão, recusa janelas que terminam depois do início do holdout, para que o protótipo
    nunca olhe o período reservado à avaliação final.
    """
    windows = window_table(panel, horizon)
    start = pd.Timestamp(as_of)
    target = windows[windows["inicio"] == start]
    if target.empty:
        raise DataSchemaError(f"Nenhuma janela de {horizon} começa em {as_of}.")
    holdout_start = pd.Timestamp(min(HOLDOUT_MONTHS))
    if not allow_holdout and (target["fim_exclusivo"] > holdout_start).any():
        raise HoldoutLockedError(f"A janela de {as_of} entra no holdout ({holdout_start.date()}).")

    end = pd.Timestamp(training_end(as_of.replace(day=1), regime))
    panel_start = pd.to_datetime(panel["dia"]).min().date()
    starts = windows.get("ativo_desde", panel_start)
    month_days = history_month_days(windows["inicio"], regime, starts)
    train_daily = panel[pd.to_datetime(panel["dia"]) < end]
    train_w = windows[windows["fim_exclusivo"] <= end]

    p0, _, factors = structural_parts(train_daily, train_w, regime, label)
    s_train = seasonal_base_rate(
        p0, train_w, regime, label, month_days[train_w.index.to_numpy()], factors
    )
    s_target = seasonal_base_rate(
        p0, target, regime, label, month_days[target.index.to_numpy()], factors
    )
    h_train = raw_window_probability(s_train, train_w, factors)
    h_target = raw_window_probability(s_target, target, factors)
    y_train = train_w[label].to_numpy(np.float64)
    edges, prob = fit_binning(h_train, y_train, float(y_train.mean()))
    out = pd.DataFrame(
        {
            "alimentador": target["alimentador"].to_numpy(),
            "probabilidade": apply_binning(h_target, edges, prob),
        }
    )
    logger.info(
        "forecast horizon=%s as_of=%s train_end=%s circuits=%d mean=%.3f",
        horizon,
        as_of,
        end.date(),
        len(out),
        float(out["probabilidade"].mean()),
    )
    return out.sort_values("alimentador", ignore_index=True)
