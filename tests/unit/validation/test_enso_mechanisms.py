"""Contexto ENSO por mecanismo: classificação das causas, grade completa, vento e diferenças."""

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from risco_energia_ce.validation.enso_mechanisms import (
    MECHANISMS,
    add_difference,
    el_nino_episodes,
    outages_by_mechanism,
    wind_by_month,
)


def test_outages_by_mechanism_classifies_causes_and_fills_zeros(tmp_path: Path) -> None:
    path = tmp_path / "trechos.parquet"
    pd.DataFrame(
        {
            "inicio": pd.to_datetime(
                [
                    "2020-03-01 10:00",  # raios
                    "2020-03-02 10:00",  # vento
                    "2020-03-03 10:00",  # árvore (com acento)
                    "2020-03-04 10:00",  # equipamento (grupo com maiúscula)
                    "2020-03-05 10:00",  # terceiros
                    "2020-03-06 10:00",  # não classificada → outras
                    "2018-03-01 10:00",  # antes de 2019: fora
                ]
            ),
            "afetados": [100, 100, 100, 100, 100, 100, 100],
            "duracao_min": [60, 60, 60, 60, 60, 60, 60],
            "classe": ["nao_programada"] * 7,
            "causa_grupo": [
                "Meio ambiente",
                "Meio Ambiente",
                "Meio ambiente",
                "Próprias do Sistema",
                "Terceiros",
                "Não classificada",
                "Meio ambiente",
            ],
            "causa_detalhe": [
                "Descarga Atmosférica",
                "Vento",
                "Árvore ou Vegetação",
                "Falha de material ou equipamento",
                "Acidente",
                None,
                "Vento",
            ],
        }
    ).to_parquet(path)
    out = outages_by_mechanism(duckdb.connect(), [path], uc_total=100.0)
    assert len(out) == len(MECHANISMS)  # só março de 2020, todos os mecanismos
    hours = dict(zip(out["mecanismo"], out["horas_por_uc"], strict=True))
    assert hours == {
        "raios": 1.0,
        "vento e árvores": 2.0,
        "queimadas": 0.0,
        "animais": 0.0,
        "equipamento e sobrecarga": 1.0,
        "terceiros": 1.0,
        "outras": 1.0,
    }


def test_add_difference_by_mechanism_and_month() -> None:
    df = pd.DataFrame(
        {
            "ano": [2019, 2020, 2026, 2019, 2026],
            "mes": [3, 3, 3, 3, 3],
            "mecanismo": ["raios", "raios", "raios", "vento", "vento"],
            "h": [1.0, 3.0, 5.0, 2.0, 1.0],
        }
    )
    out = add_difference(df, "h", "dif", (2019, 2025), ["mecanismo", "mes"])
    assert out["dif"].tolist() == pytest.approx([-1.0, 1.0, 3.0, 0.0, -1.0])


def test_wind_by_month_keeps_complete_stations(tmp_path: Path) -> None:
    rows = []
    day = date(2021, 2, 1)
    while day.month == 2:
        rows.append({"estacao_id": 1, "data": day, "vento_max": 10.0})
        rows.append({"estacao_id": 2, "data": day, "vento_max": 30.0 if day.day <= 10 else None})
        day += timedelta(days=1)
    path = tmp_path / "vento.parquet"
    pd.DataFrame(rows).to_parquet(path)
    out = wind_by_month(duckdb.connect(), path)
    assert out.to_dict(orient="records") == [
        {"ano": 2021, "mes": 2, "vento_max": 10.0, "estacoes": 1}
    ]


def test_el_nino_episodes_group_consecutive_months_across_years() -> None:
    phase = pd.DataFrame(
        {
            "ano": [2023, 2023, 2024, 2024, 2026],
            "mes": [11, 12, 1, 3, 7],
            "fase": ["El Niño", "El Niño", "El Niño", "El Niño", "El Niño"],
        }
    )
    out = el_nino_episodes(phase)
    assert out["episodio"].tolist() == [
        "2023-11 a 2024-01",
        "2023-11 a 2024-01",
        "2023-11 a 2024-01",
        "2024-03 a 2024-03",
        "2026-07 a 2026-07",
    ]
