from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.ingestion.interruptions import (
    ExtractCounts,
    exact_duplicate_ratio,
    extract_distributor,
)
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

CNPJ = "07047251000170"


def _write_2025_like(path: Path) -> None:
    """Esquema de 2025 (CNPJ BIGINT), com uma duplicata exata e uma quase-duplicata."""
    duckdb.connect().execute(
        f"""
        COPY (SELECT * FROM (VALUES
            (7047251000170, 'ENEL CE', 'ORD1', 'ACA01C1', TIMESTAMP '2025-01-01 10:00:00'),
            (7047251000170, 'ENEL CE', 'ORD1', 'ACA01C1', TIMESTAMP '2025-01-01 10:00:00'),
            (7047251000170, 'ENEL CE', 'ORD1', 'ACA01C1', TIMESTAMP '2025-01-01 10:05:00'),
            (7047251000170, 'ENEL CE', 'ORD2', 'ACP01C2', TIMESTAMP '2025-02-01 08:00:00'),
            (6981180000116, 'OUTRA',   'ORD9', 'XYZ01C1', TIMESTAMP '2025-01-01 10:00:00'),
            (6981180000116, 'OUTRA',   'ORD9', 'XYZ01C1', TIMESTAMP '2025-01-01 10:00:00')
        ) v(NumCPFCNPJ, SigAgente, NumOrdemInterrupcao, DscAlimentadorSubestacao,
            DatInicioInterrupcao))
        TO {quote_literal(path.as_posix())} (FORMAT parquet)
        """
    )


def test_extract_filters_by_cnpj_and_removes_only_exact_duplicates(tmp_path: Path) -> None:
    raw = tmp_path / "raw.parquet"
    out = tmp_path / "interim" / "ce.parquet"
    _write_2025_like(raw)

    counts = extract_distributor(duckdb.connect(), raw, out, CNPJ)

    assert counts == ExtractCounts(
        rows_read=6, rows_other_distributors=2, exact_duplicates_removed=1, rows_kept=3
    )
    con = duckdb.connect()
    kept = con.execute(f"SELECT count(*) FROM {parquet_relation(out)}").fetchone()
    assert kept == (3,)
    # A quase-duplicata (início diferente) é mantida.
    starts = con.execute(
        f"SELECT count(DISTINCT DatInicioInterrupcao) FROM {parquet_relation(out)} "
        "WHERE NumOrdemInterrupcao = 'ORD1'"
    ).fetchone()
    assert starts == (2,)


def test_extract_output_is_deterministic(tmp_path: Path) -> None:
    raw = tmp_path / "raw.parquet"
    _write_2025_like(raw)
    a, b = tmp_path / "a.parquet", tmp_path / "b.parquet"
    extract_distributor(duckdb.connect(), raw, a, CNPJ)
    extract_distributor(duckdb.connect(), raw, b, CNPJ)
    con = duckdb.connect()
    rows_a = con.execute(f"SELECT * FROM {parquet_relation(a)}").fetchall()
    rows_b = con.execute(f"SELECT * FROM {parquet_relation(b)}").fetchall()
    assert rows_a == rows_b


def test_exact_duplicate_ratio(tmp_path: Path) -> None:
    raw = tmp_path / "raw.parquet"
    _write_2025_like(raw)
    assert exact_duplicate_ratio(duckdb.connect(), raw) == (6, 4)


def test_counts_invariant_detects_inconsistency() -> None:
    with pytest.raises(DataSchemaError):
        ExtractCounts(10, 2, 1, 3).check()
