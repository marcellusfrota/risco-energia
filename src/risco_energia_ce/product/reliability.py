"""Ficha de confiabilidade por circuito e município (SPECS §1 e §6.1.2, D-013).

Indicadores no estilo DEC/FEC: horas e interrupções por consumidor, com os trechos **não
programados** e as unidades consumidoras da BDGD. Não são os indicadores oficiais da ANEEL:
não aplicam expurgos nem duração mínima.

Município: o dominante de cada alimentador (mais trechos com o código IBGE), medido num
período de 2026, quando o arquivo traz o município; a F0.5 mediu 98% de acerto.
"""

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from risco_energia_ce.modeling.panel import K_PRIMARY
from risco_energia_ce.modeling.protocol import HOLDOUT_MONTHS
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation

logger = logging.getLogger(__name__)


def complete_months_end(data_until: date) -> date:
    """1º dia depois do último mês completo até `data_until` (fim exclusivo)."""
    after = data_until + timedelta(days=1)
    return after if after.day == 1 else data_until.replace(day=1)


def sheet_period(data_until: date, holdout_released: bool) -> tuple[date, date]:
    """Os 12 meses civis inteiros mais recentes da ficha, como [início, fim).

    O fim é o 1º dia depois do último mês completo publicado. Enquanto o holdout não for
    avaliado, o fim para no início dele: a ficha não mostra o período do teste final (D-020).
    Doze meses seguidos cobrem todas as estações, então municípios continuam comparáveis.
    """
    end = complete_months_end(data_until)
    if not holdout_released:
        end = min(end, min(HOLDOUT_MONTHS))
    return end.replace(year=end.year - 1), end


def profile_period(sheet_end: date, first_year: int) -> tuple[date, date]:
    """Anos civis inteiros até o fim da ficha, para o padrão dos meses do ano.

    Só anos completos: um ano pela metade inflaria os meses que ele cobre.
    """
    end = date(sheet_end.year, 1, 1)
    if end.year <= first_year:
        raise ValueError(f"Nenhum ano completo entre {first_year} e {sheet_end}.")
    return date(first_year, 1, 1), end


# Os grupos de causa vêm com maiúsculas diferentes em 2025 e 2026; a chave é minúscula.
CAUSE_LABELS = {
    "próprias do sistema": "Próprias do sistema",
    "meio ambiente": "Meio ambiente",
    "terceiros": "Terceiros",
    "não classificada": "Não classificada",
    "falha operacional": "Falha operacional",
}
MIN_UC_RANKING = 1000  # rankings ignoram circuitos muito pequenos


def circuit_sheet(
    con: duckdb.DuckDBPyConnection,
    trechos: Path,
    circuits_geo: Path,
    start: date,
    end: date,
    municipality_start: date,
    municipality_end: date,
) -> pd.DataFrame:
    """Uma linha por circuito com rede (740), com os indicadores do período [start, end)."""
    t, g = parquet_relation(trechos), parquet_relation(circuits_geo)
    sql = f"""
    WITH tr AS (
        SELECT alimentador, afetados, duracao_min, lower(causa_grupo) AS causa,
               CAST(inicio AS DATE) AS dia
        FROM {t}
        WHERE classe = '{CLASS_UNPLANNED}' AND inicio >= DATE '{start}' AND inicio < DATE '{end}'
    ),
    per AS (
        SELECT alimentador, sum(afetados * duracao_min) / 60.0 AS uc_horas,
               sum(afetados) AS uc_interrupcoes, count(*) AS trechos,
               median(duracao_min) AS duracao_mediana_min
        FROM tr GROUP BY 1
    ),
    relevant AS (
        SELECT alimentador, count(*) FILTER (WHERE af >= {K_PRIMARY}) AS dias_relevantes
        FROM (SELECT alimentador, dia, sum(afetados) AS af FROM tr GROUP BY 1, 2)
        GROUP BY 1
    ),
    by_cause AS (
        SELECT alimentador, causa, sum(afetados * duracao_min) / 60.0 AS h FROM tr GROUP BY 1, 2
    ),
    cause AS (
        SELECT alimentador, arg_max(causa, h) AS causa_principal,
               sum(h) FILTER (WHERE causa = 'meio ambiente') / nullif(sum(h), 0)
                   AS frac_horas_meio_ambiente
        FROM by_cause GROUP BY 1
    ),
    mun_counts AS (
        SELECT alimentador, municipio_ibge, count(*) AS n
        FROM {t}
        WHERE municipio_ibge IS NOT NULL
          AND inicio >= DATE '{municipality_start}' AND inicio < DATE '{municipality_end}'
        GROUP BY 1, 2
    ),
    mun AS (
        SELECT alimentador, municipio_ibge FROM (
            SELECT *, row_number() OVER (
                PARTITION BY alimentador ORDER BY n DESC, municipio_ibge) AS r
            FROM mun_counts) WHERE r = 1
    )
    SELECT g.CTMT AS alimentador, mun.municipio_ibge, g.uc_total,
           coalesce(per.uc_horas, 0) AS uc_horas,
           coalesce(per.uc_interrupcoes, 0) AS uc_interrupcoes,
           coalesce(per.trechos, 0) AS trechos,
           per.duracao_mediana_min,
           coalesce(relevant.dias_relevantes, 0) AS dias_relevantes,
           cause.causa_principal, cause.frac_horas_meio_ambiente,
           CASE WHEN g.uc_total > 0 THEN coalesce(per.uc_horas, 0) / g.uc_total END
               AS horas_por_uc,
           CASE WHEN g.uc_total > 0 THEN coalesce(per.uc_interrupcoes, 0) / g.uc_total END
               AS interrupcoes_por_uc
    FROM {g} g
    LEFT JOIN per ON per.alimentador = g.CTMT
    LEFT JOIN relevant ON relevant.alimentador = g.CTMT
    LEFT JOIN cause ON cause.alimentador = g.CTMT
    LEFT JOIN mun ON mun.alimentador = g.CTMT
    ORDER BY g.CTMT
    """
    df = con.execute(sql).df()
    df["causa_principal"] = df["causa_principal"].map(CAUSE_LABELS).fillna(df["causa_principal"])
    ranked = df["horas_por_uc"].notna()
    df.loc[ranked, "percentil_horas_estado"] = df.loc[ranked, "horas_por_uc"].rank(pct=True)
    logger.info("reliability.circuits rows=%d with_uc=%d", len(df), int(ranked.sum()))
    return df


def municipality_sheet(circuits: pd.DataFrame) -> pd.DataFrame:
    """Agrega os circuitos pelo município dominante (indicadores ponderados por UC)."""
    c = circuits[circuits["uc_total"] > 0]
    g = c.groupby("municipio_ibge", dropna=False).agg(
        circuitos=("alimentador", "size"),
        uc_total=("uc_total", "sum"),
        uc_horas=("uc_horas", "sum"),
        uc_interrupcoes=("uc_interrupcoes", "sum"),
    )
    g["horas_por_uc"] = g["uc_horas"] / g["uc_total"]
    g["interrupcoes_por_uc"] = g["uc_interrupcoes"] / g["uc_total"]
    g["percentil_horas_estado"] = g["horas_por_uc"].rank(pct=True)
    return g.reset_index().sort_values("municipio_ibge", ignore_index=True, na_position="last")


def _q(s: pd.Series) -> dict[str, float]:
    qs = s.quantile([0.1, 0.25, 0.5, 0.75, 0.9])
    return {f"p{int(k * 100)}": float(v) for k, v in qs.items()}


def state_profile(
    con: duckdb.DuckDBPyConnection, trechos: Path, start: date, end: date
) -> dict[str, Any]:
    """Horas-consumidor por mês e por grupo de causa no estado."""
    t = parquet_relation(trechos)
    where = f"classe = '{CLASS_UNPLANNED}' AND inicio >= DATE '{start}' AND inicio < DATE '{end}'"
    months = con.execute(
        f"SELECT month(inicio), sum(afetados * duracao_min) / 60.0, count(*) FROM {t} "
        f"WHERE {where} GROUP BY 1 ORDER BY 1"
    ).fetchall()
    causes = con.execute(
        f"SELECT lower(causa_grupo), sum(afetados * duracao_min) / 60.0, count(*) FROM {t} "
        f"WHERE {where} GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall()
    total_h = sum(float(h) for _, h, _ in months)
    total_n = sum(int(n) for _, _, n in months)
    return {
        "por_mes": [
            {
                "mes": int(m),
                "uc_horas": float(h),
                "trechos": int(n),
                "frac_uc_horas": float(h) / total_h,
            }
            for m, h, n in months
        ],
        "por_causa": [
            {
                "causa": CAUSE_LABELS.get(str(c), str(c)),
                "uc_horas": float(h),
                "frac_uc_horas": float(h) / total_h,
                "trechos": int(n),
                "frac_trechos": int(n) / total_n,
            }
            for c, h, n in causes
        ],
    }


def summarize(circuits: pd.DataFrame, municipalities: pd.DataFrame) -> dict[str, Any]:
    with_uc = circuits[circuits["uc_total"] > 0]
    big = with_uc[with_uc["uc_total"] >= MIN_UC_RANKING].sort_values(
        ["horas_por_uc", "alimentador"]
    )
    cols = [
        "alimentador",
        "municipio_ibge",
        "uc_total",
        "horas_por_uc",
        "interrupcoes_por_uc",
        "dias_relevantes",
        "causa_principal",
    ]
    mun = municipalities[municipalities["municipio_ibge"].notna()].sort_values(
        ["horas_por_uc", "municipio_ibge"]
    )
    mcols = ["municipio_ibge", "circuitos", "uc_total", "horas_por_uc", "interrupcoes_por_uc"]
    uc = with_uc["uc_total"]
    return {
        "circuitos": len(circuits),
        "circuitos_com_uc": len(with_uc),
        "circuitos_sem_municipio": int(circuits["municipio_ibge"].isna().sum()),
        "municipios": int(mun["municipio_ibge"].nunique()),
        "horas_por_uc_circuitos": _q(with_uc["horas_por_uc"]),
        "interrupcoes_por_uc_circuitos": _q(with_uc["interrupcoes_por_uc"]),
        "dias_relevantes_circuitos": _q(with_uc["dias_relevantes"]),
        "media_ponderada_por_uc": {
            "horas": float((with_uc["horas_por_uc"] * uc).sum() / uc.sum()),
            "interrupcoes": float((with_uc["interrupcoes_por_uc"] * uc).sum() / uc.sum()),
        },
        "horas_por_uc_municipios": _q(mun["horas_por_uc"]),
        "ranking_min_uc": MIN_UC_RANKING,
        "circuitos_melhores": big.head(10)[cols].to_dict(orient="records"),
        "circuitos_piores": big.tail(10).iloc[::-1][cols].to_dict(orient="records"),
        "municipios_melhores": mun.head(10)[mcols].to_dict(orient="records"),
        "municipios_piores": mun.tail(10).iloc[::-1][mcols].to_dict(orient="records"),
    }
