"""INMET: catálogo de estações e sondagem de rotas, com HTTP mockado."""

from pathlib import Path

import httpx
import pytest

from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources import inmet
from risco_energia_ce.sources.http import make_client

STATIONS = [
    {
        "CD_ESTACAO": "A2",
        "DC_NOME": "B",
        "SG_ESTADO": "CE",
        "CD_SITUACAO": "Pane",
        "VL_LATITUDE": "-4.0",
        "VL_LONGITUDE": "-39.0",
        "DT_INICIO_OPERACAO": "2007",
    },
    {
        "CD_ESTACAO": "A1",
        "DC_NOME": "A",
        "SG_ESTADO": "CE",
        "CD_SITUACAO": "Operante",
        "VL_LATITUDE": "-5.0",
        "VL_LONGITUDE": "-40.0",
    },
    {
        "CD_ESTACAO": "X9",
        "DC_NOME": "SEM COORD",
        "SG_ESTADO": "PI",
        "CD_SITUACAO": "Operante",
        "VL_LATITUDE": None,
        "VL_LONGITUDE": None,
    },
]


def test_fetch_and_parse_station_catalog(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/estacoes/T"
        return httpx.Response(200, json=STATIONS)

    with make_client(httpx.MockTransport(handler)) as client:
        cat = inmet.fetch_station_catalog(client, "automaticas", tmp_path)
    assert cat.path.exists() and len(cat.sha256) == 64
    rows = inmet.parse_stations(cat)
    assert [r["codigo"] for r in rows] == ["A1", "A2"]  # sem coordenada fica de fora
    assert rows[0]["lat"] == -5.0 and rows[0]["tipo"] == "automaticas"
    assert inmet.catalog_record(cat)["estacoes"] == 3


def test_fetch_station_catalog_raises_actionable_error(tmp_path: Path) -> None:
    with (
        make_client(httpx.MockTransport(lambda r: httpx.Response(503))) as client,
        pytest.raises(SourceUnavailableError, match="INMET"),
    ):
        inmet.fetch_station_catalog(client, "convencionais", tmp_path)


def test_load_cached_catalog_checks_sha256(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=STATIONS)

    with make_client(httpx.MockTransport(handler)) as client:
        cat = inmet.fetch_station_catalog(client, "automaticas", tmp_path)
    previous = {"catalogos": [inmet.catalog_record(cat)]}

    cached = inmet.load_cached_catalog("automaticas", tmp_path, previous)
    assert cached.sha256 == cat.sha256 and cached.accessed_at == cat.accessed_at
    assert cached.url.endswith("(cache local)")

    cat.path.write_text("[]", encoding="utf-8")  # arquivo alterado depois do registro
    with pytest.raises(SourceUnavailableError, match="sha256"):
        inmet.load_cached_catalog("automaticas", tmp_path, previous)
    with pytest.raises(SourceUnavailableError, match="cache"):
        inmet.load_cached_catalog("convencionais", tmp_path, previous)


def test_probe_records_status_and_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "portal" in str(request.url):
            raise httpx.ConnectError("Connection was reset", request=request)
        return httpx.Response(204)

    with make_client(httpx.MockTransport(handler)) as client:
        ok = inmet.probe(client, "obs", "https://api.example.test/estacao/x")
        bad = inmet.probe(client, "portal", "https://portal.example.test/x")
    assert (ok.status_code, ok.bytes_received, ok.error) == (204, 0, None)
    assert bad.status_code is None and bad.error is not None and "ConnectError" in bad.error
