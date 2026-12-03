"""Dados agregados do protótipo da ficha (D-013): só números por município e por circuito.

Regras de privacidade (LGPD): nenhum dado de consumidor; circuitos com menos de
`min_uc` unidades consumidoras aparecem só pelo código, sem indicadores, porque com poucos
consumidores o número se aproxima do dado de uma pessoa ou empresa.
"""

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.product.reliability import CAUSE_LABELS
from risco_energia_ce.profiling.columns import parquet_relation

logger = logging.getLogger(__name__)

MAIN_CAUSES = ("Meio ambiente", "Próprias do sistema", "Terceiros")
OTHER_CAUSE = "Outras"
# Quadra chuvosa do Ceará (FUNCEME): fevereiro a maio.
QUADRA_CHUVOSA = (2, 3, 4, 5)
# Nomes do dia a dia para os grupos de causa da ANEEL, conferidos nos dados (spec §4.1):
# composição de out/2025–set/2026 em horas × consumidores.
CAUSE_COPY: dict[str, dict[str, str]] = {
    "Meio ambiente": {
        "nome": "Natureza",
        "exemplos": "raios, vento, árvores e animais",
        "origem": "da natureza",
    },
    "Próprias do sistema": {
        "nome": "Problemas na própria rede",
        "exemplos": "falha de equipamento, sobrecarga e manutenção de emergência",
        "origem": "de problemas na própria rede",
    },
    "Terceiros": {
        "nome": "Ações de terceiros",
        "exemplos": "acidentes, batidas de veículos e roubo",
        "origem": "de ações de terceiros",
    },
    "Outras": {
        "nome": "Outras causas",
        "exemplos": "erros de operação e casos sem classificação",
        "origem": "de outras causas",
    },
}


def _fold_cause(raw: object) -> str:
    label = CAUSE_LABELS.get(str(raw).lower(), str(raw)) if raw is not None else OTHER_CAUSE
    return label if label in MAIN_CAUSES else OTHER_CAUSE


def customer_hours(
    con: duckdb.DuckDBPyConnection,
    trechos: Sequence[Path],
    mapping: pd.DataFrame,
    start: str,
    end: str,
    by: str,
) -> pd.DataFrame:
    """Horas-consumidor de interrupções não programadas por município e `by` (mês ou causa).

    `mapping`: alimentador → municipio_ibge (só circuitos do universo com município).
    """
    con.register("site_mapping", mapping[["alimentador", "municipio_ibge"]])
    key = "month(t.inicio)" if by == "mes" else "t.causa_grupo"
    df = con.execute(
        f"""
        SELECT m.municipio_ibge, {key} AS chave,
               sum(t.afetados * t.duracao_min) / 60.0 AS uc_horas
        FROM {parquet_relation(list(trechos))} t
        JOIN site_mapping m USING (alimentador)
        WHERE t.classe = '{CLASS_UNPLANNED}'
          AND t.inicio >= DATE '{start}' AND t.inicio < DATE '{end}'
        GROUP BY 1, 2
        """
    ).df()
    con.unregister("site_mapping")
    if by == "causa":
        df["chave"] = df["chave"].map(_fold_cause)
        df = df.groupby(["municipio_ibge", "chave"], as_index=False)["uc_horas"].sum()
    return df


def _shares(df: pd.DataFrame, keys: Sequence[Any]) -> dict[str, list[float]]:
    """Fração das horas por chave, na ordem de `keys`, para cada município."""
    pivot = df.pivot_table(
        index="municipio_ibge", columns="chave", values="uc_horas", aggfunc="sum", fill_value=0.0
    ).reindex(columns=list(keys), fill_value=0.0)
    total = pivot.sum(axis=1)
    shares = pivot.div(total.where(total > 0), axis=0).fillna(0.0)
    return {str(m): [round(float(v), 4) for v in row] for m, row in shares.iterrows()}


def _weighted(values: pd.Series, weights: pd.Series) -> float | None:
    ok = values.notna() & (weights > 0)
    if not ok.any():
        return None
    return float(np.average(values[ok], weights=weights[ok]))


def _r(x: float | None, digits: int) -> float | None:
    if x is None or pd.isna(x):
        return None
    return round(float(x), digits)


def highlights(months: list[float], causes: list[float]) -> dict[str, Any]:
    """Destaques de uma ficha: mês de pico, fração da quadra chuvosa e causa principal."""
    peak = int(np.argmax(months)) + 1 if any(months) else None
    rainy = round(sum(months[m - 1] for m in QUADRA_CHUVOSA), 4)
    cause = int(np.argmax(causes)) if any(causes) else None
    return {"mes_pico": peak, "frac_quadra_chuvosa": rainy, "causa_principal": cause}


def _brief(row: dict[str, Any]) -> dict[str, Any]:
    return {"codigo": row["codigo"], "nome": row["nome"], "horas": row["horas"]}


def build_site_data(
    circuits: pd.DataFrame,
    municipalities: pd.DataFrame,
    names: dict[str, str],
    forecasts: dict[str, pd.DataFrame],
    monthly: pd.DataFrame,
    causes: pd.DataFrame,
    meta: dict[str, Any],
    min_uc: int,
) -> dict[str, Any]:
    """Monta o JSON da página. `forecasts`: {"semana": ..., "mes": ...} com probabilidade."""
    c = circuits.copy()
    for horizon, f in forecasts.items():
        c = c.merge(
            f.rename(columns={"probabilidade": f"chance_{horizon}"}),
            on="alimentador",
            how="left",
            validate="one_to_one",
        )
    c = c[c["municipio_ibge"].notna() & (c["uc_total"] > 0)]
    month_shares = _shares(monthly, range(1, 13))
    cause_order = (*MAIN_CAUSES, OTHER_CAUSE)
    cause_shares = _shares(causes, cause_order)

    m = municipalities[municipalities["municipio_ibge"].notna()].copy()
    m = m[m["uc_total"] >= min_uc]
    m["posicao"] = m["horas_por_uc"].rank(ascending=False, method="min").astype(int)
    rows: list[dict[str, Any]] = []
    hidden_circuits = 0
    for mun in m.sort_values("municipio_ibge").itertuples():
        code = str(mun.municipio_ibge)
        mc = c[c["municipio_ibge"] == code].sort_values("alimentador")
        circuit_rows: list[dict[str, Any]] = []
        for r in mc.itertuples():
            if r.uc_total < min_uc:
                hidden_circuits += 1
                circuit_rows.append({"codigo": r.alimentador, "oculto": True})
                continue
            circuit_rows.append(
                {
                    "codigo": r.alimentador,
                    "uc": int(r.uc_total),
                    "horas": _r(r.horas_por_uc, 1),
                    "interrupcoes": _r(r.interrupcoes_por_uc, 2),
                    "dias_relevantes": int(r.dias_relevantes),
                    "chance_semana": _r(getattr(r, "chance_semana", None), 3),
                    "chance_mes": _r(getattr(r, "chance_mes", None), 3),
                }
            )
        rows.append(
            {
                "codigo": code,
                "nome": names.get(code, code),
                "circuitos": len(mc),
                "uc": int(mun.uc_total),
                "horas": _r(mun.horas_por_uc, 1),
                "interrupcoes": _r(mun.interrupcoes_por_uc, 2),
                "posicao": int(mun.posicao),
                "chance_semana": _r(_weighted(mc.get("chance_semana"), mc["uc_total"]), 3),
                "chance_mes": _r(_weighted(mc.get("chance_mes"), mc["uc_total"]), 3),
                "meses": month_shares.get(code, [0.0] * 12),
                "causas": cause_shares.get(code, [0.0] * len(cause_order)),
                "lista_circuitos": circuit_rows,
            }
        )
    for row in rows:
        row.update(highlights(row["meses"], row["causas"]))
    ranked = sorted(
        (r for r in rows if r["horas"] is not None), key=lambda r: (r["horas"], r["codigo"])
    )
    state_month = monthly.assign(municipio_ibge="estado")
    state_cause = causes.assign(municipio_ibge="estado")
    state: dict[str, Any] = {
        "municipios": len(rows),
        "circuitos": len(c),
        "uc": int(c["uc_total"].sum()),
        "horas": _r(_weighted(c["horas_por_uc"], c["uc_total"]), 1),
        "interrupcoes": _r(_weighted(c["interrupcoes_por_uc"], c["uc_total"]), 2),
        "horas_mediana_municipios": _r(float(m["horas_por_uc"].median()), 1),
        "chance_semana": _r(_weighted(c.get("chance_semana"), c["uc_total"]), 3),
        "chance_mes": _r(_weighted(c.get("chance_mes"), c["uc_total"]), 3),
        "meses": _shares(state_month, range(1, 13))["estado"],
        "causas": _shares(state_cause, cause_order)["estado"],
        "menos_horas": [_brief(r) for r in ranked[:3]],
        "mais_horas": [_brief(r) for r in ranked[::-1][:3]],
    }
    state.update(highlights(state["meses"], state["causas"]))
    data = {
        **meta,
        "uc_minimo_circuito": min_uc,
        "nomes_causas": list(cause_order),
        "textos_causas": [CAUSE_COPY[name] for name in cause_order],
        "estado": state,
        "municipios": rows,
    }
    logger.info(
        "site_data municipalities=%d circuits=%d hidden_circuits=%d",
        len(rows),
        len(c),
        hidden_circuits,
    )
    return data
