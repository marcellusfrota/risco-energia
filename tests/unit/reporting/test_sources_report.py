from risco_energia_ce.reporting.sources_report import (
    format_bytes,
    render_sources_report,
    total_bytes,
)
from risco_energia_ce.sources.models import (
    Evidence,
    ManifestResource,
    Role,
    Selection,
    SourceEntry,
    SourcesManifest,
)


def _resource(rid: str, size: int | None, selection: Selection) -> ManifestResource:
    return ManifestResource(
        resource_id=rid,
        name=rid,
        format="PARQUET",
        role=Role.DATA,
        year=2025,
        reference_date=None,
        url=f"https://example.test/{rid}",
        size_bytes_catalog=size,
        last_modified=None,
        selection=selection,
        http=None,
    )


def _manifest(budget: int) -> SourcesManifest:
    source = SourceEntry(
        source_id="s",
        title="Fonte",
        catalog="ckan",
        catalog_url="https://example.test",
        license=None,
        discovery_method="teste",
        evidence=Evidence.DOCUMENTED,
        notes=["ANOMALIA: exemplo"],
        resources=[
            _resource("a", 3_000_000_000, Selection.SELECTED),
            _resource("b", 2_500_000_000, Selection.OPTIONAL),
            _resource("c", None, Selection.OPTIONAL),
            _resource("d", 9_000_000_000, Selection.LISTED),
        ],
    )
    return SourcesManifest("2026-11-30T00:00:00Z", "0.0.1", budget, [source])


def test_format_bytes() -> None:
    assert format_bytes(None) == "?"
    assert format_bytes(512) == "512 B"
    assert format_bytes(1_545_233_375) == "1,55 GB"


def test_total_bytes_counts_unknown_sizes_separately() -> None:
    manifest = _manifest(5_000_000_000)
    assert total_bytes(manifest, {Selection.SELECTED}) == (3_000_000_000, 0)
    assert total_bytes(manifest, {Selection.SELECTED, Selection.OPTIONAL}) == (5_500_000_000, 1)


def test_render_flags_scenarios_above_budget_and_lists_notes() -> None:
    text = render_sources_report(_manifest(5_000_000_000), free_disk_bytes=12_000_000_000)
    assert "| Só selecionados | 3,00 GB | 5,00 GB | dentro |" in text
    assert "**acima**" in text
    assert "(+1 sem tamanho)" in text
    assert "- ANOMALIA: exemplo" in text
