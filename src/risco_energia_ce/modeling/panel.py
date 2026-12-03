"""Painel circuito-dia com rótulos e variáveis dos dois regimes (docs/fase1_benchmark.md).

Regimes, para o dia D do mês M com `as_of` às 00:00:
- operacional (`op_`): histórico de interrupções só até o fim de M−2, porque o arquivo
  público sai com ≥ 43 dias de atraso (SPECS §6.4.1);
- oráculo (`or_`): histórico até D−1. Limite superior, nunca desempenho do produto.
"""

import logging
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import numpy.typing as npt
import pandas as pd

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

logger = logging.getLogger(__name__)

HISTORY_DAYS = 365
RECENT_DAYS = 90
K_PRIMARY = 100
K_SENSITIVITY = 1000


def history_month_days(
    days: pd.Series, regime: str, start: date | pd.Series
) -> npt.NDArray[np.int64]:
    """Dias do histórico de cada linha, por mês do ano (matriz n × 12).

    Espelha as janelas de `panel_sql`: operacional = os 365 dias até o fim de M−2;
    oráculo = os 365 dias até D−1; as duas cortadas no primeiro dia ativo do circuito
    (`start`: uma data para todas as linhas ou uma série alinhada com `days`).
    """
    d = pd.DatetimeIndex(pd.to_datetime(days)).normalize()
    if regime == "operacional":
        end = (d.to_period("M") - 1).to_timestamp() - pd.Timedelta(days=1)  # fim de M−2
    elif regime == "oraculo":
        end = d - pd.Timedelta(days=1)
    else:
        raise ValueError(f"Regime desconhecido: {regime}")
    first = (
        pd.DatetimeIndex(pd.to_datetime(start)).normalize()
        if isinstance(start, pd.Series)
        else pd.DatetimeIndex([pd.Timestamp(start)] * len(d))
    )
    begin = pd.DatetimeIndex(np.maximum(end - pd.Timedelta(days=HISTORY_DAYS - 1), first))
    lo = first.min() if len(first) else pd.Timestamp(2000, 1, 1)
    calendar = pd.date_range(lo, max(end.max(), lo) if len(end) else lo, freq="D")
    month_of = calendar.month.to_numpy()
    cum = np.stack([np.cumsum(month_of == m) for m in range(1, 13)], axis=1)  # dias ≤ data
    cum = np.vstack([np.zeros((1, 12), dtype=cum.dtype), cum])  # linha 0 = antes de tudo
    e_idx = calendar.searchsorted(end, side="right")  # dias do calendário ≤ fim
    b_idx = calendar.searchsorted(begin, side="left")  # dias < início
    return np.asarray(np.maximum(cum[e_idx] - cum[b_idx], 0), dtype=np.int64)


def panel_sql(
    trechos: Path | Sequence[Path], ctmt: Path, circuits_geo: Path, start: date, end: date
) -> str:
    """SELECT do painel, ordenado por circuito e dia.

    Circuito ativo (D-015, `HIPÓTESE`): a partir do 1º dia do primeiro mês com qualquer
    registro do circuito (programado ou não). Antes disso, o circuito pode não existir, e
    contar esses dias como negativos inventaria dias sem interrupção. Circuito sem nenhum
    registro fica ativo o período todo, como na F0.6.
    """
    t = parquet_relation(trechos)
    c, g = parquet_relation(ctmt), parquet_relation(circuits_geo)
    return f"""
    WITH first_seen AS (
        SELECT alimentador, CAST(date_trunc('month', min(inicio)) AS DATE) AS desde
        FROM {t} GROUP BY 1
    ),
    circuits AS (
        SELECT c.COD_ID AS alimentador, c.n_segmentos, c.n_segmentos_urbanos,
               c.n_transformadores,
               greatest(coalesce(f.desde, DATE '{start}'), DATE '{start}') AS ativo_desde
        FROM {c} c LEFT JOIN first_seen f ON f.alimentador = c.COD_ID
        WHERE c.n_segmentos > 0
    ),
    days AS (
        SELECT CAST(range AS DATE) AS dia
        FROM range(DATE '{start}', DATE '{end}', INTERVAL 1 DAY)
    ),
    daily AS (
        SELECT alimentador, CAST(inicio AS DATE) AS dia, sum(afetados) AS afetados,
               count(*) AS trechos
        FROM {t}
        WHERE classe = '{CLASS_UNPLANNED}'
          AND inicio >= DATE '{start}' AND inicio < DATE '{end}'
        GROUP BY 1, 2
    ),
    base AS (
        SELECT ci.alimentador, d.dia, ci.ativo_desde,
               CAST(date_trunc('month', d.dia) AS DATE) AS mes,
               coalesce(x.afetados, 0) AS afetados,
               coalesce(x.trechos, 0) AS trechos,
               CAST(coalesce(x.afetados, 0) >= {K_PRIMARY} AS INTEGER) AS y_k100,
               CAST(coalesce(x.afetados, 0) >= {K_SENSITIVITY} AS INTEGER) AS y_k1000,
               CAST(coalesce(x.trechos, 0) >= 1 AS INTEGER) AS y_qualquer
        FROM circuits ci JOIN days d ON d.dia >= ci.ativo_desde
        LEFT JOIN daily x ON x.alimentador = ci.alimentador AND x.dia = d.dia
    ),
    cut AS (
        -- Último dia de M−2: primeiro dia de M, menos um mês, menos um dia.
        SELECT DISTINCT mes,
               CAST(mes - INTERVAL 1 MONTH - INTERVAL 1 DAY AS DATE) AS corte
        FROM base
    ),
    op AS (
        SELECT k.mes, b.alimentador,
               count(*) AS op_dias,
               sum(b.y_k100) AS op_pos_k100,
               sum(b.y_k1000) AS op_pos_k1000,
               sum(b.y_qualquer) AS op_dias_qualquer,
               count(*) FILTER (WHERE b.dia > k.corte - {RECENT_DAYS}) AS op_dias_90,
               coalesce(sum(b.y_k100) FILTER (WHERE b.dia > k.corte - {RECENT_DAYS}), 0)
                   AS op_pos_k100_90,
               count(*) FILTER (WHERE b.mes = CAST(k.mes - INTERVAL 12 MONTH AS DATE))
                   AS op_dias_mes_ano_ant,
               coalesce(sum(b.y_k100) FILTER (
                   WHERE b.mes = CAST(k.mes - INTERVAL 12 MONTH AS DATE)), 0)
                   AS op_pos_k100_mes_ano_ant
        FROM cut k JOIN base b
          ON b.dia <= k.corte AND b.dia > k.corte - {HISTORY_DAYS}
        GROUP BY 1, 2
    ),
    orc AS (
        SELECT alimentador, dia,
               count(*) OVER w AS or_dias,
               coalesce(sum(y_k100) OVER w, 0) AS or_pos_k100,
               coalesce(sum(y_k1000) OVER w, 0) AS or_pos_k1000,
               coalesce(sum(y_qualquer) OVER w, 0) AS or_dias_qualquer,
               coalesce(sum(y_k100) OVER (
                   PARTITION BY alimentador ORDER BY dia
                   ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING), 0) AS or_pos_k100_7d,
               lag(y_k100) OVER (PARTITION BY alimentador ORDER BY dia) AS or_y_ontem
        FROM base
        WINDOW w AS (PARTITION BY alimentador ORDER BY dia
                     ROWS BETWEEN {HISTORY_DAYS} PRECEDING AND 1 PRECEDING)
    )
    SELECT b.*,
           coalesce(op.op_dias, 0) AS op_dias,
           coalesce(op.op_pos_k100, 0) AS op_pos_k100,
           coalesce(op.op_pos_k1000, 0) AS op_pos_k1000,
           coalesce(op.op_dias_qualquer, 0) AS op_dias_qualquer,
           coalesce(op.op_dias_90, 0) AS op_dias_90,
           coalesce(op.op_pos_k100_90, 0) AS op_pos_k100_90,
           coalesce(op.op_dias_mes_ano_ant, 0) AS op_dias_mes_ano_ant,
           coalesce(op.op_pos_k100_mes_ano_ant, 0) AS op_pos_k100_mes_ano_ant,
           orc.or_dias, orc.or_pos_k100, orc.or_pos_k1000, orc.or_dias_qualquer,
           orc.or_pos_k100_7d, orc.or_y_ontem,
           ln(1 + coalesce(g.uc_total, 0)) AS log_uc,
           g.comprimento_km, g.envoltoria_km2,
           ci.n_segmentos_urbanos / ci.n_segmentos AS frac_urbano,
           ci.n_transformadores,
           month(b.dia) AS mes_do_ano,
           isodow(b.dia) AS dia_semana
    FROM base b
    JOIN circuits ci USING (alimentador)
    LEFT JOIN {g} g ON g.CTMT = b.alimentador
    LEFT JOIN op ON op.alimentador = b.alimentador AND op.mes = b.mes
    JOIN orc ON orc.alimentador = b.alimentador AND orc.dia = b.dia
    ORDER BY b.alimentador, b.dia
    """


def build_panel(
    con: duckdb.DuckDBPyConnection,
    trechos: Path | Sequence[Path],
    ctmt: Path,
    circuits_geo: Path,
    out: Path,
    start: date,
    end: date,
) -> dict[str, Any]:
    """Grava o painel e devolve contagens conferidas.

    Invariantes: sem (circuito, dia) repetido, e cada circuito tem todos os dias de
    `ativo_desde` até o fim do período, sem buracos.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    sql = panel_sql(trechos, ctmt, circuits_geo, start, end)
    con.execute(f"COPY ({sql}) TO {quote_literal(out.as_posix())} (FORMAT parquet)")
    p = parquet_relation(out)
    rows, circuits, days, dup = con.execute(
        f"SELECT count(*), count(DISTINCT alimentador), count(DISTINCT dia), "
        f"count(*) - count(DISTINCT (alimentador, dia)) FROM {p}"
    ).fetchall()[0]
    last = end - timedelta(days=1)
    gaps, late = con.execute(
        f"""SELECT count(*) FILTER (WHERE n != date_diff('day', desde, ultimo) + 1
                                     OR ultimo != DATE '{last}' OR primeiro != desde),
                   count(*) FILTER (WHERE desde > DATE '{start}')
            FROM (SELECT alimentador, count(*) AS n, min(dia) AS primeiro, max(dia) AS ultimo,
                         min(ativo_desde) AS desde
                  FROM {p} GROUP BY 1)"""
    ).fetchall()[0]
    if dup or gaps or days != (end - start).days:
        raise DataSchemaError(
            f"Painel inconsistente: {rows} linhas, {circuits} circuitos, {days} dias, "
            f"{dup} duplicatas, {gaps} circuitos com buracos ou fim errado."
        )
    per_year = con.execute(
        f"SELECT year(dia), count(*), sum(y_k100), sum(y_k1000), sum(y_qualquer) "
        f"FROM {p} GROUP BY 1 ORDER BY 1"
    ).fetchall()
    counts = {
        "linhas": int(rows),
        "circuitos": int(circuits),
        "dias": int(days),
        "circuitos_ativados_depois_do_inicio": int(late),
        "por_ano": {
            str(y): {
                "linhas": int(n),
                "positivos_k100": int(a),
                "positivos_k1000": int(b),
                "dias_com_qualquer_interrupcao": int(q),
            }
            for y, n, a, b, q in per_year
        },
    }
    logger.info("panel.built rows=%d circuits=%d days=%d", rows, circuits, days)
    return counts
