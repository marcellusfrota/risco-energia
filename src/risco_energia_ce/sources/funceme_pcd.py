"""Vento diário das estações automáticas (PCD) da FUNCEME (D-016).

Rotas lidas do script de https://pcd.funceme.br (2026-12-01):
- `rest/pcd/estacao_pcd?limit=no`: catálogo de estações (todas as instituições do país);
- `rest/pcd/estacao_pcd/{id}?with=sensor`: sensores de uma estação;
- `rpc/v1/dado-sensor-diario?estacao=…&sensor=…&data_inicio=AAAA-MM-DD HH:MM:SS&data_fim=…`:
  série diária por sensor. A API recusa períodos de mais de 6 meses (responde 200 com
  `{"total": 0, "list": [], "msg": "Período máximo permitido são de 6 meses"}`), então os
  pedidos são por semestre, e uma resposta só vale se trouxer o objeto `data`.

Cada resposta bruta é gravada com um registro JSONL (url, acesso, status, validade, sha256).
A coleta é retomável: pula o que já foi gravado como válido.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources.http import utc_now_iso
from risco_energia_ce.sources.tls import TLS_HINT

logger = logging.getLogger(__name__)

PCD_API_URL = "https://api1.funceme.br/"
# Velocidade do vento (média, máxima, rajada; 2 m e 10 m). Direção e desvio ficam de fora.
SPEED_SENSORS = frozenset({"18", "20", "30", "31", "50", "62"})
# Temperatura do ar a 2 m: média (2) e máxima (3) diárias (D-029, caminho do calor).
TEMPERATURE_SENSORS = frozenset({"2", "3"})
HALVES = (("01-01", "06-30"), ("07-01", "12-31"))


@dataclass(frozen=True)
class WindTask:
    station: str
    sensors: str
    year: int
    half: int

    @property
    def filename(self) -> str:
        return f"{self.station}_{self.year}_s{self.half}.json"

    def url(self) -> str:
        start, end = HALVES[self.half - 1]
        return (
            f"{PCD_API_URL}rpc/v1/dado-sensor-diario?estacao={self.station}&sensor={self.sensors}"
            f"&data_inicio={self.year}-{start} 00:00:00&data_fim={self.year}-{end} 23:59:59"
        )


def fetch_catalog(client: httpx.Client, path: Path) -> list[dict[str, Any]]:
    """Catálogo de estações (país inteiro), gravado em `path` com um registro ao lado."""
    url = f"{PCD_API_URL}rest/pcd/estacao_pcd?limit=no"
    accessed = utc_now_iso()
    try:
        response = client.get(url)
        response.raise_for_status()
        items = response.json()["data"]["list"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise SourceUnavailableError(
            f"Catálogo de PCDs indisponível ({url}): {exc}. {TLS_HINT}"
        ) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    record = {
        "url": url,
        "acesso": accessed,
        "estacoes": len(items),
        "sha256": hashlib.sha256(response.content).hexdigest(),
    }
    path.with_name(path.name + ".registro.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return list(items)


def ce_automatic_stations(items: list[dict[str, Any]], since_year: int) -> list[str]:
    """Estações automáticas (modelo 1) em municípios do CE, atualizadas desde `since_year`."""
    return sorted(
        (
            str(e["id"])
            for e in items
            if str(e.get("municipio") or "").startswith("23")
            and e.get("modelo") == 1
            and str(e.get("dt_ult_atual") or "") >= str(since_year)
        ),
        key=int,
    )


def fetch_station_sensors(client: httpx.Client, station: str) -> list[str]:
    url = f"{PCD_API_URL}rest/pcd/estacao_pcd/{station}?with=sensor"
    try:
        response = client.get(url)
        response.raise_for_status()
        data = response.json().get("data") or {}
    except (httpx.HTTPError, ValueError) as exc:
        raise SourceUnavailableError(f"Sensores da estação {station} indisponíveis: {exc}") from exc
    return sorted({str(s["id"]) for s in (data.get("sensor") or [])}, key=int)


def is_valid_payload(body: object) -> bool:
    """Resposta útil: tem o objeto `data` (a recusa por período longo não tem)."""
    return isinstance(body, dict) and isinstance(body.get("data"), dict)


def valid_files(registry: Path) -> set[str]:
    if not registry.exists():
        return set()
    done = set()
    for line in registry.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec.get("valido"):
            done.add(rec["arquivo"])
    return done


def plan_tasks(
    sensors_by_station: dict[str, list[str]],
    years: Iterable[int],
    done: set[str],
    wanted: frozenset[str] = SPEED_SENSORS,
) -> list[WindTask]:
    """Um pedido por estação e semestre, com os sensores de `wanted` que a estação tem."""
    tasks = []
    for station in sorted(sensors_by_station, key=int):
        speed = sorted(set(sensors_by_station[station]) & wanted, key=int)
        if not speed:
            continue
        for year in years:
            for half in (1, 2):
                task = WindTask(station, ",".join(speed), year, half)
                if task.filename not in done:
                    tasks.append(task)
    return tasks


def fetch_task(client: httpx.Client, task: WindTask, out_dir: Path) -> dict[str, Any]:
    url = task.url()
    accessed = utc_now_iso()
    try:
        response = client.get(url)
        status, content = response.status_code, response.content
        body: object = response.json() if status == 200 else {}
    except (httpx.HTTPError, ValueError) as exc:
        status, content, body = None, f"{exc}. {TLS_HINT}".encode(), {}
    valid = is_valid_payload(body)
    (out_dir / task.filename).write_bytes(content)
    data = body.get("data") if isinstance(body, dict) else None
    return {
        "arquivo": task.filename,
        "url": url,
        "acesso": accessed,
        "status": status,
        "valido": valid,
        "total": data.get("total") if isinstance(data, dict) else None,
        "msg": None if valid else str(body)[:120],
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def run_tasks(
    client: httpx.Client,
    tasks: list[WindTask],
    out_dir: Path,
    registry: Path,
    workers: int = 4,
    pause_s: float = 0.1,
) -> int:
    """Executa os pedidos com poucas conexões simultâneas e pausa entre eles."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()

    def one(task: WindTask) -> bool:
        rec = fetch_task(client, task, out_dir)
        with lock, registry.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        time.sleep(pause_s)
        return bool(rec["valido"])

    with ThreadPoolExecutor(workers) as pool:
        ok = sum(pool.map(one, tasks))
    logger.info("pcd.collect tasks=%d valid=%d", len(tasks), ok)
    return ok
