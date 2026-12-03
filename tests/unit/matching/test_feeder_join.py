"""Junção trecho × circuito: match exato, só após normalização, ausente, sem geometria,
ambíguo (normalização que colapsa dois códigos) e não multiplicação de linhas."""

from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.matching.feeder_join import build_join_audit, join_metrics
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal

TRECHOS = [
    # trecho_id, evento_id, ano, classe, alimentador, conjunto, municipio, inicio, afetados, causa
    (
        "2025:A#001",
        "2025:A",
        2025,
        "nao_programada",
        "ACA01C1",
        "100",
        None,
        "2025-01-01 10:00",
        10,
        "Vento",
    ),
    (
        "2025:A#002",
        "2025:A",
        2025,
        "nao_programada",
        "ACP01C1",
        "100",
        None,
        "2025-01-01 10:05",
        5,
        "Vento",
    ),
    (
        "2025:B#001",
        "2025:B",
        2025,
        "programada",
        " aca01c2 ",
        "100",
        None,
        "2025-02-01 08:00",
        1,
        "Manut",
    ),
    (
        "2026:C_01",
        "2026:C",
        2026,
        "nao_programada",
        "NOV01C1",
        "200",
        "2304400",
        "2026-03-01 09:00",
        3,
        "Vento",
    ),
    (
        "2026:D_01",
        "2026:D",
        2026,
        "nao_programada",
        "SEM01C1",
        "200",
        "2304400",
        "2026-03-02 09:00",
        7,
        "Vento",
    ),
    (
        "2026:E_01",
        "2026:E",
        2026,
        "nao_programada",
        "DUP01C1",
        "300",
        "2304400",
        "2026-03-03 09:00",
        2,
        "Vento",
    ),
    (
        "2026:F_01",
        "2026:F",
        2026,
        "nao_programada",
        "ACA01C1",
        "999",
        "2304400",
        "2026-03-04 09:00",
        4,
        "Vento",
    ),
]
CIRCUITS = [
    # COD_ID, n_segmentos, conjunto
    ("ACA01C1", 10, "100"),
    ("ACA01C2", 5, "100"),
    ("ACP01C1", 8, "100"),
    ("SEM01C1", 0, None),
    # Dois códigos que só se distinguem pela caixa: normalização gera ambiguidade.
    ("dup01c1", 3, "300"),
    ("DUP01c1", 3, "300"),
]


@pytest.fixture
def paths(tmp_path: Path) -> tuple[Path, Path]:
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t (trecho_id VARCHAR, evento_id VARCHAR, ano INTEGER, classe VARCHAR, "
        "alimentador VARCHAR, conjunto VARCHAR, municipio_ibge VARCHAR, inicio TIMESTAMP, "
        "afetados BIGINT, causa_grupo VARCHAR)"
    )
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", TRECHOS)
    con.execute("CREATE TABLE c (COD_ID VARCHAR, n_segmentos BIGINT, conjunto VARCHAR)")
    con.executemany("INSERT INTO c VALUES (?, ?, ?)", CIRCUITS)
    trechos, circuits = tmp_path / "t.parquet", tmp_path / "c.parquet"
    con.execute(f"COPY t TO {quote_literal(trechos.as_posix())} (FORMAT parquet)")
    con.execute(f"COPY c TO {quote_literal(circuits.as_posix())} (FORMAT parquet)")
    return trechos, circuits


def test_join_audit_statuses_and_rules(tmp_path: Path, paths: tuple[Path, Path]) -> None:
    trechos, circuits = paths
    audit = tmp_path / "audit.parquet"
    per_rule = build_join_audit(duckdb.connect(), trechos, circuits, audit, 2025)

    rows = {
        r[0]: r[1:]
        for r in duckdb.connect()
        .execute(
            "SELECT trecho_id, status, regra, n_candidatos, ctmt_cod_id, conjunto_confere, "
            f"bdgd_anterior_ao_evento FROM {parquet_relation(audit)}"
        )
        .fetchall()
    }
    assert len(rows) == len(TRECHOS)  # a junção não multiplica linhas
    assert rows["2025:A#001"][:4] == ("match", "R1_exata", 1, "ACA01C1")
    assert rows["2025:B#001"][:4] == ("match", "R2_caixa_espacos", 1, "ACA01C2")
    assert rows["2026:C_01"][:3] == ("sem_match", None, 0)
    assert rows["2026:D_01"][0] == "match_sem_geometria"
    assert rows["2026:E_01"][:3] == ("ambiguo", "R2_caixa_espacos", 2)
    assert rows["2026:F_01"][4] is False  # conjunto diverge
    assert rows["2025:A#001"][4] is True
    assert rows["2026:F_01"][5] is True and rows["2025:A#001"][5] is False
    assert per_rule["R1_exata"] == {"alimentadores": 3, "trechos": 4}
    assert per_rule["R2_caixa_espacos"] == {"alimentadores": 2, "trechos": 2}


def test_join_metrics_numerators_and_denominators(tmp_path: Path, paths: tuple[Path, Path]) -> None:
    trechos, circuits = paths
    audit = tmp_path / "audit.parquet"
    build_join_audit(duckdb.connect(), trechos, circuits, audit, 2025)
    m = join_metrics(audit)

    r = m["total"]["registros"]
    assert r["elegiveis"] == 7
    assert r["match_inequivoco"] == 5  # 4 match + 1 sem geometria
    assert (r["ambiguos"], r["sem_match"], r["geometria_ausente"]) == (1, 1, 1)
    assert r["elegiveis"] == r["match_inequivoco"] + r["ambiguos"] + r["sem_match"]
    assert r["bdgd_anterior_ao_evento"] == 4
    assert (r["conjunto_confere"], r["conjunto_comparavel"]) == (3, 4)

    e = m["total"]["eventos"]
    assert (e["elegiveis"], e["match_inequivoco"], e["sem_match"]) == (6, 4, 2)
    assert m["2025"]["registros"]["match_rate_records"] == 1.0
    assert m["amostras"]["alimentadores_sem_match"] == [
        {"alimentador": "NOV01C1", "ano": 2026, "trechos": 1}
    ]
