"""Busca de itens no ArcGIS Hub da ANEEL, onde a BDGD é publicada."""

import logging
import re
from dataclasses import dataclass

import httpx

from risco_energia_ce.config import ARCGIS_HUB_SEARCH_URL, ARCGIS_SHARING_URL
from risco_energia_ce.errors import CatalogFormatError
from risco_energia_ce.sources.http import get_json

logger = logging.getLogger(__name__)

_DATE_TAG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class HubItem:
    item_id: str
    title: str
    file_name: str | None
    item_type: str
    tags: tuple[str, ...]
    size_bytes: int | None
    modified_ms: int | None

    @property
    def reference_date(self) -> str | None:
        """Data de referência da BDGD, lida da tag `AAAA-MM-DD` do item."""
        dates = sorted(tag for tag in self.tags if _DATE_TAG_RE.match(tag))
        return dates[0] if len(dates) == 1 else None


def item_data_url(item_id: str) -> str:
    """URL do endpoint "Item Data" da API REST do ArcGIS para um item público."""
    return f"{ARCGIS_SHARING_URL}/content/items/{item_id}/data"


def parse_search_page(payload: object) -> tuple[list[HubItem], int]:
    """Lê uma página da busca OGC Records do Hub. Devolve (itens, numberMatched)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        raise CatalogFormatError("Resposta da busca do ArcGIS Hub sem `features`.")
    items: list[HubItem] = []
    for feature in payload["features"]:
        props = feature.get("properties") or {}
        size = props.get("size")
        modified = props.get("modified")
        items.append(
            HubItem(
                item_id=str(feature.get("id") or props["id"]),
                title=str(props.get("title") or ""),
                file_name=props.get("name"),
                item_type=str(props.get("type") or ""),
                tags=tuple(str(t) for t in props.get("tags") or ()),
                size_bytes=int(size) if isinstance(size, int) else None,
                modified_ms=int(modified) if isinstance(modified, int) else None,
            )
        )
    matched = payload.get("numberMatched")
    return items, int(matched) if isinstance(matched, int) else len(items)


def search_items(client: httpx.Client, query: str, page_size: int = 100) -> list[HubItem]:
    """Busca todos os itens que casam com `query`, paginando por `startindex`."""
    items: list[HubItem] = []
    start = 1
    while True:
        payload = get_json(
            client,
            ARCGIS_HUB_SEARCH_URL,
            params={"q": query, "limit": str(page_size), "startindex": str(start)},
        )
        page, matched = parse_search_page(payload)
        items.extend(page)
        if not page or len(items) >= matched:
            break
        start += len(page)
    logger.info("arcgis_hub.search query=%r items=%d", query, len(items))
    return items
