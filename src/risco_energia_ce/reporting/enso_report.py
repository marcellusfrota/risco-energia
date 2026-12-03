"""Relatório do contexto ENSO: El Niño × chuva × interrupções na quadra chuvosa."""

from typing import Any

from risco_energia_ce.reporting.fmt import n


def _f(x: float | None, digits: int = 2) -> str:
    if x is None or x != x:
        return "—"
    return f"{x:.{digits}f}".replace(".", ",")


def _pct(x: float | None, digits: int = 0) -> str:
    """Fração como percentual pt-BR: 0,123 → '12%' (ou '12,3%' com uma casa)."""
    if x is None or x != x:
        return "—"
    return f"{100 * x:.{digits}f}%".replace(".", ",")


def _signed_pct(x: float | None) -> str:
    if x is None or x != x:
        return "—"
    return ("+" if x > 0 else "") + _pct(x)


def _signed(x: float | None, digits: int = 2) -> str:
    if x is None or x != x:
        return "—"
    return ("+" if x > 0 else "") + _f(x, digits)


def _mechanism_section(m: dict[str, Any] | None) -> list[str]:
    """Seção 3b: horas por mecanismo de falha × chuva, vento e fase do ENSO."""
    if not m:
        return []
    c = m["meses_por_fase"]
    lines = [
        f"## 3b. Por mecanismo de falha ({m['anos'][0]}–{m['anos'][1]}, {m['meses']} meses)",
        "",
        "Diferença mensal em horas por consumidor em relação ao mesmo mês de 2019–2025 "
        "(positivo = mais horas sem energia que o normal). 2018 fica fora (23% das horas da "
        "quadra sem causa). Meses com El Niño: "
        f"{c['El Niño']['quadra']} na quadra e {c['El Niño']['resto do ano']} no resto do ano; "
        f"com La Niña: {c['La Niña']['quadra']} e {c['La Niña']['resto do ano']}; neutros: "
        f"{c['neutro']['quadra']} e {c['neutro']['resto do ano']}. Com tão poucos meses, as "
        "médias por fase são indícios, não estimativas firmes.",
        "",
        "| Mecanismo | Horas por consumidor no ano | Parte | Spearman com a chuva | "
        "Spearman com o vento | Spearman com a temperatura máxima | El Niño, quadra | "
        "El Niño, resto do ano | La Niña, quadra | La Niña, resto do ano |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in m["por_mecanismo"]:
        lines.append(
            f"| {row['mecanismo']} | {_f(row['horas_por_uc_ano'], 2)} | {_pct(row['parte'])} | "
            f"{_signed(row['spearman_chuva'])} | {_signed(row['spearman_vento'])} | "
            f"{_signed(row.get('spearman_temperatura'))} | "
            f"{_signed(row['El Niño|quadra'], 3)} | {_signed(row['El Niño|resto do ano'], 3)} | "
            f"{_signed(row['La Niña|quadra'], 3)} | {_signed(row['La Niña|resto do ano'], 3)} |"
        )
    lines += [
        "",
        f"Total: {_f(m['horas_por_uc_ano_total'], 1)} horas por consumidor por ano (2019–2025).",
        "",
        "Desdobramento exploratório por episódio de El Niño (meses consecutivos com RONI > 0,5); "
        "mesma diferença mensal da tabela acima:",
        "",
        "| Episódio | Meses | RONI máximo | Total por mês | "
        + " | ".join(row["mecanismo"] for row in m["por_mecanismo"])
        + " |",
        "|---|---|---|---|" + "---|" * len(m["por_mecanismo"]),
    ]
    for ep in m.get("episodios_el_nino", []):
        cells = " | ".join(
            _signed(ep["por_mecanismo"][row["mecanismo"]], 3) for row in m["por_mecanismo"]
        )
        lines.append(
            f"| {ep['episodio']} | {ep['meses']} | {_f(ep['roni_max'], 1)} | "
            f"{_signed(ep['total_por_mes'], 3)} | {cells} |"
        )
    lines.append("")
    return lines


def render_enso_report(r: dict[str, Any]) -> str:
    d = r["definicoes"]
    longa = r["serie_longa"]
    mensal = r["mensal"]
    lines = [
        "# Contexto ENSO: El Niño, chuva e interrupções na quadra chuvosa",
        "",
        "Gerado por `risco enso-context` (D-010, D-028). **Análise descritiva e exploratória**: "
        "nada aqui entra no modelo, e as correlações não provam causa.",
        "",
        "## Definições (fixadas antes dos resultados)",
        "",
        f"- Quadra chuvosa: meses {', '.join(str(m) for m in d['meses_quadra'])}. RONI da quadra: "
        "média das estações JFM, FMA, MAM e AMJ (índice oficial do CPC/NOAA). El Niño se > "
        f"{_f(d['limiar_el_nino'], 1)}; La Niña se < −{_f(d['limiar_el_nino'], 1)}; "
        "neutro no resto.",
        f"- Chuva (FUNCEME): postos com pelo menos {_pct(d['completude_minima_posto'])} dos dias "
        "válidos no período; média diária × dias do período; média estadual dos postos. "
        f"Anomalia em relação à normal {d['normal_chuva'][0]}–{d['normal_chuva'][1]}.",
        "- Interrupções (ANEEL, Enel CE): trechos não programados; horas por consumidor "
        "com o total "
        f"de UCs da BDGD 2025 ({n(d['uc_total_denominador'])}) como denominador fixo; "
        'fração das horas em "meio ambiente"; fração de circuito-dias com ≥ 100 afetados. '
        f"Anomalia mensal em relação ao mesmo mês de {d['referencia_interrupcoes'][0]}–"
        f"{d['referencia_interrupcoes'][1]}.",
        "",
        f"## 1. El Niño e chuva na quadra ({longa['anos'][0]}–{longa['anos'][1]}, "
        f"{longa['n_anos']} anos)",
        "",
        f"Correlação de Spearman entre o RONI da quadra e a anomalia de chuva: "
        f"**{_f(longa['spearman_roni_chuva'])}**.",
        "",
        "| Fase na quadra | Anos | Anomalia média da chuva | Anomalia mediana |",
        "|---|---|---|---|",
    ]
    for row in longa["por_fase"]:
        lines.append(
            f"| {row['fase']} | {row['anos']} | {_signed_pct(row['anomalia_media'])} | "
            f"{_signed_pct(row['anomalia_mediana'])} |"
        )
    lines += [
        "",
        "Quadras com o El Niño mais forte da série:",
        "",
        "| Ano | RONI da quadra | Anomalia da chuva |",
        "|---|---|---|",
    ]
    for row in longa["el_nino_mais_fortes"]:
        lines.append(
            f"| {row['ano']} | {_f(row['roni_quadra'])} | {_signed_pct(row['anomalia_chuva'])} |"
        )
    lines += [
        "",
        "## 2. Quadras com dados de interrupção (2018–2026)",
        "",
        "| Ano | RONI | Fase | Chuva (mm) | Anomalia da chuva | Horas por consumidor | "
        'Parte em "meio ambiente" | Sem causa ("não classificada") | Circuito-dias relevantes |',
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in r["anos_com_interrupcoes"]:
        lines.append(
            f"| {row['ano']} | {_f(row['roni_quadra'])} | {row['fase']} | "
            f"{_f(row['chuva_mm'], 0)} | "
            f"{_signed_pct(row['anomalia_chuva'])} | {_f(row['horas_por_uc'], 1)} | "
            f"{_pct(row['frac_meio_ambiente'])} | {_pct(row['frac_nao_classificada'])} | "
            f"{_pct(row['frac_dias_relevantes'], 1)} |"
        )
    lines += [
        "",
        "## 3. Mês a mês: chuva fora do normal × horas sem energia fora do normal",
        "",
        f"- Todos os meses ({mensal['meses']}): Spearman **{_f(mensal['spearman_chuva_horas'])}**.",
        f"- Só os meses da quadra ({mensal['meses_quadra']}): Spearman "
        f"**{_f(mensal['spearman_chuva_horas_quadra'])}**.",
        "",
        *_mechanism_section(r.get("mecanismos")),
        "## 4. Fase do ENSO nos meses avaliados pelo protocolo (2026)",
        "",
        "| Mês | Estação | RONI | Fase | Período |",
        "|---|---|---|---|---|",
    ]
    for row in r["meses_avaliados_2026"]:
        lines.append(
            f"| {row['mes']} | {row['estacao']} | {_f(row['roni'], 1)} | {row['fase']} | "
            f"{row['periodo']} |"
        )
    lines += [
        "",
        f"Fonte do RONI: `{r['fonte_roni']['arquivo']}` "
        f"(sha256 `{r['fonte_roni']['sha256'][:16]}…`).",
        "",
    ]
    return "\n".join(lines)
