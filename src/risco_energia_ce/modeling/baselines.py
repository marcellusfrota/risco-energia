"""Modelos de referência B0–B2 (docs/fase1_benchmark.md §4). Nenhum hiperparâmetro é ajustado
na validação: a suavização de 30 dias é fixa."""

from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

SMOOTHING_DAYS = 30.0
BASELINES = ("B0", "B1", "B2")

# Colunas de histórico por regime e rótulo: (positivos, dias).
HISTORY_COLUMNS = {
    ("operacional", "y_k100"): ("op_pos_k100", "op_dias"),
    ("operacional", "y_k1000"): ("op_pos_k1000", "op_dias"),
    ("oraculo", "y_k100"): ("or_pos_k100", "or_dias"),
    ("oraculo", "y_k1000"): ("or_pos_k1000", "or_dias"),
}


def structural_parts(
    train: pd.DataFrame, rows: pd.DataFrame, regime: str, label: str
) -> tuple[float, pd.Series, dict[int, float]]:
    """Prevalência do treino, B1 das linhas `rows` e fator de cada mês do ano (1 se ausente)."""
    if train.empty:
        raise ValueError("Treino vazio.")
    p0 = float(train[label].mean())
    pos_col, days_col = HISTORY_COLUMNS[(regime, label)]
    b1 = (rows[pos_col] + SMOOTHING_DAYS * p0) / (rows[days_col] + SMOOTHING_DAYS)
    month_rate = train.groupby("mes_do_ano")[label].mean()
    factors = {m: 1.0 for m in range(1, 13)}
    if p0 > 0:
        factors.update({int(m): float(r / p0) for m, r in month_rate.items()})
    return p0, b1, factors


def seasonal_base_rate(
    p0: float,
    rows: pd.DataFrame,
    regime: str,
    label: str,
    month_days: npt.NDArray[np.int64],
    factors: dict[int, float],
) -> pd.Series:
    """Taxa do circuito com a sazonalidade do histórico descontada (taxa em fator 1).

    Positivos ÷ dias esperados, em que cada dia do histórico vale o fator do seu mês. Com
    um ano completo, fica perto de B1; com histórico parcial, não conta a estação duas vezes.
    """
    pos_col, days_col = HISTORY_COLUMNS[(regime, label)]
    if not np.array_equal(month_days.sum(axis=1), rows[days_col].to_numpy()):
        raise ValueError("Dias de histórico por mês não somam o total do painel.")
    weights = np.array([factors.get(m, 1.0) for m in range(1, 13)])
    expected_days = month_days @ weights
    rate = (rows[pos_col].to_numpy(np.float64) + SMOOTHING_DAYS * p0) / (
        expected_days + SMOOTHING_DAYS
    )
    return pd.Series(rate, index=rows.index)


def predict_baselines(
    train: pd.DataFrame, evaluate: pd.DataFrame, regime: str, label: str
) -> dict[str, npt.NDArray[np.float64]]:
    """Probabilidades de B0, B1 e B2 para as linhas de `evaluate`.

    B0: prevalência do treino. B1: taxa do circuito no histórico do regime, suavizada para
    B0. B2: B1 × (prevalência do mês do ano / prevalência total), ambas do treino.
    """
    p0, b1, factors = structural_parts(train, evaluate, regime, label)
    season = evaluate["mes_do_ano"].map(factors).fillna(1.0)
    b2 = np.clip(b1 * season, 0.0, 1.0)
    return {
        "B0": np.full(len(evaluate), p0, dtype=np.float64),
        "B1": b1.to_numpy(dtype=np.float64),
        "B2": b2.to_numpy(dtype=np.float64),
    }


# Faixas de chuva fixadas antes dos resultados (mm, limite superior incluído).
RAIN_EDGES_MM = (1.0, 10.0, 30.0, 60.0)
RAIN_BIN_ORDER = ("0", "(0;1]", "(1;10]", "(10;30]", "(30;60]", ">60", "sem dado")
RAIN_PSEUDO_POSITIVES = 10.0


def rain_bin(mm: pd.Series) -> pd.Series:
    values = mm.astype("float64")
    labels = pd.Series("sem dado", index=mm.index, dtype=object)
    labels[values == 0] = "0"
    lower = 0.0
    for edge, label in zip(RAIN_EDGES_MM, RAIN_BIN_ORDER[1:5], strict=True):
        labels[(values > lower) & (values <= edge)] = label
        lower = edge
    labels[values > RAIN_EDGES_MM[-1]] = ">60"
    return labels


# Faixas de percentil do vento máximo no histórico da própria estação (D-016).
WIND_EDGES = (0.5, 0.75, 0.9, 0.95, 0.99)
WIND_BIN_ORDER = ("<p50", "p50–p75", "p75–p90", "p90–p95", "p95–p99", "≥p99", "sem dado")


def wind_bin(pct: pd.Series) -> pd.Series:
    values = pct.astype("float64")
    labels = pd.Series("sem dado", index=pct.index, dtype=object)
    lower = -np.inf
    for edge, label in zip(WIND_EDGES, WIND_BIN_ORDER[:5], strict=True):
        labels[(values >= lower) & (values < edge)] = label
        lower = edge
    labels[values >= WIND_EDGES[-1]] = "≥p99"
    return labels


def factors_by_bin(
    y: pd.Series, expected: npt.ArrayLike, labels: pd.Series, order: tuple[str, ...]
) -> dict[str, Any]:
    """Por faixa: (positivos observados + a) / (esperados + a), com a = 10.

    Comparar com o esperado pelo modelo de base evita contar duas vezes o risco que já
    vem do circuito e da estação do ano.
    """
    df = pd.DataFrame(
        {"y": y.to_numpy(), "e": np.asarray(expected, dtype=np.float64), "b": labels.to_numpy()}
    )
    g = df.groupby("b").agg(linhas=("y", "size"), observados=("y", "sum"), esperados=("e", "sum"))
    out = {}
    for label in order:
        if label in g.index:
            r = g.loc[label]
            factor = (r["observados"] + RAIN_PSEUDO_POSITIVES) / (
                r["esperados"] + RAIN_PSEUDO_POSITIVES
            )
            out[label] = {
                "linhas": int(r["linhas"]),
                "observados": int(r["observados"]),
                "esperados": float(r["esperados"]),
                "fator": float(factor),
            }
    return out


def apply_bin_factors(
    base_eval: npt.ArrayLike, labels: pd.Series, factors: dict[str, Any]
) -> npt.NDArray[np.float64]:
    """Previsão de base × fator da faixa (faixa ausente no treino: fator 1)."""
    f = labels.map({k: v["fator"] for k, v in factors.items()}).fillna(1.0)
    adjusted = np.asarray(base_eval, dtype=np.float64) * f.to_numpy(np.float64)
    return np.asarray(np.clip(adjusted, 0.0, 1.0), dtype=np.float64)


def rain_factors(y: pd.Series, expected: npt.ArrayLike, rain_mm: pd.Series) -> dict[str, Any]:
    return factors_by_bin(y, expected, rain_bin(rain_mm), RAIN_BIN_ORDER)


def predict_rain_adjusted(
    base_eval: npt.ArrayLike, rain_eval: pd.Series, factors: dict[str, Any]
) -> npt.NDArray[np.float64]:
    return apply_bin_factors(base_eval, rain_bin(rain_eval), factors)
