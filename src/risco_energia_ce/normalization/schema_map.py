"""Mapeamento do esquema de interrupções por ano.

Os dois anos têm esquemas diferentes (dicionário até dez/2025 e a partir de jan/2026).
Cada expressão abaixo foi conferida nos arquivos reais da Enel CE em 2026-11-30 (F0.2);
a classe de evidência de cada correspondência fica em CORRESPONDENCES.
"""

from dataclasses import dataclass, replace

from risco_energia_ce.sources.models import Evidence


@dataclass(frozen=True)
class InterruptionSchema:
    """Expressões SQL (DuckDB) para os conceitos comuns, num ano específico."""

    year: int
    # Agrupa as linhas de uma mesma ordem de interrupção (restauração em etapas,
    # vários alimentadores). Não é, por si só, uma chave de evento validada.
    order_key_sql: str
    # Identificador único de linha, quando o esquema tem um.
    row_key_sql: str | None
    feeder_sql: str
    start_sql: str
    end_sql: str
    type_sql: str
    affected_sql: str
    conjunto_sql: str
    municipality_sql: str | None
    active_consumers_sql: str = "NULL"
    cause_origin_sql: str = "NULL"
    cause_type_sql: str = "NULL"
    cause_group_sql: str = "NULL"
    cause_detail_sql: str = "NULL"
    expurgo_sql: str = "NULL"
    voltage_sql: str = "NULL"
    element_sql: str = "NULL"
    area_sql: str = "NULL"
    occurrence_sql: str = "NULL"
    emergency_event_sql: str = "NULL"


# Até meados de 2023 o separador é '-' ('Interna-Não programada-Meio ambiente-Vento'); depois,
# ';'. Origem, tipo e grupo nunca têm hífen; o detalhe pode ter ('Curto-circuito') ou faltar
# ('Interna-Não programada-Não classificada'). Conferido nos arquivos de 2018–2023 (D-028).
_FATO_HYPHEN = "^([^-]*)-([^-]*)-([^-]*)(?:-(.*))?$"


def _fato_part(index: int) -> str:
    """Parte `index` (1-4) de DscFatoGeradorInterrupcao ('Origem;Tipo;Causa;Detalhe')."""
    col = '"DscFatoGeradorInterrupcao"'
    return (
        f"NULLIF(trim(CASE WHEN strpos({col}, ';') > 0 THEN split_part({col}, ';', {index}) "
        f"ELSE regexp_extract({col}, '{_FATO_HYPHEN}', {index}) END), '')"
    )


SCHEMAS: dict[int, InterruptionSchema] = {
    2025: InterruptionSchema(
        year=2025,
        order_key_sql='"NumOrdemInterrupcao"',
        row_key_sql=None,
        # Apesar do prefixo "Dsc", é um código de 7 caracteres (100% das linhas no
        # padrão AAA99XX), o mesmo formato de CodAlimentador em 2026.
        feeder_sql='"DscAlimentadorSubestacao"',
        start_sql='CAST("DatInicioInterrupcao" AS TIMESTAMP)',
        end_sql='CAST("DatFimInterrupcao" AS TIMESTAMP)',
        type_sql='"DscTipoInterrupcao"',
        affected_sql='CAST("NumUnidadeConsumidora" AS BIGINT)',
        conjunto_sql='CAST("IdeConjuntoUnidadeConsumidora" AS VARCHAR)',
        municipality_sql=None,
        active_consumers_sql='CAST("NumConsumidorConjunto" AS BIGINT)',
        cause_origin_sql=_fato_part(1),
        cause_type_sql=_fato_part(2),
        cause_group_sql=_fato_part(3),
        cause_detail_sql=_fato_part(4),
        # Código 0-8 (dicionário até dez/2025, lá chamado IdeMotivoExpurgo).
        expurgo_sql='CAST("IdeMotivoInterrupcao" AS VARCHAR)',
        voltage_sql='CAST("NumNivelTensao" AS BIGINT)',
    ),
    2026: InterruptionSchema(
        year=2026,
        # CodInterrupcao = <ordem>_<seq>; o prefixo agrupa as linhas como
        # NumOrdemInterrupcao em 2025 (mesma distribuição de linhas por grupo).
        order_key_sql="split_part(\"CodInterrupcao\", '_', 1)",
        row_key_sql='"CodInterrupcao"',
        feeder_sql='"CodAlimentador"',
        # O dicionário diz dd/mm/aaaa hh:mm:ss; os dados usam AAAA-MM-DD HH:MM:SS.
        start_sql="strptime(\"DatInicioInterrupcao\", '%Y-%m-%d %H:%M:%S')",
        end_sql="strptime(\"DatFimInterrupcao\", '%Y-%m-%d %H:%M:%S')",
        # DscTipoInterrupcao não existe mais; o tipo está em DscFatoGeradorTipo.
        type_sql='"DscFatoGeradorTipo"',
        affected_sql='CAST("QtdConsumidoresAfetados" AS BIGINT)',
        conjunto_sql='"CodConjUnidadeConsumidora"',
        municipality_sql='"CodMunicipioIBGE"',
        active_consumers_sql='CAST("QtdConsumidoresAtivos" AS BIGINT)',
        cause_origin_sql="NULLIF(trim(\"DscFatoGeradorOrigem\"), '')",
        cause_type_sql="NULLIF(trim(\"DscFatoGeradorTipo\"), '')",
        cause_group_sql="NULLIF(trim(\"DscFatoGeradorCausa\"), '')",
        cause_detail_sql="NULLIF(trim(\"DscFatoGeradorDetalhe\"), '')",
        expurgo_sql='"DscMotivoExpurgo"',
        voltage_sql='CAST("NumNivelTensao" AS BIGINT)',
        element_sql='"DscTipoElementoInterrompido"',
        area_sql='"DscLocalizacaoInterrupcao"',
        # 'NA' e '' significam ausência de vínculo (ambos aparecem nos dados).
        occurrence_sql="NULLIF(NULLIF(trim(\"CodOcorrencia\"), ''), 'NA')",
        emergency_event_sql="NULLIF(NULLIF(trim(\"CodEvento\"), ''), 'NA')",
    ),
}


def schema_for(year: int) -> InterruptionSchema:
    """Mapeamento do ano. Até 2025 vale o dicionário "dados até dez/2025": a auditoria de
    2026-12-01 encontrou as mesmas 18 colunas em 2018–2024 (D-015)."""
    if year in SCHEMAS:
        return SCHEMAS[year]
    if year < 2025:
        return replace(SCHEMAS[2025], year=year)
    raise KeyError(f"Sem mapeamento de esquema para {year}.")


@dataclass(frozen=True)
class Correspondence:
    concept: str
    column_2025: str | None
    column_2026: str | None
    evidence: Evidence
    note: str


CORRESPONDENCES: tuple[Correspondence, ...] = (
    Correspondence(
        "distribuidora (CNPJ)",
        "NumCPFCNPJ",
        "NumCNPJDistribuidora",
        Evidence.CONFIRMED_IN_DATA,
        "2025 é BIGINT (perde o zero à esquerda); normalizar para 14 dígitos.",
    ),
    Correspondence(
        "alimentador",
        "DscAlimentadorSubestacao",
        "CodAlimentador",
        Evidence.CONFIRMED_IN_DATA,
        "Mesmo formato AAA99XX nos dois anos; 704 códigos em comum, 5 só em 2025, 7 só em 2026.",
    ),
    Correspondence(
        "subestação",
        "DscSubestacaoDistribuicao",
        "CodSubestacao",
        Evidence.CONFIRMED_IN_DATA,
        "Em 2026 CodSubestacao está vazio em 100% das linhas da Enel CE.",
    ),
    Correspondence(
        "ordem / grupo de linhas",
        "NumOrdemInterrupcao",
        "CodInterrupcao (prefixo antes de '_')",
        Evidence.HYPOTHESIS,
        "Estrutura análoga (linhas por grupo, restauração em etapas); formato do número mudou "
        "(10 dígitos só em 2026). Não há como ligar ids entre anos.",
    ),
    Correspondence(
        "tipo (programada / não programada)",
        "DscTipoInterrupcao",
        "DscFatoGeradorTipo",
        Evidence.CONFIRMED_IN_DATA,
        "Em 2025 coincide com a 2ª parte de DscFatoGeradorInterrupcao em 100% das linhas.",
    ),
    Correspondence(
        "fato gerador",
        "DscFatoGeradorInterrupcao",
        "DscFatoGeradorOrigem/Tipo/Causa/Detalhe",
        Evidence.CONFIRMED_IN_DATA,
        "2025 concatena 'Origem;Tipo;Causa;Detalhe' (4 partes em 99,4% das linhas).",
    ),
    Correspondence(
        "motivo de expurgo",
        "IdeMotivoInterrupcao",
        "DscMotivoExpurgo",
        Evidence.DOCUMENTED,
        "2025 usa código 0–8 (o dicionário chama a coluna de IdeMotivoExpurgo); "
        "2026 usa texto. Tabela de equivalência ainda não verificada.",
    ),
    Correspondence(
        "consumidores afetados",
        "NumUnidadeConsumidora",
        "QtdConsumidoresAfetados",
        Evidence.HYPOTHESIS,
        "2025 tem 24.604 linhas com 0 afetados (quase todas com motivo 1); 2026 não tem zeros.",
    ),
    Correspondence(
        "conjunto elétrico",
        "IdeConjuntoUnidadeConsumidora",
        "CodConjUnidadeConsumidora",
        Evidence.NOT_VERIFIED,
        "Mesma cardinalidade (~113); equivalência de códigos não testada.",
    ),
    Correspondence(
        "município (IBGE)",
        None,
        "CodMunicipioIBGE",
        Evidence.CONFIRMED_IN_DATA,
        "Só existe em 2026.",
    ),
    Correspondence(
        "ocorrência emergencial / evento ISE",
        None,
        "CodOcorrencia / CodEvento",
        Evidence.CONFIRMED_IN_DATA,
        "Só em 2026. CodEvento usa 'NA' e '' para ausência; CodOcorrencia tem valores 'P' e 'M'.",
    ),
)
