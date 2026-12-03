"""Leitura de `postos.zip` (FUNCEME): um .txt por posto, uma linha por mês, 31 colunas de dia.

Semântica dos códigos, medida no retrato de 2026-11-30 (nenhum dicionário oficial foi
encontrado; detalhes em `reports/c2_funceme_chuva.md`):
- 888 marca dia inexistente (ex.: 30/02). Aparece também em poucas datas válidas, onde é
  tratado como ausente.
- 999 só aparece em datas válidas e é tratado como ausente (`HIPÓTESE` forte: nos meses sem
  999, a coluna `Total` é exatamente a soma dos dias).

Convenção de horário (`CONFIRMADO_EM_DADOS`, D-009): o valor do dia D é a chuva acumulada
das 7h de D−1 às 7h de D (hora local). Com `as_of` às 00:00 do dia D, só leituras até o dia
D−1 do arquivo podem virar feature; a do dia D termina às 7h, depois do `as_of`.
"""

import io
import logging
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from risco_energia_ce.errors import DataSchemaError

logger = logging.getLogger(__name__)

DAY_COLUMNS = tuple(f"Dia{i}" for i in range(1, 32))
META_COLUMNS = ("Municipios", "Postos", "Latitude", "Longitude", "Anos", "Meses", "Total")
MISSING_CODE = 999.0
NONEXISTENT_DAY_CODE = 888.0
TOTAL_TOLERANCE_MM = 0.15
# Caixa do Ceará com folga. Coordenadas fora dela (há postos em 0, 0) ficam sem posição.
CE_LAT_RANGE = (-8.5, -2.0)
CE_LON_RANGE = (-42.0, -36.5)

STATUS_OK = "ok"
STATUS_MISSING_999 = "ausente_999"
STATUS_MISSING_888 = "ausente_888"
STATUS_NON_NUMERIC = "ausente_nao_numerico"
STATUS_OUT_OF_RANGE = "ausente_fora_da_faixa"


@dataclass
class RainCounts:
    arquivos: int
    arquivos_vazios: int
    linhas_mes: int
    celulas_dia: int
    descartadas_data_inexistente: int
    inexistentes_sem_codigo_888: int
    mantidas_validas: int
    mantidas_ausentes_999: int
    mantidas_ausentes_888: int
    mantidas_ausentes_nao_numericas: int
    mantidas_ausentes_fora_da_faixa: int
    meses_sem_ausencia: int
    meses_total_inconsistente: int
    postos: int
    postos_coordenada_invalida: int

    def check(self) -> None:
        kept = (
            self.mantidas_validas
            + self.mantidas_ausentes_999
            + self.mantidas_ausentes_888
            + self.mantidas_ausentes_nao_numericas
            + self.mantidas_ausentes_fora_da_faixa
        )
        if self.celulas_dia != self.descartadas_data_inexistente + kept:
            raise DataSchemaError(f"Contagens da chuva não fecham: {asdict(self)}")
        if self.celulas_dia != self.linhas_mes * len(DAY_COLUMNS):
            raise DataSchemaError("Células de dia ≠ linhas × 31.")


@dataclass(frozen=True)
class RainTables:
    stations: pd.DataFrame
    daily: pd.DataFrame
    counts: RainCounts


def _read_members(zip_path: Path) -> tuple[pd.DataFrame, int, list[str]]:
    frames: list[pd.DataFrame] = []
    empty: list[str] = []
    with zipfile.ZipFile(zip_path) as zf:
        names = sorted(i.filename for i in zf.infolist() if not i.is_dir())
        for name in names:
            stem = Path(name).stem
            if not stem.isdigit():
                raise DataSchemaError(f"Membro inesperado em {zip_path.name}: {name}")
            try:
                df = pd.read_csv(io.BytesIO(zf.read(name)), sep=";", encoding="utf-8", dtype=str)
            except UnicodeDecodeError as exc:
                raise DataSchemaError(f"{name} não está em UTF-8: {exc}") from exc
            missing = [c for c in (*META_COLUMNS, *DAY_COLUMNS) if c not in df.columns]
            if missing:
                raise DataSchemaError(f"{name} sem as colunas {missing}")
            if df.empty:
                empty.append(name)
                continue
            df.insert(0, "posto_id", int(stem))
            frames.append(df[["posto_id", *META_COLUMNS, *DAY_COLUMNS]])
    if not frames:
        raise DataSchemaError(f"{zip_path} não tem nenhum posto com dados.")
    return pd.concat(frames, ignore_index=True), len(names), empty


def _stations(wide: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    meta_cols = ["Municipios", "Postos", "Latitude", "Longitude"]
    per_posto = wide.groupby("posto_id")[meta_cols].nunique()
    inconsistent = per_posto[(per_posto > 1).any(axis=1)]
    if len(inconsistent):
        raise DataSchemaError(
            f"Postos com mais de um nome ou coordenada: {inconsistent.index.tolist()[:10]}"
        )
    years = wide.groupby("posto_id")["Anos"].agg(["min", "max"])
    st = wide.drop_duplicates("posto_id").set_index("posto_id")[meta_cols]
    st = st.join(years).reset_index()
    lat = pd.to_numeric(st["Latitude"], errors="coerce")
    lon = pd.to_numeric(st["Longitude"], errors="coerce")
    valid = lat.between(*CE_LAT_RANGE) & lon.between(*CE_LON_RANGE)
    out = pd.DataFrame(
        {
            "posto_id": st["posto_id"].astype("int32"),
            "municipio": st["Municipios"],
            "posto": st["Postos"],
            "lat": lat.where(valid),
            "lon": lon.where(valid),
            "coordenada_valida": valid,
            "primeiro_ano": st["min"].astype("int16"),
            "ultimo_ano": st["max"].astype("int16"),
        }
    )
    return out.sort_values("posto_id", ignore_index=True), int((~valid).sum())


def parse_rain_zip(zip_path: Path) -> RainTables:
    """Lê o retrato inteiro e devolve postos, chuva diária (formato longo) e contagens."""
    wide, n_files, empty = _read_members(zip_path)
    for col in ("Anos", "Meses"):
        wide[col] = pd.to_numeric(wide[col], errors="raise").astype("int16")
    dup = wide.duplicated(["posto_id", "Anos", "Meses"])
    if dup.any():
        raise DataSchemaError(f"{int(dup.sum())} linhas repetidas de (posto, ano, mês).")
    stations, bad_coords = _stations(wide)

    vals = wide[list(DAY_COLUMNS)].apply(pd.to_numeric, errors="coerce").to_numpy(np.float64)
    first = pd.to_datetime({"year": wide["Anos"], "month": wide["Meses"], "day": 1})
    month_len = first.dt.days_in_month.to_numpy()
    exists = np.arange(1, 32)[None, :] <= month_len[:, None]

    is_nan = np.isnan(vals)
    is_999 = vals == MISSING_CODE
    is_888 = vals == NONEXISTENT_DAY_CODE
    out_of_range = ~is_nan & ~is_999 & ~is_888 & ((vals < 0) | (vals >= NONEXISTENT_DAY_CODE))
    ok = exists & ~is_nan & ~is_999 & ~is_888 & ~out_of_range

    status = np.full(vals.shape, STATUS_OK, dtype=object)
    status[is_999] = STATUS_MISSING_999
    status[is_888] = STATUS_MISSING_888
    status[is_nan] = STATUS_NON_NUMERIC
    status[out_of_range] = STATUS_OUT_OF_RANGE

    complete_month = (ok | ~exists).all(axis=1)
    month_sum = np.where(ok, vals, 0.0).sum(axis=1)
    total = pd.to_numeric(wide["Total"], errors="coerce").to_numpy(np.float64)
    inconsistent = complete_month & ~(np.abs(month_sum - total) <= TOTAL_TOLERANCE_MM)

    rows, cols = np.nonzero(exists)
    dates = first.to_numpy()[rows] + pd.to_timedelta(cols, unit="D").to_numpy()
    daily = pd.DataFrame(
        {
            "posto_id": wide["posto_id"].to_numpy()[rows].astype("int32"),
            "data": pd.Series(dates).astype("date32[pyarrow]"),
            "mm": np.where(ok, vals, np.nan)[rows, cols].astype("float32"),
            "status": pd.Categorical(status[rows, cols]),
        }
    ).sort_values(["posto_id", "data"], ignore_index=True)

    counts = RainCounts(
        arquivos=n_files,
        arquivos_vazios=len(empty),
        linhas_mes=len(wide),
        celulas_dia=int(vals.size),
        descartadas_data_inexistente=int((~exists).sum()),
        inexistentes_sem_codigo_888=int((~exists & ~is_888).sum()),
        mantidas_validas=int(ok.sum()),
        mantidas_ausentes_999=int((exists & is_999).sum()),
        mantidas_ausentes_888=int((exists & is_888).sum()),
        mantidas_ausentes_nao_numericas=int((exists & is_nan).sum()),
        mantidas_ausentes_fora_da_faixa=int((exists & out_of_range).sum()),
        meses_sem_ausencia=int(complete_month.sum()),
        meses_total_inconsistente=int(inconsistent.sum()),
        postos=len(stations),
        postos_coordenada_invalida=bad_coords,
    )
    counts.check()
    logger.info("funceme.parse %s", " ".join(f"{k}={v}" for k, v in asdict(counts).items()))
    return RainTables(stations=stations, daily=daily, counts=counts)


def write_rain_tables(tables: RainTables, daily_path: Path, stations_path: Path) -> None:
    daily_path.parent.mkdir(parents=True, exist_ok=True)
    tables.daily.to_parquet(daily_path, index=False)
    tables.stations.to_parquet(stations_path, index=False)


def counts_dict(counts: RainCounts) -> dict[str, Any]:
    return asdict(counts)
