import duckdb
import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.normalization.distributor import (
    distributor_filter_sql,
    list_agents,
    normalize_cnpj,
    resolve_agent_columns,
)


def test_resolve_agent_columns_old_and_new_schema() -> None:
    old = resolve_agent_columns(["SigAgente", "NomAgenteRegulado", "NumCPFCNPJ", "X"])
    new = resolve_agent_columns(["SigAgente", "NomAgente", "NumCNPJDistribuidora"])
    assert old == {"sigla": "SigAgente", "nome": "NomAgenteRegulado", "cnpj": "NumCPFCNPJ"}
    assert new["cnpj"] == "NumCNPJDistribuidora"


def test_resolve_agent_columns_requires_cnpj() -> None:
    with pytest.raises(DataSchemaError, match="CNPJ"):
        resolve_agent_columns(["SigAgente", "NomAgente"])


def test_normalize_cnpj() -> None:
    assert normalize_cnpj("01.234.567/0001-89") == "01234567000189"
    assert normalize_cnpj("1234567000189") == "01234567000189"
    with pytest.raises(ValueError):
        normalize_cnpj("abc")


def test_filter_matches_formatted_numeric_and_padded_cnpj_but_not_name() -> None:
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE t AS SELECT * FROM (VALUES
            ('AAA', 'Distribuidora A', '01.234.567/0001-89'),
            ('AAA', 'Distribuidora A', '1234567000189'),
            ('AAA2', 'Distribuidora A (novo nome)', '01234567000189'),
            ('BBB', 'Distribuidora A Sul', '99999999000199')
        ) v(SigAgente, NomAgente, NumCNPJDistribuidora)
        """
    )
    cols = resolve_agent_columns(["SigAgente", "NomAgente", "NumCNPJDistribuidora"])
    where = distributor_filter_sql(cols, "01234567000189")
    kept = con.execute(f"SELECT count(*) FROM t WHERE {where}").fetchone()
    assert kept == (3,)

    agents = list_agents(con, "t", cols)
    assert sum(a.rows for a in agents) == 4
    assert {a.cnpj for a in agents} == {"01234567000189", "99999999000199"}
