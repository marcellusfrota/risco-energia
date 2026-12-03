import httpx

from risco_energia_ce.sources.arcgis_hub import parse_search_page
from risco_energia_ce.sources.ckan import parse_package
from risco_energia_ce.sources.discover import (
    discover_sources,
    find_uniform_sizes,
    resource_year,
    select_bdgd_items,
    select_ckan_resources,
)
from risco_energia_ce.sources.http import make_client
from risco_energia_ce.sources.models import Role, Selection
from tests.conftest import load_fixture


def test_resource_year() -> None:
    assert resource_year("interrupcoes-energia-eletrica-2025.parquet") == 2025
    assert resource_year("Dicionário de dados (dados a partir de jan/2026)") == 2026
    assert resource_year("sem-ano") is None
    assert resource_year("2017-a-2018") is None


def test_select_ckan_resources_keeps_dictionaries_and_lists_other_years() -> None:
    resources = parse_package(load_fixture("ckan/package_interrupcoes.json")).resources
    candidates = select_ckan_resources(resources, (2025, 2026), Selection.SELECTED)

    kept = {c.resource.resource_id: c for c in candidates}
    assert set(kept) == {"dict-new", "dict-old", "z2025", "p2025", "p2026", "z2017", "p2017"}
    # Contagens somam: lidos = mantidos + descartados.
    dropped = {r.resource_id for r in resources} - set(kept)
    assert len(kept) + len(dropped) == len(resources)
    assert dropped == {"readme"}
    # Anos fora do estudo aparecem no manifesto, mas nunca são baixados.
    assert kept["p2017"].selection is Selection.LISTED and kept["p2017"].year == 2017

    assert kept["dict-new"].role is Role.DICTIONARY
    assert kept["p2025"].selection is Selection.SELECTED
    assert kept["z2025"].selection is Selection.LISTED
    assert kept["p2026"].year == 2026


def test_select_ckan_resources_applies_optional_selection_to_parquet() -> None:
    resources = parse_package(load_fixture("ckan/package_ocorrencias.json")).resources
    candidates = select_ckan_resources(resources, (2025, 2026), Selection.OPTIONAL)
    assert {c.resource.resource_id: c.selection for c in candidates} == {
        "o2024": Selection.LISTED,  # fora do estudo: só listado
        "o2025": Selection.OPTIONAL,
        "o2026": Selection.OPTIONAL,
    }


def test_find_uniform_sizes_flags_near_identical_annual_files() -> None:
    resources = parse_package(load_fixture("ckan/package_ocorrencias.json")).resources
    notes = find_uniform_sizes(resources)
    assert len(notes) == 1
    assert "ANOMALIA" in notes[0]


def test_find_uniform_sizes_ignores_varying_sizes() -> None:
    resources = parse_package(load_fixture("ckan/package_interrupcoes.json")).resources
    assert find_uniform_sizes(resources) == []


def test_select_bdgd_items_filters_distributor_type_and_marks_dates() -> None:
    items, _ = parse_search_page(load_fixture("arcgis/hub_search_enel_ce.json"))
    candidates = select_bdgd_items(items, ("2025-12-31",), ("2024-12-31",))
    by_id = {c.resource.resource_id: c for c in candidates}

    # "other" é de outra distribuidora; "doc" não é File Geodatabase.
    assert set(by_id) == {"item2025", "item2024", "item2016", "twodates"}
    assert by_id["item2025"].selection is Selection.SELECTED
    assert by_id["item2024"].selection is Selection.OPTIONAL
    assert by_id["item2016"].selection is Selection.LISTED
    # Data ambígua nunca é selecionada.
    assert by_id["twodates"].selection is Selection.LISTED
    assert by_id["twodates"].year is None
    assert by_id["item2025"].resource.url.endswith("/content/items/item2025/data")


def _catalog_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "package_show" in url:
        dataset = request.url.params["id"]
        fixture = {
            "interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao": "interrupcoes",
            "ocorrencias-emergenciais-nas-redes-de-distribuicao": "ocorrencias",
            "base-de-dados-geografica-da-distribuidora-bdgd": "bdgd",
        }[dataset]
        return httpx.Response(200, json=load_fixture(f"ckan/package_{fixture}.json"))
    if "/api/search/" in url:
        return httpx.Response(200, json=load_fixture("arcgis/hub_search_enel_ce.json"))
    if request.method == "HEAD":
        sizes = {"2025.parquet": "1900", "2026.parquet": "1600", "item2025/data": "3000"}
        length = next((v for k, v in sizes.items() if url.endswith(k)), "10")
        return httpx.Response(200, headers={"Content-Length": length, "Accept-Ranges": "bytes"})
    return httpx.Response(404)


def test_discover_sources_builds_manifest_and_notes_divergences() -> None:
    with make_client(httpx.MockTransport(_catalog_handler)) as client:
        manifest = discover_sources(client, (2025, 2026), ("2025-12-31",), ("2030-12-31",))

    assert [s.source_id for s in manifest.sources] == [
        "aneel_interrupcoes",
        "aneel_bdgd_enel_ce",
        "aneel_ocorrencias_emergenciais",
    ]
    interruptions, bdgd, occurrences = manifest.sources

    p2026 = next(r for r in interruptions.resources if r.resource_id == "p2026")
    assert p2026.http is not None and p2026.http.content_length == 1600
    assert p2026.size_bytes == 1600
    assert any("Tamanho diverge" in n and "2026" in n for n in interruptions.notes)

    z2025 = next(r for r in interruptions.resources if r.resource_id == "z2025")
    assert z2025.http is None  # listados não são verificados

    assert any("2030-12-31" in n for n in bdgd.notes)
    assert any("ANOMALIA" in n for n in occurrences.notes)
