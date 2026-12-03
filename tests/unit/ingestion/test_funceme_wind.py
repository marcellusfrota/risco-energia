"""Vento diário: prioridade de sensores, descartes contados e percentil na própria estação."""

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from risco_energia_ce.ingestion.funceme_wind import parse_wind, station_percentiles, wind_stations


def series(sensor: int, values: dict[str, object]) -> dict[str, object]:
    return {
        "name": sensor,
        "series": [{"name": f"{d} 00:00:00.000000", "value": v} for d, v in values.items()],
    }


def write(raw: Path, name: str, body: dict[str, object]) -> dict[str, object]:
    raw.mkdir(parents=True, exist_ok=True)
    (raw / name).write_text(json.dumps(body), encoding="utf-8")
    return {"arquivo": name, "valido": "data" in body}


def test_parse_wind_priority_and_counts(tmp_path: Path) -> None:
    raw = tmp_path / "diario"
    recs = [
        # Estação 12: máxima a 10 m (30) e máxima a 2 m (62); 30 tem prioridade.
        write(
            raw,
            "12_2025_s1.json",
            {
                "data": {
                    "total": 2,
                    "list": [
                        series(30, {"2025-01-01": "10.0", "2025-01-02": "abc"}),
                        series(62, {"2025-01-01": "7.0", "2025-01-02": "6.0"}),
                        series(31, {"2025-01-01": "4.0"}),
                    ],
                }
            },
        ),
        # Estação 3: só rajada a 2 m; um valor absurdo e um repetido noutro arquivo.
        write(
            raw,
            "3_2025_s1.json",
            {
                "data": {
                    "total": 2,
                    "list": [
                        series(20, {"2025-01-01": "8.0", "2025-01-02": "99.0"}),
                    ],
                }
            },
        ),
        write(
            raw,
            "3_2025_s2.json",
            {"data": {"total": 1, "list": [series(20, {"2025-01-01": "8.0"})]}},
        ),
        write(raw, "4_2025_s1.json", {"data": {"total": 0, "list": []}}),
        write(raw, "9_2025_s1.json", {"total": 0, "list": [], "msg": "Período máximo"}),  # inválido
    ]
    registry = tmp_path / "registro.jsonl"
    registry.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")

    daily, c = parse_wind(raw, registry)
    assert (c.arquivos_validos, c.arquivos_sem_valores) == (4, 1)
    assert c.valores_lidos == 8
    assert (c.descartados_nao_numericos, c.descartados_fora_da_faixa, c.descartados_repetidos) == (
        1,
        1,
        1,
    )
    d = daily.set_index(["estacao_id", "data"])
    assert d.loc[(12, date(2025, 1, 1)), "vento_max"] == 10.0  # 30 antes de 62
    assert d.loc[(12, date(2025, 1, 1)), "altura_max_m"] == 10
    assert d.loc[(12, date(2025, 1, 2)), "vento_max"] == 6.0  # 30 inválido: cai para 62
    assert d.loc[(12, date(2025, 1, 2)), "sensor_max"] == "62"
    assert d.loc[(3, date(2025, 1, 1)), "altura_max_m"] == 2
    assert (3, date(2025, 1, 2)) not in d.index  # 99 m/s descartado


def test_station_percentiles_use_only_reference_period() -> None:
    days = pd.date_range("2025-01-01", periods=300, freq="D").date
    daily = pd.DataFrame({"estacao_id": 1, "data": days, "vento_max": np.arange(300, dtype=float)})
    daily.loc[len(daily)] = {"estacao_id": 2, "data": date(2025, 1, 1), "vento_max": 5.0}
    pct = station_percentiles(daily, "2025-07-20", min_days=180).set_index(["estacao_id", "data"])
    ref_days = (pd.Timestamp("2025-07-20") - pd.Timestamp("2025-01-01")).days  # 200
    assert pct.loc[(1, days[99]), "vento_pct"] == pytest.approx(100 / ref_days)
    assert pct.loc[(1, days[299]), "vento_pct"] == 1.0  # acima de toda a referência
    assert np.isnan(pct.loc[(2, date(2025, 1, 1)), "vento_pct"])  # referência curta demais


def test_wind_stations_reads_geojson(tmp_path: Path) -> None:
    cat = tmp_path / "estacoes.json"
    cat.write_text(
        json.dumps(
            {
                "data": {
                    "list": [
                        {
                            "id": 12,
                            "nome": "Fortaleza",
                            "municipio": "2304400",
                            "instituicao": 1,
                            "geom": {"type": "Point", "coordinates": [-38.55, -3.79, 0]},
                        },
                        {"id": 99, "nome": "Outra", "municipio": "2300101", "geom": None},
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    st = wind_stations(cat, {12})
    assert (st.loc[0, "lat"], st.loc[0, "lon"]) == (-3.79, -38.55) and len(st) == 1
