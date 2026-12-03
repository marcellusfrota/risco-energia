import httpx

from risco_energia_ce.sources.arcgis_hub import (
    item_data_url,
    parse_search_page,
    search_items,
)
from risco_energia_ce.sources.http import make_client
from tests.conftest import load_fixture


def test_parse_search_page_reads_items() -> None:
    items, matched = parse_search_page(load_fixture("arcgis/hub_search_enel_ce.json"))
    assert matched == 6
    assert [i.item_id for i in items][:2] == ["item2025", "item2024"]
    assert items[0].file_name == "Enel_CE_2025.gdb.zip"
    assert items[0].size_bytes == 3000


def test_reference_date_requires_exactly_one_date_tag() -> None:
    items, _ = parse_search_page(load_fixture("arcgis/hub_search_enel_ce.json"))
    by_id = {i.item_id: i for i in items}
    assert by_id["item2025"].reference_date == "2025-12-31"
    assert by_id["doc"].reference_date is None
    assert by_id["twodates"].reference_date is None


def test_item_data_url() -> None:
    assert item_data_url("abc").endswith("/sharing/rest/content/items/abc/data")


def test_search_items_paginates_until_number_matched() -> None:
    def feature(i: int) -> dict[str, object]:
        return {"id": f"i{i}", "properties": {"title": f"t{i}", "type": "File Geodatabase"}}

    starts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        start = request.url.params["startindex"]
        starts.append(start)
        page = [feature(1), feature(2)] if start == "1" else [feature(3)]
        return httpx.Response(200, json={"numberMatched": 3, "features": page})

    with make_client(httpx.MockTransport(handler)) as client:
        items = search_items(client, "q", page_size=2)
    assert [i.item_id for i in items] == ["i1", "i2", "i3"]
    assert starts == ["1", "3"]
