"""Relatório do gate F1: resultado da avaliação única do holdout (jul–set/2026)."""

from typing import Any

from risco_energia_ce.modeling.holdout import PRIMARY_KEY
from risco_energia_ce.reporting.fmt import frac

HORIZON_NAMES = {"semana": "Próxima semana", "mes": "Próximo mês"}
CHECK_NAMES = {
    "ganho_sobre_B0": "ganho sobre a prevalência (B0)",
    "calibracao": "calibração",
    "separacao": "separação dos circuitos",
}


def _f(x: float, digits: int = 3) -> str:
    return "—" if x != x else f"{x:.{digits}f}".replace(".", ",")


def render_holdout_report(payload: dict[str, Any]) -> str:
    gate = payload["gate"]
    crit = gate["criterios"]
    lines = [
        "# Fase 1 — holdout (jul–set/2026) e gate F1",
        "",
        f"Avaliação **única**, feita em {payload['avaliado_em']} por `risco holdout`, com a "
        "configuração congelada em `docs/fase1_benchmark.md` §7.1. Rótulo principal "
        "(`y_k100`), regime operacional. Detalhes: `reports/f1_holdout_horizontes.md` e "
        "`reports/f1_holdout_diario.md`.",
        "",
        f"**Recomendação técnica: {gate['recomendacao']}.** A decisão do gate é do usuário.",
        "",
        "| Horizonte | Modelo | Janelas | Brier skill vs B0 | Diferença de Brier vs B0 "
        "[IC 95%] | ECE (limite) | ROC-AUC (mínimo) | Recomendação |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for horizon, g in gate["por_horizonte"].items():
        v = payload["horizontes"]["resultados"][PRIMARY_KEY.format(horizon=horizon)]
        x = v["validacao"][g["modelo"]]
        low, high = x["brier_dif_vs_B0_ic95"]
        lines.append(
            f"| {HORIZON_NAMES[horizon]} | {g['modelo']} | "
            f"{frac(x['positivas'], x['janelas'])} | {_f(x['brier_skill_vs_B0'])} | "
            f"[{_f(low, 4)}; {_f(high, 4)}] | {_f(x['ece'], 4)} "
            f"({_f(crit['ece_max'][horizon], 2)}) | {_f(x['roc_auc'])} "
            f"({_f(crit['roc_auc_min'], 2)}) | {g['recomendacao']} |"
        )
    lines += ["", "Critérios por horizonte:", ""]
    for horizon, g in gate["por_horizonte"].items():
        ok = [f"{CHECK_NAMES[c]}: {'sim' if v else 'não'}" for c, v in g["criterios"].items()]
        lines.append(f"- {HORIZON_NAMES[horizon]}: " + "; ".join(ok) + ".")
    lines += [
        "",
        "Regra (fixada antes da avaliação): GO se os três critérios passarem nos dois "
        "horizontes; CONDITIONAL se só a calibração falhar; NO-GO se faltar ganho ou "
        "separação. No mês, o intervalo do ganho não é exigido (3 grupos no bootstrap).",
        "",
        "Limitação (SPECS §6.4.1): jul–set é a estação seca; o resultado vale para esses meses "
        "e não generaliza o ano.",
        "",
    ]
    return "\n".join(lines)
