"""C2: retrato diário da chuva dos postos pluviométricos da FUNCEME (D-009).

Proveniência (verificada em 2026-11-30):
- o domínio antigo `www.funceme.br` redireciona (http) para o portal
  https://www.ce.gov.br/funceme/, que lista o "Calendário de Chuvas" (https://chuvas.funceme.br);
- o Calendário é um app JavaScript; o script do app cita o arquivo `postos.zip` na CDN da
  FUNCEME, com um .txt por posto e a chuva diária desde 1973, regravado todo dia.

O URL do arquivo é redescoberto no script do app a cada download, nunca montado à mão.
Os servidores da FUNCEME enviam a cadeia TLS completa; só o portal `www.ce.gov.br` omite o
intermediário (ver `sources/tls.py`), e o pipeline não depende dele.
Licença e termos de uso não foram encontrados (`NÃO_VERIFICADO`): não redistribuir o bruto.
"""

import hashlib
import io
import json
import logging
import re
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

from risco_energia_ce.errors import DataSchemaError, DownloadIntegrityError, SourceUnavailableError
from risco_energia_ce.sources.http import utc_now_iso
from risco_energia_ce.sources.tls import TLS_HINT

logger = logging.getLogger(__name__)

PORTAL_URL = "https://www.ce.gov.br/funceme/"
RAIN_APP_URL = "https://chuvas.funceme.br/"
RAIN_ZIP_RE = re.compile(r"https://cdn\.funceme\.br/calendario/postos/postos\.zip")
SCRIPT_SRC_RE = re.compile(r"""<script[^>]+src=["']([^"']+)["']""", re.IGNORECASE)
SNAPSHOT_NAME = "postos.zip"


@dataclass(frozen=True)
class RainSnapshot:
    """Registro versionado do retrato baixado (o conteúdo muda todo dia)."""

    url: str
    descoberto_em: str
    acesso: str
    last_modified: str | None
    bytes: int
    sha256: str
    arquivo: str
    membros_zip: int
    nota: str | None = None


def _get(client: httpx.Client, url: str) -> httpx.Response:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SourceUnavailableError(f"Falha ao acessar {url}: {exc}. {TLS_HINT}") from exc
    return response


def discover_rain_zip_url(client: httpx.Client) -> tuple[str, str]:
    """Procura o URL de `postos.zip` nos scripts do próprio app (mesmo host).

    Returns:
        (URL do arquivo, URL do script em que ele aparece).
    """
    page = _get(client, RAIN_APP_URL)
    app_host = httpx.URL(RAIN_APP_URL).host
    scripts = [urljoin(str(page.url), src) for src in SCRIPT_SRC_RE.findall(page.text)]
    for script_url in scripts:
        if httpx.URL(script_url).host != app_host:
            continue  # analytics e afins
        match = RAIN_ZIP_RE.search(_get(client, script_url).text)
        if match:
            logger.info("funceme.discover url=%s script=%s", match.group(0), script_url)
            return match.group(0), script_url
    raise SourceUnavailableError(
        f"Nenhum script de {RAIN_APP_URL} cita mais `postos.zip` ({len(scripts)} scripts lidos). "
        "O app mudou: refazer a descoberta antes de baixar."
    )


def _zip_members(content: bytes) -> int:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            bad = zf.testzip()
            members = len(zf.infolist())
    except zipfile.BadZipFile as exc:
        raise DownloadIntegrityError(f"O arquivo baixado não é um zip válido: {exc}") from exc
    if bad is not None:
        raise DownloadIntegrityError(f"Membro corrompido no zip baixado: {bad}")
    return members


def download_rain_snapshot(
    client: httpx.Client, url: str, discovered_in: str, out_dir: Path, project_root: Path
) -> RainSnapshot:
    """Baixa o retrato, confere o CRC de todos os membros e grava `postos.zip`."""
    accessed = utc_now_iso()
    response = _get(client, url)
    content = response.content
    members = _zip_members(content)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / SNAPSHOT_NAME
    partial = path.with_name(SNAPSHOT_NAME + ".part")
    partial.write_bytes(content)
    partial.replace(path)
    snapshot = RainSnapshot(
        url=url,
        descoberto_em=discovered_in,
        acesso=accessed,
        last_modified=response.headers.get("last-modified"),
        bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        arquivo=path.resolve().relative_to(project_root.resolve()).as_posix(),
        membros_zip=members,
    )
    logger.info(
        "funceme.download bytes=%d members=%d sha256=%s last_modified=%s",
        snapshot.bytes,
        members,
        snapshot.sha256,
        snapshot.last_modified,
    )
    return snapshot


def write_snapshot_record(path: Path, snapshot: RainSnapshot) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(snapshot), ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def load_snapshot_record(path: Path) -> RainSnapshot:
    if not path.exists():
        raise DataSchemaError(
            f"Registro do retrato da FUNCEME ausente ({path}): rode `risco funceme-download`."
        )
    return RainSnapshot(**json.loads(path.read_text(encoding="utf-8")))


def verify_snapshot(snapshot: RainSnapshot, project_root: Path) -> Path:
    """Caminho do retrato em disco, só se o sha256 conferir com o registro."""
    path = project_root / snapshot.arquivo
    if not path.exists():
        raise DownloadIntegrityError(f"Retrato {path} ausente: rode `risco funceme-download`.")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != snapshot.sha256:
        raise DownloadIntegrityError(
            f"{path} não confere com o registro (sha256 {digest} ≠ {snapshot.sha256}): "
            "rode `risco funceme-download --refresh`."
        )
    return path
