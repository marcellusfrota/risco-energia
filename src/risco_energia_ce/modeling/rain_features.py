"""Variáveis de chuva por circuito-dia (FUNCEME, D-009; docs/fase1_benchmark.md §3.1).

No arquivo da FUNCEME, o dia F guarda a chuva das 7h de F−1 às 7h de F. Para o dia D
(`as_of` às 00:00 de D):
- `*_max_d1`: maior leitura de F = D−1 entre os postos do circuito, a mais recente já medida;
- `*_max_3d`: maior soma de F = D−3…D−1 entre os postos (só com os três dias válidos);
- `teto_max_janela`: maior soma de F = D e D+1 (7h de D−1 às 7h de D+1). Usa o futuro: só
  serve de teto, nunca como variável do produto.
"""

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import geopandas as gpd
import pandas as pd
import shapely

from risco_energia_ce.geo.circuits import METRIC_CRS
from risco_energia_ce.ingestion.funceme_rain import STATUS_OK
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

logger = logging.getLogger(__name__)


def assign_postos(
    hulls: gpd.GeoDataFrame, stations: pd.DataFrame, buffer_km: float
) -> pd.DataFrame:
    """Postos dentro da envoltória ampliada em `buffer_km`; sem nenhum, o mais próximo.

    `stations` precisa de posto_id, lat, lon (só postos com coordenada válida).
    """
    pts = gpd.GeoDataFrame(
        stations[["posto_id"]].reset_index(drop=True),
        geometry=gpd.points_from_xy(stations["lon"], stations["lat"]),
        crs="EPSG:4674",
    ).to_crs(METRIC_CRS)
    polys = hulls[["CTMT", "geometry"]].to_crs(METRIC_CRS).reset_index(drop=True)
    buffered = polys.assign(geometry=polys.buffer(buffer_km * 1000.0))
    inside = gpd.sjoin(pts, buffered, predicate="within")[["CTMT", "posto_id"]]
    inside = inside.assign(regra="dentro")
    missing = polys[~polys["CTMT"].isin(set(inside["CTMT"]))]
    parts = [inside]
    if len(missing) and len(pts):
        idx = shapely.STRtree(pts.geometry.values).nearest(missing.geometry.values)
        parts.append(
            pd.DataFrame(
                {
                    "CTMT": missing["CTMT"].to_numpy(),
                    "posto_id": pts["posto_id"].to_numpy()[idx],
                    "regra": "mais_proximo",
                }
            )
        )
    out = pd.concat(parts, ignore_index=True).rename(columns={"CTMT": "alimentador"})
    out["posto_id"] = out["posto_id"].astype("int32")
    return out.drop_duplicates(["alimentador", "posto_id"]).sort_values(
        ["alimentador", "posto_id"], ignore_index=True
    )


def _per_posto_sql(rain: str, start: date, end: date) -> str:
    """Chuva válida por posto e dia de arquivo, com a soma de 3 dias e a da janela."""
    return f"""
        per_posto AS (
            SELECT posto_id, data,
                   CASE WHEN status = '{STATUS_OK}' THEN mm END AS mm
            FROM {rain}
            WHERE data >= DATE '{start}' AND data < DATE '{end}'
        ),
        rolled AS (
            SELECT p.posto_id, p.data, p.mm,
                   CASE WHEN count(p.mm) OVER w3 = 3 THEN sum(p.mm) OVER w3 END AS soma3,
                   p.mm + nx.mm AS janela
            FROM per_posto p
            LEFT JOIN per_posto nx
              ON nx.posto_id = p.posto_id AND nx.data = CAST(p.data + INTERVAL 1 DAY AS DATE)
            WINDOW w3 AS (PARTITION BY p.posto_id ORDER BY p.data
                          RANGE BETWEEN INTERVAL 2 DAYS PRECEDING AND CURRENT ROW)
        )"""


def build_rain_features(
    con: duckdb.DuckDBPyConnection,
    panel: Path,
    rain_daily: Path,
    assignments: dict[str, pd.DataFrame],
    out: Path,
    start: date,
    end: date,
) -> dict[str, Any]:
    """Grava as variáveis de chuva para toda a grade do painel.

    `assignments`: {"op": ..., "or": ...}, postos de cada rede por circuito.
    """
    for name, frame in assignments.items():
        con.register(f"assign_{name}", frame)
    rain = parquet_relation(rain_daily)
    rain_start, rain_end = start - timedelta(days=5), end + timedelta(days=2)
    sql = f"""
    WITH {_per_posto_sql(rain, rain_start, rain_end)},
    op AS (
        SELECT a.alimentador, CAST(r.data + INTERVAL 1 DAY AS DATE) AS dia,
               max(r.mm) AS op_chuva_max_d1, max(r.soma3) AS op_chuva_max_3d,
               count(r.mm) AS op_postos_d1
        FROM assign_op a JOIN rolled r USING (posto_id) GROUP BY 1, 2
    ),
    orc AS (
        SELECT a.alimentador, CAST(r.data + INTERVAL 1 DAY AS DATE) AS dia,
               max(r.mm) AS or_chuva_max_d1, max(r.soma3) AS or_chuva_max_3d,
               count(r.mm) AS or_postos_d1
        FROM assign_or a JOIN rolled r USING (posto_id) GROUP BY 1, 2
    ),
    teto AS (
        SELECT a.alimentador, r.data AS dia, max(r.janela) AS teto_max_janela
        FROM assign_or a JOIN rolled r USING (posto_id) GROUP BY 1, 2
    )
    SELECT p.alimentador, p.dia,
           op.op_chuva_max_d1, op.op_chuva_max_3d, coalesce(op.op_postos_d1, 0) AS op_postos_d1,
           orc.or_chuva_max_d1, orc.or_chuva_max_3d, coalesce(orc.or_postos_d1, 0) AS or_postos_d1,
           teto.teto_max_janela
    FROM (SELECT alimentador, dia FROM {parquet_relation(panel)}) p
    LEFT JOIN op ON op.alimentador = p.alimentador AND op.dia = p.dia
    LEFT JOIN orc ON orc.alimentador = p.alimentador AND orc.dia = p.dia
    LEFT JOIN teto ON teto.alimentador = p.alimentador AND teto.dia = p.dia
    ORDER BY p.alimentador, p.dia
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({sql}) TO {quote_literal(out.as_posix())} (FORMAT parquet)")
    cols = ("op_chuva_max_d1", "op_chuva_max_3d", "or_chuva_max_d1", "or_chuva_max_3d")
    stats = con.execute(
        "SELECT count(*), "
        + ", ".join(f"count({c})" for c in (*cols, "teto_max_janela"))
        + f" FROM {parquet_relation(out)}"
    ).fetchall()[0]
    counts: dict[str, Any] = {
        "linhas": int(stats[0]),
        "linhas_com_valor": {
            c: int(v) for c, v in zip((*cols, "teto_max_janela"), stats[1:], strict=True)
        },
        "atribuicao": {
            name: {
                "pares_circuito_posto": len(frame),
                "circuitos": int(frame["alimentador"].nunique()),
                "postos": int(frame["posto_id"].nunique()),
                "circuitos_so_com_o_mais_proximo": int(
                    frame.groupby("alimentador")["regra"]
                    .agg(lambda r: set(r) == {"mais_proximo"})
                    .sum()
                ),
                "postos_por_circuito_mediana": float(frame.groupby("alimentador").size().median()),
            }
            for name, frame in assignments.items()
        },
    }
    logger.info("rain_features.built rows=%d", counts["linhas"])
    return counts
