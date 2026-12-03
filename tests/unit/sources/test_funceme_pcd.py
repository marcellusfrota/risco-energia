"""PCDs da FUNCEME: planejamento por semestre, validação do conteúdo e retomada."""

import json
from pathlib import Path

import httpx

from risco_energia_ce.sources import funceme_pcd
from risco_energia_ce.sources.http import make_client

REFUSAL = {"total": 0, "list": [], "msg": "Período máximo permitido são de 6 meses"}
OK = {
    "data": {
        "total": 1,
        "list": [{"name": 30, "series": [{"name": "2025-01-01 00:00:00", "value": "9.1"}]}],
    }
}


def test_plan_tasks_uses_speed_sensors_halves_and_skips_done() -> None:
    sensors = {"12": ["9", "30", "31", "51"], "7": ["9"], "3": ["18", "20"]}
    done = {"12_2025_s1.json"}
    tasks = funceme_pcd.plan_tasks(sensors, [2025], done)
    assert [t.filename for t in tasks] == ["3_2025_s1.json", "3_2025_s2.json", "12_2025_s2.json"]
    assert tasks[2].sensors == "30,31"  # direção (51) e temperatura (9) ficam de fora
    assert "data_inicio=2025-07-01 00:00:00&data_fim=2025-12-31 23:59:59" in tasks[2].url()


def test_plan_tasks_for_temperature_sensors() -> None:
    sensors = {"12": ["2", "3", "4", "9", "30"], "7": ["9"]}
    tasks = funceme_pcd.plan_tasks(sensors, [2025], set(), wanted=funceme_pcd.TEMPERATURE_SENSORS)
    assert [t.filename for t in tasks] == ["12_2025_s1.json", "12_2025_s2.json"]
    assert tasks[0].sensors == "2,3"  # mínima (4) e interna (9) ficam de fora


def test_ce_automatic_stations() -> None:
    items = [
        {"id": 12, "municipio": "2304400", "modelo": 1, "dt_ult_atual": "2026-11-25"},
        {"id": 5, "municipio": "2304400", "modelo": 2, "dt_ult_atual": "2026-11-25"},  # pluviômetro
        {"id": 9, "municipio": "2208205", "modelo": 1, "dt_ult_atual": "2026-11-25"},  # PI
        {"id": 3, "municipio": "2300101", "modelo": 1, "dt_ult_atual": "2016-01-01"},  # parada
    ]
    assert funceme_pcd.ce_automatic_stations(items, 2018) == ["12"]


def test_run_tasks_records_validity_not_just_status(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = OK if "estacao=12" in str(request.url) else REFUSAL
        return httpx.Response(200, json=body)

    tasks = funceme_pcd.plan_tasks({"12": ["30"], "4": ["30"]}, [2025], set())
    registry = tmp_path / "registro.jsonl"
    with make_client(httpx.MockTransport(handler)) as client:
        ok = funceme_pcd.run_tasks(
            client, tasks, tmp_path / "diario", registry, workers=2, pause_s=0
        )
    assert ok == 2  # só a estação 12 tem resposta válida (2 semestres)
    recs = [json.loads(line) for line in registry.read_text(encoding="utf-8").splitlines()]
    refused = [r for r in recs if not r["valido"]]
    assert len(refused) == 2 and all(r["status"] == 200 for r in refused)
    assert funceme_pcd.valid_files(registry) == {"12_2025_s1.json", "12_2025_s2.json"}
    assert (
        funceme_pcd.plan_tasks(
            {"12": ["30"], "4": ["30"]}, [2025], funceme_pcd.valid_files(registry)
        )[0].station
        == "4"
    )
