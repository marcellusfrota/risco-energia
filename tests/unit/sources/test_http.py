import httpx
import pytest

from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources.http import check_resource, make_client


def test_check_resource_reads_head_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "HEAD"
        return httpx.Response(
            200,
            headers={
                "Content-Length": "1545233375",
                "Accept-Ranges": "bytes",
                "Content-Type": "application/zip",
                "Content-Disposition": 'attachment; filename="a.gdb.zip"; size=1545233375',
            },
        )

    with make_client(httpx.MockTransport(handler)) as client:
        check = check_resource(client, "https://example.test/a")
    assert check.status_code == 200
    assert check.content_length == 1545233375
    assert check.accept_ranges is True
    assert check.filename == "a.gdb.zip"


def test_check_resource_falls_back_to_range_get_when_head_not_allowed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(405)
        assert request.headers["Range"] == "bytes=0-0"
        return httpx.Response(206, headers={"Content-Range": "bytes 0-0/4242"}, content=b"x")

    with make_client(httpx.MockTransport(handler)) as client:
        check = check_resource(client, "https://example.test/b")
    assert check.status_code == 206
    assert check.content_length == 4242
    assert check.accept_ranges is True


def test_check_resource_wraps_network_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede", request=request)

    with (
        make_client(httpx.MockTransport(handler)) as client,
        pytest.raises(SourceUnavailableError),
    ):
        check_resource(client, "https://example.test/c")
