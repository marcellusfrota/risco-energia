"""Gera o protótipo estático da ficha: HTML + CSS + JS, com os dados embutidos no HTML.

Os dados vão num `<script type="application/json">` para a página abrir direto do disco
(file://), sem servidor. Todo `<` do JSON vira `\\u003c`, então nenhum texto dos dados
consegue fechar o bloco de script.
"""

import json
from datetime import date, timedelta
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from risco_energia_ce.product.reliability import complete_months_end

DATA_PLACEHOLDER = "/*DADOS*/"
ASSETS = ("styles.css", "app.js")
MONTHS_PT = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)


def date_label(d: date) -> str:
    """Data por extenso em pt-BR: '1º de junho de 2026', '30 de abril de 2026'."""
    day = "1º" if d.day == 1 else str(d.day)
    return f"{day} de {MONTHS_PT[d.month - 1]} de {d.year}"


def week_label(start: date) -> str:
    """'7 a 13 de dezembro de 2026', ou com os dois meses quando a semana vira o mês."""
    end = start + timedelta(days=6)
    first = "1º" if start.day == 1 else str(start.day)
    if end.month == start.month:
        return f"{first} a {date_label(end)}"
    return f"{date_label(start)} a {date_label(end)}"


def forecast_meta(
    week_start: date, month_start: date, data_until: date, train_until: date, today: date
) -> dict[str, Any]:
    """Datas da previsão em pt-BR. `train_until` é exclusivo (o ajuste vai até a véspera)."""
    return {
        "gerado_em_rotulo": date_label(today),
        "previsao": {
            "hoje": today.isoformat(),
            "hoje_rotulo": date_label(today),
            "semana_inicio": week_start.isoformat(),
            "semana_rotulo": week_label(week_start),
            "mes_inicio": month_start.isoformat(),
            "mes_rotulo": f"{MONTHS_PT[month_start.month - 1]} de {month_start.year}",
            "dados_ate": data_until.isoformat(),
            "dados_ate_rotulo": date_label(data_until),
            "ajuste_ate_rotulo": date_label(train_until - timedelta(days=1)),
        },
    }


def month_range_label(start: date, end: date) -> str:
    """'julho de 2025 a junho de 2026' ou 'julho a setembro de 2026', para [start, end)."""
    last = end - timedelta(days=1)
    first = MONTHS_PT[start.month - 1]
    if start.year != last.year:
        first = f"{first} de {start.year}"
    if (start.year, start.month) == (last.year, last.month):
        return f"{first} de {last.year}"
    return f"{first} a {MONTHS_PT[last.month - 1]} de {last.year}"


def period_meta(
    sheet: tuple[date, date], profile: tuple[date, date], data_until: date
) -> dict[str, Any]:
    """Períodos da ficha e do padrão dos meses, em pt-BR, para os textos da página.

    `retido_rotulo`: meses já publicados que a ficha ainda não mostra (o holdout, até a
    avaliação final); `None` quando a ficha chega à última data publicada.
    """
    start, end = sheet
    published_end = complete_months_end(data_until)
    held = month_range_label(end, published_end) if end < published_end else None
    return {
        "ficha": {
            "inicio": start.isoformat(),
            "fim_exclusivo": end.isoformat(),
            "rotulo": month_range_label(start, end),
            "retido_rotulo": held,
        },
        "perfil_meses": {
            "anos": profile[1].year - profile[0].year,
            "rotulo": f"{profile[0].year} a {profile[1].year - 1}",
        },
    }


def final_test_meta(
    holdout: dict[str, Any], models: dict[str, str], months: tuple[date, ...]
) -> dict[str, Any]:
    """Resultado do teste final (holdout) para a nota da página: chance média prevista e
    frequência observada, por horizonte, no modelo do produto (rótulo principal, operacional).
    """
    out: dict[str, Any] = {
        "rotulo": month_range_label(min(months), (max(months) + timedelta(days=32)).replace(day=1)),
    }
    for horizon, model in models.items():
        v = holdout["horizontes"]["resultados"][f"{horizon}/operacional/y_k100"]["validacao"]
        out[horizon] = {
            "prevista": round(float(v[model]["media_prevista"]), 3),
            "observada": round(float(v[model]["prevalencia"]), 3),
        }
    return out


def embed_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def render_site(
    data: dict[str, Any], out_dir: Path, template_dir: Traversable | None = None
) -> Path:
    """Escreve index.html (com os dados), styles.css e app.js em `out_dir`."""
    template = template_dir or resources.files("risco_energia_ce.product") / "site"
    html = (template / "index.html").read_text(encoding="utf-8")
    if html.count(DATA_PLACEHOLDER) != 1:
        raise ValueError("O modelo da página precisa ter exatamente um marcador de dados.")
    out_dir.mkdir(parents=True, exist_ok=True)
    index = out_dir / "index.html"
    index.write_text(
        html.replace(DATA_PLACEHOLDER, embed_json(data)), encoding="utf-8", newline="\n"
    )
    for name in ASSETS:
        (out_dir / name).write_bytes((template / name).read_bytes())
    return index
