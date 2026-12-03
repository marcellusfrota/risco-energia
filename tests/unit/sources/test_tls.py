"""Contexto TLS: intermediário fixado por sha256, sem cadeia parcial, nunca sem verificação."""

import ssl
from pathlib import Path

import pytest

from risco_energia_ce.config import PINNED_INTERMEDIATES
from risco_energia_ce.errors import SourceUnavailableError
from risco_energia_ce.sources.http import make_client
from risco_energia_ce.sources.tls import build_ssl_context, load_pinned_der

CERT, SHA = PINNED_INTERMEDIATES[0]


def test_pinned_certificate_matches_and_mismatch_is_refused(tmp_path: Path) -> None:
    assert load_pinned_der(CERT, SHA)[:1] == b"\x30"  # DER começa com SEQUENCE
    with pytest.raises(SourceUnavailableError, match="sha256"):
        load_pinned_der(CERT, "0" * 64)
    with pytest.raises(SourceUnavailableError, match="ilegível"):
        load_pinned_der(tmp_path / "nao_existe.pem", SHA)


def test_context_keeps_verification_and_disables_partial_chain() -> None:
    ctx = build_ssl_context(PINNED_INTERMEDIATES)
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert not ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    names = [dict(part[0] for part in c["subject"]).get("commonName") for c in ctx.get_ca_certs()]
    assert "Amazon RSA 2048 M01" in names and "Amazon Root CA 1" in names


def test_client_refuses_disabled_verification() -> None:
    with pytest.raises(ValueError, match="TLS"):
        make_client(verify=False)
