"""C2: distância de cada circuito à estação meteorológica mais próxima."""

from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from risco_energia_ce.geo.circuits import METRIC_CRS, quantiles

DISTANCE_BANDS_KM = (10, 25, 50)


def nearest_station_distance(hulls: gpd.GeoDataFrame, stations: pd.DataFrame) -> pd.DataFrame:
    """Distância (km) da envoltória de cada circuito à estação mais próxima (0 se dentro).

    `hulls` em qualquer CRS; `stations` com colunas lat/lon (graus, SIRGAS/WGS84).
    """
    pts = gpd.GeoDataFrame(
        stations[["codigo"]].reset_index(drop=True),
        geometry=gpd.points_from_xy(stations["lon"], stations["lat"]),
        crs="EPSG:4674",
    ).to_crs(METRIC_CRS)
    polys = hulls.to_crs(METRIC_CRS)
    tree = shapely.STRtree(pts.geometry.values)
    idx = tree.nearest(polys.geometry.values)
    dist = shapely.distance(polys.geometry.values, pts.geometry.values[idx]) / 1000.0
    return pd.DataFrame(
        {
            "CTMT": polys["CTMT"].to_numpy(),
            "estacao_mais_proxima": pts["codigo"].to_numpy()[idx],
            "dist_km": np.asarray(dist, dtype=float),
        }
    )


def coverage_summary(distances: pd.DataFrame, ucs: pd.DataFrame) -> dict[str, Any]:
    """Resumo por circuito e ponderado por unidades consumidoras."""
    merged = distances.merge(ucs[["CTMT", "uc_total"]], on="CTMT", how="left").fillna(
        {"uc_total": 0}
    )
    total_uc = float(merged["uc_total"].sum())
    bands = {}
    for km in DISTANCE_BANDS_KM:
        within = merged["dist_km"] <= km
        bands[str(km)] = {
            "circuitos": int(within.sum()),
            "uc": int(merged.loc[within, "uc_total"].sum()),
        }
    return {
        "circuitos": len(merged),
        "uc_total": int(total_uc),
        "dist_km": quantiles(merged["dist_km"]),
        "ate_km": bands,
        "estacoes_distintas_usadas": int(merged["estacao_mais_proxima"].nunique()),
    }


def load_hulls(path: Path) -> gpd.GeoDataFrame:
    return gpd.read_file(path, layer="envoltorias", engine="pyogrio")
