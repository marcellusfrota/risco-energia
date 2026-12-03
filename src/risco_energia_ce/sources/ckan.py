"""Leitura do catálogo CKAN da ANEEL (API `package_show`)."""

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from risco_energia_ce.config import CKAN_API_URL, CKAN_DATASET_PAGE_URL
from risco_energia_ce.errors import CatalogFormatError, SourceUnavailableError
from risco_energia_ce.sources.http import get_json
from risco_energia_ce.sources.models import CatalogResource

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CkanPackage:
    name: str
    title: str
    license_title: str | None
    metadata_modified: str | None
    page_url: str
    resources: list[CatalogResource]


def _parse_size(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_package(payload: object) -> CkanPackage:
    """Converte a resposta de `package_show` em `CkanPackage`."""
    if not isinstance(payload, dict):
        raise CatalogFormatError("Resposta do CKAN não é um objeto JSON.")
    if payload.get("success") is not True:
        raise SourceUnavailableError(f"CKAN respondeu success != true: {payload.get('error')}")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("resources"), list):
        raise CatalogFormatError("Resposta do CKAN sem `result.resources`.")

    resources = [
        CatalogResource(
            resource_id=str(raw["id"]),
            name=str(raw.get("name") or ""),
            format=str(raw.get("format") or "").upper(),
            url=str(raw["url"]),
            size_bytes=_parse_size(raw.get("size")),
            last_modified=raw.get("last_modified"),
        )
        for raw in result["resources"]
    ]
    name = str(result["name"])
    return CkanPackage(
        name=name,
        title=str(result.get("title") or name),
        license_title=result.get("license_title"),
        metadata_modified=result.get("metadata_modified"),
        page_url=f"{CKAN_DATASET_PAGE_URL}/{name}",
        resources=resources,
    )


def package_show(client: httpx.Client, dataset_id: str) -> CkanPackage:
    payload = get_json(client, f"{CKAN_API_URL}/package_show", params={"id": dataset_id})
    package = parse_package(payload)
    logger.info("ckan.package_show dataset=%s resources=%d", dataset_id, len(package.resources))
    return package
