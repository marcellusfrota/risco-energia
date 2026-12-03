"""Exceções do projeto. Todas herdam de RiscoEnergiaError."""


class RiscoEnergiaError(Exception):
    """Base de todas as exceções do projeto."""


class SourceUnavailableError(RiscoEnergiaError):
    """Uma fonte pública não respondeu como esperado (rede, HTTP ou formato)."""


class CatalogFormatError(RiscoEnergiaError):
    """A resposta de um catálogo não tem a estrutura esperada."""


class DownloadIntegrityError(RiscoEnergiaError):
    """O arquivo baixado não confere com o tamanho anunciado."""


class DiskBudgetError(RiscoEnergiaError):
    """O download ultrapassaria o orçamento de disco ou o espaço livre."""


class DataSchemaError(RiscoEnergiaError):
    """Os dados não têm a coluna ou o formato que o código espera."""
