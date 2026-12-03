"""Métricas de classificação rara, com numerador e denominador explícitos."""

from collections.abc import Callable
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


def average_precision(y: npt.ArrayLike, score: npt.ArrayLike) -> float:
    """PR-AUC como soma de degraus (empates de score formam um único limiar)."""
    yy = np.asarray(y, dtype=np.int64)
    ss = np.asarray(score, dtype=np.float64)
    positives = int(yy.sum())
    if positives == 0:
        return float("nan")
    order = np.argsort(-ss, kind="mergesort")
    y_sorted, s_sorted = yy[order], ss[order]
    last_of_threshold = np.r_[np.flatnonzero(np.diff(s_sorted)), len(yy) - 1]
    tp = np.cumsum(y_sorted)[last_of_threshold]
    precision = tp / (last_of_threshold + 1)
    recall = tp / positives
    return float(np.sum(np.diff(np.r_[0.0, recall]) * precision))


def roc_auc(y: npt.ArrayLike, score: npt.ArrayLike) -> float:
    """ROC-AUC pela estatística de Mann–Whitney, com postos médios nos empates."""
    yy = np.asarray(y, dtype=np.int64)
    n_pos = int(yy.sum())
    n_neg = len(yy) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = pd.Series(np.asarray(score, dtype=np.float64)).rank(method="average").to_numpy()
    return float((ranks[yy == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def brier(y: npt.ArrayLike, p: npt.ArrayLike) -> float:
    yy = np.asarray(y, dtype=np.float64)
    return float(np.mean((np.asarray(p, dtype=np.float64) - yy) ** 2))


def calibration_table(y: npt.ArrayLike, p: npt.ArrayLike, bins: int = 10) -> list[dict[str, Any]]:
    """Faixas de mesma contagem pela probabilidade prevista (empates ficam na mesma faixa)."""
    df = pd.DataFrame({"y": np.asarray(y, dtype=np.float64), "p": np.asarray(p, dtype=np.float64)})
    if df["p"].nunique() <= 1:
        df["faixa"] = 0  # previsão constante: uma faixa só
    else:
        df["faixa"] = pd.qcut(df["p"].rank(method="min"), bins, labels=False, duplicates="drop")
    g = df.groupby("faixa", sort=True).agg(
        n=("y", "size"), prevista=("p", "mean"), observada=("y", "mean")
    )
    return [
        {"n": int(r.n), "prevista": float(r.prevista), "observada": float(r.observada)}
        for r in g.itertuples()
    ]


def ece(y: npt.ArrayLike, p: npt.ArrayLike, bins: int = 10) -> float:
    table = calibration_table(y, p, bins)
    total = sum(b["n"] for b in table)
    return float(sum(b["n"] * abs(b["prevista"] - b["observada"]) for b in table) / total)


def top_k_per_day(
    y: npt.ArrayLike, score: npt.ArrayLike, day: npt.ArrayLike, k: int, seed: int
) -> dict[str, int]:
    """Os `k` maiores scores de cada dia; empates desfeitos por sorteio com semente fixa.

    Returns:
        acertos (positivos na lista), sinalizados (k × dias) e positivos (todos do período).
    """
    yy = np.asarray(y, dtype=np.int64)
    tiebreak = np.random.default_rng(seed).random(len(yy))
    df = pd.DataFrame({"y": yy, "s": np.asarray(score, dtype=np.float64), "d": day, "t": tiebreak})
    df = df.sort_values(["d", "s", "t"], ascending=[True, False, True], kind="mergesort")
    top = df.groupby("d", sort=False).head(k)
    return {
        "acertos": int(top["y"].sum()),
        "sinalizados": len(top),
        "positivos": int(yy.sum()),
    }


def bootstrap_by_day(
    y: npt.ArrayLike,
    score: npt.ArrayLike,
    day: npt.ArrayLike,
    metric: Callable[[FloatArray, FloatArray], float],
    reps: int,
    seed: int,
) -> tuple[float, float]:
    """IC de 95% reamostrando dias inteiros (os circuitos do mesmo dia andam juntos)."""
    yy = np.asarray(y, dtype=np.float64)
    ss = np.asarray(score, dtype=np.float64)
    codes, uniques = pd.factorize(pd.Series(day), sort=True)
    groups = [np.flatnonzero(codes == i) for i in range(len(uniques))]
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(reps):
        idx = np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        values.append(metric(yy[idx], ss[idx]))
    low, high = np.nanpercentile(values, [2.5, 97.5])
    return float(low), float(high)
