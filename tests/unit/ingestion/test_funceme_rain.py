"""Leitura de postos.zip: códigos 888/999, datas inexistentes, Total e contagens que fecham."""

import zipfile
from datetime import date
from pathlib import Path

import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.ingestion.funceme_rain import (
    STATUS_MISSING_888,
    STATUS_MISSING_999,
    STATUS_NON_NUMERIC,
    STATUS_OK,
    STATUS_OUT_OF_RANGE,
    parse_rain_zip,
)

HEADER = "Municipios;Postos;Latitude;Longitude;Anos;Meses;Total;" + ";".join(
    f"Dia{i}" for i in range(1, 32)
)


def month_line(
    meta: str,
    year: int,
    month: int,
    total: str,
    days: dict[int, str],
    fill: str,
    nonexistent_from: int | None = None,
    nonexistent_value: str = "888.0",
) -> str:
    cells = []
    for d in range(1, 32):
        if nonexistent_from is not None and d >= nonexistent_from:
            cells.append(days.get(d, nonexistent_value))
        else:
            cells.append(days.get(d, fill))
    return f"{meta};{year};{month};{total};" + ";".join(cells)


FORTALEZA = "Fortaleza;CENTRO;-3.7;-38.5"
POSTO_1 = "\n".join(
    [
        HEADER,
        # fev/2025: 28 dias; um 999; dias 29–31 inexistentes com 888.
        month_line(FORTALEZA, 2025, 2, "10.0", {1: "10.0", 2: "999.0"}, "0.0", 29),
        # abr/2025: Total coerente (5,0 + 2,5); dia 31 inexistente.
        month_line(FORTALEZA, 2025, 4, "7.5", {1: "5.0", 2: "2.5"}, "0.0", 31),
        # jun/2025: Total incoerente; dia 31 inexistente com 0.0 em vez de 888.
        month_line(FORTALEZA, 2025, 6, "2.0", {1: "1.0", 31: "0.0"}, "0.0", 31),
        # jul/2025: 888 em data válida, vazio e negativo.
        month_line(FORTALEZA, 2025, 7, "0.0", {5: "888.0", 6: "", 7: "-1.0"}, "0.0"),
    ]
)
POSTO_2 = "\n".join([HEADER, month_line("Sobral;SEM COORD;0;0", 2025, 1, "0.0", {}, "0.0")])


def make_zip(tmp_path: Path, members: dict[str, str]) -> Path:
    path = tmp_path / "postos.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in members.items():
            zf.writestr(name, text.encode("utf-8"))
    return path


def test_parse_counts_and_statuses(tmp_path: Path) -> None:
    path = make_zip(tmp_path, {"2.txt": POSTO_2, "1.txt": POSTO_1, "3.txt": HEADER + "\n"})
    t = parse_rain_zip(path)
    c = t.counts
    assert (c.arquivos, c.arquivos_vazios, c.linhas_mes, c.celulas_dia) == (3, 1, 5, 155)
    assert c.descartadas_data_inexistente == 5  # 3 em fev, 1 em abr, 1 em jun
    assert c.inexistentes_sem_codigo_888 == 1
    assert (c.mantidas_ausentes_999, c.mantidas_ausentes_888) == (1, 1)
    assert (c.mantidas_ausentes_nao_numericas, c.mantidas_ausentes_fora_da_faixa) == (1, 1)
    assert c.mantidas_validas == 27 + 30 + 30 + 28 + 31
    assert (c.meses_sem_ausencia, c.meses_total_inconsistente) == (3, 1)  # jun incoerente
    assert (c.postos, c.postos_coordenada_invalida) == (2, 1)

    d = t.daily
    assert len(d) == c.celulas_dia - c.descartadas_data_inexistente
    assert d["posto_id"].is_monotonic_increasing
    status = {(r.posto_id, r.data): r.status for r in d.itertuples()}
    assert status[(1, date(2025, 2, 2))] == STATUS_MISSING_999
    assert status[(1, date(2025, 7, 5))] == STATUS_MISSING_888
    assert status[(1, date(2025, 7, 6))] == STATUS_NON_NUMERIC
    assert status[(1, date(2025, 7, 7))] == STATUS_OUT_OF_RANGE
    assert status[(1, date(2025, 2, 1))] == STATUS_OK
    assert (1, date(2025, 4, 30)) in status and len([k for k in status if k[1].month == 2]) == 28
    assert d.loc[d["status"] != STATUS_OK, "mm"].isna().all()

    st = t.stations.set_index("posto_id")
    assert bool(st.loc[1, "coordenada_valida"]) and st.loc[1, "lat"] == -3.7
    assert not bool(st.loc[2, "coordenada_valida"]) and st["lat"].isna().sum() == 1


def test_duplicate_month_raises(tmp_path: Path) -> None:
    line = month_line(FORTALEZA, 2025, 1, "0.0", {}, "0.0")
    path = make_zip(tmp_path, {"1.txt": "\n".join([HEADER, line, line])})
    with pytest.raises(DataSchemaError, match="repetidas"):
        parse_rain_zip(path)


def test_unexpected_member_and_missing_column_raise(tmp_path: Path) -> None:
    with pytest.raises(DataSchemaError, match="inesperado"):
        parse_rain_zip(make_zip(tmp_path, {"leia-me.txt": HEADER}))
    bad = HEADER.replace("Total;", "") + "\n"
    with pytest.raises(DataSchemaError, match="Total"):
        parse_rain_zip(make_zip(tmp_path, {"1.txt": bad}))
