"""Prevalência de unidade-dia: denominador inclui unidades e dias sem registro."""

from pathlib import Path

import duckdb

from risco_energia_ce.profiling.columns import quote_literal
from risco_energia_ce.validation.label_prevalence import label_prevalence

# ano, classe, alimentador, conjunto, municipio, inicio, afetados
TRECHOS = [
    (2025, "nao_programada", "A", "1", None, "2025-01-01 10:00", 1),
    (2025, "nao_programada", "A", "1", None, "2025-01-01 15:00", 150),  # mesmo dia: soma 151
    (2025, "nao_programada", "B", "1", None, "2025-03-01 10:00", 5),
    (2025, "programada", "B", "1", None, "2025-04-01 10:00", 5000),  # programada: ignorada
    (2025, "nao_programada", "Z", "1", None, "2025-05-01 10:00", 50),  # fora do universo
    (2026, "nao_programada", "A", "1", "2304400", "2026-02-01 10:00", 2),
    (2026, "nao_programada", "A", "1", "2304400", "2026-10-15 10:00", 9),  # depois de set/2026
]


def test_label_prevalence_counts(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (ano INTEGER, classe VARCHAR, alimentador VARCHAR, conjunto VARCHAR, "
        "municipio_ibge VARCHAR, inicio TIMESTAMP, afetados BIGINT)"
    )
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?)", TRECHOS)
    con.execute(
        "CREATE TABLE c AS SELECT * FROM (VALUES ('A', 10), ('B', 3), ('C', 0)) v(COD_ID, n_segmentos)"
    )
    trechos, circuits = tmp_path / "t.parquet", tmp_path / "c.parquet"
    con.execute(f"COPY t TO {quote_literal(trechos.as_posix())} (FORMAT parquet)")
    con.execute(f"COPY c TO {quote_literal(circuits.as_posix())} (FORMAT parquet)")

    r = label_prevalence(trechos, tmp_path / "audit.parquet", circuits)
    c25 = r["circuito_dia"]["2025"]
    # Universo: A e B (C não tem geometria). 2 circuitos x 365 dias.
    assert (c25["unidades"], c25["dias"], c25["unidade_dias"]) == (2, 365, 730)
    pos = {k: v["positivos"] for k, v in c25["positivos_por_limiar"].items()}
    assert pos == {"1": 2, "2": 2, "10": 1, "100": 1, "1000": 0}

    c26 = r["circuito_dia"]["2026_jan_set"]
    assert c26["dias"] == 273
    assert c26["positivos_por_limiar"]["1"]["positivos"] == 1  # outubro fica fora
    m26 = r["municipio_dia"]["2026_jan_set"]
    assert m26["unidades"] == 1 and m26["positivos_por_limiar"]["2"]["positivos"] == 1

    s = r["estabilidade_k100"]
    assert s["circuitos"] == 2
    assert sum(q["circuitos"] for q in s["quintis_2025"]) == 2
    # Só A tem dia com >= 100 afetados (em 2025, jan–set).
    assert s["circuitos_positivos_por_dia"]["maximo"] == 1
