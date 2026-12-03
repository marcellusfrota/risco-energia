"""Temperatura do ar diária das PCDs da FUNCEME (D-029), lida das respostas brutas.

Sensores: 2 (temperatura do ar a 2 m, média do dia) e 3 (máxima do dia a 2 m). Valores fora
de −5 °C a 50 °C são erro de sensor no Ceará e ficam de fora, contados.
"""

import logging
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.ingestion.funceme_wind import read_points
from risco_energia_ce.sources.funceme_pcd import valid_files

logger = logging.getLogger(__name__)

MEAN_SENSOR = "2"
MAX_SENSOR = "3"
PLAUSIBLE_C = (-5.0, 50.0)


@dataclass
class TemperatureCounts:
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
            raise DataSchemaError(f"Contagens da temperatura não fecham: {asdict(self)}")


def parse_temperature(raw_dir: Path, registry: Path) -> tuple[pd.DataFrame, TemperatureCounts]:
    """Tabela estação × dia com a temperatura média e a máxima, e contagens conferidas."""
    files = sorted(valid_files(registry))
    if not files:
        raise DataSchemaError(
            f"Nenhuma resposta válida em {registry}: rode `risco funceme-temp-download`."
        )
    points, empty = read_points(raw_dir, files)
    points = points[points["sensor"].isin([MEAN_SENSOR, MAX_SENSOR])]
    read = len(points)
    points = points.assign(valor=pd.to_numeric(points["valor_bruto"], errors="coerce"))
    non_numeric = points["valor"].isna()
    out_of_range = ~non_numeric & ~points["valor"].between(*PLAUSIBLE_C)
    kept = points[~non_numeric & ~out_of_range]
    dup = kept.duplicated(["estacao_id", "sensor", "data"])
    kept = kept[~dup]
    wide = kept.pivot(index=["estacao_id", "data"], columns="sensor", values="valor").reindex(
        columns=[MEAN_SENSOR, MAX_SENSOR]
    )
    daily = pd.DataFrame(
        {"temp_media": wide[MEAN_SENSOR], "temp_max": wide[MAX_SENSOR]}, index=wide.index
    ).reset_index()
    daily["data"] = pd.to_datetime(daily["data"]).dt.date
    daily = daily.sort_values(["estacao_id", "data"], ignore_index=True)
    counts = TemperatureCounts(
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
    logger.info("temperature.parse %s", asdict(counts))
    return daily, counts
