"""Cortes de treino por regime, trava do holdout, modelos de referência e avaliação."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from risco_energia_ce.modeling.baselines import SMOOTHING_DAYS, predict_baselines
from risco_energia_ce.modeling.evaluation import evaluate_baselines
from risco_energia_ce.modeling.protocol import (
    HoldoutLockedError,
    check_months,
    split_masks,
    training_end,
)


def test_training_end_respects_publication_delay() -> None:
    assert training_end(date(2026, 1, 1), "operacional") == date(2025, 12, 1)
    assert training_end(date(2026, 1, 1), "oraculo") == date(2026, 1, 1)
    assert training_end(date(2026, 3, 1), "operacional") == date(2026, 2, 1)
    with pytest.raises(ValueError):
        training_end(date(2026, 1, 1), "outro")


def test_holdout_is_locked() -> None:
    check_months((date(2026, 6, 1),))
    with pytest.raises(HoldoutLockedError):
        check_months((date(2026, 6, 1), date(2026, 7, 1)))
    check_months((date(2026, 7, 1),), allow_holdout=True)


def test_split_masks() -> None:
    days = [date(2025, 11, 30), date(2025, 12, 15), date(2026, 1, 10), date(2026, 2, 1)]
    panel = pd.DataFrame({"dia": days})
    train, ev = split_masks(panel, date(2026, 1, 1), "operacional")
    assert train.tolist() == [True, False, False, False]
    assert ev.tolist() == [False, False, True, False]
    train, _ = split_masks(panel, date(2026, 1, 1), "oraculo")
    assert train.tolist() == [True, True, False, False]


def test_baselines_formulas() -> None:
    train = pd.DataFrame({"y_k100": [1, 0, 0, 0, 1, 0], "mes_do_ano": [1, 1, 1, 2, 2, 2]})
    ev = pd.DataFrame({"op_pos_k100": [10, 0], "op_dias": [100, 0], "mes_do_ano": [1, 3]})
    p = predict_baselines(train, ev, "operacional", "y_k100")
    p0 = 2 / 6
    assert p["B0"].tolist() == pytest.approx([p0, p0])
    b1 = (10 + SMOOTHING_DAYS * p0) / (100 + SMOOTHING_DAYS)
    assert p["B1"].tolist() == pytest.approx([b1, p0])  # sem histórico: B0
    # Mês 1 tem prevalência 1/3 = p0 (fator 1); mês 3 não está no treino (fator 1).
    assert p["B2"].tolist() == pytest.approx([b1, p0])


def synthetic_panel() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    days = [date(2025, 11, 1) + timedelta(days=i) for i in range(92)]
    rows = []
    for c, rate in (("A", 0.4), ("B", 0.05), ("C", 0.2)):
        for d in days:
            y = int(rng.random() < rate)
            rows.append(
                {
                    "alimentador": c,
                    "dia": d,
                    "mes_do_ano": d.month,
                    "y_k100": y,
                    "y_k1000": int(y and rng.random() < 0.3),
                    "op_pos_k100": int(rate * 60),
                    "op_pos_k1000": int(rate * 20),
                    "op_dias": 60,
                    "or_pos_k100": int(rate * 90),
                    "or_pos_k1000": int(rate * 30),
                    "or_dias": 90,
                }
            )
    return pd.DataFrame(rows)


def test_evaluate_baselines_structure() -> None:
    r = evaluate_baselines(synthetic_panel(), months=(date(2026, 1, 1),), bootstrap_reps=20)
    res = r["resultados"]["operacional/y_k100"]
    assert res["por_mes"][0]["linhas"] == 3 * 31
    v = res["validacao"]
    assert set(v) == {"B0", "B1", "B2"}
    assert v["B1"]["pr_auc"] > v["B0"]["pr_auc"]  # a taxa do circuito separa A de B
    assert v["B0"]["brier_skill_vs_B0"] == pytest.approx(0.0)
    with pytest.raises(HoldoutLockedError):
        evaluate_baselines(synthetic_panel(), months=(date(2026, 7, 1),))
