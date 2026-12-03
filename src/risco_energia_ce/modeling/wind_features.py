"""Variáveis de vento por circuito-dia (PCDs da FUNCEME, D-016).

Para o dia D (`as_of` às 00:00 de D):
- `vento_pct_d1`: maior percentil (no histórico de treino de cada estação) do vento máximo
  de D−1 entre as estações do circuito. Dia civil inteiro, já encerrado no `as_of`;
  supõe-se que a PCD transmite a tempo (`HIPÓTESE`, telemetria automática).
- `teto_vento_pct_d0`: o mesmo para o próprio dia D. Usa o futuro: só serve de teto.
"""

import logging
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

logger = logging.getLogger(__name__)


def build_wind_features(
    con: duckdb.DuckDBPyConnection,
    panel: Path,
    percentiles: pd.DataFrame,
    assignment: pd.DataFrame,
    out: Path,
) -> dict[str, Any]:
    """Grava as variáveis de vento para toda a grade do painel.

    `percentiles`: estacao_id, data, vento_pct. `assignment`: alimentador, posto_id (= estação).
    """
    con.register("wind_pct", percentiles[["estacao_id", "data", "vento_pct"]])
    con.register("wind_assign", assignment)
    sql = f"""
    WITH w AS (
        SELECT estacao_id, CAST(data AS DATE) AS data, vento_pct FROM wind_pct
        WHERE vento_pct IS NOT NULL
    ),
    per_day AS (
        SELECT a.alimentador, w.data, max(w.vento_pct) AS pct, count(*) AS estacoes
        FROM wind_assign a JOIN w ON w.estacao_id = a.posto_id
        GROUP BY 1, 2
    )
    SELECT p.alimentador, p.dia,
           y.pct AS vento_pct_d1, coalesce(y.estacoes, 0) AS vento_estacoes_d1,
           t.pct AS teto_vento_pct_d0
    FROM (SELECT alimentador, dia FROM {parquet_relation(panel)}) p
    LEFT JOIN per_day y
      ON y.alimentador = p.alimentador AND y.data = CAST(p.dia - INTERVAL 1 DAY AS DATE)
    LEFT JOIN per_day t ON t.alimentador = p.alimentador AND t.data = p.dia
    ORDER BY p.alimentador, p.dia
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({sql}) TO {quote_literal(out.as_posix())} (FORMAT parquet)")
    rows, d1, d0 = con.execute(
        f"SELECT count(*), count(vento_pct_d1), count(teto_vento_pct_d0) "
        f"FROM {parquet_relation(out)}"
    ).fetchall()[0]
    by_year = con.execute(
        f"SELECT year(dia), count(*), count(vento_pct_d1) FROM {parquet_relation(out)} "
        "GROUP BY 1 ORDER BY 1"
    ).fetchall()
    counts = {
        "linhas": int(rows),
        "linhas_com_vento_d1": int(d1),
        "linhas_com_vento_d0": int(d0),
        "cobertura_d1_por_ano": {str(y): [int(c), int(n)] for y, n, c in by_year},
        "atribuicao": {
            "pares_circuito_estacao": len(assignment),
            "estacoes": int(assignment["posto_id"].nunique()),
            "circuitos_so_com_a_mais_proxima": int(
                assignment.groupby("alimentador")["regra"]
                .agg(lambda r: set(r) == {"mais_proximo"})
                .sum()
            ),
        },
    }
    logger.info("wind_features.built rows=%d with_d1=%d", rows, d1)
    return counts
