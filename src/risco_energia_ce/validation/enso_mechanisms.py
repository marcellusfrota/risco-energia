"""Contexto ENSO por mecanismo de falha (D-029). Só descritivo; nada entra em modelo.

A literatura aponta efeitos de sinais opostos (docs/contexto_enso_literatura.md): El Niño
tende a reduzir chuva e raios na quadra do Nordeste, mas a reforçar ventos de fevereiro a
maio, o calor e as queimadas. Daí separar as horas sem energia por mecanismo.

Definições fixadas antes dos resultados:
- Mecanismo pela causa da ANEEL (grupo e detalhe, sem acento e sem caixa): `MECHANISM_SQL`.
- De 2019 em diante: 2018 fica fora, porque 23% das horas da quadra vieram sem causa.
- Diferença mensal: horas por consumidor no mês menos a média do mesmo mês em 2019–2025
  (diferença em horas, para causas pequenas como queimadas não gerarem razões enormes).
- Vento: média mensal do vento máximo diário de cada estação da FUNCEME com pelo menos 90%
  dos dias; média estadual; anomalia relativa ao mesmo mês de 2019–2025.
- Fase do ENSO no mês: RONI da estação de três meses centrada nele (limiares do CPC).
"""

import calendar
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from risco_energia_ce.config import QUADRA_CHUVOSA
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation
from risco_energia_ce.validation.enso_context import (
    MIN_COMPLETENESS,
    PHASES,
    add_anomaly,
    enso_phase,
)

logger = logging.getLogger(__name__)

MECHANISMS = (
    "raios",
    "vento e árvores",
    "queimadas",
    "animais",
    "equipamento e sobrecarga",
    "terceiros",
    "outras",
)
MECHANISM_FIRST_YEAR = 2019
MECHANISM_REFERENCE_YEARS = (2019, 2025)
PERIODS = ("quadra", "resto do ano")
MECHANISM_SQL = """CASE
    WHEN g = 'meio ambiente' AND d = 'descarga atmosferica' THEN 'raios'
    WHEN g = 'meio ambiente' AND d IN ('vento', 'arvore ou vegetacao') THEN 'vento e árvores'
    WHEN g = 'meio ambiente' AND d = 'queima ou incendio' THEN 'queimadas'
    WHEN g = 'meio ambiente' AND d = 'animais' THEN 'animais'
    WHEN g = 'proprias do sistema'
         AND d IN ('falha de material ou equipamento', 'sobrecarga') THEN 'equipamento e sobrecarga'
    WHEN g = 'terceiros' THEN 'terceiros'
    ELSE 'outras'
END"""


def outages_by_mechanism(
    con: duckdb.DuckDBPyConnection,
    trechos: Sequence[Path],
    uc_total: float,
    first_year: int = MECHANISM_FIRST_YEAR,
) -> pd.DataFrame:
    """Horas por consumidor por ano, mês e mecanismo, com zeros onde não houve registro."""
    df = con.execute(
        f"""
        WITH t AS (
            SELECT inicio, afetados, duracao_min,
                   lower(strip_accents(coalesce(causa_grupo, ''))) AS g,
                   lower(strip_accents(coalesce(causa_detalhe, ''))) AS d
            FROM {parquet_relation(list(trechos))}
            WHERE classe = '{CLASS_UNPLANNED}' AND year(inicio) >= {first_year}
        )
        SELECT year(inicio) AS ano, month(inicio) AS mes, {MECHANISM_SQL} AS mecanismo,
               sum(afetados * duracao_min) / 60.0 AS uc_horas
        FROM t
        GROUP BY ALL
        """
    ).df()
    grid = (
        df[["ano", "mes"]]
        .drop_duplicates()
        .merge(pd.DataFrame({"mecanismo": MECHANISMS}), how="cross")
    )
    out = grid.merge(df, on=["ano", "mes", "mecanismo"], how="left")
    out["uc_horas"] = out["uc_horas"].fillna(0.0)
    out["horas_por_uc"] = out["uc_horas"] / uc_total
    return out.sort_values(["ano", "mes", "mecanismo"], ignore_index=True)


def add_difference(
    df: pd.DataFrame,
    value: str,
    name: str,
    reference_years: tuple[int, int],
    keys: Sequence[str],
) -> pd.DataFrame:
    """`name` = valor menos a média do mesmo `keys` nos anos de referência."""
    ref = df[(df["ano"] >= reference_years[0]) & (df["ano"] <= reference_years[1])]
    clim = ref.groupby(list(keys))[value].mean().rename("_clim").reset_index()
    out = df.merge(clim, on=list(keys), how="left")
    out[name] = out[value] - out["_clim"]
    return out.drop(columns="_clim")


def wind_by_month(
    con: duckdb.DuckDBPyConnection,
    wind_path: Path,
    min_completeness: float = MIN_COMPLETENESS,
) -> pd.DataFrame:
    """Média estadual do vento máximo diário, por ano e mês (estações com dias suficientes)."""
    df = con.execute(
        f"""
        SELECT estacao_id, year(data) AS ano, month(data) AS mes,
               count(vento_max) AS dias_ok, avg(vento_max) AS vento
        FROM {parquet_relation(wind_path)}
        GROUP BY ALL
        """
    ).df()
    df["dias"] = [
        calendar.monthrange(int(a), int(m))[1] for a, m in zip(df["ano"], df["mes"], strict=True)
    ]
    ok = df[df["dias_ok"] >= min_completeness * df["dias"]]
    out = ok.groupby(["ano", "mes"]).agg(
        vento_max=("vento", "mean"), estacoes=("estacao_id", "size")
    )
    return out.reset_index()


def el_nino_episodes(phase: pd.DataFrame) -> pd.DataFrame:
    """Meses de El Niño (`ano, mes, fase`) agrupados em episódios de meses consecutivos.

    Devolve `ano, mes, episodio` (rótulo 'AAAA-MM a AAAA-MM'), só para os meses de El Niño.
    """
    nino = phase[phase["fase"] == "El Niño"].sort_values(["ano", "mes"])
    index = nino["ano"] * 12 + nino["mes"]
    group = (index.diff() != 1).cumsum()
    label = {}
    for g, sub in nino.groupby(group):
        first, last = sub.iloc[0], sub.iloc[-1]
        label[g] = f"{first['ano']}-{first['mes']:02d} a {last['ano']}-{last['mes']:02d}"
    out = nino[["ano", "mes"]].copy()
    out["episodio"] = group.map(label).to_numpy()
    return out.reset_index(drop=True)


def temperature_by_month(
    con: duckdb.DuckDBPyConnection,
    temp_path: Path,
    min_completeness: float = MIN_COMPLETENESS,
) -> pd.DataFrame:
    """Média estadual da temperatura máxima diária, por ano e mês (estações completas)."""
    df = con.execute(
        f"""
        SELECT estacao_id, year(data) AS ano, month(data) AS mes,
               count(temp_max) AS dias_ok, avg(temp_max) AS temp
        FROM {parquet_relation(temp_path)}
        GROUP BY ALL
        """
    ).df()
    df["dias"] = [
        calendar.monthrange(int(a), int(m))[1] for a, m in zip(df["ano"], df["mes"], strict=True)
    ]
    ok = df[df["dias_ok"] >= min_completeness * df["dias"]]
    out = ok.groupby(["ano", "mes"]).agg(temp_max=("temp", "mean"), estacoes=("estacao_id", "size"))
    return out.reset_index()


def _spearman(a: pd.Series, b: pd.Series) -> float | None:
    ok = a.notna() & b.notna()
    if ok.sum() < 3:
        return None
    return float(a[ok].corr(b[ok], method="spearman"))


def build_mechanism_context(
    con: duckdb.DuckDBPyConnection,
    roni: pd.DataFrame,
    rain_monthly: pd.DataFrame,
    wind_path: Path,
    trechos: Sequence[Path],
    uc_total: float,
    temp_path: Path | None = None,
) -> dict[str, Any]:
    """Tabela por mecanismo: horas por ano, correlação com chuva e vento, e diferença média
    nos meses de El Niño, La Niña e neutros, na quadra e no resto do ano.

    `rain_monthly`: `ano, mes, anomalia_chuva` (de `enso_context.rain_by_period`).
    """
    mech = add_difference(
        outages_by_mechanism(con, trechos, uc_total),
        "horas_por_uc",
        "dif_horas",
        MECHANISM_REFERENCE_YEARS,
        ["mecanismo", "mes"],
    )
    wind = add_anomaly(
        wind_by_month(con, wind_path),
        "vento_max",
        "anomalia_vento",
        MECHANISM_REFERENCE_YEARS,
        "mes",
    )
    if temp_path is not None:
        temp = add_difference(
            temperature_by_month(con, temp_path),
            "temp_max",
            "anomalia_temp",
            MECHANISM_REFERENCE_YEARS,
            ["mes"],
        )
        mech = mech.merge(temp[["ano", "mes", "anomalia_temp"]], on=["ano", "mes"], how="left")
    else:
        mech["anomalia_temp"] = np.nan
    phase = roni.assign(fase=roni["roni"].map(enso_phase))[["ano", "mes", "roni", "fase"]]
    m = (
        mech.merge(rain_monthly[["ano", "mes", "anomalia_chuva"]], on=["ano", "mes"], how="left")
        .merge(wind[["ano", "mes", "anomalia_vento"]], on=["ano", "mes"], how="left")
        .merge(phase, on=["ano", "mes"], how="left")
    )
    m["periodo"] = np.where(m["mes"].isin(QUADRA_CHUVOSA), PERIODS[0], PERIODS[1])

    months = m.drop_duplicates(["ano", "mes"])
    counts = {
        f: {p: int(((months["fase"] == f) & (months["periodo"] == p)).sum()) for p in PERIODS}
        for f in PHASES
    }
    complete = m[
        (m["ano"] >= MECHANISM_REFERENCE_YEARS[0]) & (m["ano"] <= MECHANISM_REFERENCE_YEARS[1])
    ]
    total_year = complete.groupby("ano")["horas_por_uc"].sum().mean()
    rows = []
    for name in MECHANISMS:
        sub = m[m["mecanismo"] == name]
        per_year = complete[complete["mecanismo"] == name].groupby("ano")["horas_por_uc"].sum()
        row: dict[str, Any] = {
            "mecanismo": name,
            "horas_por_uc_ano": float(per_year.mean()),
            "parte": float(per_year.mean() / total_year),
            "spearman_chuva": _spearman(sub["dif_horas"], sub["anomalia_chuva"]),
            "spearman_vento": _spearman(sub["dif_horas"], sub["anomalia_vento"]),
            "spearman_temperatura": _spearman(sub["dif_horas"], sub["anomalia_temp"]),
        }
        for f in PHASES:
            for p in PERIODS:
                cell = sub[(sub["fase"] == f) & (sub["periodo"] == p)]["dif_horas"]
                row[f"{f}|{p}"] = float(cell.mean()) if len(cell) else None
        rows.append(row)
    # Desdobramento exploratório: a média por fase mistura episódios; aqui, um por um.
    episodes = []
    in_window = months[["ano", "mes", "fase"]]
    for label, sub in m.merge(el_nino_episodes(in_window), on=["ano", "mes"]).groupby("episodio"):
        by_mech = sub.groupby("mecanismo")["dif_horas"].mean()
        episodes.append(
            {
                "episodio": label,
                "meses": int(sub[["ano", "mes"]].drop_duplicates().shape[0]),
                "roni_max": float(sub["roni"].max()),
                "total_por_mes": float(sub.groupby(["ano", "mes"])["dif_horas"].sum().mean()),
                "por_mecanismo": {k: float(by_mech[k]) for k in MECHANISMS},
            }
        )
    logger.info(
        "enso.mechanisms months=%d wind_months=%d el_nino_months=%s",
        len(months),
        int(m["anomalia_vento"].notna().sum() / len(MECHANISMS)),
        counts["El Niño"],
    )
    return {
        "anos": [int(m["ano"].min()), int(m["ano"].max())],
        "meses": len(months),
        "meses_por_fase": counts,
        "horas_por_uc_ano_total": float(total_year),
        "por_mecanismo": rows,
        "episodios_el_nino": episodes,
    }
