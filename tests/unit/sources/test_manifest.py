from pathlib import Path

import pytest
import yaml

from risco_energia_ce.errors import CatalogFormatError
from risco_energia_ce.sources.manifest import load_manifest, write_manifest
from risco_energia_ce.sources.models import (
    Evidence,
    HttpCheck,
    ManifestResource,
    Role,
    Selection,
    SourceEntry,
    SourcesManifest,
)


def _manifest() -> SourcesManifest:
    resource = ManifestResource(
        resource_id="r1",
        name="interrupções-2025.parquet",
        format="PARQUET",
        role=Role.DATA,
        year=2025,
        reference_date=None,
        url="https://example.test/r1",
        size_bytes_catalog=10,
        last_modified=None,
        selection=Selection.SELECTED,
        http=HttpCheck(200, 10, True, "application/octet-stream", None, "2026-11-30T00:00:00Z"),
    )
    source = SourceEntry(
        source_id="s1",
        title="Fonte",
        catalog="ckan",
        catalog_url="https://example.test/dataset/s1",
        license=None,
        discovery_method="teste",
        evidence=Evidence.NOT_VERIFIED,
        resources=[resource],
    )
    return SourcesManifest("2026-11-30T00:00:00Z", "0.0.1", 5_000_000_000, [source])


def test_write_manifest_serializes_enums_as_strings(tmp_path: Path) -> None:
    path = tmp_path / "config" / "sources.yaml"
    write_manifest(_manifest(), path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    source = data["sources"][0]
    assert source["evidence"] == "NÃO_VERIFICADO"
    assert source["resources"][0]["selection"] == "selected"
    assert source["resources"][0]["http"]["content_length"] == 10


def test_load_manifest_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "sources.yaml"
    original = _manifest()
    write_manifest(original, path)
    assert load_manifest(path) == original


def test_load_manifest_missing_file_has_actionable_message(tmp_path: Path) -> None:
    with pytest.raises(CatalogFormatError, match="discover-sources"):
        load_manifest(tmp_path / "nao-existe.yaml")


def test_write_manifest_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a.yaml", tmp_path / "b.yaml"
    write_manifest(_manifest(), a)
    write_manifest(_manifest(), b)
    assert a.read_bytes() == b.read_bytes()
    assert "interrupções" in a.read_text(encoding="utf-8")
