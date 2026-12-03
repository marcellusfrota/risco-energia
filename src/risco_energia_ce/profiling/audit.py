"""F0.2: junta perfil, diff de esquema, unidade de observação e inspeção da BDGD."""

import logging
from dataclasses import dataclass
from pathlib import Path

import duckdb

from risco_energia_ce.ingestion.download import DownloadRecord
from risco_energia_ce.ingestion.interruptions import ExtractCounts, exact_duplicate_ratio
from risco_energia_ce.normalization.schema_map import SCHEMAS
from risco_energia_ce.profiling import bdgd
from risco_energia_ce.profiling.columns import (
    TableProfile,
    describe,
    parquet_relation,
    profile_relation,
)
from risco_energia_ce.profiling.observation_unit import (
    ObservationUnitMetrics,
    distinct_feeders,
    observation_unit_metrics,
)
from risco_energia_ce.profiling.schema_diff import SchemaDiff, diff_schemas

logger = logging.getLogger(__name__)

# Camadas da BDGD relevantes para a junção (F0.4) e a geografia (F0.5).
BDGD_KEY_LAYERS = ("CTMT", "SSDMT", "CONJ", "SUB", "UNTRMT")


@dataclass(frozen=True)
class YearInputs:
    year: int
    raw: DownloadRecord
    raw_path: Path
    interim_path: Path
    extract_counts: ExtractCounts


@dataclass(frozen=True)
class BdgdInspection:
    record: DownloadRecord
    layers: list[tuple[str, str | None]]
    key_layers: list[bdgd.LayerInfo]
    feeder_overlap: bdgd.CodeOverlap


@dataclass(frozen=True)
class SchemaAudit:
    years: list[YearInputs]
    raw_schemas: dict[int, list[tuple[str, str]]]
    national_rows: dict[int, tuple[int, int]]
    diff: SchemaDiff
    profiles: dict[int, TableProfile]
    units: dict[int, ObservationUnitMetrics]
    bdgd: BdgdInspection | None


def run_schema_audit(
    con: duckdb.DuckDBPyConnection,
    years: list[YearInputs],
    bdgd_record: DownloadRecord | None,
    bdgd_path: Path | None,
) -> SchemaAudit:
    if len(years) != 2:
        raise ValueError("O diff de esquema compara exatamente dois anos.")
    raw_schemas: dict[int, list[tuple[str, str]]] = {}
    national: dict[int, tuple[int, int]] = {}
    profiles: dict[int, TableProfile] = {}
    units: dict[int, ObservationUnitMetrics] = {}
    feeders: set[str] = set()

    for y in years:
        raw_schemas[y.year] = describe(con, parquet_relation(y.raw_path))
        national[y.year] = exact_duplicate_ratio(con, y.raw_path)
        interim = parquet_relation(y.interim_path)
        profiles[y.year] = profile_relation(con, interim, f"Enel CE {y.year}", y.interim_path.name)
        units[y.year] = observation_unit_metrics(con, interim, SCHEMAS[y.year])
        feeders |= distinct_feeders(con, interim, SCHEMAS[y.year])

    old, new = years[0].year, years[1].year
    diff = diff_schemas(raw_schemas[old], raw_schemas[new])

    inspection: BdgdInspection | None = None
    if bdgd_record is not None and bdgd_path is not None:
        layers = bdgd.list_layers(bdgd_path)
        available = {name for name, _ in layers}
        key = [bdgd.layer_info(bdgd_path, name) for name in BDGD_KEY_LAYERS if name in available]
        ctmt_codes = bdgd.read_column(bdgd_path, "CTMT", "COD_ID")
        inspection = BdgdInspection(
            record=bdgd_record,
            layers=layers,
            key_layers=key,
            feeder_overlap=bdgd.code_overlap(feeders, ctmt_codes),
        )
    logger.info("audit.done years=%s bdgd=%s", [y.year for y in years], inspection is not None)
    return SchemaAudit(years, raw_schemas, national, diff, profiles, units, inspection)
