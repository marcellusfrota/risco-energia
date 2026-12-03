"""Contexto ENSO (D-010, D-028): El Niño × chuva × interrupções na quadra chuvosa.

Tudo descritivo; nada aqui entra em modelo. Definições fixadas antes dos resultados:

- RONI da quadra: média das estações centradas de fevereiro a maio (JFM, FMA, MAM, AMJ).
  Fase El Niño se > 0,5; La Niña se < −0,5 (limiares do CPC); neutra no resto.
- Chuva: para cada posto com pelo menos 90% dos dias válidos no período, a média diária
  vezes os dias do período; o valor estadual é a média dos postos. Anomalia em relação à
  normal 1991–2020.
- Interrupções: trechos não programados; horas por consumidor com o total de UCs da BDGD
  2025 como denominador fixo; fração das horas em "meio ambiente"; fração de circuito-dias
  relevantes (≥ 100 afetados) no painel. Anomalia mensal em relação ao mesmo mês de 2018–2025.
"""

import calendar
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from risco_energia_ce.config import (
    OUTAGE_REFERENCE_YEARS,
    QUADRA_CHUVOSA,
    RAIN_NORMAL_YEARS,
)
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation

logger = logging.getLogger(__name__)

EL_NINO_THRESHOLD = 0.5
MIN_COMPLETENESS = 0.9
PHASES = ("La Niña", "neutro", "El Niño")


def enso_phase(value: float) -> str:
    if value > EL_NINO_THRESHOLD:
        return "El Niño"
    if value < -EL_NINO_THRESHOLD:
        return "La Niña"
    return "neutro"


def season_roni(roni: pd.DataFrame, months: Sequence[int] = QUADRA_CHUVOSA) -> pd.DataFrame:
    """RONI médio das estações centradas em `months`, só para anos com todas elas."""
    sub = roni[roni["mes"].isin(months)]
    g = sub.groupby("ano")["roni"].agg(["mean", "size"])
    g = g[g["size"] == len(months)]
    out = pd.DataFrame({"ano": g.index.astype(int), "roni_quadra": g["mean"].round(2).to_numpy()})
    out["fase"] = out["roni_quadra"].map(enso_phase)
    return out.reset_index(drop=True)


def _period_filter(column: str, by: str, months: Sequence[int]) -> str:
    if by == "quadra":
        return f"AND month({column}) IN ({', '.join(str(m) for m in months)})"
    if by == "mes":
        return ""
    raise ValueError(f"Período desconhecido: {by}")


def _expected_days(year: int, months: Sequence[int]) -> int:
    return sum(calendar.monthrange(year, m)[1] for m in months)


def rain_by_period(
    con: duckdb.DuckDBPyConnection,
    rain_path: Path,
    by: str,
    months: Sequence[int] = QUADRA_CHUVOSA,
    min_completeness: float = MIN_COMPLETENESS,
) -> pd.DataFrame:
    """Chuva estadual por ano ('quadra') ou por ano e mês ('mes'): `chuva_mm` e `postos`."""
    keys = ["ano"] if by == "quadra" else ["ano", "mes"]
    select_keys = "year(data) AS ano" + (", month(data) AS mes" if by == "mes" else "")
    df = con.execute(
        f"""
        SELECT posto_id, {select_keys},
               count(*) FILTER (WHERE status = 'ok') AS dias_ok,
               avg(mm) FILTER (WHERE status = 'ok') AS mm_dia
        FROM {parquet_relation(rain_path)}
        WHERE TRUE {_period_filter("data", by, months)}
        GROUP BY ALL
        """
    ).df()
    if by == "quadra":
        df["dias"] = [_expected_days(int(a), months) for a in df["ano"]]
    else:
        df["dias"] = [
            calendar.monthrange(int(a), int(m))[1]
            for a, m in zip(df["ano"], df["mes"], strict=True)
        ]
    ok = df[df["dias_ok"] >= min_completeness * df["dias"]].copy()
    ok["total_mm"] = ok["mm_dia"] * ok["dias"]
    out = ok.groupby(keys).agg(chuva_mm=("total_mm", "mean"), postos=("posto_id", "size"))
    logger.info(
        "enso.rain by=%s posto_periods=%d kept=%d periods=%d", by, len(df), len(ok), len(out)
    )
    return out.reset_index()


def add_anomaly(
    df: pd.DataFrame, value: str, name: str, reference_years: tuple[int, int], by: str
) -> pd.DataFrame:
    """`name` = valor / média do mesmo período nos anos de referência − 1."""
    ref = df[(df["ano"] >= reference_years[0]) & (df["ano"] <= reference_years[1])]
    out = df.copy()
    if by == "mes":
        clim = ref.groupby("mes")[value].mean()
        out[name] = out[value] / out["mes"].map(clim) - 1
    else:
        out[name] = out[value] / ref[value].mean() - 1
    return out


def outages_by_period(
    con: duckdb.DuckDBPyConnection,
    trechos: Sequence[Path],
    uc_total: float,
    by: str,
    months: Sequence[int] = QUADRA_CHUVOSA,
) -> pd.DataFrame:
    """Horas por consumidor e fração de "meio ambiente", por ano ('quadra') ou ano e mês."""
    select_keys = "year(inicio) AS ano" + (", month(inicio) AS mes" if by == "mes" else "")
    df = con.execute(
        f"""
        SELECT {select_keys},
               sum(afetados * duracao_min) / 60.0 AS uc_horas,
               coalesce(sum(afetados * duracao_min) FILTER (
                   WHERE lower(causa_grupo) = 'meio ambiente'), 0) / 60.0 AS uc_horas_meio_ambiente,
               coalesce(sum(afetados * duracao_min) FILTER (
                   WHERE lower(causa_grupo) = 'não classificada'), 0) / 60.0 AS uc_horas_sem_causa
        FROM {parquet_relation(list(trechos))}
        WHERE classe = '{CLASS_UNPLANNED}' {_period_filter("inicio", by, months)}
        GROUP BY ALL
        ORDER BY ALL
        """
    ).df()
    df["horas_por_uc"] = df["uc_horas"] / uc_total
    df["frac_meio_ambiente"] = df["uc_horas_meio_ambiente"] / df["uc_horas"]
    # Horas sem causa atribuída: quando é alta (2018), a parte das outras causas não se compara.
    df["frac_nao_classificada"] = df["uc_horas_sem_causa"] / df["uc_horas"]
    return df


def relevant_share(panel: pd.DataFrame, months: Sequence[int] = QUADRA_CHUVOSA) -> pd.DataFrame:
    """Fração de circuito-dias com interrupção relevante (`y_k100`) nos meses, por ano."""
    p = panel[panel["mes_do_ano"].isin(months)]
    year = pd.to_datetime(p["dia"]).dt.year
    g = p.groupby(year)["y_k100"].mean()
    return pd.DataFrame({"ano": g.index.astype(int), "frac_dias_relevantes": g.to_numpy()})


def _spearman(a: pd.Series, b: pd.Series) -> float:
    return float(a.corr(b, method="spearman"))


def build_enso_context(
    con: duckdb.DuckDBPyConnection,
    roni: pd.DataFrame,
    rain_path: Path,
    trechos: Sequence[Path],
    uc_total: float,
    panel: pd.DataFrame,
) -> dict[str, Any]:
    """Junta as três peças: série longa de chuva, anos 2018–2026 e anomalias mensais."""
    season = season_roni(roni)
    rain_q = add_anomaly(
        rain_by_period(con, rain_path, "quadra"),
        "chuva_mm",
        "anomalia_chuva",
        RAIN_NORMAL_YEARS,
        "quadra",
    )
    long = rain_q.merge(season, on="ano")
    by_phase = (
        long.groupby("fase")
        .agg(
            anos=("ano", "size"),
            anomalia_media=("anomalia_chuva", "mean"),
            anomalia_mediana=("anomalia_chuva", "median"),
        )
        .reindex(PHASES)
        .reset_index()
    )
    strongest = long.nlargest(6, "roni_quadra")[["ano", "roni_quadra", "anomalia_chuva"]]

    out_q = outages_by_period(con, trechos, uc_total, "quadra")
    years = (
        season.merge(rain_q[["ano", "chuva_mm", "anomalia_chuva"]], on="ano")
        .merge(
            out_q[["ano", "horas_por_uc", "frac_meio_ambiente", "frac_nao_classificada"]],
            on="ano",
        )
        .merge(relevant_share(panel), on="ano")
        .sort_values("ano", ignore_index=True)
    )

    rain_m = add_anomaly(
        rain_by_period(con, rain_path, "mes"),
        "chuva_mm",
        "anomalia_chuva",
        RAIN_NORMAL_YEARS,
        "mes",
    )
    out_m = add_anomaly(
        outages_by_period(con, trechos, uc_total, "mes"),
        "horas_por_uc",
        "anomalia_horas",
        OUTAGE_REFERENCE_YEARS,
        "mes",
    )
    monthly = rain_m.merge(out_m, on=["ano", "mes"])
    in_season = monthly[monthly["mes"].isin(QUADRA_CHUVOSA)]
    evaluated = roni[(roni["ano"] == 2026) & (roni["mes"] <= 9)][["mes", "estacao", "roni"]].copy()
    evaluated["fase"] = evaluated["roni"].map(enso_phase)
    evaluated["periodo"] = evaluated["mes"].map(lambda m: "validação" if m <= 6 else "holdout")

    result: dict[str, Any] = {
        "definicoes": {
            "meses_quadra": list(QUADRA_CHUVOSA),
            "limiar_el_nino": EL_NINO_THRESHOLD,
            "completude_minima_posto": MIN_COMPLETENESS,
            "normal_chuva": list(RAIN_NORMAL_YEARS),
            "referencia_interrupcoes": list(OUTAGE_REFERENCE_YEARS),
            "uc_total_denominador": uc_total,
        },
        "serie_longa": {
            "anos": [int(long["ano"].min()), int(long["ano"].max())],
            "n_anos": len(long),
            "spearman_roni_chuva": _spearman(long["roni_quadra"], long["anomalia_chuva"]),
            "por_fase": by_phase.to_dict(orient="records"),
            "el_nino_mais_fortes": strongest.to_dict(orient="records"),
        },
        "anos_com_interrupcoes": years.to_dict(orient="records"),
        "mensal": {
            "meses": len(monthly),
            "spearman_chuva_horas": _spearman(monthly["anomalia_chuva"], monthly["anomalia_horas"]),
            "meses_quadra": len(in_season),
            "spearman_chuva_horas_quadra": _spearman(
                in_season["anomalia_chuva"], in_season["anomalia_horas"]
            ),
        },
        "meses_avaliados_2026": evaluated.to_dict(orient="records"),
    }
    logger.info(
        "enso.context long_years=%d rho_long=%.2f months=%d rho_monthly=%.2f",
        len(long),
        result["serie_longa"]["spearman_roni_chuva"],
        len(monthly),
        result["mensal"]["spearman_chuva_horas"],
    )
    return result
