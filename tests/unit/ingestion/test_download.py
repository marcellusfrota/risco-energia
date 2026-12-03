import hashlib
from pathlib import Path

import httpx
import pytest

from risco_energia_ce.errors import DiskBudgetError, DownloadIntegrityError
from risco_energia_ce.ingestion.download import (
    DownloadRecord,
    PlannedDownload,
    check_budget,
    download_file,
    find_record,
    load_records,
    local_filename,
    plan_downloads,
    run_downloads,
)
from risco_energia_ce.sources.http import make_client
from risco_energia_ce.sources.models import (
    Evidence,
    HttpCheck,
    ManifestResource,
    Role,
    Selection,
    SourceEntry,
    SourcesManifest,
)

PAYLOAD = b"0123456789" * 10


def _resource(
    rid: str, size: int | None, selection: Selection, filename: str | None = None
) -> ManifestResource:
    http = HttpCheck(200, size, True, None, filename, "2026-11-30T00:00:00Z")
    return ManifestResource(
        resource_id=rid,
        name=rid,
        format="PARQUET",
        role=Role.DATA,
        year=2025,
        reference_date=None,
        url=f"https://example.test/download/{rid}.parquet",
        size_bytes_catalog=size,
        last_modified=None,
        selection=selection,
        http=http,
    )


def _range_handler(request: httpx.Request) -> httpx.Response:
    range_header = request.headers.get("Range")
    if range_header:
        start = int(range_header.removeprefix("bytes=").rstrip("-"))
        return httpx.Response(206, content=PAYLOAD[start:])
    return httpx.Response(200, content=PAYLOAD)


def test_local_filename_prefixes_resource_id_and_sanitizes() -> None:
    r = _resource("abcdef123456", 1, Selection.SELECTED, filename="a b/c.gdb.zip")
    assert local_filename(r) == "abcdef12_a_b_c.gdb.zip"
    no_http_name = _resource("0011223344", 1, Selection.SELECTED)
    assert local_filename(no_http_name) == "00112233_0011223344.parquet"


def test_plan_downloads_filters_selection_and_orders_by_size(tmp_path: Path) -> None:
    source = SourceEntry(
        "s",
        "S",
        "ckan",
        "u",
        None,
        "m",
        Evidence.DOCUMENTED,
        resources=[
            _resource("big", 300, Selection.SELECTED),
            _resource("small", 10, Selection.SELECTED),
            _resource("opt", 50, Selection.OPTIONAL),
            _resource("listed", 5, Selection.LISTED),
        ],
    )
    manifest = SourcesManifest("t", "v", 1000, [source])
    plan = plan_downloads(manifest, tmp_path, {Selection.SELECTED})
    assert [p.resource.resource_id for p in plan] == ["small", "big"]
    plan_opt = plan_downloads(manifest, tmp_path, {Selection.SELECTED, Selection.OPTIONAL})
    assert [p.resource.resource_id for p in plan_opt] == ["small", "opt", "big"]
    assert plan_downloads(manifest, tmp_path, {Selection.SELECTED}, {"outra"}) == []


def test_download_file_resumes_from_part(tmp_path: Path) -> None:
    dest = tmp_path / "f.parquet"
    (tmp_path / "f.parquet.part").write_bytes(PAYLOAD[:40])
    with make_client(httpx.MockTransport(_range_handler)) as client:
        download_file(client, "https://example.test/f", dest, len(PAYLOAD))
    assert dest.read_bytes() == PAYLOAD
    assert not (tmp_path / "f.parquet.part").exists()


def test_download_file_restarts_when_server_ignores_range(tmp_path: Path) -> None:
    dest = tmp_path / "f.parquet"
    (tmp_path / "f.parquet.part").write_bytes(b"lixo")
    with make_client(httpx.MockTransport(lambda r: httpx.Response(200, content=PAYLOAD))) as c:
        download_file(c, "https://example.test/f", dest, len(PAYLOAD))
    assert dest.read_bytes() == PAYLOAD


def test_download_file_rejects_size_mismatch_and_keeps_partial(tmp_path: Path) -> None:
    dest = tmp_path / "f.parquet"
    with (
        make_client(httpx.MockTransport(lambda r: httpx.Response(200, content=PAYLOAD))) as c,
        pytest.raises(DownloadIntegrityError),
    ):
        download_file(c, "https://example.test/f", dest, len(PAYLOAD) + 5)
    assert not dest.exists()
    assert (tmp_path / "f.parquet.part").exists()


def test_check_budget_counts_partial_and_existing_files(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    (raw / "s").mkdir(parents=True)
    (raw / "s" / "old.bin").write_bytes(b"x" * 100)
    plan = [PlannedDownload("s", _resource("r", 500, Selection.SELECTED), raw / "s" / "r.parquet")]
    (raw / "s" / "r.parquet.part").write_bytes(b"x" * 200)

    assert check_budget(plan, raw, budget_bytes=1000, free_bytes=10**10) == 300
    with pytest.raises(DiskBudgetError, match="orçamento"):
        check_budget(plan, raw, budget_bytes=500, free_bytes=10**10)
    with pytest.raises(DiskBudgetError, match="Espaço livre"):
        check_budget(plan, raw, budget_bytes=1000, free_bytes=10)


def test_find_record_requires_exactly_one_match(tmp_path: Path) -> None:
    records = {
        "a": DownloadRecord("s", "a", "x-2025.parquet", "u", "p", 1, "h", "t"),
        "b": DownloadRecord("s", "b", "x-2026.parquet", "u", "p", 1, "h", "t"),
    }
    assert find_record(records, "s", "2025").resource_id == "a"
    with pytest.raises(DownloadIntegrityError, match="achados 2"):
        find_record(records, "s", "x-")
    with pytest.raises(DownloadIntegrityError, match="achados 0"):
        find_record(records, "outra", "2025")


def test_run_downloads_records_sha256_and_is_idempotent(tmp_path: Path) -> None:
    resource = _resource("r1", len(PAYLOAD), Selection.SELECTED)
    dest = tmp_path / "data" / "raw" / "s" / "r1.parquet"
    plan = [PlannedDownload("s", resource, dest)]
    records_path = tmp_path / "config" / "downloads.yaml"

    with make_client(httpx.MockTransport(_range_handler)) as client:
        first = run_downloads(client, plan, tmp_path, records_path)
        second = run_downloads(client, plan, tmp_path, records_path)

    assert first[0].sha256 == hashlib.sha256(PAYLOAD).hexdigest()
    assert first[0].path == "data/raw/s/r1.parquet"
    assert second == first
    assert load_records(records_path) == {"r1": first[0]}
