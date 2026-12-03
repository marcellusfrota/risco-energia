"""F0.4: junção trecho × circuito da BDGD (CTMT) pelo código do alimentador.

Regras aplicadas em ordem; um alimentador casado por uma regra não passa pelas
seguintes. Não há correspondência aproximada: só igualdade, e depois uma normalização
conservadora (caixa e espaços). Cada trecho recebe um status e a regra que o casou.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal
from risco_energia_ce.sources.models import Evidence

logger = logging.getLogger(__name__)

STATUS_MATCH = "match"
STATUS_MATCH_NO_GEOMETRY = "match_sem_geometria"
STATUS_AMBIGUOUS = "ambiguo"
STATUS_UNMATCHED = "sem_match"
UNAMBIGUOUS = (STATUS_MATCH, STATUS_MATCH_NO_GEOMETRY)


@dataclass(frozen=True)
class JoinRule:
    rule_id: str
    condition_sql: str  # sobre f.alimentador (interrupções) e c.COD_ID (BDGD)
    description: str
    evidence: Evidence


RULES: tuple[JoinRule, ...] = (
    JoinRule(
        "R1_exata",
        "f.alimentador = c.COD_ID",
        "Código do alimentador idêntico a CTMT.COD_ID.",
        Evidence.DOCUMENTED,  # dicionário 2026: CodAlimentador "conforme ... BDGD"
    ),
    JoinRule(
        "R2_caixa_espacos",
        "upper(trim(f.alimentador)) = upper(trim(c.COD_ID))",
        "Igualdade após remover espaços nas pontas e ignorar maiúsculas/minúsculas.",
        Evidence.HYPOTHESIS,
    ),
)


def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def build_join_audit(
    con: duckdb.DuckDBPyConnection,
    trechos: Path,
    circuits: Path,
    out_path: Path,
    bdgd_reference_year: int,
) -> dict[str, dict[str, int]]:
    """Grava o audit por trecho e devolve, por regra, alimentadores e trechos casados."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE t AS SELECT * FROM {parquet_relation(trechos)}")
    con.execute(f"CREATE OR REPLACE TEMP TABLE c AS SELECT * FROM {parquet_relation(circuits)}")
    con.execute(
        "CREATE OR REPLACE TEMP TABLE feeder_map "
        "(alimentador VARCHAR, regra VARCHAR, n_candidatos BIGINT, ctmt VARCHAR)"
    )
    for rule in RULES:
        con.execute(
            f"""
            INSERT INTO feeder_map
            SELECT f.alimentador, '{rule.rule_id}', count(c.COD_ID),
                   CASE WHEN count(c.COD_ID) = 1 THEN min(c.COD_ID) END
            FROM (SELECT DISTINCT alimentador FROM t WHERE alimentador IS NOT NULL
                  AND alimentador NOT IN (SELECT alimentador FROM feeder_map)) f
            JOIN c ON {rule.condition_sql}
            GROUP BY f.alimentador
            """
        )

    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE audit AS
        SELECT
            t.trecho_id, t.evento_id, t.ano, t.classe, t.alimentador, t.conjunto,
            t.municipio_ibge, t.inicio, t.afetados, t.causa_grupo,
            m.regra,
            coalesce(m.n_candidatos, 0) AS n_candidatos,
            m.ctmt AS ctmt_cod_id,
            c.n_segmentos,
            c.conjunto AS conjunto_bdgd,
            CASE
                WHEN m.n_candidatos IS NULL THEN '{STATUS_UNMATCHED}'
                WHEN m.n_candidatos > 1 THEN '{STATUS_AMBIGUOUS}'
                WHEN c.n_segmentos = 0 THEN '{STATUS_MATCH_NO_GEOMETRY}'
                ELSE '{STATUS_MATCH}'
            END AS status,
            CASE WHEN c.conjunto IS NOT NULL THEN t.conjunto = c.conjunto END
                AS conjunto_confere,
            year(t.inicio) > {int(bdgd_reference_year)} AS bdgd_anterior_ao_evento
        FROM t
        LEFT JOIN feeder_map m USING (alimentador)
        LEFT JOIN c ON c.COD_ID = m.ctmt
        """
    )
    rows_t = _scalar(con, "SELECT count(*) FROM t")
    rows_audit = _scalar(con, "SELECT count(*) FROM audit")
    if rows_t != rows_audit:
        raise DataSchemaError(f"A junção multiplicou linhas: {rows_t} trechos → {rows_audit}.")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY (SELECT * FROM audit ORDER BY trecho_id) TO "
        f"{quote_literal(out_path.as_posix())} (FORMAT parquet, COMPRESSION zstd)"
    )
    per_rule: dict[str, dict[str, int]] = {}
    for rule in RULES:
        per_rule[rule.rule_id] = {
            "alimentadores": _scalar(
                con, f"SELECT count(*) FROM feeder_map WHERE regra = '{rule.rule_id}'"
            ),
            "trechos": _scalar(con, f"SELECT count(*) FROM audit WHERE regra = '{rule.rule_id}'"),
        }
    logger.info("join.audit rows=%d per_rule=%s", rows_audit, per_rule)
    return per_rule


def _record_metrics(con: duckdb.DuckDBPyConnection, where: str) -> dict[str, Any]:
    row = con.execute(
        f"""
        SELECT
            count(*),
            count(*) FILTER (WHERE status IN {UNAMBIGUOUS}),
            count(*) FILTER (WHERE status = '{STATUS_AMBIGUOUS}'),
            count(*) FILTER (WHERE status = '{STATUS_UNMATCHED}'),
            count(*) FILTER (WHERE status = '{STATUS_MATCH_NO_GEOMETRY}'),
            count(*) FILTER (WHERE bdgd_anterior_ao_evento),
            count(*) FILTER (WHERE conjunto_confere),
            count(*) FILTER (WHERE conjunto_confere IS NOT NULL),
            coalesce(sum(afetados), 0),
            coalesce(sum(afetados) FILTER (WHERE status = '{STATUS_MATCH}'), 0)
        FROM audit_rel WHERE {where}
        """
    ).fetchone()
    if row is None:
        raise DataSchemaError("Sem resultado nas métricas de registro.")
    total, ok, amb, none, nogeo, temporal, conj_ok, conj_den, aff, aff_geo = (int(v) for v in row)
    return {
        "elegiveis": total,
        "match_inequivoco": ok,
        "match_rate_records": ok / total if total else None,
        "ambiguos": amb,
        "sem_match": none,
        "geometria_ausente": nogeo,
        "bdgd_anterior_ao_evento": temporal,
        "conjunto_confere": conj_ok,
        "conjunto_comparavel": conj_den,
        "afetados_total": aff,
        "afetados_com_match_e_geometria": aff_geo,
    }


def _event_metrics(con: duckdb.DuckDBPyConnection, where: str) -> dict[str, Any]:
    row = con.execute(
        f"""
        SELECT count(*),
               count(*) FILTER (WHERE n_ok = n),
               count(*) FILTER (WHERE n_ok > 0 AND n_ok < n),
               count(*) FILTER (WHERE n_ok = 0)
        FROM (
            SELECT evento_id, count(*) n,
                   count(*) FILTER (WHERE status IN {UNAMBIGUOUS}) n_ok
            FROM audit_rel WHERE {where} GROUP BY evento_id
        )
        """
    ).fetchone()
    if row is None:
        raise DataSchemaError("Sem resultado nas métricas de evento.")
    total, full, partial, none = (int(v) for v in row)
    return {
        "elegiveis": total,
        "match_inequivoco": full,
        "match_rate_events": full / total if total else None,
        "parcial": partial,
        "sem_match": none,
    }


def join_metrics(audit_path: Path) -> dict[str, Any]:
    """Métricas do SPECS F0.4, com numerador e denominador, por ano e classe."""
    con = duckdb.connect()
    con.execute(f"CREATE TEMP VIEW audit_rel AS SELECT * FROM {parquet_relation(audit_path)}")
    year_rows = con.execute("SELECT DISTINCT ano FROM audit_rel ORDER BY 1").fetchall()
    years = [int(r[0]) for r in year_rows]
    scopes: dict[str, str] = {
        "total": "true",
        f"total_{CLASS_UNPLANNED}": f"classe = '{CLASS_UNPLANNED}'",
    }
    for y in years:
        scopes[str(y)] = f"ano = {y}"
        scopes[f"{y}_{CLASS_UNPLANNED}"] = f"ano = {y} AND classe = '{CLASS_UNPLANNED}'"
    metrics: dict[str, Any] = {
        scope: {"registros": _record_metrics(con, w), "eventos": _event_metrics(con, w)}
        for scope, w in scopes.items()
    }

    def coverage(column: str, where: str = "true") -> list[dict[str, Any]]:
        rows = con.execute(
            f"""
            SELECT {column} AS chave, count(*) n,
                   count(*) FILTER (WHERE status IN {UNAMBIGUOUS}) ok
            FROM audit_rel WHERE {where} GROUP BY 1 ORDER BY ok / n, n DESC, 1
            """
        ).fetchall()
        return [{"chave": r[0], "elegiveis": int(r[1]), "match": int(r[2])} for r in rows]

    metrics["cobertura"] = {
        "por_conjunto": coverage("conjunto"),
        "por_municipio_2026": coverage("municipio_ibge", "ano = 2026"),
        "por_causa": coverage("lower(strip_accents(coalesce(causa_grupo, '(vazio)')))"),
        "por_ano_classe": coverage("ano || ' ' || classe"),
    }
    unmatched = con.execute(
        f"SELECT alimentador, ano, count(*) FROM audit_rel WHERE status = '{STATUS_UNMATCHED}' "
        "GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2"
    ).fetchall()
    metrics["amostras"] = {
        "alimentadores_sem_match": [
            {"alimentador": a, "ano": int(y), "trechos": int(k)} for a, y, k in unmatched
        ],
        "alimentadores_sem_geometria": [
            {"alimentador": a, "trechos": int(k)}
            for a, k in con.execute(
                f"SELECT alimentador, count(*) FROM audit_rel "
                f"WHERE status = '{STATUS_MATCH_NO_GEOMETRY}' GROUP BY 1 ORDER BY 2 DESC, 1"
            ).fetchall()
        ],
        # Amostra determinística (ordem por hash) de matches para auditoria manual.
        "matches": [
            {
                "alimentador": a,
                "ctmt": c,
                "trechos": int(k),
                "conjunto_interrupcoes": cj,
                "conjunto_bdgd": cb,
            }
            for a, c, k, cj, cb in con.execute(
                f"SELECT alimentador, ctmt_cod_id, count(*), min(conjunto), min(conjunto_bdgd) "
                f"FROM audit_rel WHERE status = '{STATUS_MATCH}' GROUP BY 1, 2 "
                "ORDER BY hash(alimentador), alimentador LIMIT 10"
            ).fetchall()
        ],
        "conjunto_divergente": [
            {"alimentador": a, "conjunto_interrupcoes": cj, "conjunto_bdgd": cb, "trechos": int(k)}
            for a, cj, cb, k in con.execute(
                "SELECT alimentador, conjunto, conjunto_bdgd, count(*) FROM audit_rel "
                "WHERE conjunto_confere = false GROUP BY 1, 2, 3 ORDER BY 4 DESC, 1 LIMIT 15"
            ).fetchall()
        ],
    }
    return metrics
