"""Serialização do manifesto de fontes em YAML."""

from dataclasses import asdict
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

from risco_energia_ce.errors import CatalogFormatError
from risco_energia_ce.sources.models import (
    Evidence,
    HttpCheck,
    ManifestResource,
    Role,
    Selection,
    SourceEntry,
    SourcesManifest,
)

_HEADER = (
    "# Manifesto de fontes gerado por `risco discover-sources` (F0.1).\n"
    "# Não edite à mão: rode o comando de novo. Checksums dos downloads ficam em downloads.yaml.\n"
)


def _dict_factory(items: list[tuple[str, Any]]) -> dict[str, Any]:
    return {key: value.value if isinstance(value, Enum) else value for key, value in items}


def manifest_to_dict(manifest: SourcesManifest) -> dict[str, Any]:
    return asdict(manifest, dict_factory=_dict_factory)


def write_manifest(manifest: SourcesManifest, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(
        manifest_to_dict(manifest), sort_keys=False, allow_unicode=True, width=120
    )
    path.write_text(_HEADER + body, encoding="utf-8", newline="\n")


def _resource_from_dict(raw: dict[str, Any]) -> ManifestResource:
    http_raw = raw.get("http")
    return ManifestResource(
        resource_id=raw["resource_id"],
        name=raw["name"],
        format=raw["format"],
        role=Role(raw["role"]),
        year=raw.get("year"),
        reference_date=raw.get("reference_date"),
        url=raw["url"],
        size_bytes_catalog=raw.get("size_bytes_catalog"),
        last_modified=raw.get("last_modified"),
        selection=Selection(raw["selection"]),
        http=HttpCheck(**http_raw) if http_raw else None,
    )


def load_manifest(path: Path) -> SourcesManifest:
    """Lê o manifesto gerado por `write_manifest`."""
    if not path.exists():
        raise CatalogFormatError(
            f"Manifesto não encontrado em {path}. Rode `risco discover-sources` antes."
        )
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        sources = [
            SourceEntry(
                source_id=s["source_id"],
                title=s["title"],
                catalog=s["catalog"],
                catalog_url=s["catalog_url"],
                license=s.get("license"),
                discovery_method=s["discovery_method"],
                evidence=Evidence(s["evidence"]),
                notes=list(s.get("notes") or []),
                resources=[_resource_from_dict(r) for r in s.get("resources") or []],
            )
            for s in raw["sources"]
        ]
        return SourcesManifest(
            generated_at=raw["generated_at"],
            tool_version=raw["tool_version"],
            disk_budget_bytes=int(raw["disk_budget_bytes"]),
            sources=sources,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CatalogFormatError(f"Manifesto inválido em {path}: {exc}") from exc
