"""Relatório da F0.4: junção trecho × circuito (CTMT) da BDGD."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n

_SCOPES = (
    ("total", "Total"),
    ("total_nao_programada", "Total, só não programadas"),
    ("2025", "2025"),
    ("2025_nao_programada", "2025, só não programadas"),
    ("2026", "2026"),
    ("2026_nao_programada", "2026, só não programadas"),
)


def render_join_report(p: dict[str, Any]) -> str:
    b = p["bdgd"]
    lines = [
        "# F0.4 — Cruzamento interrupções × BDGD (circuitos de média tensão)",
        "",
        f"Gerado por `risco match-bdgd`. BDGD: `{b['arquivo']}` (sha256 `{b['sha256'][:16]}…`), "
        f"{n(b['circuitos'])} circuitos em `CTMT`. Unidade de registro: trecho (D-002). "
        "Audit por trecho em `data/processed/join_audit.parquet` (regenerável).",
        "",
        "## 1. Regras de chave, em ordem de aplicação",
        "",
        "| Regra | Descrição | Evidência | Alimentadores casados | Trechos casados |",
        "|---|---|---|---|---|",
    ]
    for r in p["regras"]:
        lines.append(
            f"| `{r['id']}` | {r['descricao']} | `{r['evidencia']}` | {n(r['alimentadores'])} | "
            f"{n(r['trechos'])} |"
        )
    lines += [
        "",
        "Sem correspondência aproximada. `R1_exata` se apoia no dicionário de 2026 "
        '(CodAlimentador "conforme encaminhado ... na BDGD") e no formato idêntico observado '
        "em 2025, 2026 e `CTMT.COD_ID`. `R2` existe para medir se normalização acrescenta algo.",
        "",
        "## 2. Métricas do SPECS F0.4",
        "",
        "Match inequívoco = exatamente um circuito candidato. Evento com match = todos os "
        "seus trechos com match inequívoco.",
        "",
        "| Escopo | match_rate_records | match_rate_events | ambíguos | sem match | "
        "geometria ausente | BDGD anterior ao evento |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, label in _SCOPES:
        if key not in p:
            continue
        r, e = p[key]["registros"], p[key]["eventos"]
        den = r["elegiveis"]
        lines.append(
            f"| {label} | {frac(r['match_inequivoco'], den)} | "
            f"{frac(e['match_inequivoco'], e['elegiveis'])} | {frac(r['ambiguos'], den)} | "
            f"{frac(r['sem_match'], den)} | {frac(r['geometria_ausente'], den)} | "
            f"{frac(r['bdgd_anterior_ao_evento'], den)} |"
        )
    t = p["total"]["registros"]
    lines += [
        "",
        "- **Geometria ausente**: o circuito existe em `CTMT` mas não tem segmento em `SSDMT`.",
        "- **BDGD anterior ao evento** (`temporal_mismatch` do SPECS): evento depois do ano de "
        f"referência da BDGD ({b['ano_referencia']}). Todos os eventos de 2026 usam a rede de "
        "31/12/2025; os de 2025 usam a rede do fim do próprio ano, o que também é imperfeito "
        "para eventos do começo do ano.",
        "",
        "## 3. Checagem semântica: conjunto do trecho × conjunto do circuito na BDGD",
        "",
        "Se o código casa e o conjunto elétrico informado na interrupção é o mesmo do "
        "circuito na BDGD, os dois lados falam do mesmo circuito, não só de um código igual.",
        "",
        f"- Conjunto confere: {frac(t['conjunto_confere'], t['conjunto_comparavel'])} dos "
        "trechos com match e geometria.",
        "",
        "| Alimentador | Conjunto (interrupções) | Conjunto (BDGD) | Trechos |",
        "|---|---|---|---|",
    ]
    for d in p["amostras"]["conjunto_divergente"]:
        lines.append(
            f"| `{d['alimentador']}` | {d['conjunto_interrupcoes']} | {d['conjunto_bdgd']} | "
            f"{n(d['trechos'])} |"
        )
    lines += [
        "",
        "## 4. Consumidores afetados cobertos",
        "",
        f"- Soma de `afetados` em trechos com match e geometria: "
        f"{frac(t['afetados_com_match_e_geometria'], t['afetados_total'])}.",
        "",
        "## 5. Não matches e circuitos sem geometria (lista completa)",
        "",
        "| Alimentador | Ano | Trechos | Situação |",
        "|---|---|---|---|",
    ]
    for u in p["amostras"]["alimentadores_sem_match"]:
        lines.append(
            f"| `{u['alimentador']}` | {u['ano']} | {n(u['trechos'])} | sem match em CTMT |"
        )
    for g in p["amostras"]["alimentadores_sem_geometria"]:
        lines.append(f"| `{g['alimentador']}` | — | {n(g['trechos'])} | em CTMT, sem SSDMT |")
    lines += [
        "",
        "Os três sem match só aparecem em 2026; leitura provável: alimentadores criados "
        "depois de 31/12/2025 (`HIPÓTESE`, a confirmar com uma BDGD posterior quando publicada).",
        "",
        "## 6. Amostra de matches para auditoria (determinística, ordem por hash)",
        "",
        "| Alimentador | CTMT | Trechos | Conjunto (interrupções) | Conjunto (BDGD) |",
        "|---|---|---|---|---|",
    ]
    for m in p["amostras"]["matches"]:
        lines.append(
            f"| `{m['alimentador']}` | `{m['ctmt']}` | {n(m['trechos'])} | "
            f"{m['conjunto_interrupcoes']} | {m['conjunto_bdgd']} |"
        )
    lines += ["", "## 7. Cobertura (piores casos)", ""]
    for key, label in (
        ("por_conjunto", "Conjunto"),
        ("por_municipio_2026", "Município IBGE (2026)"),
        ("por_causa", "Grupo de causa"),
    ):
        rows = p["cobertura"][key]
        lines += [f"### {label}", "", f"| {label} | Match / elegíveis |", "|---|---|"]
        for row in rows[:8]:
            lines.append(f"| {row['chave']} | {frac(row['match'], row['elegiveis'])} |")
        full = sum(1 for row in rows if row["match"] == row["elegiveis"])
        lines += ["", f"{n(full)} de {n(len(rows))} com cobertura total.", ""]
    lines += [
        "## 8. O que este resultado não mostra",
        "",
        "- Que a área do circuito seja a área afetada: um trecho pode atingir só parte do "
        "circuito (F0.5).",
        "- Que a topologia de 31/12/2025 valha para todo o período: a BDGD é um retrato anual.",
        "- Nada sobre capacidade de previsão: a taxa de match mede só a possibilidade de "
        "localizar os registros num circuito.",
        "",
    ]
    return "\n".join(lines)
