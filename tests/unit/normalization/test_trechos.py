from pathlib import Path

import duckdb
import pytest

from risco_energia_ce.normalization.schema_map import SCHEMAS
from risco_energia_ce.normalization.trechos import (
    build_events,
    build_feeder_events,
    build_trechos,
)
from risco_energia_ce.profiling.columns import parquet_relation, quote_literal
from risco_energia_ce.validation.event_counts import count_tables, days_in_window

NP = "Não Programada"
FATO = "Interna;Não programada;Meio ambiente;Vento"


def _write(path: Path, create_sql: str, rows: list[tuple[object, ...]]) -> None:
    con = duckdb.connect()
    con.execute(create_sql)
    placeholders = ", ".join("?" for _ in rows[0])
    con.executemany(f"INSERT INTO t VALUES ({placeholders})", rows)
    con.execute(f"COPY t TO {quote_literal(path.as_posix())} (FORMAT parquet)")


@pytest.fixture
def interim(tmp_path: Path) -> tuple[Path, Path]:
    p25, p26 = tmp_path / "ce_2025.parquet", tmp_path / "ce_2026.parquet"
    _write(
        p25,
        "CREATE TABLE t (NumOrdemInterrupcao VARCHAR, DscAlimentadorSubestacao VARCHAR, "
        "DatInicioInterrupcao TIMESTAMP, DatFimInterrupcao TIMESTAMP, DscTipoInterrupcao VARCHAR, "
        "NumUnidadeConsumidora BIGINT, IdeConjuntoUnidadeConsumidora BIGINT, "
        "NumConsumidorConjunto BIGINT, DscFatoGeradorInterrupcao VARCHAR, "
        "IdeMotivoInterrupcao BIGINT, NumNivelTensao BIGINT)",
        [
            # ORD1: restauração em etapas, mesmo alimentador
            (
                "ORD1",
                "ACA01C1",
                "2025-03-01 10:00:00",
                "2025-03-01 10:30:00",
                NP,
                30,
                1,
                900,
                FATO,
                0,
                13800,
            ),
            (
                "ORD1",
                "ACA01C1",
                "2025-03-01 10:00:00",
                "2025-03-01 12:00:00",
                NP,
                10,
                1,
                900,
                FATO,
                0,
                13800,
            ),
            # ORD2: dois alimentadores; fato gerador com 3 partes
            (
                "ORD2",
                "ACA01C2",
                "2025-12-31 23:00:00",
                "2026-01-01 01:00:00",
                NP,
                1,
                1,
                900,
                "Interna;Não programada;Não classificada",
                0,
                220,
            ),
            (
                "ORD2",
                "ACP01C1",
                "2025-12-31 23:10:00",
                "2025-12-31 23:40:00",
                NP,
                5,
                2,
                500,
                "Interna;Não programada;Não classificada",
                0,
                220,
            ),
            # ORD3: tipo inesperado
            (
                "ORD3",
                "ACA01C1",
                "2025-05-01 08:00:00",
                "2025-05-01 09:00:00",
                "Emergencial",
                2,
                1,
                900,
                FATO,
                3,
                220,
            ),
        ],
    )
    _write(
        p26,
        "CREATE TABLE t (CodInterrupcao VARCHAR, CodAlimentador VARCHAR, "
        "DatInicioInterrupcao VARCHAR, DatFimInterrupcao VARCHAR, DscFatoGeradorTipo VARCHAR, "
        "QtdConsumidoresAfetados VARCHAR, CodConjUnidadeConsumidora VARCHAR, "
        "CodMunicipioIBGE VARCHAR, QtdConsumidoresAtivos VARCHAR, DscFatoGeradorOrigem VARCHAR, "
        "DscFatoGeradorCausa VARCHAR, DscFatoGeradorDetalhe VARCHAR, DscMotivoExpurgo VARCHAR, "
        "NumNivelTensao VARCHAR, DscTipoElementoInterrompido VARCHAR, "
        "DscLocalizacaoInterrupcao VARCHAR, CodOcorrencia VARCHAR, CodEvento VARCHAR)",
        [
            (
                "900_01",
                "ACA01C1",
                "2026-02-01 10:00:00",
                "2026-02-01 11:00:00",
                NP,
                "1",
                "C1",
                "2304400",
                "900",
                "Interna",
                "Meio Ambiente",
                "Vento",
                "Não houve Expurgo",
                "220",
                "Medidor",
                "Área Urbana",
                "NA",
                "",
            ),
            (
                "900_02",
                "ACA01C1",
                "2026-02-03 10:00:00",
                "2026-02-03 11:00:00",
                NP,
                "4",
                "C1",
                "2304400",
                "900",
                "Interna",
                "Meio Ambiente",
                "Vento",
                "Não houve Expurgo",
                "220",
                "Ramal",
                "Área Urbana",
                "12345678",
                "ISE 01 - 02_2026 - CE",
            ),
        ],
    )
    return p25, p26


def _build(tmp_path: Path, interim: tuple[Path, Path]) -> tuple[Path, Path, Path]:
    p25, p26 = interim
    trechos, fe, ev = tmp_path / "t.parquet", tmp_path / "fe.parquet", tmp_path / "ev.parquet"
    con = duckdb.connect()
    counts = build_trechos(con, [(SCHEMAS[2025], p25), (SCHEMAS[2026], p26)], trechos)
    assert counts.rows_in == {2025: 5, 2026: 2}
    assert counts.rows_out == 7
    build_feeder_events(con, trechos, fe)
    build_events(con, trechos, ev)
    return trechos, fe, ev


def test_trechos_ids_classes_and_parsed_fields(tmp_path: Path, interim: tuple[Path, Path]) -> None:
    trechos, _, _ = _build(tmp_path, interim)
    con = duckdb.connect()
    rows = con.execute(
        "SELECT trecho_id, evento_id, classe, causa_grupo, causa_detalhe, ocorrencia, evento_ise "
        f"FROM {parquet_relation(trechos)} ORDER BY trecho_id"
    ).fetchall()
    by_id = {r[0]: r for r in rows}
    assert set(by_id) == {
        "2025:ORD1#001",
        "2025:ORD1#002",
        "2025:ORD2#001",
        "2025:ORD2#002",
        "2025:ORD3#001",
        "2026:900_01",
        "2026:900_02",
    }
    assert by_id["2025:ORD1#001"][1] == "2025:ORD1"
    assert by_id["2026:900_02"][1] == "2026:900"
    assert by_id["2025:ORD3#001"][2] == "incerta"
    assert by_id["2025:ORD1#001"][2] == "nao_programada"
    # Fato gerador com 3 partes: detalhe ausente.
    assert by_id["2025:ORD2#001"][3:5] == ("Não classificada", None)
    # 'NA' e '' viram nulo; valor real é mantido.
    assert by_id["2026:900_01"][5:7] == (None, None)
    assert by_id["2026:900_02"][5:7] == ("12345678", "ISE 01 - 02_2026 - CE")


def test_trecho_ids_are_deterministic(tmp_path: Path, interim: tuple[Path, Path]) -> None:
    a, _, _ = _build(tmp_path / "a", interim)
    b, _, _ = _build(tmp_path / "b", interim)
    con = duckdb.connect()
    q = "SELECT trecho_id, afetados FROM {} ORDER BY trecho_id"
    assert (
        con.execute(q.format(parquet_relation(a))).fetchall()
        == con.execute(q.format(parquet_relation(b))).fetchall()
    )


def test_feeder_events_and_events(tmp_path: Path, interim: tuple[Path, Path]) -> None:
    _, fe, ev = _build(tmp_path, interim)
    con = duckdb.connect()
    fe_rows = {
        (r[0], r[1]): r[2:]
        for r in con.execute(
            "SELECT evento_id, alimentador, n_trechos, afetados_soma, afetados_max "
            f"FROM {parquet_relation(fe)}"
        ).fetchall()
    }
    assert fe_rows[("2025:ORD1", "ACA01C1")] == (2, 40, 30)
    assert ("2025:ORD2", "ACA01C2") in fe_rows and ("2025:ORD2", "ACP01C1") in fe_rows
    assert len(fe_rows) == 5  # ORD1, ORD2 x2, ORD3, 900

    ev_rows = {
        r[0]: r[1:]
        for r in con.execute(
            "SELECT evento_id, n_trechos, n_alimentadores, round(dispersao_inicio_h, 2), classe "
            f"FROM {parquet_relation(ev)}"
        ).fetchall()
    }
    assert ev_rows["2025:ORD2"][:2] == (2, 2)
    assert ev_rows["2026:900"][2] == 48.0
    assert ev_rows["2025:ORD3"][3] == "incerta"


def test_count_tables_denominators_and_window(tmp_path: Path, interim: tuple[Path, Path]) -> None:
    trechos, fe, ev = _build(tmp_path, interim)
    c = count_tables(trechos, fe, ev)
    assert c["trechos"]["total"] == {"2025": 5, "2026": 2}
    assert sum(c["trechos"]["por_classe"]["2025"].values()) == 5
    assert c["trechos"]["fim_no_ano_seguinte"]["2025"] == 1
    assert c["eventos"]["total"] == {"2025": 3, "2026": 1}
    assert c["eventos"]["dispersao_inicio_maior_24h"] == {"2025": 0, "2026": 1}
    assert c["eventos"]["individuais_afetados_soma_ate_1"] == {"2025": 0, "2026": 0}
    window = c["janela_comparavel"]["por_ano"]
    # ORD2 começa em dezembro: fora da janela jan–set.
    assert window["2025"]["eventos_nao_programados"] == 1
    assert window["2026"]["eventos_nao_programados"] == 1
    assert c["hora_inicio_nao_programados"]["2026"][10] == 1


def test_days_in_window() -> None:
    assert days_in_window(2025, (1, 9)) == 273
    assert days_in_window(2024, (1, 12)) == 366
