"""Temperatura das PCDs: sensores 2 e 3, faixa plausível, repetidos e contagens que fecham."""

import json
from pathlib import Path

import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.ingestion.funceme_temperature import parse_temperature


def write_response(raw_dir: Path, name: str, series: dict[str, list[tuple[str, object]]]) -> None:
    body = {
        "data": {
            "total": 2,
            "list": [
                {
                    "name": sensor,
                    "series": [{"name": f"{d} 00:00:00.000000", "value": v} for d, v in points],
                }
                for sensor, points in series.items()
            ],
        }
    }
    (raw_dir / name).write_text(json.dumps(body), encoding="utf-8")


def test_parse_temperature_keeps_mean_and_max_and_counts(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_response(
        raw,
        "12_2025_s1.json",
        {
            "2": [("2025-01-01", "27.5"), ("2025-01-02", "x"), ("2025-01-02", "28.0")],
            "3": [("2025-01-01", "33.1"), ("2025-01-02", "99.0")],  # 99 °C: erro de sensor
            "9": [("2025-01-01", "40.0")],  # temperatura interna: ignorada
        },
    )
    registry = tmp_path / "registro.jsonl"
    registry.write_text(json.dumps({"arquivo": "12_2025_s1.json", "valido": True}) + "\n")
    daily, counts = parse_temperature(raw, registry)
    rows = daily.to_dict(orient="records")
    assert rows[0]["temp_media"] == 27.5 and rows[0]["temp_max"] == 33.1
    assert rows[1]["temp_media"] == 28.0 and rows[1]["temp_max"] != rows[1]["temp_max"]  # NaN
    assert (counts.valores_lidos, counts.descartados_nao_numericos) == (5, 1)
    assert (counts.descartados_fora_da_faixa, counts.mantidos) == (1, 3)
    assert counts.estacoes_com_valor == 1 and counts.estacao_dias == 2


def test_parse_temperature_requires_valid_responses(tmp_path: Path) -> None:
    with pytest.raises(DataSchemaError):
        parse_temperature(tmp_path, tmp_path / "sem_registro.jsonl")
