"""Modelos do manifesto de fontes."""

from dataclasses import dataclass, field
from enum import StrEnum


class Evidence(StrEnum):
    """Classes de afirmação do SPECS §2."""

    CONFIRMED_IN_DATA = "CONFIRMADO_EM_DADOS"
    DOCUMENTED = "DOCUMENTADO"
    HYPOTHESIS = "HIPÓTESE"
    NOT_VERIFIED = "NÃO_VERIFICADO"


class Role(StrEnum):
    DATA = "data"
    DICTIONARY = "dictionary"


class Selection(StrEnum):
    """Se o recurso entra no plano de download da Fase 0."""

    SELECTED = "selected"
    OPTIONAL = "optional"
    LISTED = "listed"


@dataclass(frozen=True)
class CatalogResource:
    """Recurso como o catálogo o descreve, antes de qualquer verificação."""

    resource_id: str
    name: str
    format: str
    url: str
    size_bytes: int | None
    last_modified: str | None
    reference_date: str | None = None


@dataclass(frozen=True)
class HttpCheck:
    """Resultado de um HEAD (ou GET de 1 byte) no URL do recurso."""

    status_code: int
    content_length: int | None
    accept_ranges: bool
    content_type: str | None
    filename: str | None
    checked_at: str


@dataclass(frozen=True)
class ManifestResource:
    resource_id: str
    name: str
    format: str
    role: Role
    year: int | None
    reference_date: str | None
    url: str
    size_bytes_catalog: int | None
    last_modified: str | None
    selection: Selection
    http: HttpCheck | None

    @property
    def size_bytes(self) -> int | None:
        """Tamanho confirmado por HTTP quando houver; senão, o do catálogo."""
        if self.http is not None and self.http.content_length is not None:
            return self.http.content_length
        return self.size_bytes_catalog


@dataclass(frozen=True)
class SourceEntry:
    source_id: str
    title: str
    catalog: str
    catalog_url: str
    license: str | None
    discovery_method: str
    evidence: Evidence
    notes: list[str] = field(default_factory=list)
    resources: list[ManifestResource] = field(default_factory=list)


@dataclass(frozen=True)
class SourcesManifest:
    generated_at: str
    tool_version: str
    disk_budget_bytes: int
    sources: list[SourceEntry]
