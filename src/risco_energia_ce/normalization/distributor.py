"""Identificação da distribuidora nos arquivos de interrupções.

O filtro usa o CNPJ normalizado (só dígitos, 14 posições), nunca substring do nome:
nomes e siglas de agentes mudam com fusões e rebatizações (SPECS F0.3).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import duckdb

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.profiling.columns import quote_ident, quote_literal

# Nomes das colunas de identificação do agente em cada versão do esquema, conforme os
# dicionários da ANEEL (até dez/2025 e a partir de jan/2026). Confirmados nos dados na F0.2.
AGENT_COLUMN_CANDIDATES: dict[str, tuple[str, ...]] = {
    "sigla": ("SigAgente",),
    "nome": ("NomAgenteRegulado", "NomAgente"),
    "cnpj": ("NumCPFCNPJ", "NumCNPJDistribuidora"),
}


@dataclass(frozen=True)
class AgentRow:
    sigla: str | None
    nome: str | None
    cnpj: str | None
    rows: int


def resolve_agent_columns(columns: Sequence[str]) -> dict[str, str]:
    """Mapeia papel (sigla/nome/cnpj) para o nome real da coluna no arquivo."""
    available = set(columns)
    resolved: dict[str, str] = {}
    for role, candidates in AGENT_COLUMN_CANDIDATES.items():
        found = [c for c in candidates if c in available]
        if len(found) > 1:
            raise DataSchemaError(f"Mais de uma coluna candidata para {role}: {found}")
        if found:
            resolved[role] = found[0]
    if "cnpj" not in resolved:
        raise DataSchemaError(
            "Nenhuma coluna de CNPJ do agente encontrada "
            f"(procuradas: {AGENT_COLUMN_CANDIDATES['cnpj']}). Atualize o mapeamento."
        )
    return resolved


def normalized_cnpj_sql(column: str) -> str:
    """Expressão SQL: só dígitos, com zeros à esquerda até 14 posições."""
    digits = f"regexp_replace(CAST({quote_ident(column)} AS VARCHAR), '[^0-9]', '', 'g')"
    return f"lpad({digits}, 14, '0')"


def normalize_cnpj(value: str) -> str:
    digits = "".join(ch for ch in value if ch.isdigit())
    if not digits or len(digits) > 14:
        raise ValueError(f"CNPJ inválido: {value!r}")
    return digits.rjust(14, "0")


def distributor_filter_sql(agent_columns: dict[str, str], cnpj: str) -> str:
    return f"{normalized_cnpj_sql(agent_columns['cnpj'])} = {quote_literal(normalize_cnpj(cnpj))}"


def list_agents(
    con: duckdb.DuckDBPyConnection, relation: str, agent_columns: dict[str, str]
) -> list[AgentRow]:
    """Combinações distintas de sigla, nome e CNPJ normalizado, com contagem de linhas."""

    def expr(role: str) -> str:
        if role not in agent_columns:
            return "NULL"
        if role == "cnpj":
            return normalized_cnpj_sql(agent_columns["cnpj"])
        return f"CAST({quote_ident(agent_columns[role])} AS VARCHAR)"

    rows = con.execute(
        f"SELECT {expr('sigla')} AS sigla, {expr('nome')} AS nome, {expr('cnpj')} AS cnpj, "
        f"count(*) AS n FROM {relation} GROUP BY 1, 2, 3 ORDER BY n DESC, 1, 2, 3"
    ).fetchall()
    return [AgentRow(r[0], r[1], r[2], int(r[3])) for r in rows]
