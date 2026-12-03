"""Relatório do histórico de interrupções (D-015)."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n, pct


def render_history_report(p: dict[str, Any]) -> str:
    years = p["por_ano"]
    lines = [
        "# Fase 1 — histórico de interrupções 2018–2026 (D-015)",
        "",
        "Gerado por `risco build-history`. Os anos 2018–2024 usam o mapeamento de 2025 "
        '(dicionário "dados até dez/2025", mesmas 18 colunas) e entram só no treino; validação '
        "e holdout não mudam. 2025–2026 vêm da F0.3, para comparação. O arquivo de 2017 do "
        "catálogo não tem linhas da Enel CE.",
        "",
        "## 1. Extração (Enel CE, filtro por CNPJ, sem duplicatas exatas)",
        "",
        "| Ano | Linhas lidas (Brasil) | Duplicatas exatas removidas | Mantidas |",
        "|---|---|---|---|",
    ]
    for y in years:
        e = y["extracao"]
        if e:
            lines.append(
                f"| {y['ano']} | {n(e['rows_read'])} | {n(e['exact_duplicates_removed'])} | "
                f"{n(e['rows_kept'])} |"
            )
        else:
            lines.append(f"| {y['ano']} | — (F0.2) | — | — |")
    lines += [
        "",
        "## 2. Trechos por ano",
        "",
        "| Ano | Período | Trechos | Não programados | Programados | Incertos | Com 0 afetados "
        "| Alimentador na BDGD 2025 (trechos) | Alimentadores na BDGD 2025 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for y in years:
        lines.append(
            f"| {y['ano']} | {y['primeiro_inicio'][:10]} a {y['ultimo_inicio'][:10]} | "
            f"{n(y['trechos'])} | {pct(y['nao_programados'], y['trechos'])} | "
            f"{pct(y['programados'], y['trechos'])} | {pct(y['incertos'], y['trechos'])} | "
            f"{pct(y['trechos_com_zero_afetados'], y['trechos'])} | "
            f"{frac(y['trechos_com_alimentador_na_bdgd'], y['trechos'])} | "
            f"{frac(y['alimentadores_na_bdgd'], y['alimentadores'])} |"
        )
    lines += [
        "",
        "## 3. Rótulo da Fase 1 por ano (universo de 740 circuitos)",
        "",
        "| Ano | Circuito-dias com ≥ 100 afetados | Consumidores afetados (não programadas) "
        "| Circuitos vistos pela 1ª vez |",
        "|---|---|---|---|",
    ]
    for y in years:
        lines.append(
            f"| {y['ano']} | {n(y['circuito_dias_k100'])} | {n(y['afetados_nao_programados'])} | "
            f"{n(y['circuitos_vistos_pela_primeira_vez'])} |"
        )
    lines += [
        "",
        f"Circuitos do universo sem nenhum registro em 2018–2026: "
        f"{n(p['circuitos_do_universo_nunca_vistos'])}.",
        "",
        "## 4. Uso no painel",
        "",
        "- Um circuito entra no painel a partir do 1º dia do primeiro mês em que aparece nos "
        "dados (`HIPÓTESE`): antes disso, ele pode não existir. Circuito nunca visto fica o "
        "período todo, como na F0.6.",
        "- 2026 vai só até setembro (atraso de publicação); 2025 vinha com todas as linhas "
        "duplicadas no arquivo nacional (D-003).",
        "",
    ]
    return "\n".join(lines)
