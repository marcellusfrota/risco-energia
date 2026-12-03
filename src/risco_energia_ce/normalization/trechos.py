"""Tabela unificada de trechos (2025 + 2026) e agregações por evento.

Decisão D-002 (docs/decisoes.md): uma linha é um trecho; um evento é uma ordem
(`ano:ordem`). Um evento-alimentador é a parte de um evento num alimentador, que é a
unidade usada na junção com a BDGD.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import duckdb

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.normalization.schema_map import InterruptionSchema
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

logger = logging.getLogger(__name__)

CLASS_UNPLANNED = "nao_programada"
CLASS_PLANNED = "programada"
CLASS_UNCERTAIN = "incerta"
CLASS_MIXED = "mista"


def classification_sql(type_expr: str) -> str:
    """Classe a partir do texto do tipo. Qualquer valor fora dos dois esperados é 'incerta'."""
    norm = f"lower(strip_accents(trim(CAST({type_expr} AS VARCHAR))))"
    return (
        f"CASE {norm} WHEN 'nao programada' THEN '{CLASS_UNPLANNED}' "
        f"WHEN 'programada' THEN '{CLASS_PLANNED}' ELSE '{CLASS_UNCERTAIN}' END"
    )


def trechos_select_sql(relation: str, schema: InterruptionSchema) -> str:
    """SELECT com as colunas comuns de um ano. Nomes em pt-BR, como no resto dos artefatos."""
    s = schema
    municipality = s.municipality_sql or "NULL"
    row_key = s.row_key_sql or "NULL"
    return f"""
        SELECT
            {s.year} AS ano,
            CAST({s.order_key_sql} AS VARCHAR) AS ordem,
            CAST({row_key} AS VARCHAR) AS id_origem,
            CAST({s.feeder_sql} AS VARCHAR) AS alimentador,
            CAST({s.conjunto_sql} AS VARCHAR) AS conjunto,
            CAST({municipality} AS VARCHAR) AS municipio_ibge,
            {s.start_sql} AS inicio,
            {s.end_sql} AS fim,
            CAST({s.type_sql} AS VARCHAR) AS tipo_original,
            {classification_sql(s.type_sql)} AS classe,
            {s.affected_sql} AS afetados,
            CAST({s.active_consumers_sql} AS BIGINT) AS consumidores_ativos_conjunto,
            CAST({s.cause_origin_sql} AS VARCHAR) AS causa_origem,
            CAST({s.cause_type_sql} AS VARCHAR) AS causa_tipo,
            CAST({s.cause_group_sql} AS VARCHAR) AS causa_grupo,
            CAST({s.cause_detail_sql} AS VARCHAR) AS causa_detalhe,
            CAST({s.expurgo_sql} AS VARCHAR) AS expurgo,
            CAST({s.voltage_sql} AS BIGINT) AS tensao_v,
            CAST({s.element_sql} AS VARCHAR) AS elemento,
            CAST({s.area_sql} AS VARCHAR) AS area,
            CAST({s.occurrence_sql} AS VARCHAR) AS ocorrencia,
            CAST({s.emergency_event_sql} AS VARCHAR) AS evento_ise
        FROM {relation}
    """


@dataclass(frozen=True)
class TrechosCounts:
    rows_in: dict[int, int]
    rows_out: int


def build_trechos(
    con: duckdb.DuckDBPyConnection,
    sources: Sequence[tuple[InterruptionSchema, Path]],
    out_path: Path,
) -> TrechosCounts:
    """Une os anos num Parquet de trechos, com `trecho_id` estável e `evento_id`.

    2026 tem id de linha (CodInterrupcao). 2025 não tem: o id é `ordem#n`, numerado
    dentro da ordem por uma ordenação total das colunas, o que o torna determinístico.
    Nenhuma linha é descartada nesta etapa.
    """
    rows_in: dict[int, int] = {}
    selects = []
    for schema, path in sources:
        relation = parquet_relation(path)
        row = con.execute(f"SELECT count(*) FROM {relation}").fetchone()
        rows_in[schema.year] = int(row[0]) if row else 0
        selects.append(trechos_select_sql(relation, schema))
    union = " UNION ALL ".join(f"({s})" for s in selects)

    con.execute(f"CREATE OR REPLACE TEMP TABLE trechos_raw AS {union}")
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE trechos AS
        SELECT
            ano || ':' || coalesce(
                id_origem,
                ordem || '#' || lpad(CAST(row_number() OVER (
                    PARTITION BY ano, ordem
                    ORDER BY alimentador, conjunto, inicio, fim, afetados, expurgo,
                             causa_detalhe, tipo_original, tensao_v, consumidores_ativos_conjunto
                ) AS VARCHAR), 3, '0')
            ) AS trecho_id,
            ano || ':' || ordem AS evento_id,
            date_diff('second', inicio, fim) / 60.0 AS duracao_min,
            *
        FROM trechos_raw
        """
    )
    dup = con.execute("SELECT count(*) - count(DISTINCT trecho_id) FROM trechos").fetchone()
    if dup and dup[0]:
        raise DataSchemaError(f"trecho_id não é único: {dup[0]} repetições.")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY (SELECT * FROM trechos ORDER BY ano, evento_id, trecho_id) "
        f"TO {quote_literal(out_path.as_posix())} (FORMAT parquet, COMPRESSION zstd)"
    )
    out = con.execute(f"SELECT count(*) FROM {parquet_relation(out_path)}").fetchone()
    counts = TrechosCounts(rows_in=rows_in, rows_out=int(out[0]) if out else 0)
    if counts.rows_out != sum(rows_in.values()):
        raise DataSchemaError(f"Trechos perdidos ou multiplicados: {counts}.")
    logger.info("trechos.built rows_in=%s rows_out=%d", rows_in, counts.rows_out)
    return counts


def _class_agg() -> str:
    return f"CASE WHEN count(DISTINCT classe) = 1 THEN min(classe) ELSE '{CLASS_MIXED}' END"


def build_feeder_events(con: duckdb.DuckDBPyConnection, trechos: Path, out_path: Path) -> int:
    """Evento-alimentador: trechos de um evento num mesmo alimentador.

    `afetados_soma` soma os trechos (restauração em etapas costuma separar grupos de
    consumidores); `afetados_max` é o limite inferior. Qual dos dois é o correto
    é HIPÓTESE: os dados não dizem se os trechos repetem consumidores.
    """
    con.execute(
        f"""
        COPY (
            SELECT
                ano, evento_id, alimentador,
                min(inicio) AS inicio, max(fim) AS fim,
                date_diff('second', min(inicio), max(fim)) / 60.0 AS duracao_min,
                count(*) AS n_trechos,
                sum(afetados) AS afetados_soma,
                max(afetados) AS afetados_max,
                {_class_agg()} AS classe,
                count(DISTINCT conjunto) AS n_conjuntos,
                count(DISTINCT municipio_ibge) AS n_municipios,
                CASE WHEN count(DISTINCT municipio_ibge) = 1 THEN min(municipio_ibge) END
                    AS municipio_ibge
            FROM {parquet_relation(trechos)}
            GROUP BY ano, evento_id, alimentador
            ORDER BY ano, evento_id, alimentador
        ) TO {quote_literal(out_path.as_posix())} (FORMAT parquet, COMPRESSION zstd)
        """
    )
    row = con.execute(f"SELECT count(*) FROM {parquet_relation(out_path)}").fetchone()
    n = int(row[0]) if row else 0
    logger.info("feeder_events.built rows=%d", n)
    return n


def build_events(con: duckdb.DuckDBPyConnection, trechos: Path, out_path: Path) -> int:
    """Evento (ordem) com marcas de qualidade, sem descartar nada."""
    con.execute(
        f"""
        COPY (
            SELECT
                ano, evento_id,
                min(inicio) AS inicio, max(fim) AS fim,
                date_diff('second', min(inicio), max(fim)) / 60.0 AS duracao_min,
                date_diff('second', min(inicio), max(inicio)) / 3600.0 AS dispersao_inicio_h,
                count(*) AS n_trechos,
                count(DISTINCT alimentador) AS n_alimentadores,
                count(DISTINCT conjunto) AS n_conjuntos,
                sum(afetados) AS afetados_soma,
                max(afetados) AS afetados_max,
                {_class_agg()} AS classe,
                min(causa_grupo) AS causa_grupo,
                count(DISTINCT causa_detalhe) AS n_causas_detalhe
            FROM {parquet_relation(trechos)}
            GROUP BY ano, evento_id
            ORDER BY ano, evento_id
        ) TO {quote_literal(out_path.as_posix())} (FORMAT parquet, COMPRESSION zstd)
        """
    )
    row = con.execute(f"SELECT count(*) FROM {parquet_relation(out_path)}").fetchone()
    n = int(row[0]) if row else 0
    logger.info("events.built rows=%d", n)
    return n
