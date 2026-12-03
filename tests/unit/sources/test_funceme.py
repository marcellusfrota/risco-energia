"""FUNCEME: descoberta do URL no script do app, download e registro, com HTTP mockado."""

import io
import zipfile
from pathlib import Path

import httpx
import pytest

from risco_energia_ce.errors import DownloadIntegrityError, SourceUnavailableError
from risco_energia_ce.sources import funceme
from risco_energia_ce.sources.http import make_client

ZIP_URL = "https://cdn.funceme.br/calendario/postos/postos.zip"
APP_HTML = (
    '<html><script async src="https://www.googletagmanager.com/gtag/js?id=X"></script>'
    '<script src="runtime.js"></script><script src="main.js"></script></html>'
)


def zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("1.txt", "Municipios;Postos\n")
    return buf.getvalue()


def app_handler(requested: list[str], main_js: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.host == "www.googletagmanager.com":
            return httpx.Response(500)
        if request.url.path == "/":
            return httpx.Response(200, text=APP_HTML)
        if request.url.path == "/runtime.js":
            return httpx.Response(200, text="var a=1;")
        if request.url.path == "/main.js":
            return httpx.Response(200, text=main_js)
        if str(request.url) == ZIP_URL:
            return httpx.Response(
                200, content=zip_bytes(), headers={"Last-Modified": "Mon, 30 Nov 2026 17:11:58 GMT"}
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_discover_reads_same_host_scripts_only() -> None:
    requested: list[str] = []
    js = f'x="{ZIP_URL}\\";y="https://api1.funceme.br/"'
    with make_client(app_handler(requested, js)) as client:
        url, script = funceme.discover_rain_zip_url(client)
    assert url == ZIP_URL and script == "https://chuvas.funceme.br/main.js"
    assert not any("googletagmanager" in r for r in requested)


def test_discover_fails_when_app_no_longer_cites_the_zip() -> None:
    with (
        make_client(app_handler([], "nada aqui")) as client,
        pytest.raises(SourceUnavailableError, match=r"postos\.zip"),
    ):
        funceme.discover_rain_zip_url(client)


def test_network_error_message_mentions_tls_interception() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("certificate verify failed", request=request)

    with (
        make_client(httpx.MockTransport(handler)) as client,
        pytest.raises(SourceUnavailableError, match="antivírus"),
    ):
        funceme.discover_rain_zip_url(client)


def test_download_record_roundtrip_and_integrity(tmp_path: Path) -> None:
    with make_client(app_handler([], "")) as client:
        snap = funceme.download_rain_snapshot(
            client, ZIP_URL, "https://chuvas.funceme.br/main.js", tmp_path / "raw", tmp_path
        )
    assert snap.arquivo == "raw/postos.zip" and snap.membros_zip == 1
    assert snap.last_modified == "Mon, 30 Nov 2026 17:11:58 GMT" and len(snap.sha256) == 64
    record = tmp_path / "funceme_chuva.json"
    funceme.write_snapshot_record(record, snap)
    loaded = funceme.load_snapshot_record(record)
    assert loaded == snap
    assert funceme.verify_snapshot(loaded, tmp_path) == tmp_path / "raw" / "postos.zip"

    (tmp_path / "raw" / "postos.zip").write_bytes(b"alterado")
    with pytest.raises(DownloadIntegrityError, match="sha256"):
        funceme.verify_snapshot(loaded, tmp_path)


def test_download_rejects_non_zip(tmp_path: Path) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>erro</html>"))
    with (
        make_client(transport) as client,
        pytest.raises(DownloadIntegrityError, match="zip"),
    ):
        funceme.download_rain_snapshot(client, ZIP_URL, "x", tmp_path, tmp_path)
    assert not (tmp_path / "postos.zip").exists()
