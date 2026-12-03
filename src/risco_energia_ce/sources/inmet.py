"""C2: inventário de estações do INMET e teste de acesso às rotas públicas.

Rotas usadas (verificadas por resposta HTTP em 2026-11-30; a documentação oficial, no
portal do INMET, não respondeu deste ambiente):
- catálogo de estações automáticas e convencionais (JSON público);
- rota de observações por estação e período (respondeu 204 sem conteúdo);
- portal de dados históricos anuais (conexão recusada).
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources.http import utc_now_iso

logger = logging.getLogger(__name__)

INMET_API_URL = "https://apitempo.inmet.gov.br"
INMET_PORTAL_HISTORICAL_URL = "https://portal.inmet.gov.br/dadoshistoricos"
STATION_CATALOGS = {"automaticas": "T", "convencionais": "M"}

# Outras fontes oficiais candidatas (C2). Só se testa o acesso; nada é baixado.
# A verificação de certificado TLS nunca é desligada: sem ela não há como garantir a
# origem dos dados.
OTHER_PROBES: tuple[tuple[str, str], ...] = (
    ("FUNCEME (site)", "https://www.funceme.br/"),
    (
        "Dados abertos do Ceará (API CKAN)",
        "https://dados.ce.gov.br/api/3/action/package_search?q=funceme",
    ),
)


@dataclass(frozen=True)
class Probe:
    """Resultado de uma tentativa de acesso, com o erro exato quando houver."""

    name: str
    url: str
    status_code: int | None
    bytes_received: int
    error: str | None
    checked_at: str


def probe(client: httpx.Client, name: str, url: str) -> Probe:
    checked_at = utc_now_iso()
    try:
        response = client.get(url)
        return Probe(name, url, response.status_code, len(response.content), None, checked_at)
    except httpx.HTTPError as exc:
        return Probe(name, url, None, 0, f"{type(exc).__name__}: {exc}", checked_at)


@dataclass(frozen=True)
class StationCatalog:
    kind: str
    url: str
    path: Path
    sha256: str
    accessed_at: str
    stations: list[dict[str, Any]]


def fetch_station_catalog(client: httpx.Client, kind: str, out_dir: Path) -> StationCatalog:
    """Baixa o catálogo de estações (`kind` = automaticas | convencionais) e grava o JSON."""
    url = f"{INMET_API_URL}/estacoes/{STATION_CATALOGS[kind]}"
    accessed_at = utc_now_iso()
    try:
        response = client.get(url)
        response.raise_for_status()
        stations = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SourceUnavailableError(
            f"Catálogo de estações INMET indisponível ({url}): {exc}"
        ) from exc
    if not isinstance(stations, list):
        raise SourceUnavailableError(f"Resposta inesperada do catálogo INMET em {url}.")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"estacoes_{kind}.json"
    path.write_bytes(response.content)
    digest = hashlib.sha256(response.content).hexdigest()
    logger.info("inmet.catalog kind=%s stations=%d sha256=%s", kind, len(stations), digest)
    return StationCatalog(kind, url, path, digest, accessed_at, stations)


def load_cached_catalog(
    kind: str, out_dir: Path, previous: dict[str, Any] | None
) -> StationCatalog:
    """Catálogo gravado numa execução anterior, para quando a API estiver fora do ar.

    O sha256 é recalculado e precisa bater com o registrado; a data de acesso é a original.
    """
    path = out_dir / f"estacoes_{kind}.json"
    records = {c["tipo"]: c for c in (previous or {}).get("catalogos", [])}
    if not path.exists() or kind not in records:
        raise SourceUnavailableError(
            f"API do INMET indisponível e sem catálogo '{kind}' em cache ({path})."
        )
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != records[kind]["sha256"]:
        raise SourceUnavailableError(
            f"Catálogo em cache {path} não confere com o sha256 registrado."
        )
    logger.warning(
        "inmet.catalog kind=%s source=cache accessed_at=%s", kind, records[kind]["acesso"]
    )
    return StationCatalog(
        kind=kind,
        url=records[kind]["url"] + " (cache local)",
        path=path,
        sha256=digest,
        accessed_at=records[kind]["acesso"],
        stations=json.loads(content),
    )


def parse_stations(catalog: StationCatalog) -> list[dict[str, Any]]:
    """Normaliza as estações: código, nome, UF, situação, coordenadas (graus decimais)."""
    rows = []
    for s in catalog.stations:
        try:
            lat, lon = float(s["VL_LATITUDE"]), float(s["VL_LONGITUDE"])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append(
            {
                "codigo": str(s.get("CD_ESTACAO")),
                "nome": str(s.get("DC_NOME")),
                "uf": str(s.get("SG_ESTADO")),
                "situacao": str(s.get("CD_SITUACAO")),
                "tipo": catalog.kind,
                "inicio_operacao": s.get("DT_INICIO_OPERACAO"),
                "fim_operacao": s.get("DT_FIM_OPERACAO"),
                "lat": lat,
                "lon": lon,
            }
        )
    return sorted(rows, key=lambda r: (r["tipo"], r["codigo"]))


def catalog_record(catalog: StationCatalog) -> dict[str, Any]:
    return {
        "tipo": catalog.kind,
        "url": catalog.url,
        "arquivo": catalog.path.name,
        "sha256": catalog.sha256,
        "acesso": catalog.accessed_at,
        "estacoes": len(catalog.stations),
    }


def dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"
