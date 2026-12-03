"""Leitura da tabela do RONI na página do CPC."""

from pathlib import Path

import pytest

from risco_energia_ce.errors import DataSchemaError
from risco_energia_ce.sources.cpc_roni import latest_roni_page, parse_roni_table

PAGE = """
<p>Warm value: RONI greater than 0.5 degrees Celsius.</p>
<table>
<tr><td>Year</td><td>DJF</td><td>JFM</td><td>FMA</td><td>MAM</td><td>AMJ</td><td>MJJ</td>
<td>JJA</td><td>JAS</td><td>ASO</td><td>SON</td><td>OND</td><td>NDJ</td></tr>
<tr><td>2025</td><td>-1.1</td><td>-0.8</td><td>-0.7</td><td>-0.5</td><td>-0.5</td><td>-0.4</td>
<td>-0.4</td><td>-0.6</td><td>-0.8</td><td>-0.9</td><td>-1.0</td><td>-1.0</td></tr>
<tr><td>2026</td><td>-0.9</td><td>-0.8</td><td>-0.4</td><td>0.0</td><td>0.5</td></tr>
</table>
"""


def test_parse_roni_table_maps_seasons_to_center_month() -> None:
    df = parse_roni_table(PAGE)
    assert len(df) == 12 + 5
    first = df.iloc[0]
    assert (first["ano"], first["mes"], first["estacao"], first["roni"]) == (2025, 1, "DJF", -1.1)
    last = df.iloc[-1]
    assert (last["ano"], last["mes"], last["estacao"], last["roni"]) == (2026, 5, "AMJ", 0.5)


def test_parse_roni_table_rejects_page_without_table() -> None:
    with pytest.raises(DataSchemaError):
        parse_roni_table("<p>sem tabela</p>")


def test_latest_roni_page(tmp_path: Path) -> None:
    for name in ("roni_2026-11-01.html", "roni_2026-12-01.html"):
        (tmp_path / name).write_text(PAGE, encoding="utf-8")
    assert latest_roni_page(tmp_path).name == "roni_2026-12-01.html"
    with pytest.raises(DataSchemaError):
        latest_roni_page(tmp_path / "vazio")
