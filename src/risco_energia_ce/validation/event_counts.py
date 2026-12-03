"""F0.3: contagens de trechos e eventos, sempre com numerador e denominador."""

from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from risco_energia_ce.normalization.trechos import CLASS_UNPLANNED
from risco_energia_ce.profiling.columns import parquet_relation

# Janela comparável entre anos: o arquivo de 2026 vai até 30/09 (último início observado).
COMPARISON_MONTHS = (1, 9)
# Interrupções curtas (< 3 min) costumam ficar fora dos indicadores de continuidade da
# regulação; isso é NÃO_VERIFICADO aqui (não consultamos o PRODIST). Contamos para saber
# se aparecem nos dados.
SHORT_INTERRUPTION_MIN = 3.0
# Dispersão de inícios dentro de uma ordem acima disto sugere reuso de número de ordem.
START_SPREAD_ALERT_H = 24.0


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple[Any, ...]]:
    return con.execute(sql).fetchall()


def _by_year(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, int]:
    """Executa `sql` que devolve (ano, n) e converte em dict ordenado por ano."""
    return {str(r[0]): int(r[1]) for r in _rows(con, sql + " ORDER BY 1")}


def _by_year_and_key(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for year, key, n in _rows(con, sql + " ORDER BY 1, 3 DESC, 2"):
        out.setdefault(str(year), {})[str(key)] = int(n)
    return out


def days_in_window(year: int, months: tuple[int, int]) -> int:
    first = date(year, months[0], 1)
    last = date(year + 1, 1, 1) if months[1] == 12 else date(year, months[1] + 1, 1)
    return (last - first).days


def count_tables(trechos: Path, feeder_events: Path, events: Path) -> dict[str, Any]:
    con = duckdb.connect()
    t, fe, ev = (parquet_relation(p) for p in (trechos, feeder_events, events))
    m0, m1 = COMPARISON_MONTHS

    result: dict[str, Any] = {
        "trechos": {
            "total": _by_year(con, f"SELECT ano, count(*) FROM {t} GROUP BY 1"),
            "por_classe": _by_year_and_key(
                con, f"SELECT ano, classe, count(*) FROM {t} GROUP BY 1, 2"
            ),
            "afetados_0": _by_year(
                con, f"SELECT ano, count(*) FILTER (WHERE afetados = 0) FROM {t} GROUP BY 1"
            ),
            "afetados_1": _by_year(
                con, f"SELECT ano, count(*) FILTER (WHERE afetados = 1) FROM {t} GROUP BY 1"
            ),
            "duracao_menor_3min": _by_year(
                con,
                f"SELECT ano, count(*) FILTER (WHERE duracao_min < {SHORT_INTERRUPTION_MIN}) "
                f"FROM {t} GROUP BY 1",
            ),
            "fim_no_ano_seguinte": _by_year(
                con,
                f"SELECT ano, count(*) FILTER (WHERE year(fim) > ano) FROM {t} GROUP BY 1",
            ),
            # Mesma ordem, alimentador, conjunto, início e fim, mas alguma outra coluna difere.
            "quase_duplicatas_linhas": _by_year(
                con,
                f"SELECT ano, coalesce(sum(n), 0) FROM (SELECT ano, count(*) n FROM {t} "
                "GROUP BY ano, evento_id, alimentador, conjunto, inicio, fim "
                "HAVING count(*) > 1) GROUP BY 1",
            ),
        },
        "eventos": {
            "total": _by_year(con, f"SELECT ano, count(*) FROM {ev} GROUP BY 1"),
            "por_classe": _by_year_and_key(
                con, f"SELECT ano, classe, count(*) FROM {ev} GROUP BY 1, 2"
            ),
            "com_mais_de_um_trecho": _by_year(
                con, f"SELECT ano, count(*) FILTER (WHERE n_trechos > 1) FROM {ev} GROUP BY 1"
            ),
            "com_mais_de_um_alimentador": _by_year(
                con,
                f"SELECT ano, count(*) FILTER (WHERE n_alimentadores > 1) FROM {ev} GROUP BY 1",
            ),
            "dispersao_inicio_maior_24h": _by_year(
                con,
                f"SELECT ano, count(*) FILTER (WHERE dispersao_inicio_h > {START_SPREAD_ALERT_H})"
                f" FROM {ev} GROUP BY 1",
            ),
            "individuais_afetados_soma_ate_1": _by_year(
                con,
                f"SELECT ano, count(*) FILTER (WHERE afetados_soma <= 1) FROM {ev} GROUP BY 1",
            ),
        },
        "eventos_alimentador": {
            "total": _by_year(con, f"SELECT ano, count(*) FROM {fe} GROUP BY 1"),
            "por_classe": _by_year_and_key(
                con, f"SELECT ano, classe, count(*) FROM {fe} GROUP BY 1, 2"
            ),
        },
    }

    window: dict[str, Any] = {}
    for year, n_np, n_np_coletivo in _rows(
        con,
        f"SELECT ano, count(*) FILTER (WHERE classe = '{CLASS_UNPLANNED}'), "
        f"count(*) FILTER (WHERE classe = '{CLASS_UNPLANNED}' AND afetados_soma >= 2) "
        f"FROM {ev} WHERE month(inicio) BETWEEN {m0} AND {m1} AND year(inicio) = ano "
        "GROUP BY 1 ORDER BY 1",
    ):
        days = days_in_window(int(year), COMPARISON_MONTHS)
        window[str(year)] = {
            "dias": days,
            "eventos_nao_programados": int(n_np),
            "por_dia": round(int(n_np) / days, 1),
            "eventos_nao_programados_coletivos": int(n_np_coletivo),
            "coletivos_por_dia": round(int(n_np_coletivo) / days, 1),
        }
    result["janela_comparavel"] = {"meses": list(COMPARISON_MONTHS), "por_ano": window}

    result["por_mes"] = [
        {
            "ano": int(year),
            "mes": int(month),
            "eventos_nao_programados": int(n),
            "coletivos": int(nc),
        }
        for year, month, n, nc in _rows(
            con,
            f"SELECT ano, month(inicio), count(*), count(*) FILTER (WHERE afetados_soma >= 2) "
            f"FROM {ev} WHERE classe = '{CLASS_UNPLANNED}' AND year(inicio) = ano "
            "GROUP BY 1, 2 ORDER BY 1, 2",
        )
    ]
    hours: dict[str, list[int]] = {}
    for year, hour, n in _rows(
        con,
        f"SELECT ano, hour(inicio), count(*) FROM {ev} WHERE classe = '{CLASS_UNPLANNED}' "
        "GROUP BY 1, 2 ORDER BY 1, 2",
    ):
        hours.setdefault(str(year), [0] * 24)[int(hour)] = int(n)
    result["hora_inicio_nao_programados"] = hours
    return result
