"""D-015: auditoria do histórico de interrupções (2018–2024) ao lado de 2025–2026.

Mede, por ano, o que a extração manteve, a classificação dos trechos, o casamento dos
alimentadores com a BDGD 2025 e os circuito-dias positivos no universo da Fase 1. Serve
para decidir se os anos antigos são comparáveis antes de treinar com eles.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb

from risco_energia_ce.modeling.panel import K_PRIMARY
from risco_energia_ce.normalization.trechos import (
    CLASS_PLANNED,
    CLASS_UNCERTAIN,
    CLASS_UNPLANNED,
)
from risco_energia_ce.profiling.columns import parquet_relation


def history_audit(
    con: duckdb.DuckDBPyConnection,
    trechos: Sequence[Path],
    ctmt: Path,
    extract_counts: dict[str, dict[str, int]],
) -> dict[str, Any]:
    t = parquet_relation(trechos)
    universe = f"SELECT COD_ID FROM {parquet_relation(ctmt)} WHERE n_segmentos > 0"
    rows = con.execute(
        f"""
        SELECT year(inicio) AS ano, count(*),
               count(*) FILTER (WHERE classe = '{CLASS_UNPLANNED}'),
               count(*) FILTER (WHERE classe = '{CLASS_PLANNED}'),
               count(*) FILTER (WHERE classe = '{CLASS_UNCERTAIN}'),
               count(*) FILTER (WHERE alimentador IN ({universe})),
               count(DISTINCT alimentador),
               count(DISTINCT alimentador) FILTER (WHERE alimentador IN ({universe})),
               min(inicio), max(inicio),
               count(*) FILTER (WHERE afetados = 0),
               coalesce(sum(afetados) FILTER (WHERE classe = '{CLASS_UNPLANNED}'), 0)
        FROM {t} GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    positives = dict(
        con.execute(
            f"""
            SELECT ano, count(*) FILTER (WHERE af >= {K_PRIMARY}) FROM (
                SELECT year(inicio) AS ano, alimentador, CAST(inicio AS DATE), sum(afetados) AS af
                FROM {t}
                WHERE classe = '{CLASS_UNPLANNED}' AND alimentador IN ({universe})
                GROUP BY 1, 2, 3)
            GROUP BY 1
            """
        ).fetchall()
    )
    first_seen = dict(
        con.execute(
            f"""
            SELECT year(desde), count(*) FROM (
                SELECT alimentador, min(inicio) AS desde FROM {t}
                WHERE alimentador IN ({universe}) GROUP BY 1)
            GROUP BY 1
            """
        ).fetchall()
    )
    never = con.execute(
        f"SELECT count(*) FROM ({universe}) u WHERE COD_ID NOT IN (SELECT alimentador FROM {t})"
    ).fetchall()[0][0]
    per_year = []
    for r in rows:
        year = int(r[0])
        per_year.append(
            {
                "ano": year,
                "extracao": extract_counts.get(str(year)),
                "trechos": int(r[1]),
                "nao_programados": int(r[2]),
                "programados": int(r[3]),
                "incertos": int(r[4]),
                "trechos_com_alimentador_na_bdgd": int(r[5]),
                "alimentadores": int(r[6]),
                "alimentadores_na_bdgd": int(r[7]),
                "primeiro_inicio": str(r[8]),
                "ultimo_inicio": str(r[9]),
                "trechos_com_zero_afetados": int(r[10]),
                "afetados_nao_programados": int(r[11]),
                "circuito_dias_k100": int(positives.get(year, 0)),
                "circuitos_vistos_pela_primeira_vez": int(first_seen.get(year, 0)),
            }
        )
    return {"por_ano": per_year, "circuitos_do_universo_nunca_vistos": int(never)}
