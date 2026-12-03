"""Vento por circuito-dia (D−1 e teto) e faixas de percentil."""

from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from risco_energia_ce.modeling.baselines import (
    WIND_BIN_ORDER,
    apply_bin_factors,
    factors_by_bin,
    wind_bin,
)
from risco_energia_ce.modeling.wind_features import build_wind_features


def test_wind_features_take_the_max_station_of_the_right_day(tmp_path: Path) -> None:
    panel = pd.DataFrame({"alimentador": ["A", "A"], "dia": [date(2025, 3, 10), date(2025, 3, 11)]})
    panel_path = tmp_path / "painel.parquet"
    panel.to_parquet(panel_path)
    pct = pd.DataFrame(
        {
            "estacao_id": [1, 2, 1, 1],
            "data": [date(2025, 3, 9), date(2025, 3, 9), date(2025, 3, 10), date(2025, 3, 11)],
            "vento_pct": [0.5, 0.97, 0.8, np.nan],
        }
    )
    assign = pd.DataFrame({"alimentador": ["A", "A"], "posto_id": [1, 2], "regra": "dentro"})
    out = tmp_path / "v.parquet"
    counts = build_wind_features(duckdb.connect(), panel_path, pct, assign, out)
    f = pd.read_parquet(out).set_index("dia")
    assert f.loc[date(2025, 3, 10), "vento_pct_d1"] == 0.97  # D−1 = 09/03, maior das duas
    assert f.loc[date(2025, 3, 10), "vento_estacoes_d1"] == 2
    assert f.loc[date(2025, 3, 10), "teto_vento_pct_d0"] == 0.8  # o próprio dia
    assert np.isnan(f.loc[date(2025, 3, 11), "teto_vento_pct_d0"])  # sem percentil válido
    assert counts["linhas"] == 2 and counts["atribuicao"]["estacoes"] == 2


def test_wind_bins_and_factors() -> None:
    pct = pd.Series([0.1, 0.6, 0.8, 0.92, 0.97, 0.995, np.nan])
    assert wind_bin(pct).tolist() == list(WIND_BIN_ORDER)
    labels = wind_bin(pd.Series([0.1] * 100 + [0.995] * 100))
    y = pd.Series([0] * 90 + [1] * 10 + [1] * 30 + [0] * 70)
    f = factors_by_bin(y, np.full(200, 0.1), labels, WIND_BIN_ORDER)
    assert f["≥p99"]["fator"] == pytest.approx((30 + 10) / (10 + 10))
    p = apply_bin_factors(np.array([0.1, 0.1]), wind_bin(pd.Series([0.995, 0.6])), f)
    assert p.tolist() == pytest.approx([0.2, 0.1])  # faixa sem treino: fator 1
