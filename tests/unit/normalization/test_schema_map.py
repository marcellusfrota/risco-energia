"""Fato gerador: separador ';' (a partir de 2023) e '-' (arquivos de 2018 a meados de 2023)."""

import duckdb

from risco_energia_ce.normalization.schema_map import schema_for


def parts(value: str, year: int = 2019) -> tuple[object, ...]:
    s = schema_for(year)
    sql = (
        f"SELECT {s.cause_origin_sql}, {s.cause_type_sql}, {s.cause_group_sql}, "
        f'{s.cause_detail_sql} FROM (SELECT ? AS "DscFatoGeradorInterrupcao")'
    )
    row = duckdb.connect().execute(sql, [value]).fetchone()
    assert row is not None
    return tuple(row)


EXPECTED = ("Interna", "Não programada", "Meio ambiente", "Descarga Atmosférica")


def test_semicolon_and_hyphen_separators_give_the_same_parts() -> None:
    assert parts("Interna;Não programada;Meio ambiente;Descarga Atmosférica") == EXPECTED
    assert parts("Interna-Não programada-Meio ambiente-Descarga Atmosférica") == EXPECTED
    assert parts("Interna;Não programada;Meio ambiente;Descarga Atmosférica", 2025) == EXPECTED


def test_hyphen_inside_the_detail_is_kept() -> None:
    assert parts("Interna-Não programada-Terceiros-Curto-circuito na rede")[3] == (
        "Curto-circuito na rede"
    )


def test_three_parts_without_detail() -> None:
    assert parts("Interna-Não programada-Não classificada") == (
        "Interna",
        "Não programada",
        "Não classificada",
        None,
    )
