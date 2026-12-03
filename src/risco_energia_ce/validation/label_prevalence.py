"""F0.6: prevalência de rótulos candidatos (descritivo; nenhum modelo é treinado).

Rótulo candidato: 'ao menos uma interrupção não programada que atinja ≥ k consumidores
na unidade espacial, no dia'. Usa o início de cada trecho (não o intervalo do evento),
conforme a F0.3. Dias sem nenhum registro contam como negativos.
"""

from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation

THRESHOLDS = (1, 2, 10, 100, 1000)
PERIODS: dict[str, tuple[date, date]] = {
    # Fim exclusivo. 2026 vai até 30/09 (último início observado).
    "2025": (date(2025, 1, 1), date(2026, 1, 1)),
    "2026_jan_set": (date(2026, 1, 1), date(2026, 10, 1)),
}


def _prevalence(
    con: duckdb.DuckDBPyConnection,
    unit_sql: str,
    universe_sql: str,
    trechos: str,
    start: date,
    end: date,
) -> dict[str, Any]:
    """Unidade-dia positiva = soma de afetados dos trechos iniciados no dia ≥ k."""
    days = (end - start).days
    n_units = con.execute(f"SELECT count(*) FROM ({universe_sql})").fetchall()[0][0]
    daily = f"""
        daily AS (
            SELECT {unit_sql} AS unidade, CAST(inicio AS DATE) AS dia,
                   sum(afetados) AS afetados
            FROM {trechos}
            WHERE classe = '{CLASS_UNPLANNED}'
              AND inicio >= DATE '{start}' AND inicio < DATE '{end}'
              AND {unit_sql} IN (SELECT unidade FROM ({universe_sql}))
            GROUP BY 1, 2
        )"""
    counts = ", ".join(f"count(*) FILTER (WHERE afetados >= {k})" for k in THRESHOLDS)
    rows = con.execute(f"WITH {daily} SELECT {counts} FROM daily").fetchall()[0]
    per_unit = con.execute(
        f"""
        WITH {daily}, u AS (SELECT unidade FROM ({universe_sql})),
        rate AS (
            SELECT u.unidade, count(d.dia) FILTER (WHERE d.afetados >= 2) / {days} AS taxa
            FROM u LEFT JOIN daily d USING (unidade) GROUP BY 1
        )
        SELECT quantile_cont(taxa, [0.1, 0.25, 0.5, 0.75, 0.9]),
               count(*) FILTER (WHERE taxa = 0)
        FROM rate
        """
    ).fetchall()[0]
    denominator = int(n_units) * days
    return {
        "unidades": int(n_units),
        "dias": days,
        "unidade_dias": denominator,
        "positivos_por_limiar": {
            str(k): {"positivos": int(v), "prevalencia": int(v) / denominator}
            for k, v in zip(THRESHOLDS, rows, strict=True)
        },
        "taxa_diaria_coletivos_por_unidade_quantis": [float(x) for x in per_unit[0]],
        "unidades_sem_dia_positivo_coletivo": int(per_unit[1]),
    }


def risk_stability(trechos: Path, circuits: Path, k: int = 100) -> dict[str, Any]:
    """Estabilidade entre anos, na mesma janela (jan–set), da taxa de dias com rótulo positivo.

    Descritivo, não é avaliação de modelo: mede se o risco de cada circuito e o perfil
    sazonal se repetem, o que diz se um histórico atrasado ainda informa.
    """
    con = duckdb.connect()
    t, c = parquet_relation(trechos), parquet_relation(circuits)
    days = (date(2025, 10, 1) - date(2025, 1, 1)).days  # 273, igual em 2026
    base = f"""
        WITH d AS (
            SELECT alimentador, ano, month(inicio) AS mes, CAST(inicio AS DATE) AS dia,
                   sum(afetados) AS af
            FROM {t}
            WHERE classe = '{CLASS_UNPLANNED}' AND month(inicio) <= 9 AND year(inicio) = ano
            GROUP BY ALL
        ),
        u AS (SELECT COD_ID AS alimentador FROM {c} WHERE n_segmentos > 0),
        r AS (
            SELECT u.alimentador,
                   count(*) FILTER (WHERE d.ano = 2025 AND d.af >= {k}) / {days}.0 AS r25,
                   count(*) FILTER (WHERE d.ano = 2026 AND d.af >= {k}) / {days}.0 AS r26
            FROM u LEFT JOIN d USING (alimentador) GROUP BY 1
        )
    """
    corr = con.execute(
        base + "SELECT count(*), corr(a, b), corr(r25, r26) FROM ("
        "SELECT r25, r26, rank() OVER (ORDER BY r25) a, rank() OVER (ORDER BY r26) b FROM r)"
    ).fetchall()[0]
    quintiles = con.execute(
        base + "SELECT q, count(*), avg(r25), avg(r26) FROM ("
        "SELECT *, ntile(5) OVER (ORDER BY r25, alimentador) q FROM r) GROUP BY 1 ORDER BY 1"
    ).fetchall()
    monthly = con.execute(
        base + "SELECT mes, count(*) FILTER (WHERE ano = 2025 AND af >= "
        f"{k}), count(*) FILTER (WHERE ano = 2026 AND af >= {k}) FROM d GROUP BY 1 ORDER BY 1"
    ).fetchall()
    monthly_corr = con.execute(
        "SELECT corr(a, b) FROM (SELECT unnest(?::BIGINT[]) a, unnest(?::BIGINT[]) b)",
        [[int(m[1]) for m in monthly], [int(m[2]) for m in monthly]],
    ).fetchall()[0][0]
    statewide = con.execute(
        f"""
        WITH d AS (SELECT alimentador, CAST(inicio AS DATE) dia, sum(afetados) af FROM {t}
                   WHERE classe = '{CLASS_UNPLANNED}' GROUP BY 1, 2),
        s AS (SELECT dia, count(*) FILTER (WHERE af >= {k}) n FROM d GROUP BY 1)
        SELECT count(*), quantile_cont(n, [0.1, 0.5, 0.9, 0.99]), min(n), max(n) FROM s
        """
    ).fetchall()[0]
    return {
        "k": k,
        "janela": "jan–set de 2025 e de 2026",
        "circuitos": int(corr[0]),
        "spearman_taxa_circuito_2025_2026": float(corr[1]),
        "pearson_taxa_circuito_2025_2026": float(corr[2]),
        "quintis_2025": [
            {"quintil": int(q), "circuitos": int(n), "taxa_2025": float(a), "taxa_2026": float(b)}
            for q, n, a, b in quintiles
        ],
        "por_mes": [
            {"mes": int(m), "dias_2025": int(a), "dias_2026": int(b)} for m, a, b in monthly
        ],
        "correlacao_mensal": float(monthly_corr),
        "circuitos_positivos_por_dia": {
            "dias": int(statewide[0]),
            "quantis_p10_p50_p90_p99": [float(x) for x in statewide[1]],
            "minimo": int(statewide[2]),
            "maximo": int(statewide[3]),
        },
    }


def label_prevalence(trechos: Path, audit: Path, circuits: Path) -> dict[str, Any]:
    con = duckdb.connect()
    t = parquet_relation(trechos)
    # Universo de circuitos: CTMT com geometria (n_segmentos > 0), inclusive os sem evento.
    circuit_universe = (
        f"SELECT COD_ID AS unidade FROM {parquet_relation(circuits)} WHERE n_segmentos > 0"
    )
    result: dict[str, Any] = {
        "limiares_afetados": list(THRESHOLDS),
        "circuito_dia": {},
        "municipio_dia": {},
        "conjunto_dia": {},
    }
    for label, (start, end) in PERIODS.items():
        result["circuito_dia"][label] = _prevalence(
            con, "alimentador", circuit_universe, t, start, end
        )
        result["conjunto_dia"][label] = _prevalence(
            con, "conjunto", f"SELECT DISTINCT conjunto AS unidade FROM {t}", t, start, end
        )
    # Município só existe em 2026; universo = municípios que aparecem em 2026.
    start, end = PERIODS["2026_jan_set"]
    result["municipio_dia"]["2026_jan_set"] = _prevalence(
        con,
        "municipio_ibge",
        f"SELECT DISTINCT municipio_ibge AS unidade FROM {t} WHERE ano = 2026",
        t,
        start,
        end,
    )
    result["universo_circuitos"] = (
        "CTMT com n_segmentos > 0 (BDGD 2025-12-31); circuitos sem nenhum registro entram "
        "como negativos em todos os dias."
    )
    result["fonte_audit"] = audit.name
    result["estabilidade_k100"] = risk_stability(trechos, circuits, k=100)
    return result
