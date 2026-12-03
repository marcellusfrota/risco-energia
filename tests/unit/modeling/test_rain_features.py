"""Chuva por circuito-dia: atribuição de postos, dias do arquivo e fatores por faixa."""

from datetime import date, timedelta
from pathlib import Path

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from risco_energia_ce.ingestion.funceme_rain import STATUS_MISSING_999, STATUS_OK
from risco_energia_ce.modeling.baselines import predict_rain_adjusted, rain_bin, rain_factors
from risco_energia_ce.modeling.rain_features import assign_postos, build_rain_features


def hulls() -> gpd.GeoDataFrame:
    # Dois quadrados de ~0,1° em Fortaleza e um circuito isolado a ~1° de distância.
    return gpd.GeoDataFrame(
        {"CTMT": ["A", "B"]},
        geometry=[box(-38.6, -3.8, -38.5, -3.7), box(-39.6, -4.8, -39.5, -4.7)],
        crs="EPSG:4674",
    )


STATIONS = pd.DataFrame(
    {
        "posto_id": [1, 2, 3],
        "lat": [-3.75, -3.69, -3.30],  # 1 dentro de A; 2 ~1 km fora de A; 3 longe de tudo
        "lon": [-38.55, -38.55, -38.55],
    }
)


def test_assign_postos_buffer_and_fallback() -> None:
    a = assign_postos(hulls(), STATIONS, buffer_km=5.0)
    pairs = {(r.alimentador, r.posto_id, r.regra) for r in a.itertuples()}
    assert ("A", 1, "dentro") in pairs and ("A", 2, "dentro") in pairs
    assert not any(p[0] == "A" and p[1] == 3 for p in pairs)
    b = a[a["alimentador"] == "B"]
    assert len(b) == 1 and b["regra"].iloc[0] == "mais_proximo"


def test_rain_features_use_the_right_file_days(tmp_path: Path) -> None:
    start, end = date(2025, 3, 10), date(2025, 3, 12)
    con = duckdb.connect()
    panel = pd.DataFrame({"alimentador": ["A", "A"], "dia": [start, start + timedelta(days=1)]})
    panel_path = tmp_path / "painel.parquet"
    panel.to_parquet(panel_path)
    # Posto 1: arquivo dias 6..12 de março.
    mm = {6: 1.0, 7: 2.0, 8: 3.0, 9: 40.0, 10: 5.0, 11: 7.0, 12: 0.0}
    rows = [(1, date(2025, 3, d), v, STATUS_OK) for d, v in mm.items()]
    rows.append((2, date(2025, 3, 9), None, STATUS_MISSING_999))
    rain = pd.DataFrame(rows, columns=["posto_id", "data", "mm", "status"])
    rain["data"] = rain["data"].astype("date32[pyarrow]")
    rain_path = tmp_path / "chuva.parquet"
    rain.to_parquet(rain_path)
    assign = pd.DataFrame({"alimentador": ["A", "A"], "posto_id": [1, 2], "regra": "dentro"})
    out = tmp_path / "f.parquet"
    counts = build_rain_features(
        con, panel_path, rain_path, {"op": assign, "or": assign}, out, start, end
    )
    f = pd.read_parquet(out).set_index("dia")
    d10 = f.loc[start]
    assert d10["op_chuva_max_d1"] == 40.0  # arquivo do dia 9: 7h de 8/3 às 7h de 9/3
    assert d10["op_postos_d1"] == 1  # o posto 2 está ausente no dia 9
    assert d10["op_chuva_max_3d"] == pytest.approx(2.0 + 3.0 + 40.0)  # dias 7, 8 e 9
    assert d10["teto_max_janela"] == pytest.approx(5.0 + 7.0)  # dias 10 e 11 do arquivo
    assert f.loc[start + timedelta(days=1), "op_chuva_max_d1"] == 5.0
    assert counts["linhas"] == 2 and counts["atribuicao"]["op"]["postos"] == 2


def test_rain_bins_and_factors() -> None:
    mm = pd.Series([0.0, 0.5, 5.0, 20.0, 45.0, 80.0, np.nan])
    assert rain_bin(mm).tolist() == [
        "0",
        "(0;1]",
        "(1;10]",
        "(10;30]",
        "(30;60]",
        ">60",
        "sem dado",
    ]
    y = pd.Series([0] * 90 + [1] * 10 + [1] * 30 + [0] * 70)
    expected = np.full(200, 0.1)
    rain = pd.Series([0.0] * 100 + [50.0] * 100)
    f = rain_factors(y, expected, rain)
    assert f["0"]["fator"] == pytest.approx((10 + 10) / (10 + 10))
    assert f["(30;60]"]["fator"] == pytest.approx((30 + 10) / (10 + 10))
    p = predict_rain_adjusted(np.array([0.1, 0.1, 0.1]), pd.Series([0.0, 50.0, 5.0]), f)
    assert p.tolist() == pytest.approx([0.1, 0.2, 0.1])  # faixa sem treino: fator 1
