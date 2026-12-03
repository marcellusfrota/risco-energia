"""Protocolo temporal da Fase 1 (SPECS §6.4.1, D-008) e trava do holdout."""

from datetime import date

import pandas as pd

from risco_energia_ce.errors import RiscoEnergiaError

VALIDATION_MONTHS: tuple[date, ...] = tuple(date(2026, m, 1) for m in range(1, 7))
HOLDOUT_MONTHS: tuple[date, ...] = tuple(date(2026, m, 1) for m in range(7, 10))
# True desde a avaliação única do holdout (2026-12-01, reports/f1_holdout.md) e o gate F1 GO
# (D-024): o produto passa a mostrar e a ajustar com os meses do holdout (D-020). As funções
# de avaliação continuam recusando esses meses sem `allow_holdout`.
HOLDOUT_RELEASED = True
REGIMES = ("operacional", "oraculo")
LABELS = ("y_k100", "y_k1000")


class HoldoutLockedError(RiscoEnergiaError):
    """Tentativa de avaliar o holdout antes de a configuração ser congelada e aprovada."""


def check_months(months: tuple[date, ...], allow_holdout: bool = False) -> None:
    touched = sorted(set(months) & set(HOLDOUT_MONTHS))
    if touched and not allow_holdout:
        raise HoldoutLockedError(
            f"Meses do holdout ({', '.join(m.isoformat() for m in touched)}) só são avaliados "
            "uma vez, ao fim da Fase 1, com a configuração congelada e aprovada."
        )


def _shift_months(month: date, delta: int) -> date:
    index = month.year * 12 + month.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def training_end(month: date, regime: str) -> date:
    """Primeiro dia **fora** do treino para avaliar `month` (fim exclusivo).

    Operacional: rótulos só até o fim de M−2 (atraso de publicação). Oráculo: até o fim de M−1.
    """
    if regime == "operacional":
        return _shift_months(month, -1)
    if regime == "oraculo":
        return month
    raise ValueError(f"Regime desconhecido: {regime}")


def split_masks(panel: pd.DataFrame, month: date, regime: str) -> tuple[pd.Series, pd.Series]:
    """Máscaras de treino e avaliação para um mês."""
    end = pd.Timestamp(training_end(month, regime))
    next_month = pd.Timestamp(_shift_months(month, 1))
    day = pd.to_datetime(panel["dia"])
    train = day < end
    evaluate = (day >= pd.Timestamp(month)) & (day < next_month)
    return train, evaluate
