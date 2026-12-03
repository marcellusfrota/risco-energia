"""Contexto TLS do projeto: raízes do certifi mais intermediários fixados por sha256.

O portal do governo do Ceará (`www.ce.gov.br`, verificado em 2026-11-30 e 2026-12-01) envia
só o certificado final, sem o intermediário. Navegadores completam a cadeia sozinhos; o
Python não. Os servidores da FUNCEME usados pelo pipeline (`chuvas`, `cdn`, `pcd`, `api1`)
enviam a cadeia completa e **não** precisam deste módulo (verificado em 2026-12-01).

O intermediário entra no repositório de confiança e `VERIFY_X509_PARTIAL_CHAIN` é
desligado: a cadeia ainda precisa terminar numa raiz do certifi, e o intermediário nunca
vira âncora de confiança por conta própria.

A verificação nunca é desligada. Se um antivírus substituir o certificado do servidor
(verificação de HTTPS), a conexão falha de propósito.
"""

import hashlib
import ssl
from collections.abc import Sequence
from pathlib import Path

import certifi

from risco_energia_ce.errors import SourceUnavailableError

TLS_HINT = (
    "Se o erro for de certificado, veja quem emitiu o certificado recebido "
    "(`openssl s_client -connect HOST:443 -servername HOST | openssl x509 -noout -issuer`). "
    "Antivírus com verificação de HTTPS (ex.: Avast Web Shield) trocam o certificado do "
    "servidor pelo deles, e o projeto recusa a conexão de propósito: crie uma exceção para "
    "o domínio no antivírus ou use os dados já baixados."
)


def load_pinned_der(path: Path, sha256: str) -> bytes:
    """Certificado em DER, só se o sha256 conferir com o fixado."""
    try:
        der = ssl.PEM_cert_to_DER_cert(path.read_text(encoding="ascii"))
    except (OSError, ValueError) as exc:
        raise SourceUnavailableError(
            f"Certificado intermediário ilegível em {path}: {exc}"
        ) from exc
    digest = hashlib.sha256(der).hexdigest()
    if digest != sha256:
        raise SourceUnavailableError(
            f"Certificado {path} não confere com o sha256 fixado (lido {digest}, "
            f"esperado {sha256})."
        )
    return der


def build_ssl_context(intermediates: Sequence[tuple[Path, str]] = ()) -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    for path, sha256 in intermediates:
        ctx.load_verify_locations(cadata=load_pinned_der(path, sha256))
    return ctx
