"""Completude, meses, curva de disponibilidade e checagem da convenção de horário."""

from datetime import date, timedelta

import pandas as pd

from risco_energia_ce.ingestion.funceme_rain import STATUS_MISSING_999, STATUS_OK
from risco_energia_ce.validation.rain_coverage import (
    CONVENTION_WINDOW_END,
    check_reading_convention,
    completeness,
    monthly_reporting,
    network_ids,
    reporting_curve,
)


def daily_frame(rows: list[tuple[int, date, float | None, str]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["posto_id", "data", "mm", "status"])
    df["data"] = df["data"].astype("date32[pyarrow]")
    return df


def days(start: date, n: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(n)]


DAILY = daily_frame(
    [(1, d, 0.0, STATUS_OK) for d in days(date(2025, 1, 1), 10)]
    + [(2, d, 0.0, STATUS_OK) for d in days(date(2025, 1, 1), 4)]
    + [(2, date(2025, 1, 5), None, STATUS_MISSING_999)]
    + [(3, date(2024, 12, 31), 1.0, STATUS_OK)]
)


def test_completeness_uses_calendar_days_as_denominator() -> None:
    c = completeness(DAILY, date(2025, 1, 1), date(2025, 1, 11)).set_index("posto_id")
    assert c.loc[1, "completude"] == 1.0
    assert c.loc[2, "dias_validos"] == 4 and c.loc[2, "completude"] == 0.4
    assert c.loc[3, "dias_validos"] == 0  # só tem dado fora do período


def test_monthly_reporting_counts_only_active_postos() -> None:
    rows = monthly_reporting(DAILY, date(2024, 12, 1), date(2025, 2, 1))
    assert rows == [
        {"mes": "2024-12", "postos_com_dado": 1, "dias_validos": 1, "posto_dias": 1},
        {"mes": "2025-01", "postos_com_dado": 2, "dias_validos": 14, "posto_dias": 15},
    ]


def test_reporting_curve_and_network() -> None:
    stations = pd.DataFrame({"posto_id": [1, 2, 3], "coordenada_valida": [True, True, False]})
    compl = completeness(DAILY, date(2025, 1, 1), date(2025, 1, 11))
    net = network_ids(stations, compl, 0.4)
    assert net.tolist() == [1, 2]
    curve = reporting_curve(DAILY, net, date(2025, 1, 5), days=2)
    assert [(r["data"], r["postos_com_valor"], r["rede"]) for r in curve] == [
        ("2025-01-05", 1, 2),  # posto 2 tem 999 nesse dia
        ("2025-01-04", 2, 2),
    ]


def test_reading_convention_matches_end_of_window() -> None:
    stations = pd.DataFrame(
        {"posto_id": [7], "municipio": ["Caririaçu"], "posto": ["VILA FEITOSA"]}
    )
    end = CONVENTION_WINDOW_END
    daily = daily_frame(
        [
            (7, end - timedelta(days=1), 1.5, STATUS_OK),
            (7, end, 73.0, STATUS_OK),
            (7, end + timedelta(days=1), 0.0, STATUS_OK),
        ]
    )
    r = check_reading_convention(daily, stations)
    first = r["registros"][0]
    assert first["posto_id"] == 7 and first["dia_que_confere"] == end.isoformat()
    assert r["conferem_no_dia_do_fim_da_janela"] == 1
    assert r["registros"][1]["posto_id"] is None  # Ingazeira não está nesta fixture
