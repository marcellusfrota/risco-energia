import pytest

from risco_energia_ce.errors import CatalogFormatError, SourceUnavailableError
from risco_energia_ce.sources.ckan import parse_package
from tests.conftest import load_fixture


def test_parse_package_reads_all_resources() -> None:
    package = parse_package(load_fixture("ckan/package_interrupcoes.json"))
    assert package.name == "interrupcoes-sintetico"
    assert len(package.resources) == 8
    assert package.page_url.endswith("/dataset/interrupcoes-sintetico")


def test_parse_package_normalizes_format_and_empty_size() -> None:
    package = parse_package(load_fixture("ckan/package_interrupcoes.json"))
    by_id = {r.resource_id: r for r in package.resources}
    assert by_id["p2025"].format == "PARQUET"
    assert by_id["dict-old"].size_bytes is None
    assert by_id["p2025"].size_bytes == 1900


def test_parse_package_rejects_unsuccessful_response() -> None:
    with pytest.raises(SourceUnavailableError):
        parse_package({"success": False, "error": {"message": "Not found"}})


def test_parse_package_rejects_missing_resources() -> None:
    with pytest.raises(CatalogFormatError):
        parse_package({"success": True, "result": {"name": "x"}})
