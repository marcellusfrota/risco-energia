"""F0.1: descobre os recursos oficiais e monta o manifesto, sem baixar dados."""

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import httpx

from risco_energia_ce import __version__
from risco_energia_ce.config import (
    BDGD_DISTRIBUTOR_TAG,
    BDGD_HUB_QUERY,
    CKAN_BDGD_DATASET,
    CKAN_INTERRUPTIONS_DATASET,
    CKAN_OCCURRENCES_DATASET,
    DISK_BUDGET_BYTES,
)
from risco_energia_ce.sources import arcgis_hub, ckan
from risco_energia_ce.sources.http import check_resource, utc_now_iso
from risco_energia_ce.sources.models import (
    CatalogResource,
    Evidence,
    ManifestResource,
    Role,
    Selection,
    SourceEntry,
    SourcesManifest,
)

logger = logging.getLogger(__name__)

_YEAR_RE = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
_DATA_FORMATS = frozenset({"PARQUET", "ZIP", "CSV"})
# Variação relativa abaixo da qual tamanhos de anos diferentes são suspeitos de serem iguais.
_UNIFORM_SIZE_TOLERANCE = 0.001


@dataclass(frozen=True)
class Candidate:
    resource: CatalogResource
    role: Role
    year: int | None
    selection: Selection


def resource_year(name: str) -> int | None:
    """Ano no nome do recurso (ex.: `interrupcoes-energia-eletrica-2025.parquet`)."""
    years = _YEAR_RE.findall(name)
    return int(years[0]) if len(years) == 1 else None


def is_dictionary(resource: CatalogResource) -> bool:
    return resource.format == "PDF" and resource.name.lower().startswith("dicion")


def select_ckan_resources(
    resources: Iterable[CatalogResource],
    years: Sequence[int],
    data_selection: Selection,
    history_years: Sequence[int] = (),
) -> list[Candidate]:
    """Escolhe dicionários e os arquivos de dados dos anos de estudo.

    Parquet recebe `data_selection`: a ANEEL publica o mesmo ano em Parquet e em ZIP,
    e o Parquet permite leitura colunar. ZIP e CSV dos mesmos anos ficam só listados.
    Arquivos de dados de **outros anos** também ficam listados (nunca baixados): o
    manifesto precisa mostrar o catálogo inteiro, não só o recorte do estudo. Até
    2026-12-01 eles eram descartados, o que escondia os anos anteriores.
    """
    candidates: list[Candidate] = []
    for resource in resources:
        if is_dictionary(resource):
            candidates.append(Candidate(resource, Role.DICTIONARY, None, Selection.SELECTED))
            continue
        year = resource_year(resource.name)
        if resource.format not in _DATA_FORMATS:
            continue
        if resource.format != "PARQUET":
            selection = Selection.LISTED
        elif year in years:
            selection = data_selection
        elif year in history_years:
            selection = Selection.OPTIONAL  # anos anteriores aprovados para o treino
        else:
            selection = Selection.LISTED
        candidates.append(Candidate(resource, Role.DATA, year, selection))
    return sorted(
        candidates, key=lambda c: (c.role, c.year or 0, c.resource.format, c.resource.name)
    )


def find_uniform_sizes(resources: Iterable[CatalogResource]) -> list[str]:
    """Aponta formatos cujos arquivos anuais têm praticamente o mesmo tamanho no catálogo.

    Tamanhos idênticos entre anos diferentes sugerem metadado desatualizado ou arquivo
    acumulado; não é prova de erro, só motivo para verificar.
    """
    by_format: dict[str, list[int]] = {}
    for resource in resources:
        if is_dictionary(resource) or resource.size_bytes is None:
            continue
        if resource_year(resource.name) is None:
            continue
        by_format.setdefault(resource.format, []).append(resource.size_bytes)
    notes: list[str] = []
    for fmt in sorted(by_format):
        sizes = by_format[fmt]
        if len(sizes) >= 3 and (max(sizes) - min(sizes)) / max(sizes) < _UNIFORM_SIZE_TOLERANCE:
            notes.append(
                f"ANOMALIA: {len(sizes)} arquivos anuais {fmt} têm tamanho quase idêntico no "
                f"catálogo (de {min(sizes)} a {max(sizes)} bytes). Verificar se o metadado está "
                "desatualizado ou se cada arquivo acumula vários anos."
            )
    return notes


def select_bdgd_items(
    items: Iterable[arcgis_hub.HubItem],
    selected_dates: Sequence[str],
    optional_dates: Sequence[str],
) -> list[Candidate]:
    """Filtra os File Geodatabases da BDGD da distribuidora e marca as datas escolhidas."""
    candidates: list[Candidate] = []
    for item in items:
        if item.item_type != "File Geodatabase":
            continue
        if "BDGD" not in item.tags or BDGD_DISTRIBUTOR_TAG not in item.tags:
            continue
        ref = item.reference_date
        if ref in selected_dates:
            selection = Selection.SELECTED
        elif ref in optional_dates:
            selection = Selection.OPTIONAL
        else:
            selection = Selection.LISTED
        resource = CatalogResource(
            resource_id=item.item_id,
            name=item.file_name or item.title,
            format="GDB.ZIP",
            url=arcgis_hub.item_data_url(item.item_id),
            size_bytes=item.size_bytes,
            last_modified=str(item.modified_ms) if item.modified_ms is not None else None,
            reference_date=ref,
        )
        year = int(ref[:4]) if ref else None
        candidates.append(Candidate(resource, Role.DATA, year, selection))
    return sorted(candidates, key=lambda c: (c.resource.reference_date or "", c.resource.name))


def _verify(
    client: httpx.Client, candidates: list[Candidate]
) -> tuple[list[ManifestResource], list[str]]:
    """Faz HEAD nos recursos selecionados/opcionais e anota divergências."""
    resources: list[ManifestResource] = []
    notes: list[str] = []
    for c in candidates:
        http = check_resource(client, c.resource.url) if c.selection != Selection.LISTED else None
        if http is not None:
            if http.status_code not in (200, 206):
                notes.append(f"HTTP {http.status_code} em {c.resource.name}.")
            elif (
                c.resource.size_bytes is not None
                and http.content_length is not None
                and http.content_length != c.resource.size_bytes
            ):
                notes.append(
                    f"Tamanho diverge em {c.resource.name}: catálogo={c.resource.size_bytes}, "
                    f"HTTP={http.content_length}."
                )
        resources.append(
            ManifestResource(
                resource_id=c.resource.resource_id,
                name=c.resource.name,
                format=c.resource.format,
                role=c.role,
                year=c.year,
                reference_date=c.resource.reference_date,
                url=c.resource.url,
                size_bytes_catalog=c.resource.size_bytes,
                last_modified=c.resource.last_modified,
                selection=c.selection,
                http=http,
            )
        )
    return resources, notes


def _ckan_source(
    client: httpx.Client,
    source_id: str,
    dataset: str,
    years: Sequence[int],
    data_selection: Selection,
    evidence: Evidence,
    history_years: Sequence[int] = (),
) -> SourceEntry:
    package = ckan.package_show(client, dataset)
    candidates = select_ckan_resources(package.resources, years, data_selection, history_years)
    resources, notes = _verify(client, candidates)
    logger.info(
        "discover.source id=%s catalog_resources=%d kept=%d dropped=%d",
        source_id,
        len(package.resources),
        len(candidates),
        len(package.resources) - len(candidates),
    )
    return SourceEntry(
        source_id=source_id,
        title=package.title,
        catalog="ckan",
        catalog_url=package.page_url,
        license=package.license_title,
        discovery_method=f"CKAN package_show id={dataset}",
        evidence=evidence,
        notes=find_uniform_sizes(package.resources) + notes,
        resources=resources,
    )


def _bdgd_source(
    client: httpx.Client, selected_dates: Sequence[str], optional_dates: Sequence[str]
) -> SourceEntry:
    package = ckan.package_show(client, CKAN_BDGD_DATASET)
    items = arcgis_hub.search_items(client, BDGD_HUB_QUERY)
    candidates = select_bdgd_items(items, selected_dates, optional_dates)
    resources, notes = _verify(client, candidates)
    for r in resources:
        if r.http is not None and r.http.filename and r.http.filename != r.name:
            notes.append(f"Nome do arquivo HTTP ({r.http.filename}) difere do item ({r.name}).")
    found = {r.reference_date for r in resources}
    for wanted in (*selected_dates, *optional_dates):
        if wanted not in found:
            notes.append(f"Nenhuma BDGD {BDGD_DISTRIBUTOR_TAG} com data de referência {wanted}.")
    logger.info("discover.source id=bdgd_enel_ce hub_items=%d kept=%d", len(items), len(candidates))
    return SourceEntry(
        source_id="aneel_bdgd_enel_ce",
        title=f"{package.title} — {BDGD_DISTRIBUTOR_TAG}",
        catalog="arcgis_hub",
        catalog_url=package.page_url,
        license=package.license_title,
        discovery_method=(
            f"CKAN package_show id={CKAN_BDGD_DATASET} -> ArcGIS Hub search q={BDGD_HUB_QUERY!r} "
            "-> ArcGIS REST Item Data"
        ),
        evidence=Evidence.DOCUMENTED,
        notes=notes,
        resources=resources,
    )


def discover_sources(
    client: httpx.Client,
    years: Sequence[int],
    bdgd_selected_dates: Sequence[str],
    bdgd_optional_dates: Sequence[str],
    history_years: Sequence[int] = (),
) -> SourcesManifest:
    """Consulta os catálogos e devolve o manifesto. Não baixa arquivos de dados.

    `history_years`: anos anteriores de interrupções marcados como opcionais (D-015).
    """
    sources = [
        _ckan_source(
            client,
            "aneel_interrupcoes",
            CKAN_INTERRUPTIONS_DATASET,
            years,
            Selection.SELECTED,
            Evidence.DOCUMENTED,
            history_years,
        ),
        _bdgd_source(client, bdgd_selected_dates, bdgd_optional_dates),
        _ckan_source(
            client,
            "aneel_ocorrencias_emergenciais",
            CKAN_OCCURRENCES_DATASET,
            years,
            Selection.OPTIONAL,
            Evidence.NOT_VERIFIED,
        ),
    ]
    return SourcesManifest(
        generated_at=utc_now_iso(),
        tool_version=__version__,
        disk_budget_bytes=DISK_BUDGET_BYTES,
        sources=sources,
    )
