"""Relatório dos horizontes do produto (semana e mês) na validação."""

from typing import Any

from risco_energia_ce.reporting.fmt import frac, pct

NAMES = {
    "B0": "prevalência das janelas de treino",
    "H1": "risco do circuito convertido para a janela (sem calibrar)",
    "H2": "H1 calibrado por faixas no treino",
    "H3": "como H1, com a taxa do circuito ajustada à sazonalidade do histórico (D-014)",
    "H4": "H3 calibrado por faixas no treino (D-014)",
    "J1": "LightGBM por janela: histórico, rede, mês e a probabilidade H3 (§6.1)",
}
HORIZON_NAMES = {"semana": "Próxima semana (semana ISO)", "mes": "Próximo mês (mês civil)"}
REGIME_NAMES = {"operacional": "operacional (histórico até M−2)", "oraculo": "oráculo (até D−1)"}


def _f(x: float, digits: int = 3) -> str:
    return "—" if x != x else f"{x:.{digits}f}".replace(".", ",")


def _ml_line(c: dict[str, Any]) -> str:
    low, high = c["diferenca_brier_ic95"]
    verdict = "atendida" if c["regra_atendida"] else "não atendida"
    return (
        f"J1 contra H4: diferença de Brier {_f(c['diferenca_brier'], 4)} "
        f"[IC 95% {_f(low, 4)}; {_f(high, 4)}]; diferença de ECE {_f(c['diferenca_ece'], 4)}. "
        f"Regra de troca (§6.1): **{verdict}**."
    )


def render_horizons_report(r: dict[str, Any], holdout: bool = False) -> str:
    present = {m for res in r["resultados"].values() for m in res["validacao"]}
    if holdout:
        head = [
            "# Fase 1 — horizontes do produto: semana e mês (holdout jul–set/2026)",
            "",
            "Gerado por `risco holdout`, **uma única vez**, com a configuração congelada "
            "(`docs/fase1_benchmark.md` §7.1). Definições: SPECS §6.1.2 e §6 do benchmark. "
            "Janelas que começam em jul–set/2026 e terminam até a última data publicada. Tudo o "
            "que o modelo usa vem do `as_of` (00:00 do primeiro dia da janela).",
        ]
    else:
        head = [
            "# Fase 1 — horizontes do produto: semana e mês (validação jan–jun/2026)",
            "",
            "Gerado por `risco benchmark-horizons`. Definições: SPECS §6.1.2 e "
            "`docs/fase1_benchmark.md` §6 (D-013). **O holdout (jul–set/2026) não foi "
            "avaliado**; janelas que encostam em julho ficam de fora. Tudo o que o modelo usa "
            "vem do `as_of` (00:00 do primeiro dia da janela).",
        ]
    lines = [
        *head,
        "",
        "| Modelo | Probabilidade |",
        "|---|---|",
        *(f"| {k} | {v} |" for k, v in NAMES.items() if k in present),
        "",
        "Métricas principais: Brier skill contra B0 e calibração (ECE). Com prevalência alta, "
        "a PR-AUC informa pouco.",
    ]
    for key, res in r["resultados"].items():
        horizon, regime, label = key.split("/")
        v = res["validacao"]
        first = v["B0"]
        lines += [
            "",
            f"## {HORIZON_NAMES[horizon]} — {REGIME_NAMES[regime]} — `{label}`",
            "",
            f"Janelas avaliadas: {frac(first['positivas'], first['janelas'])} com interrupção "
            "relevante.",
            "",
            "| Modelo | Brier [IC 95%] | Brier skill vs B0 | ECE | ROC-AUC | PR-AUC "
            "| Média prevista |",
            "|---|---|---|---|---|---|---|",
        ]
        for m, x in v.items():
            ci = x["brier_ic95"]
            lines.append(
                f"| {m} | {_f(x['brier'], 4)} [{_f(ci[0], 4)}; {_f(ci[1], 4)}] | "
                f"{_f(x['brier_skill_vs_B0'])} | {_f(x['ece'], 4)} | {_f(x['roc_auc'])} | "
                f"{_f(x['pr_auc'])} | {pct(x['media_prevista'], 1)} |"
            )
        if "J1_vs_H4" in res:
            lines += ["", _ml_line(res["J1_vs_H4"])]
        if label == "y_k100":
            calibrated = [m for m in ("H2", "H4", "J1") if m in v]
            lines += [
                "",
                "Calibração (faixas de mesma contagem da probabilidade prevista de cada modelo):",
                "",
                "| Faixa | "
                + " | ".join(f"{m}: prevista | {m}: observada" for m in calibrated)
                + " |",
                "|---|" + "---|---|" * len(calibrated),
            ]
            tables = [v[m]["calibracao"] for m in calibrated]
            for i in range(max(len(t) for t in tables)):
                cells = []
                for t in tables:
                    b = t[i] if i < len(t) else None
                    cells += [pct(b["prevista"], 1), pct(b["observada"], 1)] if b else ["—", "—"]
                lines.append(f"| {i + 1} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Leitura",
        "",
        "- Brier skill positivo e ECE baixa significam probabilidades que separam os circuitos "
        "e batem com a frequência observada: é o que a ficha mostraria ao usuário.",
        "- H1 e H2 contam a sazonalidade duas vezes quando o histórico tem menos de um ano "
        "(D-014); H3 e H4 descontam a sazonalidade do histórico.",
        "",
    ]
    return "\n".join(lines)
