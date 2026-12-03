"""F0.5: geometria dos circuitos de média tensão a partir dos segmentos (SSDMT).

A BDGD não traz polígono de circuito: `CTMT` é tabela e a rede está em `SSDMT`
(linhas). Aqui o circuito vira (a) comprimento total da rede e (b) envoltória convexa
dos segmentos. A envoltória é um limite superior grosseiro da área servida, não a área
afetada por um evento.
"""

import logging
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from risco_energia_ce.profiling.bdgd import read_columns

logger = logging.getLogger(__name__)

# SIRGAS 2000 / UTM 24S: cobre a longitude do Ceará (-41,4 a -37,2) e mede em metros.
METRIC_CRS = "EPSG:31984"
SOURCE_CRS = "EPSG:4674"


@dataclass(frozen=True)
class LayerValidity:
    layer: str
    crs: str | None
    features: int
    null_geometries: int
    empty_geometries: int
    invalid_geometries: int


def read_layer(gdb_zip: Path, layer: str, columns: list[str]) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(gdb_zip, layer=layer, columns=columns, engine="pyogrio")
    logger.info("geo.read layer=%s rows=%d crs=%s", layer, len(gdf), gdf.crs)
    return gdf


def validity(layer: str, gdf: gpd.GeoDataFrame) -> LayerValidity:
    geoms = gdf.geometry.values
    present = ~pd.isna(geoms)
    return LayerValidity(
        layer=layer,
        crs=None if gdf.crs is None else gdf.crs.to_string(),
        features=len(gdf),
        null_geometries=int((~present).sum()),
        empty_geometries=int(shapely.is_empty(geoms[present]).sum()),
        invalid_geometries=int((~shapely.is_valid(geoms[present])).sum()),
    )


def circuit_shapes(segments: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Por circuito: nº de segmentos, comprimento (km) e envoltória convexa (km²).

    `segments` deve estar em CRS métrico e ter a coluna `CTMT`.
    """
    seg = segments[~segments.geometry.isna()].copy()
    seg["comprimento_m"] = seg.geometry.length
    codes, index = np.unique(seg["CTMT"].to_numpy(dtype=str), return_inverse=True)
    # geometrycollections exige índices ordenados.
    order = np.argsort(index, kind="stable")
    collections = shapely.geometrycollections(
        np.asarray(seg.geometry.values)[order], indices=index[order]
    )
    hulls = shapely.convex_hull(collections)
    stats = seg.groupby("CTMT").agg(
        n_segmentos=("CTMT", "size"), comprimento_m=("comprimento_m", "sum")
    )
    out = gpd.GeoDataFrame(
        {
            "CTMT": codes,
            "n_segmentos": stats.loc[codes, "n_segmentos"].to_numpy(),
            "comprimento_km": stats.loc[codes, "comprimento_m"].to_numpy() / 1000.0,
        },
        geometry=hulls,
        crs=segments.crs,
    )
    out["envoltoria_km2"] = out.geometry.area / 1e6
    return out.sort_values("CTMT").reset_index(drop=True)


def hull_overlap(hulls: gpd.GeoDataFrame) -> pd.DataFrame:
    """Para cada envoltória: quantas outras a intersectam e que fração dela é coberta."""
    polys = hulls[hulls.geometry.geom_type == "Polygon"].reset_index(drop=True)
    tree = shapely.STRtree(polys.geometry.values)
    left, right = tree.query(polys.geometry.values, predicate="intersects")
    keep = left != right
    left, right = left[keep], right[keep]
    rows = []
    for i, geom in enumerate(polys.geometry.values):
        others = polys.geometry.values[right[left == i]]
        covered = 0.0
        if len(others):
            covered = shapely.intersection(geom, shapely.union_all(others)).area / geom.area
        rows.append(
            {
                "CTMT": polys.at[i, "CTMT"],
                "n_sobrepostos": len(others),
                "fracao_sobreposta": covered,
            }
        )
    return pd.DataFrame(rows)


def segment_conjunto_consistency(
    segments_src_crs: gpd.GeoDataFrame, conj: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Compara o CONJ de atributo de cada segmento com o polígono CONJ onde ele cai.

    Usa um ponto sobre cada segmento (point_on_surface). Devolve, por circuito, o nº de
    segmentos dentro do conjunto do atributo, em outro conjunto e fora de qualquer um.
    """
    pts = gpd.GeoDataFrame(
        {"CTMT": segments_src_crs["CTMT"].to_numpy(), "CONJ": segments_src_crs["CONJ"].to_numpy()},
        geometry=shapely.point_on_surface(segments_src_crs.geometry.values),
        crs=segments_src_crs.crs,
    )
    joined = gpd.sjoin(pts, conj[["COD_ID", "geometry"]], how="left", predicate="within")
    # Um ponto na fronteira pode cair em dois polígonos; fica o primeiro por segmento.
    joined = joined[~joined.index.duplicated(keep="first")]
    status = np.where(
        joined["COD_ID"].isna(),
        "fora",
        np.where(joined["COD_ID"].astype(str) == joined["CONJ"].astype(str), "mesmo", "outro"),
    )
    table = pd.crosstab(joined["CTMT"], status)
    for col in ("mesmo", "outro", "fora"):
        if col not in table:
            table[col] = 0
    return table[["mesmo", "outro", "fora"]].reset_index()


def substation_distance(
    segments_metric: gpd.GeoDataFrame,
    circuit_substation: dict[str, str],
    substations_metric: gpd.GeoDataFrame,
    seed: int = 42,
) -> pd.DataFrame:
    """Distância (m) da rede de cada circuito ao polígono da própria subestação.

    Todo alimentador sai de uma subestação: distância ~0 indica que geometria e
    atributos (CTMT.SUB) são coerentes. A distância a uma subestação sorteada (seed
    fixa) serve de referência do que seria acaso.
    """
    sub_geom = dict(
        zip(
            substations_metric["COD_ID"].astype(str),
            substations_metric.geometry.values,
            strict=True,
        )
    )
    codes = sorted(sub_geom)
    rng = np.random.default_rng(seed)
    rows = []
    for circuit, group in segments_metric.groupby("CTMT", sort=True):
        own = circuit_substation.get(str(circuit))
        if own not in sub_geom:
            continue
        network = shapely.GeometryCollection(list(group.geometry.values))
        other = codes[int(rng.integers(len(codes)))]
        rows.append(
            {
                "CTMT": circuit,
                "dist_sub_propria_m": float(shapely.distance(network, sub_geom[own])),
                "dist_sub_sorteada_m": float(shapely.distance(network, sub_geom[other])),
            }
        )
    return pd.DataFrame(rows)


def conjunto_polygon_agreement(
    segments_src_crs: gpd.GeoDataFrame, conj: gpd.GeoDataFrame
) -> dict[str, int]:
    """Para cada código de conjunto dos segmentos: o centróide de seus pontos cai no
    polígono CONJ de mesmo código? Devolve (concordantes, total)."""
    pts = shapely.point_on_surface(segments_src_crs.geometry.values)
    frame = gpd.GeoDataFrame(
        {"CONJ": segments_src_crs["CONJ"].astype(str).to_numpy()},
        geometry=pts,
        crs=segments_src_crs.crs,
    )
    centroids = frame.groupby("CONJ").geometry.apply(
        lambda g: shapely.MultiPoint(list(g.values)).centroid
    )
    cent = gpd.GeoDataFrame(
        {"CONJ": centroids.index.astype(str)},
        geometry=list(centroids.values),
        crs=segments_src_crs.crs,
    )
    joined = gpd.sjoin(cent, conj[["COD_ID", "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]
    agree = int((joined["COD_ID"].astype(str) == joined["CONJ"]).sum())
    return {"concordantes": agree, "total": len(joined)}


def consumers_per_circuit(gdb_zip: Path) -> pd.DataFrame:
    """Contagem de unidades consumidoras de BT e MT por circuito (só agregados)."""
    bt = Counter(read_columns(gdb_zip, "UCBT_tab", ["CTMT"])["CTMT"])
    mt = Counter(read_columns(gdb_zip, "UCMT_tab", ["CTMT"])["CTMT"])
    codes = sorted(set(bt) | set(mt))
    return pd.DataFrame(
        {
            "CTMT": codes,
            "uc_bt": [bt.get(c, 0) for c in codes],
            "uc_mt": [mt.get(c, 0) for c in codes],
        }
    ).assign(uc_total=lambda d: d["uc_bt"] + d["uc_mt"])


def quantiles(
    values: pd.Series, qs: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75, 0.9)
) -> dict[str, Any]:
    clean = values.dropna()
    if clean.empty:
        return {"n": 0}
    return {"n": len(clean), **{f"p{int(q * 100)}": float(clean.quantile(q)) for q in qs}}
