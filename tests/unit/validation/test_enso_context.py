"""Contexto ENSO: fase da quadra, chuva estadual com completude, horas por consumidor."""

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from risco_energia_ce.validation.enso_context import (
    add_anomaly,
    enso_phase,
    outages_by_period,
    rain_by_period,
    relevant_share,
    season_roni,
)


def test_enso_phase_uses_cpc_thresholds() -> None:
    assert enso_phase(0.6) == "El Niño" and enso_phase(0.5) == "neutro"
    assert enso_phase(-0.6) == "La Niña" and enso_phase(-0.5) == "neutro"


def test_season_roni_averages_feb_to_may_and_drops_incomplete_years() -> None:
    roni = pd.DataFrame(
        [
            {"ano": 2024, "mes": m, "roni": v}
            for m, v in zip(range(1, 7), [1.1, 0.8, 0.4, 0.0, -0.2, -0.4], strict=True)
        ]
        + [{"ano": 2026, "mes": m, "roni": 1.0} for m in (2, 3)]  # quadra incompleta
    )
    out = season_roni(roni)
    assert out.to_dict(orient="records") == [{"ano": 2024, "roni_quadra": 0.25, "fase": "neutro"}]


def daily_rain(path: Path) -> None:
    """Posto 1 completo (2 mm/dia na quadra); posto 2 com metade dos dias ausentes."""
    rows = []
    day = date(2025, 1, 1)
    while day.year == 2025:
        rows.append({"posto_id": 1, "data": day, "mm": 2.0, "status": "ok"})
        ok = day.day % 2 == 0
        rows.append(
            {
                "posto_id": 2,
                "data": day,
                "mm": 10.0 if ok else None,
                "status": "ok" if ok else "ausente_999",
            }
        )
        day += timedelta(days=1)
    pd.DataFrame(rows).to_parquet(path)


def test_rain_by_period_keeps_complete_stations_and_scales_to_days(tmp_path: Path) -> None:
    path = tmp_path / "chuva.parquet"
    daily_rain(path)
    con = duckdb.connect()
    quadra = rain_by_period(con, path, "quadra")
    # Só o posto 1 passa nos 90%: 2 mm × 120 dias de fevereiro a maio de 2025.
    assert quadra.to_dict(orient="records") == [{"ano": 2025, "chuva_mm": 240.0, "postos": 1}]
    monthly = rain_by_period(con, path, "mes")
    assert len(monthly) == 12 and monthly.loc[monthly["mes"] == 2, "chuva_mm"].item() == 56.0


def test_add_anomaly_by_month() -> None:
    df = pd.DataFrame({"ano": [2020, 2021, 2022], "mes": [3, 3, 3], "v": [10.0, 30.0, 40.0]})
    out = add_anomaly(df, "v", "anom", (2020, 2021), "mes")
    assert out["anom"].tolist() == pytest.approx([-0.5, 0.5, 1.0])


def test_outages_by_period_hours_per_customer_and_nature_share(tmp_path: Path) -> None:
    path = tmp_path / "trechos.parquet"
    pd.DataFrame(
        {
            "inicio": pd.to_datetime(
                ["2025-03-01 10:00", "2025-03-02 10:00", "2025-08-01 10:00", "2025-03-03 10:00"]
            ),
            "afetados": [100, 50, 999, 10],
            "duracao_min": [60, 120, 60, 600],
            "classe": ["nao_programada", "nao_programada", "nao_programada", "programada"],
            "causa_grupo": ["Meio Ambiente", "Terceiros", "Meio ambiente", "Meio ambiente"],
        }
    ).to_parquet(path)
    out = outages_by_period(duckdb.connect(), [path], uc_total=1000.0, by="quadra")
    # Quadra de 2025: 100 UC × 1 h + 50 UC × 2 h = 200 UC-horas; agosto e programada fora.
    assert out["uc_horas"].item() == pytest.approx(200.0)
    assert out["horas_por_uc"].item() == pytest.approx(0.2)
    assert out["frac_meio_ambiente"].item() == pytest.approx(0.5)
    assert out["frac_nao_classificada"].item() == pytest.approx(0.0)


def test_relevant_share_by_year() -> None:
    panel = pd.DataFrame(
        {
            "dia": pd.to_datetime(["2025-02-01", "2025-02-02", "2025-07-01", "2026-03-01"]),
            "mes_do_ano": [2, 2, 7, 3],
            "y_k100": [1, 0, 1, 1],
        }
    )
    assert relevant_share(panel).to_dict(orient="records") == [
        {"ano": 2025, "frac_dias_relevantes": 0.5},
        {"ano": 2026, "frac_dias_relevantes": 1.0},
    ]
