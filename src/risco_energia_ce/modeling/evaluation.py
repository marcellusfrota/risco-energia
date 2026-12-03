"""Avaliação walk-forward mensal dos modelos de referência (só meses de validação)."""

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from risco_energia_ce.modeling.baselines import (
    BASELINES,
    WIND_BIN_ORDER,
    apply_bin_factors,
    factors_by_bin,
    predict_baselines,
    predict_rain_adjusted,
    rain_factors,
    wind_bin,
)
from risco_energia_ce.modeling.metrics import (
    average_precision,
    bootstrap_by_day,
    brier,
    calibration_table,
    ece,
    roc_auc,
    top_k_per_day,
)
from risco_energia_ce.modeling.ml_models import feature_frame, fit_predict
from risco_energia_ce.modeling.protocol import (
    LABELS,
    REGIMES,
    VALIDATION_MONTHS,
    check_months,
    split_masks,
    training_end,
)

logger = logging.getLogger(__name__)

RAIN_MODELS = ("R1", "R2")
# Coluna de chuva por modelo e regime. R2 é teto (chuva da própria janela): não operacional.
RAIN_COLUMNS = {
    ("R1", "operacional"): "op_chuva_max_d1",
    ("R1", "oraculo"): "or_chuva_max_d1",
    ("R2", "operacional"): "teto_max_janela",
    ("R2", "oraculo"): "teto_max_janela",
}
# Vento (D-016): V1 usa o dia anterior; V2 é teto (o próprio dia), não operacional.
WIND_MODELS = ("V1", "V2")
WIND_COLUMNS = {
    ("V1", "operacional"): "vento_pct_d1",
    ("V1", "oraculo"): "vento_pct_d1",
    ("V2", "operacional"): "teto_vento_pct_d0",
    ("V2", "oraculo"): "teto_vento_pct_d0",
}
ML_LABEL = "y_k100"


def ml_models_for(regime: str, label: str, ml: bool, has_ceiling: bool = True) -> tuple[str, ...]:
    """B3 e M1 só no rótulo principal; tetos (B3T, M1T) só no operacional e com chuva e vento."""
    if not ml or label != ML_LABEL:
        return ()
    if regime == "operacional" and has_ceiling:
        return ("B3", "M1", "B3T", "M1T")
    return ("B3", "M1")


TOP_K = 50
ECE_BINS = 10
BOOTSTRAP_REPS = 200
SEED = 42


def _metrics(y: np.ndarray, p: np.ndarray, day: np.ndarray, p_ref: np.ndarray) -> dict[str, Any]:
    top = top_k_per_day(y, p, day, TOP_K, SEED)
    b, b_ref = brier(y, p), brier(y, p_ref)
    return {
        "linhas": len(y),
        "positivos": int(y.sum()),
        "prevalencia": float(y.mean()),
        "pr_auc": average_precision(y, p),
        "roc_auc": roc_auc(y, p),
        "brier": b,
        "brier_skill_vs_B0": 1 - b / b_ref if b_ref > 0 else float("nan"),
        "ece": ece(y, p, ECE_BINS),
        "media_prevista": float(p.mean()),
        f"top{TOP_K}": top,
    }


def evaluate_baselines(
    panel: pd.DataFrame,
    months: tuple[date, ...] = VALIDATION_MONTHS,
    bootstrap_reps: int = BOOTSTRAP_REPS,
    allow_holdout: bool = False,
    ml: bool = False,
) -> dict[str, Any]:
    """Para cada regime e rótulo, treina até o corte do regime e prevê cada mês.

    `ml`: inclui B3 e M1 (só no rótulo principal) e, no operacional, os tetos B3T e M1T.
    """
    check_months(months, allow_holdout)
    results: dict[str, Any] = {
        "meses": [m.isoformat() for m in months],
        "top_k": TOP_K,
        "bootstrap": {"reamostragens": bootstrap_reps, "semente": SEED, "unidade": "dia"},
        "cortes_de_treino": {
            r: {m.isoformat(): training_end(m, r).isoformat() for m in months} for r in REGIMES
        },
        "resultados": {},
    }
    has_rain = all(c in panel.columns for c in RAIN_COLUMNS.values())
    has_wind = all(c in panel.columns for c in WIND_COLUMNS.values())
    models = (
        *BASELINES,
        *(RAIN_MODELS if has_rain else ()),
        *(WIND_MODELS if has_wind else ()),
    )
    results["modelos"] = list(models) + list(
        dict.fromkeys(
            m for r in REGIMES for m in ml_models_for(r, ML_LABEL, ml, has_rain and has_wind)
        )
    )
    for regime in REGIMES:
        for label in LABELS:
            label_models = models + ml_models_for(regime, label, ml, has_rain and has_wind)
            preds: dict[str, list[np.ndarray]] = {b: [] for b in label_models}
            ys, days, per_month = [], [], []
            for month in months:
                train_mask, eval_mask = split_masks(panel, month, regime)
                train, ev = panel[train_mask], panel[eval_mask]
                p = predict_baselines(train, ev, regime, label)
                month_row: dict[str, Any] = {}
                if has_rain or has_wind:
                    # Fatores medidos contra o que B2 esperava no próprio treino.
                    b2_train = predict_baselines(train, train, regime, label)["B2"]
                for model in RAIN_MODELS if has_rain else ():
                    col = RAIN_COLUMNS[(model, regime)]
                    factors = rain_factors(train[label], b2_train, train[col])
                    p[model] = predict_rain_adjusted(p["B2"], ev[col], factors)
                    month_row[f"fatores_{model}"] = factors
                for model in WIND_MODELS if has_wind else ():
                    col = WIND_COLUMNS[(model, regime)]
                    factors = factors_by_bin(
                        train[label], b2_train, wind_bin(train[col]), WIND_BIN_ORDER
                    )
                    p[model] = apply_bin_factors(p["B2"], wind_bin(ev[col]), factors)
                    month_row[f"fatores_{model}"] = factors
                for model in ml_models_for(regime, label, ml, has_rain and has_wind):
                    ceiling = model.endswith("T")
                    p0 = float(train[label].mean())
                    x_train = feature_frame(train, regime, label, p0, ceiling)
                    x_eval = feature_frame(ev, regime, label, p0, ceiling)
                    p[model] = fit_predict(model[:2], x_train, train[label], x_eval)
                y = ev[label].to_numpy(dtype=np.int64)
                day = ev["dia"].astype(str).to_numpy()
                for b in label_models:
                    preds[b].append(p[b])
                ys.append(y)
                days.append(day)
                per_month.append(
                    {
                        "mes": month.isoformat(),
                        "linhas_treino": int(train_mask.sum()),
                        "positivos": int(y.sum()),
                        "linhas": len(y),
                        **{f"pr_auc_{b}": average_precision(y, p[b]) for b in label_models},
                        **month_row,
                    }
                )
            y_all, day_all = np.concatenate(ys), np.concatenate(days)
            ref = np.concatenate(preds["B0"])
            pooled = {}
            for b in label_models:
                p_all = np.concatenate(preds[b])
                m = _metrics(y_all, p_all, day_all, ref)
                m["pr_auc_ic95"] = bootstrap_by_day(
                    y_all, p_all, day_all, average_precision, bootstrap_reps, SEED
                )
                m["brier_ic95"] = bootstrap_by_day(
                    y_all, p_all, day_all, brier, bootstrap_reps, SEED
                )
                m["calibracao"] = calibration_table(y_all, p_all, ECE_BINS)
                pooled[b] = m
            results["resultados"][f"{regime}/{label}"] = {
                "por_mes": per_month,
                "validacao": pooled,
            }
            logger.info(
                "benchmark.done regime=%s label=%s %s",
                regime,
                label,
                " ".join(f"{b}={pooled[b]['pr_auc']:.4f}" for b in label_models),
            )
    return results
