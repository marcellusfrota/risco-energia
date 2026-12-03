"""Índice RONI do CPC/NOAA (contexto ENSO, D-010), lido da página HTML salva.

A página traz uma linha por ano com até 12 estações de 3 meses (DJF … NDJ). Cada estação é
atribuída ao mês do meio: DJF → janeiro, JFM → fevereiro, …, NDJ → dezembro. O ano corrente
vem incompleto (só as estações já fechadas).
"""

import re
from pathlib import Path

import pandas as pd

from risco_energia_ce.errors import DataSchemaError

SEASONS = ("DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ")
_ROW_RE = re.compile(r"\b((?:19|20)\d\d)((?:\s+-?\d+\.\d+){1,12})(?=\s|$)")


def parse_roni_table(html: str) -> pd.DataFrame:
    """Linhas `ano, mes, estacao, roni` da tabela da página (um valor por estação)."""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"\s+", " ", text)
    by_year: dict[int, list[float]] = {}
    for year, values in _ROW_RE.findall(text):
        numbers = [float(v) for v in values.split()]
        # Se o ano aparecer mais de uma vez (texto solto), fica a linha mais longa da tabela.
        if len(numbers) > len(by_year.get(int(year), [])):
            by_year[int(year)] = numbers
    rows = [
        {"ano": year, "mes": i + 1, "estacao": SEASONS[i], "roni": value}
        for year, numbers in by_year.items()
        for i, value in enumerate(numbers)
    ]
    if not rows:
        raise DataSchemaError("Nenhuma linha do RONI na página do CPC.")
    return pd.DataFrame(rows).sort_values(["ano", "mes"], ignore_index=True)


def latest_roni_page(directory: Path) -> Path:
    """A página salva mais recente (`roni_AAAA-MM-DD.html`)."""
    pages = sorted(directory.glob("roni_*.html"))
    if not pages:
        raise DataSchemaError(
            f"Nenhuma página do RONI em {directory}: "
            "salve a página do CPC como roni_AAAA-MM-DD.html."
        )
    return pages[-1]
