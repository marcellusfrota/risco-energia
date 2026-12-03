"""Relatório da F0.3: regras de normalização, eventos e contagens com denominadores."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n

_MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def render_events_report(c: dict[str, Any]) -> str:
    years = sorted(c["trechos"]["total"])
    tt, ev, fe = c["trechos"], c["eventos"], c["eventos_alimentador"]
    head = "| Métrica | " + " | ".join(years) + " |"
    sep = "|---|" + "---|" * len(years)

    def row(label: str, numerators: dict[str, int], denominators: dict[str, int]) -> str:
        cells = [frac(numerators.get(y, 0), denominators[y]) for y in years]
        return f"| {label} | " + " | ".join(cells) + " |"

    def classes(block: dict[str, Any]) -> list[str]:
        names = sorted({k for y in years for k in block["por_classe"].get(y, {})})
        return [
            row(
                f"classe `{name}`",
                {y: block["por_classe"][y].get(name, 0) for y in years},
                block["total"],
            )
            for name in names
        ]

    lines = [
        "# F0.3 — Normalização e identificação de eventos (Enel CE)",
        "",
        "Gerado por `risco build-events`. Toda contagem aparece como numerador / denominador.",
        "Números `CONFIRMADO_EM_DADOS`; regras marcadas com sua classe de evidência.",
        "",
        "## 1. Regras aplicadas",
        "",
        "| # | Regra | Evidência | Efeito |",
        "|---|---|---|---|",
        "| R1 | Filtro da distribuidora pelo CNPJ normalizado (14 dígitos) `07047251000170`, "
        "nunca por nome ou sigla. | `CONFIRMADO_EM_DADOS`: um único CNPJ, sigla e nome "
        "nos dois anos. | ver `f0_2_extract_counts.json` |",
        "| R2 | Remoção de duplicatas exatas (todas as colunas iguais). | "
        "`CONFIRMADO_EM_DADOS`: arquivo 2025 nacional com razão 2,004 (D-003). | "
        "2025: 404.858 linhas removidas; 2026: 0 |",
        "| R3 | Classe pelo tipo do fato gerador: `nao_programada`, `programada`; "
        "qualquer outro valor vira `incerta`. Comparação sem acento e sem caixa. | "
        "`CONFIRMADO_EM_DADOS`: só os dois valores aparecem. | nenhuma linha `incerta` |",
        "| R4 | Evento = ordem (`ano:ordem`); trecho = linha (D-002). Em 2025 o "
        "`trecho_id` é `ordem#n`, numerado por ordenação total das colunas. | "
        "`HIPÓTESE` aprovada no Checkpoint B. | — |",
        "| R5 | Evento-alimentador = trechos de um evento num alimentador (unidade da "
        "junção com a BDGD). `afetados_soma` e `afetados_max` guardados lado a lado. | "
        "`HIPÓTESE`: não se sabe se trechos repetem consumidores. | — |",
        "| R6 | Horários tratados como hora local, sem fuso explícito. | "
        "`HIPÓTESE`: nenhum campo informa fuso; ver distribuição por hora (§6). | — |",
        "| R7 | Anomalias são sinalizadas e contadas, nunca descartadas nesta etapa. | — | "
        "ver §5 |",
        "",
        "## 2. Trechos",
        "",
        head,
        sep,
        "| Total | " + " | ".join(n(tt["total"][y]) for y in years) + " |",
        *classes(tt),
        row("afetados = 0", tt["afetados_0"], tt["total"]),
        row("afetados = 1", tt["afetados_1"], tt["total"]),
        row("duração < 3 min", tt["duracao_menor_3min"], tt["total"]),
        row("fim no ano seguinte", tt["fim_no_ano_seguinte"], tt["total"]),
        row("quase-duplicatas (§5)", tt["quase_duplicatas_linhas"], tt["total"]),
        "",
        "## 3. Eventos (ordens) e eventos-alimentador",
        "",
        head,
        sep,
        "| Eventos | " + " | ".join(n(ev["total"][y]) for y in years) + " |",
        *classes(ev),
        row("com mais de um trecho", ev["com_mais_de_um_trecho"], ev["total"]),
        row("com mais de um alimentador", ev["com_mais_de_um_alimentador"], ev["total"]),
        row("individuais (afetados_soma ≤ 1)", ev["individuais_afetados_soma_ate_1"], ev["total"]),
        row("dispersão de início > 24h", ev["dispersao_inicio_maior_24h"], ev["total"]),
        "| Eventos-alimentador | " + " | ".join(n(fe["total"][y]) for y in years) + " |",
        *classes(fe),
        "",
    ]

    window = c["janela_comparavel"]
    m0, m1 = window["meses"]
    lines += [
        f"## 4. Comparação entre anos na mesma janela ({_MONTHS[m0 - 1]}–{_MONTHS[m1 - 1]})",
        "",
        "O arquivo de 2026 termina em 30/09; comparar o ano inteiro de 2025 com 2026 "
        "distorceria o volume. Coletivos = eventos com `afetados_soma ≥ 2`.",
        "",
        "| Ano | Dias | Eventos não programados | Por dia | Coletivos | Coletivos por dia |",
        "|---|---|---|---|---|---|",
    ]
    for y, w in sorted(window["por_ano"].items()):
        lines.append(
            f"| {y} | {w['dias']} | {n(w['eventos_nao_programados'])} | {n(w['por_dia'])} | "
            f"{n(w['eventos_nao_programados_coletivos'])} | {n(w['coletivos_por_dia'])} |"
        )
    lines += [
        "",
        "Dois anos não bastam para falar em tendência, e o esquema mudou entre eles; a "
        "diferença é descritiva.",
        "",
        "### Eventos não programados por mês",
        "",
        "| Mês | " + " | ".join(f"{y} (todos / coletivos)" for y in years) + " |",
        "|---|" + "---|" * len(years),
    ]
    by_month = {(r["ano"], r["mes"]): r for r in c["por_mes"]}
    for m in range(1, 13):
        cells = []
        for y in years:
            r = by_month.get((int(y), m))
            cells.append(f"{n(r['eventos_nao_programados'])} / {n(r['coletivos'])}" if r else "—")
        lines.append(f"| {_MONTHS[m - 1]} | " + " | ".join(cells) + " |")

    lines += [
        "",
        "## 5. Anomalias sinalizadas (mantidas nos dados)",
        "",
        "- **Quase-duplicatas**: linhas com mesmo evento, alimentador, conjunto, início e fim. "
        "Diferem só em `afetados` (e no id de origem em 2026). Lidas como trechos "
        "restaurados no mesmo instante; somadas em `afetados_soma`.",
        "- **Dispersão de início > 24h**: eventos cujos trechos começam em dias diferentes, "
        "concentrados em causa 'meio ambiente', em geral 2–3 trechos num mesmo alimentador. "
        "Leitura provável: reincidência registrada na mesma ordem. Consequência: rótulos "
        "temporais devem usar o início de cada trecho, não o intervalo do evento.",
        "- **afetados = 0 em 2025**: quase todos com motivo de expurgo 1 (falha na "
        "instalação da unidade consumidora); 2026 não tem zeros. Semântica a confirmar.",
        "- **Capitalização das causas muda entre anos** ('Meio ambiente' × 'Meio Ambiente'): "
        "comparações entre anos usam texto sem acento e sem caixa.",
        "",
        "## 6. Início dos eventos não programados por hora",
        "",
        "Checagem fraca de fuso: um deslocamento de 3h apareceria como pico em horário "
        "implausível. Os dados não informam fuso.",
        "",
        "| Hora | " + " | ".join(years) + " |",
        "|---|" + "---|" * len(years),
    ]
    hours = c["hora_inicio_nao_programados"]
    for h in range(24):
        lines.append(f"| {h:02d} | " + " | ".join(n(hours[y][h]) for y in years) + " |")
    lines.append("")
    return "\n".join(lines)
