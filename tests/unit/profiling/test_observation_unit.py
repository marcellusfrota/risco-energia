import duckdb
import pytest

from risco_energia_ce.normalization.schema_map import SCHEMAS
from risco_energia_ce.profiling.observation_unit import (
    distinct_feeders,
    observation_unit_metrics,
)

NP = "Não Programada"
P = "Programada"

# (CodInterrupcao, CodAlimentador, início, fim, tipo, afetados)
ROWS_2026 = [
    # 100: ordem com 1 linha
    ("100_01", "ACA01C1", "2026-01-01 10:00:00", "2026-01-01 11:00:00", NP, "1"),
    # 200: restauração em etapas (mesmo início, fins diferentes)
    ("200_01", "ACA01C2", "2026-01-02 10:00:00", "2026-01-02 10:30:00", NP, "50"),
    ("200_02", "ACA01C2", "2026-01-02 10:00:00", "2026-01-02 12:00:00", NP, "20"),
    # 300: ordem em dois alimentadores; primeira linha com duração zero
    ("300_01", "ACA01C3", "2026-01-03 09:00:00", "2026-01-03 09:00:00", P, "5"),
    ("300_02", "ACP01C1", "2026-01-03 09:10:00", "2026-01-03 09:40:00", P, "7"),
    # 400: alimentador fora do padrão, fim antes do início, 0 afetados
    ("400_01", "XX", "2026-01-04 08:00:00", "2026-01-04 07:00:00", NP, "0"),
]


@pytest.fixture
def con_2026() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (CodInterrupcao VARCHAR, CodAlimentador VARCHAR, "
        "DatInicioInterrupcao VARCHAR, DatFimInterrupcao VARCHAR, "
        "DscFatoGeradorTipo VARCHAR, QtdConsumidoresAfetados VARCHAR)"
    )
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?)", ROWS_2026)
    return con


def test_metrics_2026(con_2026: duckdb.DuckDBPyConnection) -> None:
    m = observation_unit_metrics(con_2026, "t", SCHEMAS[2026])
    assert m.rows == 6
    assert m.row_key_distinct == 6
    assert m.orders == 4
    assert (m.orders_single_row, m.orders_multi_row) == (2, 2)
    assert m.multi_row_same_start_different_end == 1
    assert m.multi_row_multiple_feeders == 1
    assert m.feeder_pattern_mismatch == 1
    assert m.end_before_start == 1
    assert m.zero_duration == 1
    assert (m.affected_zero, m.affected_one) == (1, 1)
    assert m.type_counts == {NP: 4, P: 2}
    assert m.start_min.startswith("2026-01-01 10:00:00")


def test_metrics_2025_schema_runs_on_typed_columns() -> None:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (NumOrdemInterrupcao VARCHAR, DscAlimentadorSubestacao VARCHAR, "
        "DatInicioInterrupcao TIMESTAMP, DatFimInterrupcao TIMESTAMP, "
        "DscTipoInterrupcao VARCHAR, NumUnidadeConsumidora BIGINT, "
        "IdeConjuntoUnidadeConsumidora BIGINT)"
    )
    con.executemany(
        "INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("ORD1", "ACA01C1", "2025-01-01 10:00:00", "2025-01-01 10:30:00", NP, 3, 13234),
            ("ORD1", "ACA01C1", "2025-01-01 10:00:00", "2025-01-01 11:00:00", NP, 2, 13234),
        ],
    )
    m = observation_unit_metrics(con, "t", SCHEMAS[2025])
    assert m.row_key_distinct is None
    assert (m.orders, m.orders_multi_row, m.multi_row_same_start_different_end) == (1, 1, 1)
    assert distinct_feeders(con, "t", SCHEMAS[2025]) == {"ACA01C1"}
