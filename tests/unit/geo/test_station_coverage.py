import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from risco_energia_ce.geo.station_coverage import coverage_summary, nearest_station_distance


def test_nearest_station_distance_and_bands() -> None:
    # Circuitos em graus perto de (-39, -4); uma estação dentro de A, outra ~ 55 km a leste de B.
    hulls = gpd.GeoDataFrame(
        {"CTMT": ["A", "B"]},
        geometry=[box(-39.01, -4.01, -38.99, -3.99), box(-38.51, -4.01, -38.49, -3.99)],
        crs="EPSG:4674",
    )
    stations = pd.DataFrame({"codigo": ["S1", "S2"], "lat": [-4.0, -4.0], "lon": [-39.0, -38.0]})
    d = nearest_station_distance(hulls, stations).set_index("CTMT")
    assert d.loc["A", "dist_km"] == 0.0
    assert d.loc["A", "estacao_mais_proxima"] == "S1"
    assert d.loc["B", "dist_km"] == pytest.approx(53.6, abs=3.0)

    ucs = pd.DataFrame({"CTMT": ["A", "B"], "uc_total": [100, 300]})
    s = coverage_summary(d.reset_index(), ucs)
    assert s["ate_km"]["10"] == {"circuitos": 1, "uc": 100}
    assert s["ate_km"]["50"] == {"circuitos": 1, "uc": 100}
    assert s["uc_total"] == 400
