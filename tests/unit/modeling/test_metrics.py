"""Métricas conferidas contra valores calculados à mão."""

import numpy as np
import pytest

from risco_energia_ce.modeling.metrics import (
    average_precision,
    bootstrap_by_day,
    brier,
    calibration_table,
    ece,
    roc_auc,
    top_k_per_day,
)

Y = np.array([1, 0, 1, 0])
S = np.array([0.9, 0.8, 0.7, 0.1])


def test_average_precision_by_hand() -> None:
    # Positivos nas posições 1 e 3: (1/1 + 2/3) / 2.
    assert average_precision(Y, S) == pytest.approx((1 + 2 / 3) / 2)
    assert average_precision(Y, np.full(4, 0.3)) == pytest.approx(0.5)  # empate = prevalência
    assert np.isnan(average_precision(np.zeros(3), np.ones(3)))


def test_roc_auc_by_hand() -> None:
    assert roc_auc(Y, S) == pytest.approx(0.75)  # 3 de 4 pares em ordem
    assert roc_auc(Y, np.full(4, 0.3)) == pytest.approx(0.5)


def test_brier_and_calibration() -> None:
    assert brier(Y, S) == pytest.approx((0.01 + 0.64 + 0.09 + 0.01) / 4)
    y = np.array([1, 0, 0, 0])
    assert ece(y, np.full(4, 0.25)) == pytest.approx(0.0)
    table = calibration_table(np.array([0, 0, 1, 1]), np.array([0.1, 0.1, 0.9, 0.9]), bins=2)
    assert [b["n"] for b in table] == [2, 2] and table[1]["observada"] == 1.0
    assert ece(np.array([0, 0, 1, 1]), np.array([0.1, 0.1, 0.9, 0.9]), bins=2) == pytest.approx(0.1)


def test_top_k_per_day() -> None:
    y = np.array([1, 0, 0, 1, 0, 0])
    s = np.array([0.9, 0.5, 0.1, 0.2, 0.8, 0.3])
    day = np.array(["d1", "d1", "d1", "d2", "d2", "d2"])
    assert top_k_per_day(y, s, day, k=1, seed=0) == {"acertos": 1, "sinalizados": 2, "positivos": 2}
    assert top_k_per_day(y, s, day, k=3, seed=0)["acertos"] == 2


def test_bootstrap_is_deterministic_and_brackets_estimate() -> None:
    rng = np.random.default_rng(1)
    day = np.repeat(np.arange(30), 20)
    y = rng.integers(0, 2, len(day))
    s = y * 0.3 + rng.random(len(day))
    a = bootstrap_by_day(y, s, day, average_precision, reps=50, seed=7)
    b = bootstrap_by_day(y, s, day, average_precision, reps=50, seed=7)
    assert a == b and a[0] <= average_precision(y, s) <= a[1]
