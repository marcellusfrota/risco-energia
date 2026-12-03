"""Painel circuito-dia: grade completa, rótulos e cortes dos dois regimes."""

from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from risco_energia_ce.modeling.panel import build_panel
from risco_energia_ce.profiling.columns import quote_literal

TRECHOS = [
    ("A", "2025-01-05 10:00", 60, "nao_programada"),
    ("A", "2025-01-05 15:00", 50, "nao_programada"),  # mesmo dia: soma 110
    ("A", "2025-02-10 08:00", 1500, "nao_programada"),
    ("A", "2025-03-03 08:00", 200, "programada"),  # programada: ignorada
    ("B", "2025-03-20 08:00", 5, "nao_programada"),
    ("Z", "2025-01-07 08:00", 500, "nao_programada"),  # circuito sem rede: fora
]


def write(con: duckdb.DuckDBPyConnection, sql: str, path: Path) -> Path:
    con.execute(f"COPY ({sql}) TO {quote_literal(path.as_posix())} (FORMAT parquet)")
    return path


def test_panel_labels_and_regime_cutoffs(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (alimentador VARCHAR, inicio TIMESTAMP, afetados BIGINT, classe VARCHAR)"
    )
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?)", TRECHOS)
    trechos = write(con, "SELECT * FROM t", tmp_path / "t.parquet")
    ctmt = write(
        con,
        "SELECT * FROM (VALUES ('A', 10, 5, 3), ('B', 4, 0, 1), ('C', 2, 0, 1), ('Z', 0, 0, 0)) "
        "v(COD_ID, n_segmentos, n_segmentos_urbanos, n_transformadores)",
        tmp_path / "c.parquet",
    )
    geo = write(
        con,
        "SELECT * FROM (VALUES ('A', 1000.0, 12.5, 3.0), ('B', 50.0, 2.0, 0.5)) "
        "v(CTMT, uc_total, comprimento_km, envoltoria_km2)",
        tmp_path / "g.parquet",
    )
    out = tmp_path / "painel.parquet"
    counts = build_panel(con, trechos, ctmt, geo, out, date(2025, 1, 1), date(2025, 4, 1))
    # A: 90 dias; B só a partir de 01/03 (1º registro em março): 31; C nunca visto: 90.
    assert (counts["linhas"], counts["circuitos"], counts["dias"]) == (211, 3, 90)
    assert counts["circuitos_ativados_depois_do_inicio"] == 1
    assert counts["por_ano"]["2025"]["positivos_k100"] == 2  # 05/01 e 10/02
    assert counts["por_ano"]["2025"]["positivos_k1000"] == 1

    p = pd.read_parquet(out).set_index(["alimentador", "dia"])
    a = p.loc["A"]
    assert a.loc[date(2025, 1, 5), "afetados"] == 110 and a.loc[date(2025, 3, 3), "y_k100"] == 0
    assert p.loc[("B", date(2025, 3, 20)), "y_qualquer"] == 1
    assert ("B", date(2025, 2, 28)) not in p.index and ("B", date(2025, 3, 1)) in p.index
    assert p.loc[("C", date(2025, 1, 1)), "ativo_desde"] == date(2025, 1, 1)
    assert p.loc[("A", date(2025, 1, 5)), "frac_urbano"] == 0.5

    # Operacional: em março, o histórico vai até 31/01 (fim de M−2).
    mar = a.loc[date(2025, 3, 15)]
    assert (mar["op_dias"], mar["op_pos_k100"], mar["op_pos_k1000"]) == (31, 1, 0)
    assert a.loc[date(2025, 2, 15), "op_dias"] == 0  # corte em 31/12/2024: sem dados

    # Oráculo: até D−1.
    feb11 = a.loc[date(2025, 2, 11)]
    assert (feb11["or_dias"], feb11["or_pos_k100"], feb11["or_pos_k1000"]) == (41, 2, 1)
    assert (feb11["or_y_ontem"], feb11["or_pos_k100_7d"]) == (1, 1)
    assert a.loc[date(2025, 2, 10), "or_pos_k100"] == 1  # o próprio dia não entra
