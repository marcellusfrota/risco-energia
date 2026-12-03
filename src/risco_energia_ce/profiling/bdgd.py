"""Inspeção do File Geodatabase da BDGD, lido direto do .gdb.zip pelo GDAL."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import pyogrio
import pyogrio.raw

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LayerInfo:
    name: str
    geometry_type: str | None
    features: int
    crs: str | None
    fields: list[str]


@dataclass(frozen=True)
class CodeOverlap:
    """Interseção de códigos distintos. Não é taxa de match por registro (F0.4)."""

    interruption_codes: int
    bdgd_codes: int
    in_both: int
    only_interruptions: list[str]
    only_bdgd: int


def list_layers(path: Path) -> list[tuple[str, str | None]]:
    return [
        (str(name), None if geom is None else str(geom)) for name, geom in pyogrio.list_layers(path)
    ]


def layer_info(path: Path, layer: str) -> LayerInfo:
    info = pyogrio.read_info(path, layer=layer)
    return LayerInfo(
        name=layer,
        geometry_type=info.get("geometry_type"),
        features=int(info["features"]),
        crs=info.get("crs"),
        fields=[str(f) for f in info["fields"]],
    )


def read_columns(path: Path, layer: str, columns: list[str]) -> dict[str, list[str]]:
    """Lê colunas de uma camada sem geometria, indexadas pelo nome do campo.

    O pyogrio devolve os campos na ordem da camada, não na ordem pedida; por isso o
    resultado é mapeado pelos nomes que vêm em `meta["fields"]`.
    """
    meta, _, _, field_data = pyogrio.raw.read(
        path, layer=layer, columns=columns, read_geometry=False
    )
    names = [str(f) for f in meta["fields"]]
    result = {
        name: [str(v) for v in values] for name, values in zip(names, field_data, strict=True)
    }
    missing = set(columns) - set(result)
    if missing:
        raise KeyError(f"Campos ausentes em {layer}: {sorted(missing)}")
    logger.info(
        "bdgd.read_columns layer=%s columns=%s rows=%d",
        layer,
        columns,
        len(next(iter(result.values()), [])),
    )
    return result


def read_column(path: Path, layer: str, column: str) -> list[str]:
    """Lê uma coluna de uma camada sem geometria (leitura colunar)."""
    return read_columns(path, layer, [column])[column]


def code_overlap(interruption_codes: Iterable[str], bdgd_codes: Iterable[str]) -> CodeOverlap:
    left = set(interruption_codes)
    right = set(bdgd_codes)
    return CodeOverlap(
        interruption_codes=len(left),
        bdgd_codes=len(right),
        in_both=len(left & right),
        only_interruptions=sorted(left - right),
        only_bdgd=len(right - left),
    )
