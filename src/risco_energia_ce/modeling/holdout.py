"""Avaliação única do holdout (jul–set/2026) e critérios do gate F1 (docs/fase1_benchmark.md §7).

A configuração congelada fica aqui, versionada. O comando `risco holdout` só roda com uma
confirmação explícita e recusa uma segunda avaliação.
"""

from typing import Any

from risco_energia_ce.modeling.horizons import HORIZONS

# Modelo do produto por horizonte: J1 venceu H4 nos dois pela regra de §6.1 (D-021).
PRODUCT_MODELS: dict[str, str] = {"semana": "J1", "mes": "J1"}
PRIMARY_KEY = "{horizon}/operacional/y_k100"
# Critérios do gate F1 (§7.1), fixados antes do holdout. O ECE do mês tolera mais porque,
# com ~2 mil janelas, só o acaso já leva o ECE a ~0,02–0,03.
GATE_ECE_MAX: dict[str, float] = {"semana": 0.03, "mes": 0.05}
GATE_ROC_AUC_MIN = 0.70
# No mês, o bootstrap tem 3 grupos (um por mês): o intervalo não informa e vale o ponto.
GATE_CI_HORIZONS = ("semana",)


def gate_f1(horizons: dict[str, Any]) -> dict[str, Any]:
    """Aplica os critérios do gate ao resultado de `evaluate_horizons` no holdout.

    Por horizonte: ganho sobre B0, calibração e separação. Recomendação: GO se tudo passar;
    CONDITIONAL se só a calibração falhar; NO-GO se faltar ganho ou separação. A decisão
    final é do usuário.
    """
    per_horizon: dict[str, Any] = {}
    for horizon in HORIZONS:
        model = PRODUCT_MODELS[horizon]
        v = horizons["resultados"][PRIMARY_KEY.format(horizon=horizon)]["validacao"][model]
        gain = v["brier_skill_vs_B0"] > 0
        if horizon in GATE_CI_HORIZONS:
            gain = gain and v["brier_dif_vs_B0_ic95"][1] < 0
        checks = {
            "ganho_sobre_B0": bool(gain),
            "calibracao": bool(v["ece"] <= GATE_ECE_MAX[horizon]),
            "separacao": bool(v["roc_auc"] >= GATE_ROC_AUC_MIN),
        }
        if all(checks.values()):
            verdict = "GO"
        elif checks["ganho_sobre_B0"] and checks["separacao"]:
            verdict = "CONDITIONAL"
        else:
            verdict = "NO-GO"
        per_horizon[horizon] = {"modelo": model, "criterios": checks, "recomendacao": verdict}
    order = ("NO-GO", "CONDITIONAL", "GO")
    overall = min((h["recomendacao"] for h in per_horizon.values()), key=order.index)
    return {
        "criterios": {
            "ece_max": GATE_ECE_MAX,
            "roc_auc_min": GATE_ROC_AUC_MIN,
            "ic_do_ganho_exigido_em": list(GATE_CI_HORIZONS),
        },
        "por_horizonte": per_horizon,
        "recomendacao": overall,
    }
