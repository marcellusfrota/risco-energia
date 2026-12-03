"""Histórico: mapeamento dos anos antigos e auditoria por ano."""

from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.normalization.schema_map import SCHEMAS, schema_for
from risco_energia_ce.profiling.columns import quote_literal
from risco_energia_ce.validation.history_audit import history_audit


def test_schema_for_reuses_2025_mapping_for_older_years() -> None:
    s = schema_for(2019)
    assert s.year == 2019 and s.feeder_sql == SCHEMAS[2025].feeder_sql
    assert schema_for(2026) is SCHEMAS[2026]
    with pytest.raises(KeyError):
        schema_for(2027)


def test_history_audit_counts_by_year(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES "
        "('A', TIMESTAMP '2019-05-01 10:00', 'nao_programada', 150), "
        "('A', TIMESTAMP '2019-05-01 12:00', 'programada', 900), "
        "('X', TIMESTAMP '2019-06-01 10:00', 'nao_programada', 500), "  # fora da BDGD
        "('B', TIMESTAMP '2020-01-02 10:00', 'nao_programada', 5)"
        ") v(alimentador, inicio, classe, afetados)"
    )
    con.execute(
        "CREATE TABLE c AS SELECT * FROM (VALUES ('A', 3), ('B', 2), ('C', 1)) v(COD_ID, n_segmentos)"
    )
    t, c = tmp_path / "t.parquet", tmp_path / "c.parquet"
    con.execute(f"COPY t TO {quote_literal(t.as_posix())} (FORMAT parquet)")
    con.execute(f"COPY c TO {quote_literal(c.as_posix())} (FORMAT parquet)")
    a = history_audit(con, [t], c, {"2019": {"rows_read": 10}})
    y19, y20 = a["por_ano"]
    assert (y19["ano"], y19["trechos"], y19["nao_programados"], y19["programados"]) == (
        2019,
        3,
        2,
        1,
    )
    assert y19["trechos_com_alimentador_na_bdgd"] == 2 and y19["alimentadores_na_bdgd"] == 1
    assert y19["circuito_dias_k100"] == 1  # A em 01/05 (X está fora do universo)
    assert (
        y19["circuitos_vistos_pela_primeira_vez"] == 1
        and y20["circuitos_vistos_pela_primeira_vez"] == 1
    )
    assert y19["extracao"] == {"rows_read": 10} and y20["extracao"] is None
    assert a["circuitos_do_universo_nunca_vistos"] == 1  # C
