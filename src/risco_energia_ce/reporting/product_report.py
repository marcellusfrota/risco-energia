"""Relatório da ficha de confiabilidade (D-013)."""

from typing import Any

from risco_energia_ce.reporting.fmt import n, pct

MONTHS = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def _f(x: float | None, digits: int = 1) -> str:
    if x is None or x != x:
        return "—"
    return f"{x:.{digits}f}".replace(".", ",")


def _q_row(name: str, q: dict[str, float], digits: int = 1) -> str:
    return (
        f"| {name} | "
        + " | ".join(_f(q[k], digits) for k in ("p10", "p25", "p50", "p75", "p90"))
        + " |"
    )


def render_product_report(p: dict[str, Any]) -> str:
    s, prof = p["resumo"], p["perfil_estado"]
    start, end = p["periodo"]
    lines = [
        f"# Ficha de confiabilidade — período [{start}, {end})",
        "",
        "Gerado por `risco reliability-sheet`. Núcleo do produto (SPECS §1, D-013). "
        "Indicadores **no estilo** DEC/FEC, com interrupções não programadas e as unidades "
        "consumidoras (UCs) da BDGD 2025-12-31. **Não são os indicadores oficiais da ANEEL** "
        "(sem expurgos nem duração mínima). Estimativas, não comunicação oficial.",
        "",
        "## 1. Cobertura",
        "",
        f"- Circuitos com rede: {n(s['circuitos'])}; com UCs na BDGD: {n(s['circuitos_com_uc'])}.",
        f"- Circuitos sem município (sem trecho com código IBGE em "
        f"[{p['periodo_municipio'][0]}, {p['periodo_municipio'][1]})): "
        f"{n(s['circuitos_sem_municipio'])}.",
        f"- Municípios: {n(s['municipios'])} (código IBGE; nomes ainda não incorporados).",
        "",
        "## 2. Distribuição entre circuitos",
        "",
        "| Indicador por circuito | p10 | p25 | p50 | p75 | p90 |",
        "|---|---|---|---|---|---|",
        _q_row("Horas sem energia por consumidor no ano", s["horas_por_uc_circuitos"]),
        _q_row("Interrupções por consumidor no ano", s["interrupcoes_por_uc_circuitos"]),
        _q_row(
            "Dias com interrupção relevante (≥ 100 afetados) no circuito",
            s["dias_relevantes_circuitos"],
            0,
        ),
        _q_row("Horas por consumidor, por município", s["horas_por_uc_municipios"]),
        "",
        f"Média ponderada por consumidor no estado: {_f(s['media_ponderada_por_uc']['horas'])} "
        f"horas e {_f(s['media_ponderada_por_uc']['interrupcoes'], 2)} interrupções por ano.",
        "",
        "## 3. Quando e por quê (estado)",
        "",
        "| Mês | " + " | ".join(MONTHS[m["mes"] - 1] for m in prof["por_mes"]) + " |",
        "|---|" + "---|" * len(prof["por_mes"]),
        "| % das horas-consumidor | "
        + " | ".join(pct(m["frac_uc_horas"], 1) for m in prof["por_mes"])
        + " |",
        "",
        "| Grupo de causa | % das horas-consumidor | % dos trechos |",
        "|---|---|---|",
        *(
            f"| {c['causa']} | {pct(c['frac_uc_horas'], 1)} | {pct(c['frac_trechos'], 1)} |"
            for c in prof["por_causa"]
        ),
    ]
    k = s["ranking_min_uc"]
    for title, key in (("piores", "circuitos_piores"), ("melhores", "circuitos_melhores")):
        lines += [
            "",
            f"## {'4' if title == 'piores' else '5'}. Os 10 circuitos {title} "
            f"(horas por consumidor; só circuitos com ≥ {n(k)} UCs)",
            "",
            "| Circuito | Município (IBGE) | UCs | Horas/UC | Interrupções/UC | Dias relevantes | "
            "Causa principal (horas) |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in s[key]:
            lines.append(
                f"| {r['alimentador']} | {r['municipio_ibge'] or '—'} | {n(r['uc_total'])} | "
                f"{_f(r['horas_por_uc'])} | {_f(r['interrupcoes_por_uc'], 2)} | "
                f"{n(r['dias_relevantes'])} | {r['causa_principal'] or '—'} |"
            )
    lines += [
        "",
        "## 6. Municípios extremos (horas por consumidor)",
        "",
        "| Grupo | Município (IBGE) | Circuitos | UCs | Horas/UC | Interrupções/UC |",
        "|---|---|---|---|---|---|",
    ]
    for title, key in (("Piores", "municipios_piores"), ("Melhores", "municipios_melhores")):
        for r in s[key]:
            lines.append(
                f"| {title} | {r['municipio_ibge']} | {n(r['circuitos'])} | {n(r['uc_total'])} | "
                f"{_f(r['horas_por_uc'])} | {_f(r['interrupcoes_por_uc'], 2)} |"
            )
    lines += [
        "",
        "## 7. Limitações",
        "",
        "- Um ano de dados (2025). A estabilidade entre anos foi medida na F0.6 "
        "(correlação de postos 0,86 na taxa de dias relevantes por circuito).",
        "- Município pelo alimentador dominante: municípios pequenos atendidos por circuitos de "
        "um vizinho maior podem ficar sem ficha própria.",
        "- A ficha completa por circuito e município está em `data/processed/` (não versionada).",
        "",
    ]
    return "\n".join(lines)
