"""F0.5: evidências de granularidade espacial e classificação por nível."""

import logging
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from risco_energia_ce.geo.circuits import (
    METRIC_CRS,
    circuit_shapes,
    conjunto_polygon_agreement,
    consumers_per_circuit,
    hull_overlap,
    quantiles,
    read_layer,
    segment_conjunto_consistency,
    substation_distance,
    validity,
)
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.bdgd import read_columns
from risco_energia_ce.profiling.columns import parquet_relation

logger = logging.getLogger(__name__)

# Limiares propostos (não vêm do SPECS): ver seção "Critérios" do relatório.
REPRESENTABLE_MIN = 0.99  # fração mínima de registros localizáveis na unidade
MAPPING_ACCURACY_MIN = 0.95  # acerto mínimo de um mapeamento derivado (ex.: alimentador→município)
CE_IBGE_PREFIX = "23"


def _p(x: float, digits: int = 2) -> str:
    """Percentual com vírgula decimal (pt-BR)."""
    return f"{x * 100:.{digits}f}%".replace(".", ",")


def _municipality_evidence(con: duckdb.DuckDBPyConnection, trechos: Path) -> dict[str, Any]:
    t = parquet_relation(trechos)
    valid = con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE regexp_full_match(municipio_ibge, "
        f"'{CE_IBGE_PREFIX}[0-9]{{5}}')), count(DISTINCT municipio_ibge) "
        f"FROM {t} WHERE ano = 2026"
    ).fetchall()[0]
    per_feeder = con.execute(
        f"""
        SELECT n_mun, count(*) FROM (
            SELECT alimentador, count(DISTINCT municipio_ibge) n_mun FROM {t}
            WHERE ano = 2026 GROUP BY 1) GROUP BY 1 ORDER BY 1
        """
    ).fetchall()
    # Acerto do mapeamento alimentador → município dominante, medido em 2026: é o que
    # se obteria ao atribuir município aos trechos de 2025, que não têm o campo.
    dominant = con.execute(
        f"""
        WITH c AS (SELECT alimentador, municipio_ibge, count(*) n FROM {t}
                   WHERE ano = 2026 GROUP BY 1, 2),
             d AS (SELECT alimentador, max(n) n_dom, sum(n) n_tot FROM c GROUP BY 1)
        SELECT sum(n_dom), sum(n_tot) FROM d
        """
    ).fetchall()[0]
    feeders_2025 = con.execute(
        f"""
        SELECT count(DISTINCT alimentador) FILTER (WHERE alimentador NOT IN (
                   SELECT alimentador FROM {t} WHERE ano = 2026)),
               count(DISTINCT alimentador),
               count(*) FILTER (WHERE alimentador NOT IN (
                   SELECT alimentador FROM {t} WHERE ano = 2026))
        FROM {t} WHERE ano = 2025
        """
    ).fetchall()[0]
    if not (valid and dominant and feeders_2025):
        raise RuntimeError("Consulta de município sem resultado.")
    return {
        "trechos_2026": int(valid[0]),
        "codigo_ibge_ce_valido": int(valid[1]),
        "municipios_distintos_2026": int(valid[2]),
        "alimentadores_por_n_municipios": {str(int(k)): int(v) for k, v in per_feeder},
        "mapeamento_alimentador_municipio_acerto": int(dominant[0]),
        "mapeamento_alimentador_municipio_den": int(dominant[1]),
        "alimentadores_2025_sem_2026": int(feeders_2025[0]),
        "alimentadores_2025": int(feeders_2025[1]),
        "trechos_2025_sem_mapeamento": int(feeders_2025[2]),
    }


def _affected_share(
    con: duckdb.DuckDBPyConnection, feeder_events: Path, ucs: pd.DataFrame
) -> dict[str, Any]:
    con.register("ucs", ucs)
    fe = parquet_relation(feeder_events)
    df = con.execute(
        f"""
        SELECT e.ano, e.afetados_soma, e.afetados_max, u.uc_total,
               e.afetados_soma / u.uc_total AS fracao
        FROM {fe} e JOIN ucs u ON u.CTMT = e.alimentador
        WHERE e.classe = '{CLASS_UNPLANNED}' AND u.uc_total > 0
        """
    ).df()
    total = con.execute(f"SELECT count(*) FROM {fe} WHERE classe = '{CLASS_UNPLANNED}'").fetchall()[
        0
    ]
    collective = df[df["afetados_soma"] >= 2]
    return {
        "eventos_alimentador_nao_programados": int(total[0]) if total else 0,
        "com_contagem_de_uc": len(df),
        "fracao_do_circuito_afetada": quantiles(df["fracao"]),
        "fracao_coletivos": quantiles(collective["fracao"]),
        "ate_1pct": int((df["fracao"] <= 0.01).sum()),
        "acima_10pct": int((df["fracao"] > 0.10).sum()),
        "acima_50pct": int((df["fracao"] > 0.50).sum()),
        "acima_100pct": int((df["fracao"] > 1.0).sum()),
    }


def classify(evidence: dict[str, Any]) -> list[dict[str, str]]:
    """Classifica cada nível com as regras declaradas. Devolve nível, classe e motivo."""
    j = evidence["juncao"]
    mun = evidence["municipio"]
    aff = evidence["fracao_afetada"]
    rep_circ = j["match_inequivoco"] / j["elegiveis"]
    geo_circ = 1 - j["geometria_ausente"] / j["elegiveis"]
    mun_valid = mun["codigo_ibge_ce_valido"] / mun["trechos_2026"]
    mun_map = (
        mun["mapeamento_alimentador_municipio_acerto"] / mun["mapeamento_alimentador_municipio_den"]
    )
    median_frac = aff["fracao_do_circuito_afetada"].get("p50", 0.0)

    levels = []
    circuit_ok = rep_circ >= REPRESENTABLE_MIN and geo_circ >= REPRESENTABLE_MIN
    levels.append(
        {
            "nivel": "circuito (alimentador MT)",
            "classe": "condicional" if circuit_ok else "nao_sustentado",
            "motivo": (
                f"Localizável: {_p(rep_circ)} dos trechos com match inequívoco e {_p(geo_circ)} "
                f"com geometria. Mas um evento-alimentador não programado atinge, na mediana, "
                f"{_p(median_frac, 3)} dos consumidores do circuito e as envoltórias se sobrepõem: "
                "serve como unidade de agregação do risco ('alguma interrupção no circuito'), "
                "não como área afetada."
            ),
        }
    )
    conj = evidence["conjunto"]
    conj_rep = conj["trechos_com_conjunto_em_CONJ"] / conj["trechos"]
    poly = evidence["conjunto_poligono_vs_segmentos"]
    poly_ok = poly["concordantes"] / poly["total"] if poly["total"] else 0.0
    conj_ok = conj_rep >= REPRESENTABLE_MIN and poly_ok >= MAPPING_ACCURACY_MIN
    levels.append(
        {
            "nivel": "conjunto elétrico",
            "classe": "viavel"
            if conj_ok
            else ("condicional" if conj_rep >= REPRESENTABLE_MIN else "nao_sustentado"),
            "motivo": (
                f"Por código: {_p(conj_rep)} dos trechos com conjunto existente em CONJ e o "
                "conjunto do trecho bate com o do circuito na BDGD (F0.4). Mas só "
                f"{poly['concordantes']} de {poly['total']} conjuntos têm a rede dentro do "
                "polígono CONJ de mesmo código: os polígonos oficiais não servem para mapear "
                "por código nesta versão; a geometria do conjunto teria de ser derivada da "
                "rede (segmentos agrupados pelo atributo CONJ)."
            ),
        }
    )
    mun_ok = mun_valid >= REPRESENTABLE_MIN and mun_map >= MAPPING_ACCURACY_MIN
    levels.append(
        {
            "nivel": "município",
            "classe": "viavel" if mun_ok else "condicional",
            "motivo": (
                f"2026: {_p(mun_valid)} dos trechos com código IBGE do CE. 2025 não tem o campo; "
                f"atribuir o município dominante do alimentador acerta {_p(mun_map)} dos "
                "trechos de 2026 (estimativa do erro para 2025)."
            ),
        }
    )
    levels.append(
        {
            "nivel": "bairro / CEP / endereço",
            "classe": "nao_sustentado",
            "motivo": (
                "Nenhuma fonte pública do inventário traz o local do trecho abaixo do "
                "circuito; inferir bairro a partir do circuito atribuiria a interrupção a "
                "áreas não afetadas (SPECS F0.5)."
            ),
        }
    )
    return levels


def run_geography(
    gdb_zip: Path,
    trechos: Path,
    feeder_events: Path,
    join_metrics_total: dict[str, Any],
    out_circuits: Path,
    out_hulls: Path,
) -> dict[str, Any]:
    ss = read_layer(gdb_zip, "SSDMT", ["CTMT", "CONJ"])
    conj = read_layer(gdb_zip, "CONJ", ["COD_ID"])
    sub = read_layer(gdb_zip, "SUB", ["COD_ID"])
    validity_rows = [validity(name, g) for name, g in (("SSDMT", ss), ("CONJ", conj), ("SUB", sub))]

    consistency = segment_conjunto_consistency(ss, conj)
    conj_agreement = conjunto_polygon_agreement(ss, conj)
    ss_metric = ss.to_crs(METRIC_CRS)
    del ss
    shapes = circuit_shapes(ss_metric)
    ctmt_attrs = read_columns(gdb_zip, "CTMT", ["COD_ID", "SUB"])
    circuit_sub = dict(zip(ctmt_attrs["COD_ID"], ctmt_attrs["SUB"], strict=True))
    sub_dist = substation_distance(ss_metric, circuit_sub, sub.to_crs(METRIC_CRS))
    del ss_metric
    overlap = hull_overlap(shapes)
    ucs = consumers_per_circuit(gdb_zip)

    table = (
        shapes.drop(columns="geometry")
        .merge(overlap, on="CTMT", how="left")
        .merge(consistency, on="CTMT", how="left")
        .merge(sub_dist, on="CTMT", how="left")
        .merge(ucs, on="CTMT", how="left")
        .sort_values("CTMT")
    )
    out_circuits.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(out_circuits, index=False)
    shapes.to_crs("EPSG:4674").to_file(
        out_hulls, layer="envoltorias", driver="GPKG", engine="pyogrio"
    )

    con = duckdb.connect()
    t = parquet_relation(trechos)
    conj_codes = set(conj["COD_ID"].astype(str))
    con.register("conj_codes", pd.DataFrame({"cod": sorted(conj_codes)}))
    conj_row = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE conjunto IN (SELECT cod FROM conj_codes)) "
        f"FROM {t}"
    ).fetchall()[0]
    conj_area = conj.to_crs(METRIC_CRS).geometry.area / 1e6

    evidence: dict[str, Any] = {
        "validade": [v.__dict__ for v in validity_rows],
        "circuitos_com_geometria": len(shapes),
        "comprimento_km": quantiles(table["comprimento_km"]),
        "envoltoria_km2": quantiles(table["envoltoria_km2"]),
        "conj_area_km2": quantiles(conj_area),
        "sobreposicao": {
            "n_sobrepostos": quantiles(table["n_sobrepostos"]),
            "fracao_sobreposta": quantiles(table["fracao_sobreposta"]),
            "circuitos_mais_da_metade_sobreposta": int((table["fracao_sobreposta"] > 0.5).sum()),
        },
        "segmentos_vs_conjunto": {
            "mesmo": int(table["mesmo"].sum()),
            "outro": int(table["outro"].sum()),
            "fora": int(table["fora"].sum()),
        },
        "conjunto_poligono_vs_segmentos": conj_agreement,
        "distancia_subestacao": {
            "propria_m": quantiles(table["dist_sub_propria_m"]),
            "sorteada_m": quantiles(table["dist_sub_sorteada_m"]),
            "propria_ate_1km": int((table["dist_sub_propria_m"] <= 1000).sum()),
            "sorteada_ate_1km": int((table["dist_sub_sorteada_m"] <= 1000).sum()),
            "circuitos": int(table["dist_sub_propria_m"].notna().sum()),
        },
        "uc_por_circuito": quantiles(table["uc_total"]),
        "uc_total": int(ucs["uc_total"].sum()),
        "uc_sem_circuito_com_geometria": int(
            ucs.loc[~ucs["CTMT"].isin(set(shapes["CTMT"])), "uc_total"].sum()
        ),
        "conjunto": {
            "trechos": int(conj_row[0]) if conj_row else 0,
            "trechos_com_conjunto_em_CONJ": int(conj_row[1]) if conj_row else 0,
        },
        "municipio": _municipality_evidence(con, trechos),
        "fracao_afetada": _affected_share(con, feeder_events, ucs),
        "juncao": join_metrics_total,
    }
    evidence["classificacao"] = classify(evidence)
    logger.info("geo.done circuits=%d", len(shapes))
    return evidence
