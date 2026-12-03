from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.profiling.columns import (
    TOP_VALUES_MAX_DISTINCT,
    connect,
    describe,
    parquet_relation,
    profile_relation,
    quote_ident,
    quote_literal,
)


@pytest.fixture
def sample_parquet(tmp_path: Path) -> Path:
    path = tmp_path / "amostra's.parquet"
    con = duckdb.connect()
    con.execute(
        f"""
        COPY (
            SELECT
                i AS id,
                CASE WHEN i % 2 = 0 THEN 'Programada' ELSE 'Não Programada' END AS tipo,
                CASE WHEN i % 5 = 0 THEN NULL ELSE 'AG' || (i % 3) END AS agente,
                'texto-livre-' || i AS descricao,
                DATE '2025-01-01' + CAST(i AS INTEGER) AS dia
            FROM range(100) t(i)
        ) TO {quote_literal(path.as_posix())} (FORMAT parquet)
        """
    )
    return path


def test_quote_helpers_escape() -> None:
    assert quote_ident('a"b') == '"a""b"'
    assert quote_literal("a'b") == "'a''b'"


def test_describe_and_profile(sample_parquet: Path) -> None:
    con = connect(memory_limit="256MB", threads=1)
    relation = parquet_relation(sample_parquet)
    assert [name for name, _ in describe(con, relation)] == [
        "id",
        "tipo",
        "agente",
        "descricao",
        "dia",
    ]

    profile = profile_relation(con, relation, "amostra", str(sample_parquet))
    cols = {c.name: c for c in profile.columns}
    assert profile.row_count == 100
    assert cols["agente"].null_count == 20
    assert cols["id"].min_value == "0" and cols["id"].max_value == "99"
    assert cols["dia"].min_value == "2025-01-01"

    tipo_counts = {v.value: v.count for v in cols["tipo"].top_values}
    assert tipo_counts == {"Programada": 50, "Não Programada": 50}
    # Colunas de texto de alta cardinalidade não expõem valores, só comprimentos.
    assert cols["descricao"].distinct_approx > TOP_VALUES_MAX_DISTINCT
    assert cols["descricao"].top_values == []
    assert cols["descricao"].min_value is None
    assert cols["descricao"].min_length == len("texto-livre-0")


def test_profile_with_filter_counts_only_filtered_rows(sample_parquet: Path) -> None:
    con = connect(memory_limit="256MB", threads=1)
    profile = profile_relation(
        con,
        parquet_relation(sample_parquet),
        "filtrado",
        str(sample_parquet),
        filter_sql="tipo = 'Programada'",
    )
    assert profile.row_count == 50
    assert profile.filter_sql == "tipo = 'Programada'"
