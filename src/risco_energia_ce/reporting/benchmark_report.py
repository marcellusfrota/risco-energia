"""Relatório da Fase 1: modelos de referência (com e sem chuva) na validação."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, n, pct

REGIME_NAMES = {"operacional": "Operacional (histórico até M−2)", "oraculo": "Oráculo (até D−1)"}
MODEL_NAMES = {
    "B0": "prevalência do treino",
    "B1": "taxa histórica do circuito (suavizada)",
    "B2": "B1 × fator do mês do ano",
    "R1": "B2 × fator da chuva já medida no `as_of` (7h de D−2 às 7h de D−1)",
    "R2": "B2 × fator da chuva da própria janela — **teto, não operacional**",
    "V1": "B2 × fator do vento máximo de D−1 (percentil na própria estação)",
    "V2": "B2 × fator do vento máximo do próprio dia — **teto, não operacional**",
    "B3": "regressão logística com histórico, rede, calendário, chuva e vento (só `y_k100`)",
    "M1": "LightGBM com as mesmas variáveis de B3 (só `y_k100`)",
    "B3T": "B3 + chuva e vento do próprio dia — **teto, não operacional**",
    "M1T": "M1 + chuva e vento do próprio dia — **teto, não operacional**",
}


def _f(x: float, digits: int = 3) -> str:
    return "—" if x != x else f"{x:.{digits}f}".replace(".", ",")


def _ci(ci: list[float] | tuple[float, float]) -> str:
    return f"[{_f(ci[0])}; {_f(ci[1])}]"


def render_benchmark_report(panel: dict[str, Any], r: dict[str, Any], holdout: bool = False) -> str:
    k = r["top_k"]
    if holdout:
        head = [
            "# Fase 1 — dia seguinte, benchmark de pesquisa (holdout jul–set/2026)",
            "",
            "Gerado por `risco holdout`, **uma única vez**, com a configuração congelada "
            "(`docs/fase1_benchmark.md` §7.1). Especificação: `docs/fase1_benchmark.md`. "
            "Rótulo: SPECS §6.1.1. Protocolo: SPECS §6.4.1.",
        ]
    else:
        head = [
            "# Fase 1 — modelos de referência (validação jan–jun/2026)",
            "",
            "Gerado por `risco benchmark`. Especificação: `docs/fase1_benchmark.md` (D-011). "
            "Rótulo: SPECS §6.1.1. Protocolo: SPECS §6.4.1. **O holdout (jul–set/2026) não foi "
            "avaliado.**",
        ]
    lines = [
        *head,
        "",
        "| Modelo | Previsão |",
        "|---|---|",
        *(f"| {m} | {MODEL_NAMES[m]} |" for m in r.get("modelos", ["B0", "B1", "B2"])),
        "",
        "## 1. Painel",
        "",
        f"{n(panel['linhas'])} linhas = {n(panel['circuitos'])} circuitos × "
        f"{n(panel['dias'])} dias, grade completa. Positivos conferidos com "
        "`reports/f0_6_prevalencia.json`.",
        "",
        "| Ano | Linhas | Positivos k100 | Positivos k1000 |",
        "|---|---|---|---|",
    ]
    for year, c in panel["por_ano"].items():
        lines.append(
            f"| {year} | {n(c['linhas'])} | {frac(c['positivos_k100'], c['linhas'])} | "
            f"{frac(c['positivos_k1000'], c['linhas'])} |"
        )
    lines += [
        "",
        "## 2. Cortes de treino",
        "",
        "Primeiro dia fora do treino para cada mês avaliado. No operacional, os rótulos de "
        "M−1 ainda não foram publicados no dia 1º de M.",
        "",
        "| Mês avaliado | Operacional | Oráculo |",
        "|---|---|---|",
    ]
    for m in r["meses"]:
        lines.append(
            f"| {m} | {r['cortes_de_treino']['operacional'][m]} | "
            f"{r['cortes_de_treino']['oraculo'][m]} |"
        )
    lines += [
        "",
        "## 3. Resultado no holdout (três meses juntos)"
        if holdout
        else "## 3. Resultado na validação (seis meses juntos)",
        "",
        "Um score sem informação tem PR-AUC perto da prevalência; B0 varia um pouco porque a "
        "prevalência do treino muda de mês para mês. B1 e B2 ordenam os circuitos do mesmo "
        "jeito dentro de cada mês (o fator sazonal é igual para todos), então só diferem no "
        "conjunto dos meses e na calibração. IC de 95% "
        f"por bootstrap de dias ({r['bootstrap']['reamostragens']} reamostragens). "
        f"Lista diária: os {k} circuitos de maior risco de cada dia.",
    ]
    for key, res in r["resultados"].items():
        regime, label = key.split("/")
        v = res["validacao"]
        first = next(iter(v.values()))
        lines += [
            "",
            f"### {REGIME_NAMES[regime]} — `{label}`",
            "",
            f"Prevalência: {frac(first['positivos'], first['linhas'])}.",
            "",
            f"| Modelo | PR-AUC [IC 95%] | ROC-AUC | Brier [IC 95%] | Brier skill vs B0 | ECE | "
            f"Precisão da lista de {k} | Recall da lista de {k} |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for b, m in v.items():
            t = m[f"top{k}"]
            lines.append(
                f"| {b} | {_f(m['pr_auc'])} {_ci(m['pr_auc_ic95'])} | {_f(m['roc_auc'])} | "
                f"{_f(m['brier'], 4)} {_ci(m['brier_ic95'])} | {_f(m['brier_skill_vs_B0'])} | "
                f"{_f(m['ece'], 4)} | {pct(t['acertos'], t['sinalizados'])} "
                f"({n(t['acertos'])}/{n(t['sinalizados'])}) | "
                f"{pct(t['acertos'], t['positivos'])} ({n(t['acertos'])}/{n(t['positivos'])}) |"
            )
        models = list(v)
        lines += [
            "",
            "| Mês | Linhas de treino | Positivos | "
            + " | ".join(f"PR-AUC {b}" for b in models)
            + " |",
            "|---|---|---|" + "---|" * len(models),
        ]
        for pm in res["por_mes"]:
            lines.append(
                f"| {pm['mes'][:7]} | {n(pm['linhas_treino'])} | "
                f"{frac(pm['positivos'], pm['linhas'])} | "
                + " | ".join(_f(pm[f"pr_auc_{b}"]) for b in models)
                + " |"
            )
    lines += _rain_factor_section(r)
    lines += _wind_factor_section(r)
    lines += [
        "",
        "## 5. Leitura",
        "",
        "- Estes números são a régua da Fase 1: um modelo só vale se superar B2 (e R1, quando "
        "houver chuva) no regime operacional, com intervalos que não se sobreponham.",
        "- A diferença entre operacional e oráculo mede quanto o atraso de publicação custa.",
        "- R2 usa a chuva que ainda não caiu no `as_of`: a distância entre R1 e R2 é o "
        "máximo que uma previsão do tempo perfeita poderia acrescentar a este tipo de modelo.",
        "- Calibração por faixa está em "
        + ("`reports/f1_holdout.json`." if holdout else "`reports/f1_baselines.json`."),
        "",
    ]
    return "\n".join(lines)


def _rain_factor_section(r: dict[str, Any]) -> list[str]:
    """Fatores por faixa de chuva no treino do primeiro mês avaliado (só 2025)."""
    res = r["resultados"].get("operacional/y_k100")
    if not res or "fatores_R1" not in res["por_mes"][0]:
        return []
    first = res["por_mes"][0]
    lines = [
        "",
        "## 4a. Chuva: risco observado ÷ esperado por faixa",
        "",
        f"Treino usado para avaliar {first['mes'][:7]} no regime operacional, rótulo `y_k100`. "
        "Esperado = soma das probabilidades de B2 (que já conhece o circuito e o mês). Fator "
        "suavizado com 10 positivos a mais em cima e embaixo.",
        "",
        "| Faixa de chuva (mm) | R1: linhas | R1: observados / esperados | R1: fator | "
        "R2: linhas | R2: observados / esperados | R2: fator |",
        "|---|---|---|---|---|---|---|",
    ]
    f1, f2 = first["fatores_R1"], first["fatores_R2"]
    for label in dict.fromkeys([*f1, *f2]):
        cells = []
        for f in (f1, f2):
            if label in f:
                x = f[label]
                cells += [
                    n(x["linhas"]),
                    f"{n(x['observados'])} / {n(round(x['esperados']))}",
                    _f(x["fator"], 2),
                ]
            else:
                cells += ["—", "—", "—"]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    with_data = {k: v for k, v in f2.items() if k != "sem dado"}
    dry = with_data.get("0", {}).get("observados", 0)
    total = sum(v["observados"] for v in with_data.values())
    lines += [
        "",
        f"Positivos do treino em dias **sem chuva** na janela (faixa 0 de R2, entre os que têm "
        f"dado): {frac(dry, total)}. Os fatores ficam abaixo de 1 em quase todas as faixas "
        "porque B2 superestima um pouco o treino; o que importa é a diferença entre faixas.",
    ]
    return lines


def _wind_factor_section(r: dict[str, Any]) -> list[str]:
    """Fatores por faixa de vento (percentil na própria estação) no treino do 1º mês."""
    res = r["resultados"].get("operacional/y_k100")
    if not res or "fatores_V1" not in res["por_mes"][0]:
        return []
    first = res["por_mes"][0]
    lines = [
        "",
        "## 4b. Vento: risco observado ÷ esperado por faixa",
        "",
        f"Mesmo treino da seção 4a ({first['mes'][:7]}, operacional, `y_k100`). Faixas pelo "
        "percentil do vento máximo diário no histórico de treino da própria estação.",
        "",
        "| Faixa de vento | V1: linhas | V1: observados / esperados | V1: fator | "
        "V2: linhas | V2: observados / esperados | V2: fator |",
        "|---|---|---|---|---|---|---|",
    ]
    f1, f2 = first["fatores_V1"], first["fatores_V2"]
    for label in dict.fromkeys([*f1, *f2]):
        cells = []
        for f in (f1, f2):
            if label in f:
                x = f[label]
                cells += [
                    n(x["linhas"]),
                    f"{n(x['observados'])} / {n(round(x['esperados']))}",
                    _f(x["fator"], 2),
                ]
            else:
                cells += ["—", "—", "—"]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines
