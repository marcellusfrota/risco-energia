"""Extrai as interrupções de uma distribuidora de um arquivo anual nacional."""

import logging
from dataclasses import dataclass
from pathlib import Path

import duckdb

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.normalization.distributor import (
    distributor_filter_sql,
    resolve_agent_columns,
)
from risco_energia_ce.profiling.columns import describe, parquet_relation, quote_literal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractCounts:
    """Contagens da extração. Invariante: lidas = outras + duplicatas + mantidas."""

    rows_read: int
    rows_other_distributors: int
    exact_duplicates_removed: int
    rows_kept: int

    def check(self) -> None:
        total = self.rows_other_distributors + self.exact_duplicates_removed + self.rows_kept
        if total != self.rows_read:
            raise DataSchemaError(
                f"Contagens não fecham: lidas={self.rows_read}, soma das partes={total}."
            )


def _count(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    return int(row[0]) if row else 0


def extract_distributor(
    con: duckdb.DuckDBPyConnection, raw_path: Path, out_path: Path, cnpj: str
) -> ExtractCounts:
    """Filtra a distribuidora pelo CNPJ, remove duplicatas exatas e grava Parquet ordenado.

    Duplicatas exatas (todas as colunas iguais) são removidas porque o arquivo de 2025
    traz cada linha duas vezes em todas as distribuidoras (razão 2,00 no arquivo
    nacional), enquanto o de 2026 não tem nenhuma. Linhas que diferem em qualquer
    coluna são mantidas.
    """
    relation = parquet_relation(raw_path)
    columns = [name for name, _ in describe(con, relation)]
    where = distributor_filter_sql(resolve_agent_columns(columns), cnpj)

    rows_read = _count(con, f"SELECT count(*) FROM {relation}")
    rows_distributor = _count(con, f"SELECT count(*) FROM {relation} WHERE {where}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    con.execute(
        f"COPY (SELECT DISTINCT * FROM {relation} WHERE {where} ORDER BY ALL) "
        f"TO {quote_literal(tmp.as_posix())} (FORMAT parquet, COMPRESSION zstd)"
    )
    tmp.replace(out_path)
    rows_kept = _count(con, f"SELECT count(*) FROM {parquet_relation(out_path)}")

    counts = ExtractCounts(
        rows_read=rows_read,
        rows_other_distributors=rows_read - rows_distributor,
        exact_duplicates_removed=rows_distributor - rows_kept,
        rows_kept=rows_kept,
    )
    counts.check()
    logger.info(
        "extract.interruptions file=%s read=%d other=%d duplicates=%d kept=%d",
        raw_path.name,
        counts.rows_read,
        counts.rows_other_distributors,
        counts.exact_duplicates_removed,
        counts.rows_kept,
    )
    return counts


def exact_duplicate_ratio(con: duckdb.DuckDBPyConnection, raw_path: Path) -> tuple[int, int]:
    """(linhas, linhas distintas) do arquivo inteiro, para documentar a duplicação nacional.

    Usa hash de todas as colunas; colisão de 64 bits é desprezível nesse volume.
    """
    relation = parquet_relation(raw_path)
    columns = [name for name, _ in describe(con, relation)]
    hashed = "hash(" + ", ".join(f'"{c}"' for c in columns) + ")"
    row = con.execute(f"SELECT count(*), count(DISTINCT {hashed}) FROM {relation}").fetchone()
    if row is None:
        raise DataSchemaError(f"Sem resultado ao contar {raw_path}.")
    return int(row[0]), int(row[1])
