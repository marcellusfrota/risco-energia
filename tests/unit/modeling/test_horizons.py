"""Janelas de semana e mês: alinhamento, janelas inteiras, fórmula de H1, calibração e holdout."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from risco_energia_ce.modeling.baselines import seasonal_base_rate
from risco_energia_ce.modeling.horizons import (
    apply_binning,
    compare_ml,
    evaluate_horizons,
    fit_binning,
    raw_window_probability,
    window_start,
    window_table,
)
from risco_energia_ce.modeling.panel import history_month_days
from risco_energia_ce.modeling.protocol import HoldoutLockedError


def panel(start: date, days: int, circuits: dict[str, float], seed: int = 0) -> pd.DataFrame:
    """Painel sintético com dias de histórico coerentes com as janelas reais do painel."""
    rng = np.random.default_rng(seed)
    dates = pd.Series([start + timedelta(days=i) for i in range(days)])
    op_days = history_month_days(dates, "operacional", start).sum(axis=1)
    or_days = history_month_days(dates, "oraculo", start).sum(axis=1)
    rows = []
    for c, rate in circuits.items():
        for i, d in enumerate(dates):
            y = int(rng.random() < rate)
            rows.append(
                {
                    "alimentador": c,
                    "dia": d,
                    "mes_do_ano": d.month,
                    "y_k100": y,
                    "y_k1000": int(y and rng.random() < 0.3),
                    # varia por dia: só o 1º dia da janela vale
                    "op_pos_k100": int(rate * op_days[i]) + i % 3 * (op_days[i] > 3),
                    "op_pos_k1000": int(rate * 0.3 * op_days[i]),
                    "op_dias": int(op_days[i]),
                    "or_pos_k100": int(rate * or_days[i]),
                    "or_pos_k1000": int(rate * 0.3 * or_days[i]),
                    "or_dias": int(or_days[i]),
                }
            )
    return pd.DataFrame(rows)


def test_history_month_days_mirrors_panel_windows() -> None:
    start = date(2025, 1, 1)
    days = pd.Series([date(2025, 3, 15), date(2026, 2, 10), date(2025, 2, 11), date(2025, 2, 1)])
    op = history_month_days(days, "operacional", start)
    assert op[0].tolist() == [31] + [0] * 11  # março: corte em 31/01
    assert op[1].tolist() == [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]  # ano inteiro
    assert op[3].sum() == 0  # fevereiro de 2025: corte antes do painel
    orc = history_month_days(days, "oraculo", start)
    assert orc[2].tolist() == [31, 10] + [0] * 10  # 01/01 a 10/02
    assert orc[3].tolist() == [31] + [0] * 11
    # Início por linha (circuito ativado em 20/01): o histórico começa no dia de ativação.
    starts = pd.Series([date(2025, 1, 1), date(2025, 1, 20)])
    per_row = history_month_days(pd.Series([date(2025, 3, 15)] * 2), "operacional", starts)
    assert per_row[:, 0].tolist() == [31, 12]


def test_seasonal_base_rate_discounts_history_season() -> None:
    rows = pd.DataFrame({"op_pos_k100": [20, 20], "op_dias": [100, 100]})
    month_days = np.zeros((2, 12), dtype=np.int64)
    month_days[0, 0] = 100  # histórico todo em janeiro (fator 2)
    month_days[1, 6] = 100  # histórico todo em julho (fator 1)
    rate = seasonal_base_rate(0.1, rows, "operacional", "y_k100", month_days, {1: 2.0, 7: 1.0})
    assert rate[0] == pytest.approx((20 + 3) / (200 + 30))
    assert rate[1] == pytest.approx((20 + 3) / (100 + 30))
    with pytest.raises(ValueError):
        seasonal_base_rate(0.1, rows.assign(op_dias=99), "operacional", "y_k100", month_days, {})


def test_window_start() -> None:
    days = pd.Series([date(2026, 1, 1), date(2026, 1, 4), date(2026, 1, 5)])  # qui, dom, seg
    assert window_start(days, "semana").dt.date.tolist() == [date(2025, 12, 29)] * 2 + [
        date(2026, 1, 5)
    ]
    assert window_start(days, "mes").dt.date.tolist() == [date(2026, 1, 1)] * 3


def test_window_table_keeps_whole_windows_and_first_day_history() -> None:
    p = panel(date(2026, 1, 1), 45, {"A": 0.3})  # 01/01 (qui) a 14/02
    w = window_table(p, "semana")
    # Primeira segunda: 05/01. Última semana inteira: 09/02 a 15/02? Não (painel acaba 14/02).
    assert w["inicio"].min() == pd.Timestamp(2026, 1, 5)
    assert w["inicio"].max() == pd.Timestamp(2026, 2, 2)
    cross = w[w["inicio"] == pd.Timestamp(2026, 1, 26)].iloc[0]  # 26/01 a 01/02
    assert (cross["dias_m1"], cross["dias_m2"]) == (6, 1)
    first_day = p[(p["dia"] == date(2026, 1, 26))]["op_pos_k100"].iloc[0]
    assert cross["op_pos_k100"] == first_day
    m = window_table(p, "mes")
    assert m["inicio"].tolist() == [pd.Timestamp(2026, 1, 1)]  # fevereiro incompleto


def test_raw_window_probability_formula() -> None:
    w = pd.DataFrame({f"dias_m{m}": [0] for m in range(1, 13)})
    w.loc[0, "dias_m1"], w.loc[0, "dias_m2"] = 6, 1
    p = raw_window_probability(pd.Series([0.1]), w, {1: 1.0, 2: 2.0})
    assert p[0] == pytest.approx(1 - 0.9**6 * 0.8)


def test_binning_calibration() -> None:
    score = np.array([0.1, 0.1, 0.2, 0.2, 0.9, 0.9, 0.8, 0.8, 0.5, 0.5])
    y = np.array([0, 0, 0, 1, 1, 1, 1, 0, 1, 0], dtype=float)
    edges, prob = fit_binning(score, y, prior=0.5)
    assert np.all(np.diff(edges) > 0) and len(prob) == len(edges) + 1
    out = apply_binning(np.array([0.0, 1.0]), edges, prob)
    assert out[0] < out[1]


def test_evaluate_horizons_never_touches_holdout() -> None:
    p = panel(date(2025, 11, 1), 270, {"A": 0.4, "B": 0.05, "C": 0.2})  # até 28/07/2026
    r = evaluate_horizons(p, months=(date(2026, 6, 1),), bootstrap_reps=10)
    week = r["resultados"]["semana/operacional/y_k100"]
    # Semanas de junho que terminam até 30/06: começam em 01, 08, 15 e 22/06.
    assert week["por_mes"][0]["janelas"] == 4 * 3
    v = week["validacao"]
    assert set(v) == {"B0", "H1", "H2", "H3", "H4"} and v["B0"][
        "brier_skill_vs_B0"
    ] == pytest.approx(0.0)
    month = r["resultados"]["mes/oraculo/y_k100"]
    assert month["por_mes"][0]["janelas"] == 3
    with pytest.raises(HoldoutLockedError):
        evaluate_horizons(p, months=(date(2026, 7, 1),))


def with_ml_columns(p: pd.DataFrame) -> pd.DataFrame:
    """Colunas de rede, calendário e histórico extra que o J1 lê no 1º dia da janela."""
    p = p.copy()
    uc = p["alimentador"].map({"A": 9.0, "B": 7.0, "C": 8.0})
    p["log_uc"], p["comprimento_km"], p["envoltoria_km2"] = uc, uc * 10, uc * 3
    p["frac_urbano"], p["n_transformadores"] = 0.5, 100
    p["dia_semana"] = pd.to_datetime(p["dia"]).dt.day_of_week + 1
    for prefix in ("op", "or"):
        p[f"{prefix}_dias_qualquer"] = p[f"{prefix}_pos_k100"]
    p["op_dias_90"], p["op_pos_k100_90"] = 90, p["op_pos_k100"] // 4
    p["op_dias_mes_ano_ant"], p["op_pos_k100_mes_ano_ant"] = 0, 0
    p["or_y_ontem"], p["or_pos_k100_7d"] = 0, 0
    return p


def test_j1_runs_on_the_same_windows_and_never_touches_holdout() -> None:
    p = with_ml_columns(panel(date(2025, 11, 1), 270, {"A": 0.4, "B": 0.05, "C": 0.2}))
    r = evaluate_horizons(p, months=(date(2026, 6, 1),), bootstrap_reps=10, with_ml=True)
    week = r["resultados"]["semana/operacional/y_k100"]
    assert set(week["validacao"]) == {"B0", "H1", "H2", "H3", "H4", "J1"}
    assert week["validacao"]["J1"]["janelas"] == week["validacao"]["H4"]["janelas"] == 12
    assert 0.0 <= week["validacao"]["J1"]["media_prevista"] <= 1.0
    assert set(week["J1_vs_H4"]) >= {"diferenca_brier", "diferenca_brier_ic95", "regra_atendida"}
    with pytest.raises(HoldoutLockedError):
        evaluate_horizons(p, months=(date(2026, 7, 1),), with_ml=True)


def test_compare_ml_rule() -> None:
    rng = np.random.default_rng(1)
    truth = rng.uniform(0.05, 0.95, 40000)
    y = (rng.random(40000) < truth).astype(float)
    groups = np.repeat(np.arange(40), 1000)
    flat = np.full(40000, y.mean())
    better = compare_ml(y, truth, flat, groups, reps=50)
    assert better["regra_atendida"] and better["diferenca_brier_ic95"][1] < 0
    worse = compare_ml(y, flat, truth, groups, reps=50)
    assert not worse["regra_atendida"] and worse["diferenca_brier"] > 0
    # Melhor no Brier, mas descalibrado demais: a regra recusa.
    shifted = np.clip(truth + 0.08, 0, 1)
    assert compare_ml(y, shifted, flat, groups, reps=50)["diferenca_ece"] > 0.01
    assert not compare_ml(y, shifted, flat, groups, reps=50)["regra_atendida"]
