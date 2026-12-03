"""Ficha de confiabilidade: horas e interrupções por consumidor, causas e município dominante."""

from datetime import date
from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.product.reliability import (
    circuit_sheet,
    complete_months_end,
    municipality_sheet,
    profile_period,
    sheet_period,
    summarize,
)
from risco_energia_ce.profiling.columns import quote_literal

# alimentador, inicio, afetados, duracao_min, classe, causa_grupo, municipio_ibge
TRECHOS = [
    ("A", "2025-01-10 08:00", 100, 60, "nao_programada", "Meio ambiente", None),
    ("A", "2025-01-10 12:00", 20, 30, "nao_programada", "Próprias do sistema", None),
    ("A", "2025-03-01 08:00", 50, 120, "nao_programada", "Meio Ambiente", None),
    ("A", "2025-03-02 08:00", 900, 600, "programada", "Meio ambiente", None),  # fora
    ("B", "2025-05-01 08:00", 10, 6, "nao_programada", "Terceiros", None),
    ("A", "2026-02-01 08:00", 1, 1, "nao_programada", "Terceiros", "2304400"),
    ("A", "2026-02-02 08:00", 1, 1, "nao_programada", "Terceiros", "2304400"),
    ("A", "2026-02-03 08:00", 1, 1, "nao_programada", "Terceiros", "2307650"),
    ("B", "2026-02-01 08:00", 1, 1, "nao_programada", "Terceiros", "2307650"),
    ("B", "2026-02-02 08:00", 1, 1, "nao_programada", "Terceiros", "2304400"),  # empate
]


def test_circuit_and_municipality_sheets(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (alimentador VARCHAR, inicio TIMESTAMP, afetados BIGINT, "
        "duracao_min DOUBLE, classe VARCHAR, causa_grupo VARCHAR, municipio_ibge VARCHAR)"
    )
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?)", TRECHOS)
    trechos, geo = tmp_path / "t.parquet", tmp_path / "g.parquet"
    con.execute(f"COPY t TO {quote_literal(trechos.as_posix())} (FORMAT parquet)")
    con.execute(
        "COPY (SELECT * FROM (VALUES ('A', 100.0), ('B', 50.0), ('C', 0.0)) v(CTMT, uc_total)) "
        f"TO {quote_literal(geo.as_posix())} (FORMAT parquet)"
    )
    c = circuit_sheet(
        con, trechos, geo, date(2025, 1, 1), date(2026, 1, 1), date(2026, 1, 1), date(2026, 7, 1)
    ).set_index("alimentador")
    # A: horas-consumidor = (100×60 + 20×30 + 50×120) / 60 = 210; 100 UCs.
    assert c.loc["A", "horas_por_uc"] == pytest.approx(2.1)
    assert c.loc["A", "interrupcoes_por_uc"] == pytest.approx(1.7)
    assert c.loc["A", "dias_relevantes"] == 1  # 10/01: 120 afetados
    assert c.loc["A", "causa_principal"] == "Meio ambiente"  # maiúsculas unificadas
    assert c.loc["A", "frac_horas_meio_ambiente"] == pytest.approx(200 / 210)
    assert c.loc["A", "municipio_ibge"] == "2304400"  # 2 de 3 trechos
    assert c.loc["B", "municipio_ibge"] == "2304400"  # empate: menor código
    assert c.loc["C", "horas_por_uc"] != c.loc["C", "horas_por_uc"]  # sem UC: nulo

    m = municipality_sheet(c.reset_index()).set_index("municipio_ibge")
    # 2304400: A (210 h, 100 UC) + B (1 h, 50 UC).
    assert m.loc["2304400", "horas_por_uc"] == pytest.approx((210 + 1) / 150)
    assert m.loc["2304400", "circuitos"] == 2

    s = summarize(c.reset_index(), m.reset_index())
    assert s["circuitos"] == 3 and s["circuitos_com_uc"] == 2
    assert s["media_ponderada_por_uc"]["horas"] == pytest.approx((210 + 1) / 150)


def test_sheet_period_stops_before_the_holdout_until_it_is_released() -> None:
    # Dados publicados até 30/09/2026; o holdout começa em 01/07/2026.
    assert sheet_period(date(2026, 9, 30), holdout_released=False) == (
        date(2025, 7, 1),
        date(2026, 7, 1),
    )
    assert sheet_period(date(2026, 9, 30), holdout_released=True) == (
        date(2025, 10, 1),
        date(2026, 10, 1),
    )
    # Antes do holdout a trava não muda nada.
    assert sheet_period(date(2026, 4, 30), holdout_released=False) == (
        date(2025, 5, 1),
        date(2026, 5, 1),
    )


def test_sheet_period_drops_an_incomplete_last_month() -> None:
    assert complete_months_end(date(2026, 9, 15)) == date(2026, 9, 1)
    assert complete_months_end(date(2026, 12, 31)) == date(2027, 1, 1)
    assert sheet_period(date(2026, 12, 31), holdout_released=True) == (
        date(2026, 1, 1),
        date(2027, 1, 1),
    )


def test_profile_period_uses_only_complete_years() -> None:
    assert profile_period(date(2026, 7, 1), 2018) == (date(2018, 1, 1), date(2026, 1, 1))
    assert profile_period(date(2027, 1, 1), 2018) == (date(2018, 1, 1), date(2027, 1, 1))
    with pytest.raises(ValueError):
        profile_period(date(2018, 7, 1), 2018)
