"""Perfil de colunas de arquivos Parquet com DuckDB, lido de forma colunar."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

logger = logging.getLogger(__name__)

# Colunas com até esse número de valores distintos têm os valores mais frequentes listados.
# Acima disso, colunas de texto mostram só comprimentos: evita expor nomes, endereços ou
# outros valores individuais no relatório.
TOP_VALUES_MAX_DISTINCT = 40
TOP_VALUES_LIMIT = 15

_ORDERABLE_PREFIXES = (
    "TINYINT",
    "SMALLINT",
    "INTEGER",
    "BIGINT",
    "HUGEINT",
    "UTINYINT",
    "USMALLINT",
    "UINTEGER",
    "UBIGINT",
    "FLOAT",
    "DOUBLE",
    "DECIMAL",
    "DATE",
    "TIME",
    "TIMESTAMP",
)


@dataclass(frozen=True)
class ValueCount:
    value: str | None
    count: int


@dataclass(frozen=True)
class ColumnProfile:
    name: str
    dtype: str
    null_count: int
    distinct_approx: int
    min_value: str | None
    max_value: str | None
    min_length: int | None
    max_length: int | None
    top_values: list[ValueCount] = field(default_factory=list)


@dataclass(frozen=True)
class TableProfile:
    label: str
    source_path: str
    filter_sql: str | None
    row_count: int
    columns: list[ColumnProfile]


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def parquet_relation(path: Path | Sequence[Path]) -> str:
    """Expressão SQL que lê um ou vários Parquets locais (caminhos com barras normais)."""
    if isinstance(path, Path):
        return f"read_parquet({quote_literal(path.as_posix())})"
    paths = ", ".join(quote_literal(p.as_posix()) for p in path)
    return f"read_parquet([{paths}])"


def connect(memory_limit: str = "4GB", threads: int = 6) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit = {quote_literal(memory_limit)}")
    con.execute(f"SET threads = {int(threads)}")
    return con


def describe(con: duckdb.DuckDBPyConnection, relation: str) -> list[tuple[str, str]]:
    """Nome e tipo de cada coluna, na ordem do arquivo."""
    rows = con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _is_orderable(dtype: str) -> bool:
    return dtype.upper().startswith(_ORDERABLE_PREFIXES)


def profile_relation(
    con: duckdb.DuckDBPyConnection,
    relation: str,
    label: str,
    source_path: str,
    filter_sql: str | None = None,
) -> TableProfile:
    """Perfila todas as colunas de `relation`, opcionalmente filtrada por `filter_sql`."""
    columns = describe(con, relation)
    where = f" WHERE {filter_sql}" if filter_sql else ""
    base = f"SELECT * FROM {relation}{where}"

    aggregates = ["count(*)"]
    for name, dtype in columns:
        col = quote_ident(name)
        text = f"CAST({col} AS VARCHAR)"
        aggregates += [
            f"count(*) - count({col})",
            f"approx_count_distinct({col})",
            f"CAST(min({col}) AS VARCHAR)" if _is_orderable(dtype) else "NULL",
            f"CAST(max({col}) AS VARCHAR)" if _is_orderable(dtype) else "NULL",
            f"min(length({text}))",
            f"max(length({text}))",
        ]
    row = con.execute(f"SELECT {', '.join(aggregates)} FROM ({base})").fetchone()
    if row is None:
        raise RuntimeError("DuckDB não devolveu linha para uma agregação.")
    row_count = int(row[0])

    profiles: list[ColumnProfile] = []
    for index, (name, dtype) in enumerate(columns):
        nulls, distinct, min_v, max_v, min_len, max_len = row[1 + index * 6 : 7 + index * 6]
        top: list[ValueCount] = []
        if distinct is not None and int(distinct) <= TOP_VALUES_MAX_DISTINCT:
            col = quote_ident(name)
            top_rows = con.execute(
                f"SELECT CAST({col} AS VARCHAR) AS v, count(*) AS n FROM ({base}) "
                f"GROUP BY 1 ORDER BY n DESC, v NULLS LAST LIMIT {TOP_VALUES_LIMIT}"
            ).fetchall()
            top = [ValueCount(r[0], int(r[1])) for r in top_rows]
        profiles.append(
            ColumnProfile(
                name=name,
                dtype=dtype,
                null_count=int(nulls),
                distinct_approx=int(distinct or 0),
                min_value=min_v,
                max_value=max_v,
                min_length=None if min_len is None else int(min_len),
                max_length=None if max_len is None else int(max_len),
                top_values=top,
            )
        )
    logger.info(
        "profiling.table label=%s rows=%d columns=%d filter=%s",
        label,
        row_count,
        len(profiles),
        filter_sql,
    )
    return TableProfile(label, source_path, filter_sql, row_count, profiles)
