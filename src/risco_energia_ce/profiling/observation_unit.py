"""Métricas que descrevem o que é uma linha no arquivo de interrupções."""

from dataclasses import dataclass

import duckdb

from risco_energia_ce.normalization.schema_map import InterruptionSchema

# Formato dos códigos de alimentador observado nos dois anos e em CTMT.COD_ID da BDGD.
FEEDER_CODE_PATTERN = "[A-Z]{3}[0-9]{2}[A-Z0-9]{2}"


@dataclass(frozen=True)
class ObservationUnitMetrics:
    rows: int
    row_key_distinct: int | None
    orders: int
    orders_single_row: int
    orders_multi_row: int
    multi_row_same_start_different_end: int
    multi_row_multiple_feeders: int
    feeders_distinct: int
    feeder_missing: int
    feeder_pattern_mismatch: int
    start_min: str
    start_max: str
    end_before_start: int
    zero_duration: int
    affected_zero: int
    affected_one: int
    type_counts: dict[str, int]


def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def observation_unit_metrics(
    con: duckdb.DuckDBPyConnection, relation: str, schema: InterruptionSchema
) -> ObservationUnitMetrics:
    s = schema
    base = (
        f"SELECT {s.order_key_sql} AS ordem, {s.feeder_sql} AS alim, {s.start_sql} AS ini, "
        f"{s.end_sql} AS fim, {s.type_sql} AS tipo, {s.affected_sql} AS afetados"
        + (f", {s.row_key_sql} AS row_key" if s.row_key_sql else "")
        + f" FROM {relation}"
    )
    con.execute(f"CREATE OR REPLACE TEMP VIEW unit_base AS {base}")

    groups = (
        "SELECT ordem, count(*) n, count(DISTINCT ini) n_ini, count(DISTINCT fim) n_fim, "
        "count(DISTINCT alim) n_alim FROM unit_base GROUP BY 1"
    )
    row = con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE n = 1), count(*) FILTER (WHERE n > 1), "
        f"count(*) FILTER (WHERE n > 1 AND n_ini = 1 AND n_fim > 1), "
        f"count(*) FILTER (WHERE n > 1 AND n_alim > 1) FROM ({groups})"
    ).fetchone()
    orders, single, multi, staged, multi_feeder = (int(v) for v in row) if row else (0,) * 5

    rng = con.execute("SELECT CAST(min(ini) AS VARCHAR), CAST(max(ini) AS VARCHAR) FROM unit_base")
    start_min, start_max = rng.fetchone() or (None, None)
    types = con.execute(
        "SELECT CAST(tipo AS VARCHAR), count(*) FROM unit_base GROUP BY 1 ORDER BY 2 DESC, 1"
    ).fetchall()

    return ObservationUnitMetrics(
        rows=_scalar(con, "SELECT count(*) FROM unit_base"),
        row_key_distinct=(
            _scalar(con, "SELECT count(DISTINCT row_key) FROM unit_base") if s.row_key_sql else None
        ),
        orders=orders,
        orders_single_row=single,
        orders_multi_row=multi,
        multi_row_same_start_different_end=staged,
        multi_row_multiple_feeders=multi_feeder,
        feeders_distinct=_scalar(con, "SELECT count(DISTINCT alim) FROM unit_base"),
        feeder_missing=_scalar(
            con,
            "SELECT count(*) FROM unit_base WHERE alim IS NULL OR trim(alim) IN ('', 'NA')",
        ),
        feeder_pattern_mismatch=_scalar(
            con,
            "SELECT count(*) FROM unit_base WHERE alim IS NULL OR NOT "
            f"regexp_full_match(alim, '{FEEDER_CODE_PATTERN}')",
        ),
        start_min=str(start_min),
        start_max=str(start_max),
        end_before_start=_scalar(con, "SELECT count(*) FROM unit_base WHERE fim < ini"),
        zero_duration=_scalar(con, "SELECT count(*) FROM unit_base WHERE fim = ini"),
        affected_zero=_scalar(con, "SELECT count(*) FROM unit_base WHERE afetados = 0"),
        affected_one=_scalar(con, "SELECT count(*) FROM unit_base WHERE afetados = 1"),
        type_counts={str(t): int(n) for t, n in types},
    )


def distinct_feeders(
    con: duckdb.DuckDBPyConnection, relation: str, schema: InterruptionSchema
) -> set[str]:
    rows = con.execute(
        f"SELECT DISTINCT {schema.feeder_sql} FROM {relation} WHERE {schema.feeder_sql} IS NOT NULL"
    ).fetchall()
    return {str(r[0]) for r in rows}
