"""Previsão do produto: janela certa, ordem entre circuitos e trava do holdout."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.modeling.panel import history_month_days
from risco_energia_ce.modeling.protocol import HoldoutLockedError
from risco_energia_ce.product.forecast import (
    current_history,
    forecast_live,
    forecast_windows,
    j1_inputs,
    next_windows,
    window_month_days,
)


def panel(start: date, days: int, rates: dict[str, float], seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.Series([start + timedelta(days=i) for i in range(days)])
    op = history_month_days(dates, "operacional", start).sum(axis=1)
    rows = []
    for c, rate in rates.items():
        ys = (rng.random(days) < rate).astype(int)
        for i, d in enumerate(dates):
            rows.append(
                {
                    "alimentador": c,
                    "dia": d,
                    "mes_do_ano": d.month,
                    "y_k100": int(ys[i]),
                    "y_k1000": 0,
                    "op_pos_k100": round(rate * op[i]),
                    "op_pos_k1000": 0,
                    "op_dias": int(op[i]),
                    "or_pos_k100": 0,
                    "or_pos_k1000": 0,
                    "or_dias": 0,
                }
            )
    return pd.DataFrame(rows)


RATES = {f"C{i:02d}": 0.02 + 0.02 * i for i in range(20)}  # 2% a 40% dos dias
P = panel(date(2025, 1, 1), 600, RATES)


def test_forecast_orders_circuits_and_stays_in_range() -> None:
    week = forecast_windows(P, "semana", date(2026, 6, 1)).set_index("alimentador")
    month = forecast_windows(P, "mes", date(2026, 6, 1)).set_index("alimentador")
    for f in (week, month):
        assert f["probabilidade"].between(0, 1).all()
        p = f.loc[list(RATES), "probabilidade"].to_numpy()
        # A calibração por faixas usa frequências do treino e pode inverter faixas vizinhas
        # por ruído; a ordem geral entre circuitos precisa se manter.
        rho = pd.Series(p).corr(pd.Series(list(RATES.values())), method="spearman")
        assert rho > 0.8 and p[-1] > p[0]  # no mês, muitas chances saturam perto de 1
    assert (month["probabilidade"] >= week["probabilidade"] - 1e-9).all()


def test_forecast_requires_window_start_and_respects_holdout() -> None:
    with pytest.raises(DataSchemaError):
        forecast_windows(P, "semana", date(2026, 6, 3))  # quarta-feira
    with pytest.raises(HoldoutLockedError):
        forecast_windows(P, "mes", date(2026, 7, 1))
    with pytest.raises(HoldoutLockedError):
        forecast_windows(P, "semana", date(2026, 6, 29))  # semana termina em julho


def test_next_windows_start_from_today() -> None:
    assert next_windows(date(2026, 12, 1)) == {
        "semana": date(2026, 12, 7),
        "mes": date(2026, 12, 1),
    }
    assert next_windows(date(2026, 12, 7)) == {"semana": date(2026, 12, 7), "mes": date(2027, 1, 1)}
    week = window_month_days(date(2026, 6, 29), "semana")
    assert (week["dias_m6"], week["dias_m7"]) == (2, 5)
    assert window_month_days(date(2027, 2, 1), "mes")["dias_m2"] == 28


def test_current_history_counts_the_last_365_published_days() -> None:
    h = current_history(P, date(2026, 6, 30), "y_k100")
    d = pd.to_datetime(P["dia"])
    w = P[(d > pd.Timestamp(2025, 6, 30)) & (d <= pd.Timestamp(2026, 6, 30))]
    a = w[w["alimentador"] == "C05"]
    assert h.loc["C05", "op_dias"] == 365 == len(a)
    assert h.loc["C05", "op_pos_k100"] == a["y_k100"].sum()
    assert sum(h.loc["C05", "meses_historico"]) == 365


def test_forecast_live_orders_circuits_and_never_fits_on_holdout() -> None:
    # Painel até 23/08/2026; janela futura começa depois dos dados.
    f = forecast_live(P, "semana", date(2026, 9, 7), date(2026, 8, 23), date(2026, 7, 1))
    p = f.set_index("alimentador").loc[list(RATES), "probabilidade"].to_numpy()
    assert ((p >= 0) & (p <= 1)).all() and p[-1] > p[0]
    rho = pd.Series(p).corr(pd.Series(list(RATES.values())), method="spearman")
    assert rho > 0.8
    with pytest.raises(HoldoutLockedError):
        forecast_live(P, "mes", date(2026, 9, 1), date(2026, 8, 23), date(2026, 8, 1))
    with pytest.raises(DataSchemaError):
        forecast_live(P, "semana", date(2026, 8, 17), date(2026, 8, 23), date(2026, 7, 1))


def with_j1_columns(p: pd.DataFrame) -> pd.DataFrame:
    """Rede e `y_qualquer` que o J1 lê; os circuitos maiores têm mais UCs."""
    p = p.copy()
    size = p["alimentador"].str[1:].astype(int).astype(float)
    p["y_qualquer"] = p["y_k100"]
    p["log_uc"], p["comprimento_km"], p["envoltoria_km2"] = 6 + size / 5, size, size / 2
    p["frac_urbano"], p["n_transformadores"] = 0.5, 50
    p["dia_semana"] = pd.to_datetime(p["dia"]).dt.day_of_week + 1
    for col in ("op_dias_qualquer", "op_dias_90", "op_pos_k100_90"):
        p[col] = 0
    p["op_dias_mes_ano_ant"], p["op_pos_k100_mes_ano_ant"] = 0, 0
    return p


PJ = with_j1_columns(P)


def test_j1_inputs_follow_the_panel_definitions() -> None:
    x = j1_inputs(PJ, date(2026, 6, 30), date(2026, 9, 7))
    d = pd.to_datetime(PJ["dia"])
    a = PJ[PJ["alimentador"] == "C05"]
    da = pd.to_datetime(a["dia"])
    recent = a[(da > pd.Timestamp(2026, 4, 1)) & (da <= pd.Timestamp(2026, 6, 30))]
    assert x.loc["C05", "op_dias_90"] == 90 == len(recent)
    assert x.loc["C05", "op_pos_k100_90"] == recent["y_k100"].sum()
    september = a[(da >= pd.Timestamp(2025, 9, 1)) & (da < pd.Timestamp(2025, 10, 1))]
    assert x.loc["C05", "op_dias_mes_ano_ant"] == 30
    assert x.loc["C05", "op_pos_k100_mes_ano_ant"] == september["y_k100"].sum()
    year = a[(da > pd.Timestamp(2025, 6, 30)) & (da <= pd.Timestamp(2026, 6, 30))]
    assert x.loc["C05", "op_dias_qualquer"] == year["y_qualquer"].sum()
    assert x.loc["C05", "mes_do_ano"] == 9 and x.loc["C05", "dia_semana"] == 1  # segunda
    assert x.loc["C05", "log_uc"] == pytest.approx(7.0)
    assert len(x) == PJ["alimentador"].nunique() and d.max().date() == date(2026, 8, 23)


def test_forecast_live_j1_orders_circuits_and_fits_on_everything_once_released() -> None:
    f = forecast_live(
        PJ,
        "semana",
        date(2026, 9, 7),
        date(2026, 8, 23),
        date(2026, 8, 24),  # depois do holdout: só com a liberação
        allow_holdout=True,
        model="J1",
    )
    p = f.set_index("alimentador").loc[list(RATES), "probabilidade"].to_numpy()
    assert ((p >= 0) & (p <= 1)).all() and p[-1] > p[0]
    rho = pd.Series(p).corr(pd.Series(list(RATES.values())), method="spearman")
    assert rho > 0.8
    with pytest.raises(HoldoutLockedError):
        forecast_live(PJ, "semana", date(2026, 9, 7), date(2026, 8, 23), date(2026, 8, 24))
    with pytest.raises(ValueError):
        forecast_live(
            PJ, "semana", date(2026, 9, 7), date(2026, 8, 23), date(2026, 7, 1), model="X"
        )
