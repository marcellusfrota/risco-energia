"""Geometria de circuitos com feições sintéticas em coordenadas métricas simples."""

import geopandas as gpd
import pytest
from shapely.geometry import LineString, MultiLineString, box

from risco_energia_ce.geo.circuits import (
    circuit_shapes,
    conjunto_polygon_agreement,
    hull_overlap,
    quantiles,
    segment_conjunto_consistency,
    substation_distance,
)
from risco_energia_ce.geo.granularity import classify

CRS = "EPSG:31984"


@pytest.fixture
def segments() -> gpd.GeoDataFrame:
    # Circuito A: dois segmentos formando um "L" de 1 km x 1 km, no conjunto 1.
    # Circuito B: um segmento longe, no conjunto 2.
    return gpd.GeoDataFrame(
        {"CTMT": ["A", "B", "A"], "CONJ": ["1", "2", "1"]},
        geometry=[
            LineString([(0, 0), (1000, 0)]),
            MultiLineString([[(5000, 0), (6000, 0)]]),
            LineString([(1000, 0), (1000, 1000)]),
        ],
        crs=CRS,
    )


def test_circuit_shapes_length_and_hull(segments: gpd.GeoDataFrame) -> None:
    shapes = circuit_shapes(segments)
    a = shapes.set_index("CTMT").loc["A"]
    assert a["n_segmentos"] == 2
    assert a["comprimento_km"] == pytest.approx(2.0)
    assert a["envoltoria_km2"] == pytest.approx(0.5)  # triângulo de 1 km x 1 km
    assert list(shapes["CTMT"]) == ["A", "B"]


def test_hull_overlap_counts_neighbors() -> None:
    hulls = gpd.GeoDataFrame(
        {"CTMT": ["A", "B", "C"]},
        geometry=[box(0, 0, 10, 10), box(5, 0, 15, 10), box(100, 100, 110, 110)],
        crs=CRS,
    )
    ov = hull_overlap(hulls).set_index("CTMT")
    assert ov.loc["A", "n_sobrepostos"] == 1
    assert ov.loc["A", "fracao_sobreposta"] == pytest.approx(0.5)
    assert ov.loc["C", "n_sobrepostos"] == 0


def test_substation_distance_own_vs_random(segments: gpd.GeoDataFrame) -> None:
    subs = gpd.GeoDataFrame(
        {"COD_ID": ["S1", "S2"]},
        geometry=[box(-10, -10, 0, 0), box(6000, 0, 6010, 10)],
        crs=CRS,
    )
    d = substation_distance(segments, {"A": "S1", "B": "S2"}, subs).set_index("CTMT")
    assert d.loc["A", "dist_sub_propria_m"] == 0.0
    assert d.loc["B", "dist_sub_propria_m"] == 0.0


def test_conjunto_polygons_detect_swapped_codes(segments: gpd.GeoDataFrame) -> None:
    # Polígonos com códigos trocados: a rede do conjunto 1 cai no polígono "2".
    conj = gpd.GeoDataFrame(
        {"COD_ID": [2, 1]},
        geometry=[box(-100, -100, 2000, 2000), box(4000, -100, 7000, 100)],
        crs=CRS,
    )
    agreement = conjunto_polygon_agreement(segments, conj)
    assert agreement == {"concordantes": 0, "total": 2}
    per_circuit = segment_conjunto_consistency(segments, conj).set_index("CTMT")
    assert per_circuit.loc["A", "outro"] == 2 and per_circuit.loc["A", "mesmo"] == 0


def test_quantiles_handles_empty() -> None:
    import pandas as pd

    assert quantiles(pd.Series([], dtype=float)) == {"n": 0}
    q = quantiles(pd.Series([1.0, 2.0, 3.0]))
    assert q["n"] == 3 and q["p50"] == 2.0


def _evidence(poly_ok: int, mun_hits: int) -> dict[str, object]:
    return {
        "juncao": {"match_inequivoco": 999, "elegiveis": 1000, "geometria_ausente": 1},
        "municipio": {
            "codigo_ibge_ce_valido": 100,
            "trechos_2026": 100,
            "mapeamento_alimentador_municipio_acerto": mun_hits,
            "mapeamento_alimentador_municipio_den": 100,
        },
        "fracao_afetada": {"fracao_do_circuito_afetada": {"n": 10, "p50": 0.0002}},
        "conjunto": {"trechos": 1000, "trechos_com_conjunto_em_CONJ": 1000},
        "conjunto_poligono_vs_segmentos": {"concordantes": poly_ok, "total": 100},
        "conj_area_km2": {"n": 1, "p50": 1000.0},
    }


def test_classify_levels() -> None:
    levels = {c["nivel"]: c["classe"] for c in classify(_evidence(poly_ok=2, mun_hits=98))}
    assert levels["circuito (alimentador MT)"] == "condicional"
    assert levels["conjunto elétrico"] == "condicional"
    assert levels["município"] == "viavel"
    assert levels["bairro / CEP / endereço"] == "nao_sustentado"

    good = {c["nivel"]: c["classe"] for c in classify(_evidence(poly_ok=99, mun_hits=90))}
    assert good["conjunto elétrico"] == "viavel"
    assert good["município"] == "condicional"
