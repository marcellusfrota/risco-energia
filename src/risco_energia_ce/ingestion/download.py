"""Download retomável dos recursos do manifesto, com sha256 e checagem de orçamento."""

import hashlib
import logging
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

from risco_energia_ce.errors import (
    DiskBudgetError,
    DownloadIntegrityError,
    SourceUnavailableError,
)
from risco_energia_ce.sources.http import utc_now_iso
from risco_energia_ce.sources.models import ManifestResource, Selection, SourcesManifest

logger = logging.getLogger(__name__)

_CHUNK = 1 << 20
_PROGRESS_EVERY = 100 * _CHUNK
_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")
# Folga mínima de disco que deve sobrar depois dos downloads.
FREE_SPACE_MARGIN_BYTES = 1_000_000_000

_HEADER = (
    "# Registro de downloads gerado por `risco download`.\n"
    "# Cada entrada: URL de origem, data de acesso, tamanho e sha256 do arquivo baixado.\n"
)


@dataclass(frozen=True)
class PlannedDownload:
    source_id: str
    resource: ManifestResource
    dest: Path


@dataclass(frozen=True)
class DownloadRecord:
    source_id: str
    resource_id: str
    name: str
    url: str
    path: str
    size_bytes: int
    sha256: str
    downloaded_at: str


def local_filename(resource: ManifestResource) -> str:
    """Nome local do arquivo: prefixo do id do recurso + nome do arquivo remoto.

    O prefixo evita colisão: os dois dicionários de um mesmo dataset têm o mesmo
    nome de arquivo no servidor.
    """
    remote = (resource.http.filename if resource.http else None) or resource.url.rsplit("/", 1)[-1]
    safe = _UNSAFE_CHARS.sub("_", remote).strip("._") or "arquivo"
    return f"{resource.resource_id[:8]}_{safe}"


def plan_downloads(
    manifest: SourcesManifest,
    raw_dir: Path,
    selections: set[Selection],
    source_ids: set[str] | None = None,
) -> list[PlannedDownload]:
    """Lista os recursos a baixar, do menor para o maior (dicionários primeiro)."""
    planned = [
        PlannedDownload(source.source_id, r, raw_dir / source.source_id / local_filename(r))
        for source in manifest.sources
        if source_ids is None or source.source_id in source_ids
        for r in source.resources
        if r.selection in selections
    ]
    return sorted(planned, key=lambda p: (p.resource.size_bytes or 0, p.dest.name))


def _bytes_still_needed(plan: PlannedDownload) -> int:
    expected = plan.resource.size_bytes or 0
    if plan.dest.exists():
        return 0
    part = plan.dest.with_name(plan.dest.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    return max(expected - done, 0)


def directory_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def check_budget(
    planned: Iterable[PlannedDownload], raw_dir: Path, budget_bytes: int, free_bytes: int
) -> int:
    """Confere orçamento e espaço livre. Devolve quantos bytes ainda serão baixados."""
    needed = sum(_bytes_still_needed(p) for p in planned)
    used = directory_size(raw_dir)
    if used + needed > budget_bytes:
        raise DiskBudgetError(
            f"Download levaria data/raw a {used + needed} bytes, acima do orçamento de "
            f"{budget_bytes} bytes. Peça aprovação ao usuário antes de aumentar o orçamento."
        )
    if needed + FREE_SPACE_MARGIN_BYTES > free_bytes:
        raise DiskBudgetError(
            f"Espaço livre insuficiente: faltam baixar {needed} bytes e há {free_bytes} livres "
            f"(margem exigida: {FREE_SPACE_MARGIN_BYTES})."
        )
    return needed


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(client: httpx.Client, url: str, dest: Path, expected_size: int | None) -> None:
    """Baixa `url` em `dest`, retomando de `dest.part` se existir.

    Se o servidor ignorar o Range e devolver 200, recomeça do zero. O arquivo só
    ganha o nome final depois de conferir o tamanho.
    """
    if dest.exists():
        if expected_size is None or dest.stat().st_size == expected_size:
            logger.info("download.skip path=%s reason=already_present", dest)
            return
        raise DownloadIntegrityError(
            f"{dest} existe com {dest.stat().st_size} bytes, esperado {expected_size}. "
            "Apague o arquivo para baixar de novo."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    offset = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}

    try:
        with client.stream("GET", url, headers=headers) as response:
            if offset and response.status_code == 200:
                logger.info("download.restart path=%s reason=range_ignored", dest)
                offset = 0
            elif response.status_code not in (200, 206):
                raise SourceUnavailableError(f"HTTP {response.status_code} ao baixar {url}")
            written = offset
            next_log = written + _PROGRESS_EVERY
            with part.open("ab" if offset else "wb") as handle:
                for chunk in response.iter_bytes(_CHUNK):
                    handle.write(chunk)
                    written += len(chunk)
                    if written >= next_log:
                        logger.info(
                            "download.progress path=%s bytes=%d total=%s",
                            dest.name,
                            written,
                            expected_size,
                        )
                        next_log += _PROGRESS_EVERY
    except httpx.HTTPError as exc:
        raise SourceUnavailableError(
            f"Falha de rede ao baixar {url}: {exc}. Rode o comando de novo para retomar."
        ) from exc

    size = part.stat().st_size
    if expected_size is not None and size != expected_size:
        if size > expected_size:
            part.unlink()
        raise DownloadIntegrityError(
            f"{dest.name}: recebidos {size} bytes, esperado {expected_size}. "
            "Rode de novo para retomar (ou baixar do zero, se excedeu)."
        )
    part.replace(dest)
    logger.info("download.done path=%s bytes=%d", dest, size)


def load_records(path: Path) -> dict[str, DownloadRecord]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {r["resource_id"]: DownloadRecord(**r) for r in raw.get("downloads", [])}


def find_record(
    records: dict[str, DownloadRecord], source_id: str, name_contains: str
) -> DownloadRecord:
    """Localiza um download pelo source_id e por um trecho do nome do recurso."""
    found = [r for r in records.values() if r.source_id == source_id and name_contains in r.name]
    if len(found) != 1:
        raise DownloadIntegrityError(
            f"Esperado 1 download de {source_id} com {name_contains!r}, achados {len(found)}. "
            "Rode `risco download` antes."
        )
    return found[0]


def write_records(records: dict[str, DownloadRecord], path: Path) -> None:
    ordered = sorted(records.values(), key=lambda r: (r.source_id, r.name, r.resource_id))
    body: dict[str, Any] = {"downloads": [asdict(r) for r in ordered]}
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=120)
    path.write_text(_HEADER + text, encoding="utf-8", newline="\n")


def run_downloads(
    client: httpx.Client,
    planned: list[PlannedDownload],
    project_root: Path,
    records_path: Path,
) -> list[DownloadRecord]:
    """Baixa cada recurso, calcula o sha256 e atualiza o registro após cada arquivo."""
    records = load_records(records_path)
    done: list[DownloadRecord] = []
    for plan in planned:
        resource = plan.resource
        previous = records.get(resource.resource_id)
        already_hashed = previous is not None and plan.dest.exists()
        download_file(client, resource.url, plan.dest, resource.size_bytes)
        if already_hashed and previous is not None:
            done.append(previous)
            continue
        record = DownloadRecord(
            source_id=plan.source_id,
            resource_id=resource.resource_id,
            name=resource.name,
            url=resource.url,
            path=plan.dest.relative_to(project_root).as_posix(),
            size_bytes=plan.dest.stat().st_size,
            sha256=sha256_file(plan.dest),
            downloaded_at=utc_now_iso(),
        )
        records[resource.resource_id] = record
        write_records(records, records_path)
        done.append(record)
        logger.info("download.recorded name=%s sha256=%s", record.name, record.sha256)
    return done
