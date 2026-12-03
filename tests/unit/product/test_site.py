"""Protótipo: dados agregados (privacidade, médias, frações) e geração da página."""

import json
import re
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from risco_energia_ce.product.site import (
    DATA_PLACEHOLDER,
    date_label,
    embed_json,
    final_test_meta,
    forecast_meta,
    month_range_label,
    period_meta,
    render_site,
    week_label,
)
from risco_energia_ce.product.site_data import build_site_data, highlights

CIRCUITS = pd.DataFrame(
    {
        "alimentador": ["A1", "A2", "A3", "B1", "Z9"],
        "municipio_ibge": ["2304400", "2304400", "2304400", "2300101", None],
        "uc_total": [1000.0, 3000.0, 10.0, 800.0, 500.0],
        "horas_por_uc": [10.0, 2.0, 99.0, 30.0, 5.0],
        "interrupcoes_por_uc": [5.0, 1.0, 9.0, 12.0, 1.0],
        "dias_relevantes": [20, 3, 1, 50, 2],
    }
)
MUNICIPALITIES = pd.DataFrame(
    {
        "municipio_ibge": ["2304400", "2300101"],
        "circuitos": [3, 1],
        "uc_total": [4010.0, 800.0],
        "horas_por_uc": [4.2, 30.0],
        "interrupcoes_por_uc": [2.0, 12.0],
    }
)
FORECASTS = {
    "semana": pd.DataFrame(
        {"alimentador": ["A1", "A2", "A3", "B1", "Z9"], "probabilidade": [0.5, 0.1, 0.9, 0.6, 0.2]}
    ),
    "mes": pd.DataFrame(
        {"alimentador": ["A1", "A2", "A3", "B1", "Z9"], "probabilidade": [0.9, 0.4, 1.0, 0.95, 0.5]}
    ),
}
MONTHLY = pd.DataFrame(
    {
        "municipio_ibge": ["2304400", "2304400", "2300101"],
        "chave": [1, 2, 1],
        "uc_horas": [30.0, 10.0, 5.0],
    }
)
CAUSES = pd.DataFrame(
    {
        "municipio_ibge": ["2304400", "2304400", "2300101"],
        "chave": ["Meio ambiente", "Outras", "Terceiros"],
        "uc_horas": [3.0, 1.0, 2.0],
    }
)


def build() -> dict:
    return build_site_data(
        CIRCUITS,
        MUNICIPALITIES,
        {"2304400": "Fortaleza", "2300101": "Abaiara"},
        FORECASTS,
        MONTHLY,
        CAUSES,
        {"simulacao": {}},
        min_uc=50,
    )


def test_small_circuits_are_hidden_and_weighted_means() -> None:
    d = build()
    fortaleza = next(m for m in d["municipios"] if m["codigo"] == "2304400")
    rows = {c["codigo"]: c for c in fortaleza["lista_circuitos"]}
    assert rows["A3"] == {"codigo": "A3", "oculto": True}  # 10 UCs: sem números
    assert rows["A1"]["horas"] == 10.0 and rows["A1"]["chance_semana"] == 0.5
    # Média ponderada por UC inclui o circuito pequeno (agregado não expõe ninguém).
    assert fortaleza["chance_semana"] == pytest.approx(
        (0.5 * 1000 + 0.1 * 3000 + 0.9 * 10) / 4010, abs=1e-3
    )
    assert fortaleza["nome"] == "Fortaleza" and fortaleza["posicao"] == 2
    assert fortaleza["meses"][:2] == [0.75, 0.25] and sum(fortaleza["meses"]) == pytest.approx(1)
    assert fortaleza["causas"] == [
        0.75,
        0.0,
        0.0,
        0.25,
    ]  # Meio ambiente, Próprias, Terceiros, Outras
    # O circuito sem município (Z9) fica fora de tudo.
    assert d["estado"]["circuitos"] == 4
    assert d["estado"]["meses"][0] == pytest.approx(35 / 45, abs=1e-4)


def test_embed_json_cannot_close_the_script_block() -> None:
    out = embed_json({"nome": "</script><script>alert(1)</script>"})
    assert "</" not in out and "<" not in out
    assert json.loads(out)["nome"].startswith("</script>")


def test_render_site_writes_assets(tmp_path: Path) -> None:
    index = render_site({"municipios": [], "texto": "<b>"}, tmp_path / "site")
    html = index.read_text(encoding="utf-8")
    assert DATA_PLACEHOLDER not in html and '"texto":"\\u003cb>"' in html
    assert (tmp_path / "site" / "app.js").exists() and (tmp_path / "site" / "styles.css").exists()


def test_date_labels() -> None:
    assert date_label(date(2026, 6, 1)) == "1º de junho de 2026"
    assert week_label(date(2026, 12, 7)) == "7 a 13 de dezembro de 2026"
    assert week_label(date(2026, 6, 29)) == "29 de junho de 2026 a 5 de julho de 2026"
    meta = forecast_meta(
        date(2026, 12, 7), date(2026, 12, 1), date(2026, 9, 30), date(2026, 7, 1), date(2026, 12, 1)
    )["previsao"]
    assert meta["mes_rotulo"] == "dezembro de 2026" and meta["mes_inicio"] == meta["hoje"]
    assert meta["dados_ate_rotulo"] == "30 de setembro de 2026"
    assert meta["ajuste_ate_rotulo"] == "30 de junho de 2026"  # fim exclusivo menos um dia


def test_period_labels_and_held_months() -> None:
    assert month_range_label(date(2025, 7, 1), date(2026, 7, 1)) == (
        "julho de 2025 a junho de 2026"
    )
    assert month_range_label(date(2026, 7, 1), date(2026, 10, 1)) == "julho a setembro de 2026"
    assert month_range_label(date(2026, 9, 1), date(2026, 10, 1)) == "setembro de 2026"
    meta = period_meta(
        (date(2025, 7, 1), date(2026, 7, 1)),
        (date(2018, 1, 1), date(2026, 1, 1)),
        date(2026, 9, 30),
    )
    assert meta["ficha"]["rotulo"] == "julho de 2025 a junho de 2026"
    assert meta["ficha"]["retido_rotulo"] == "julho a setembro de 2026"
    assert meta["perfil_meses"] == {"anos": 8, "rotulo": "2018 a 2025"}
    # Ficha até a última data publicada: nada retido (mês incompleto não conta como retido).
    free = period_meta(
        (date(2025, 9, 1), date(2026, 9, 1)),
        (date(2018, 1, 1), date(2026, 1, 1)),
        date(2026, 9, 15),
    )
    assert free["ficha"]["retido_rotulo"] is None


def test_final_test_meta_reads_the_product_model() -> None:
    def res(pred: float, obs: float) -> dict:
        return {"validacao": {"J1": {"media_prevista": pred, "prevalencia": obs}}}

    holdout = {
        "horizontes": {
            "resultados": {
                "semana/operacional/y_k100": res(0.3604, 0.3759),
                "mes/operacional/y_k100": res(0.6931, 0.7297),
            }
        }
    }
    months = (date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1))
    meta = final_test_meta(holdout, {"semana": "J1", "mes": "J1"}, months)
    assert meta["rotulo"] == "julho a setembro de 2026"
    assert meta["mes"] == {"prevista": 0.693, "observada": 0.73}


def test_highlights_peak_month_rainy_season_and_main_cause() -> None:
    months = [0.1, 0.1, 0.3, 0.1, 0.1] + [0.0] * 7
    assert highlights(months, [0.2, 0.5, 0.2, 0.1]) == {
        "mes_pico": 3,
        "frac_quadra_chuvosa": 0.6,  # fevereiro a maio
        "causa_principal": 1,
    }
    assert highlights([0.0] * 12, [0.0] * 4) == {
        "mes_pico": None,
        "frac_quadra_chuvosa": 0.0,
        "causa_principal": None,
    }


def test_site_data_adds_highlights_rankings_and_cause_texts() -> None:
    d = build()
    fortaleza = next(m for m in d["municipios"] if m["codigo"] == "2304400")
    abaiara = next(m for m in d["municipios"] if m["codigo"] == "2300101")
    assert fortaleza["mes_pico"] == 1 and fortaleza["frac_quadra_chuvosa"] == 0.25
    assert fortaleza["causa_principal"] == 0 and abaiara["causa_principal"] == 2
    assert [c["codigo"] for c in d["estado"]["menos_horas"]] == ["2304400", "2300101"]
    assert d["estado"]["mais_horas"][0] == {"codigo": "2300101", "nome": "Abaiara", "horas": 30.0}
    assert d["estado"]["mes_pico"] == 1
    assert [t["nome"] for t in d["textos_causas"]] == [
        "Natureza",
        "Problemas na própria rede",
        "Ações de terceiros",
        "Outras causas",
    ]
    assert d["textos_causas"][0]["origem"] == "da natureza"


GOOGLE_FONTS = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")


def test_page_loads_only_google_fonts_from_outside(tmp_path: Path) -> None:
    """D-027: as fontes vêm do Google Fonts; nenhum outro recurso externo."""
    index = render_site({"municipios": []}, tmp_path / "site")
    html = index.read_text(encoding="utf-8")
    css = (tmp_path / "site" / "styles.css").read_text(encoding="utf-8")
    js = (tmp_path / "site" / "app.js").read_text(encoding="utf-8")
    assert "http://" not in css and "https://" not in css
    assert re.findall(r"https?://[^'\"\s)]+", js) == ["http://www.w3.org/2000/svg"]
    urls = list(re.finditer(r"https?://[^\"'\s>]+", html))
    assert any(m.group(0).startswith(GOOGLE_FONTS[0]) for m in urls)
    for match in urls:  # fora as fontes, endereço externo só como link (<a href>)
        before = html[max(0, match.start() - 9) : match.start()]
        assert match.group(0).startswith(GOOGLE_FONTS) or before == '<a href="', match.group(0)
