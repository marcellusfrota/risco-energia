"""Leitura do vento diário das PCDs da FUNCEME (respostas brutas de `sources/funceme_pcd`).

Cada resposta traz uma série por sensor, com um valor por dia (`AAAA-MM-DD 00:00:00`). A
média diária vem de 24 valores horários, o que sugere dia civil, das 0h às 24h (`HIPÓTESE`).
Sensores escolhidos por prioridade, para cada estação e dia:
- máxima: 30 (máxima a 10 m) > 62 (máxima a 2 m) > 20 (rajada a 2 m);
- média: 31 (média a 10 m) > 50 (velocidade a 10 m) > 18 (velocidade a 2 m).
Estações a 2 m medem vento mais fraco que a 10 m: compare cada estação com o próprio
histórico (percentil), não em m/s absolutos.
"""

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.sources.funceme_pcd import valid_files

logger = logging.getLogger(__name__)

MAX_PRIORITY = ("30", "62", "20")
MEAN_PRIORITY = ("31", "50", "18")
HEIGHT_M = {"30": 10, "31": 10, "50": 10, "62": 2, "20": 2, "18": 2}
# Acima disso é erro de sensor, não vento (o recorde de rajada no Brasil fica bem abaixo).
MAX_PLAUSIBLE_MS = 60.0


@dataclass
class WindCounts:
    arquivos_validos: int
    arquivos_sem_valores: int
    valores_lidos: int
    descartados_nao_numericos: int
    descartados_fora_da_faixa: int
    descartados_repetidos: int
    mantidos: int
    estacoes_com_valor: int
    estacao_dias: int

    def check(self) -> None:
        dropped = (
            self.descartados_nao_numericos
            + self.descartados_fora_da_faixa
            + self.descartados_repetidos
        )
        if self.valores_lidos != self.mantidos + dropped:
            raise DataSchemaError(f"Contagens do vento não fecham: {asdict(self)}")


def read_points(raw_dir: Path, files: list[str]) -> tuple[pd.DataFrame, int]:
    """Pontos (estação, sensor, data, valor bruto) das respostas e quantas vieram vazias."""
    rows: list[tuple[int, str, str, object]] = []
    empty = 0
    for name in files:
        body = json.loads((raw_dir / name).read_text(encoding="utf-8"))
        station = int(name.split("_")[0])
        before = len(rows)
        for series in body["data"]["list"]:
            sensor = str(series["name"])
            for point in series["series"]:
                rows.append((station, sensor, str(point["name"])[:10], point["value"]))
        empty += len(rows) == before
    df = pd.DataFrame(rows, columns=["estacao_id", "sensor", "data", "valor_bruto"])
    return df, empty


def _pick(wide: pd.DataFrame, priority: tuple[str, ...]) -> tuple[pd.Series, pd.Series]:
    value = pd.Series(np.nan, index=wide.index)
    sensor = pd.Series(pd.NA, index=wide.index, dtype="string")
    for s in reversed(priority):  # o de maior prioridade sobrescreve
        if s in wide.columns:
            has = wide[s].notna()
            value[has] = wide.loc[has, s]
            sensor[has] = s
    return value, sensor


def parse_wind(raw_dir: Path, registry: Path) -> tuple[pd.DataFrame, WindCounts]:
    """Tabela estação × dia com vento máximo e médio, e contagens conferidas."""
    files = sorted(valid_files(registry))
    if not files:
        raise DataSchemaError(
            f"Nenhuma resposta válida em {registry}: rode `risco funceme-wind-download`."
        )
    points, empty = read_points(raw_dir, files)
    read = len(points)
    points["valor"] = pd.to_numeric(points["valor_bruto"], errors="coerce")
    non_numeric = points["valor"].isna()
    out_of_range = ~non_numeric & ((points["valor"] < 0) | (points["valor"] > MAX_PLAUSIBLE_MS))
    kept = points[~non_numeric & ~out_of_range]
    dup = kept.duplicated(["estacao_id", "sensor", "data"])
    kept = kept[~dup]
    wide = kept.pivot(index=["estacao_id", "data"], columns="sensor", values="valor")
    vmax, smax = _pick(wide, MAX_PRIORITY)
    vmean, smean = _pick(wide, MEAN_PRIORITY)
    daily = pd.DataFrame(
        {
            "vento_max": vmax,
            "sensor_max": smax,
            "altura_max_m": smax.map(HEIGHT_M).astype("Int64"),
            "vento_medio": vmean,
            "sensor_medio": smean,
        }
    ).reset_index()
    daily = daily[daily["vento_max"].notna() | daily["vento_medio"].notna()]
    daily["data"] = pd.to_datetime(daily["data"]).dt.date
    daily = daily.sort_values(["estacao_id", "data"], ignore_index=True)
    counts = WindCounts(
        arquivos_validos=len(files),
        arquivos_sem_valores=empty,
        valores_lidos=read,
        descartados_nao_numericos=int(non_numeric.sum()),
        descartados_fora_da_faixa=int(out_of_range.sum()),
        descartados_repetidos=int(dup.sum()),
        mantidos=len(kept),
        estacoes_com_valor=int(daily["estacao_id"].nunique()),
        estacao_dias=len(daily),
    )
    counts.check()
    logger.info("wind.parse %s", " ".join(f"{k}={v}" for k, v in asdict(counts).items()))
    return daily, counts


def wind_stations(catalog: Path, station_ids: set[int]) -> pd.DataFrame:
    """Posição e município das estações com vento, do catálogo de PCDs."""
    items = json.loads(catalog.read_text(encoding="utf-8"))["data"]["list"]
    rows: list[dict[str, Any]] = []
    for e in items:
        if int(e["id"]) not in station_ids:
            continue
        coords = (e.get("geom") or {}).get("coordinates") or [None, None]
        rows.append(
            {
                "estacao_id": int(e["id"]),
                "nome": e.get("nome"),
                "municipio_ibge": str(e.get("municipio") or ""),
                "instituicao": e.get("instituicao"),
                "lon": coords[0],
                "lat": coords[1],
                "dt_inicio_ativ": e.get("dt_inicio_ativ"),
                "dt_ult_atual": e.get("dt_ult_atual"),
            }
        )
    return pd.DataFrame(rows).sort_values("estacao_id", ignore_index=True)


def station_percentiles(daily: pd.DataFrame, train_end: str, min_days: int = 180) -> pd.DataFrame:
    """Percentil do vento máximo de cada dia no histórico de treino da própria estação.

    A referência usa só dias anteriores a `train_end`, para não vazar a distribuição da
    validação nem do holdout. Estações com menos de `min_days` dias de referência ficam sem
    percentil.
    """
    out = daily[["estacao_id", "data", "vento_max"]].copy()
    out["vento_pct"] = np.nan
    cut = pd.Timestamp(train_end).date()
    for _, g in out.groupby("estacao_id"):
        ref = np.sort(g.loc[(g["data"] < cut) & g["vento_max"].notna(), "vento_max"].to_numpy())
        if len(ref) < min_days:
            continue
        v = g["vento_max"].to_numpy()
        pct = np.searchsorted(ref, v, side="right") / len(ref)
        out.loc[g.index, "vento_pct"] = np.where(np.isnan(v), np.nan, pct)
    logger.info(
        "wind.percentiles stations_with_reference=%d",
        out.groupby("estacao_id")["vento_pct"].count().gt(0).sum(),
    )
    return out
