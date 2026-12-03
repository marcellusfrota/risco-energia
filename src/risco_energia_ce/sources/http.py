"""Cliente HTTP e verificação de recursos sem baixar o conteúdo."""

import logging
import re
import ssl
from datetime import UTC, datetime

import httpx

from risco_energia_ce.config import HTTP_TIMEOUT_S, USER_AGENT
from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources.models import HttpCheck

logger = logging.getLogger(__name__)

_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', re.IGNORECASE)
_CONTENT_RANGE_TOTAL_RE = re.compile(r"/(\d+)\s*$")


def make_client(
    transport: httpx.BaseTransport | None = None, verify: ssl.SSLContext | bool = True
) -> httpx.Client:
    """Cria o cliente HTTP do projeto. `transport` existe para testes sem rede.

    `verify` aceita um contexto de `sources.tls.build_ssl_context`; nunca `False`.
    """
    if verify is False:
        raise ValueError("A verificação TLS não pode ser desligada.")
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=HTTP_TIMEOUT_S,
        follow_redirects=True,
        transport=transport,
        verify=verify,
    )


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_json(client: httpx.Client, url: str, params: dict[str, str] | None = None) -> object:
    try:
        response = client.get(url, params=params)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise SourceUnavailableError(f"Falha ao consultar {url}: {exc}") from exc
    except ValueError as exc:
        raise SourceUnavailableError(f"Resposta não é JSON válido em {url}: {exc}") from exc


def check_resource(client: httpx.Client, url: str) -> HttpCheck:
    """Confere status, tamanho e suporte a leitura parcial de um recurso.

    Usa HEAD. Se o servidor não aceitar HEAD (405/501), pede só o primeiro byte
    com Range e lê o tamanho total em Content-Range.
    """
    checked_at = utc_now_iso()
    try:
        response = client.head(url)
        if response.status_code in (405, 501):
            response = client.get(url, headers={"Range": "bytes=0-0"})
    except httpx.HTTPError as exc:
        raise SourceUnavailableError(f"Falha ao verificar {url}: {exc}") from exc

    headers = response.headers
    content_length: int | None = None
    content_range = headers.get("content-range")
    if response.status_code == 206 and content_range:
        match = _CONTENT_RANGE_TOTAL_RE.search(content_range)
        content_length = int(match.group(1)) if match else None
    elif "content-length" in headers:
        content_length = int(headers["content-length"])

    disposition = headers.get("content-disposition", "")
    filename_match = _FILENAME_RE.search(disposition)
    check = HttpCheck(
        status_code=response.status_code,
        content_length=content_length,
        accept_ranges=headers.get("accept-ranges", "").lower() == "bytes"
        or response.status_code == 206,
        content_type=headers.get("content-type"),
        filename=filename_match.group(1).strip() if filename_match else None,
        checked_at=checked_at,
    )
    logger.info(
        "http.check url=%s status=%d content_length=%s accept_ranges=%s",
        url,
        check.status_code,
        check.content_length,
        check.accept_ranges,
    )
    return check
