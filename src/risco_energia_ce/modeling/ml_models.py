"""B3 (regressão logística) e M1 (LightGBM) — docs/fase1_benchmark.md §4.1.

Parâmetros fixos, sem busca na validação. Todas as variáveis existem no `as_of` do regime,
exceto as de teto (`ceiling=True`), que só medem o limite e nunca são resultado do produto.
"""

import logging
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from risco_energia_ce.modeling.baselines import HISTORY_COLUMNS, SMOOTHING_DAYS

logger = logging.getLogger(__name__)

SEED = 42
LGBM_PARAMS: dict[str, Any] = {
    "n_estimators": 300,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 200,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": SEED,
    "n_jobs": 6,
    "verbose": -1,
}


def _ratio(num: pd.Series, den: pd.Series) -> pd.Series:
    return (num / den.where(den > 0)).astype("float64")


def _with_flag(f: dict[str, pd.Series], name: str, values: pd.Series) -> None:
    """Valor com ausência virando 0, mais um indicador de ausência."""
    f[f"{name}_ausente"] = values.isna().astype("float32")
    f[name] = values.fillna(0.0)


def feature_frame(
    df: pd.DataFrame, regime: str, label: str, p0: float, ceiling: bool = False
) -> pd.DataFrame:
    """Variáveis de §4.1 para as linhas de `df` no regime dado."""
    pos_col, days_col = HISTORY_COLUMNS[(regime, label)]
    prefix = "op" if regime == "operacional" else "or"
    f: dict[str, pd.Series] = {}
    f["taxa_b1"] = (df[pos_col] + SMOOTHING_DAYS * p0) / (df[days_col] + SMOOTHING_DAYS)
    f["log_dias_hist"] = np.log1p(df[days_col].astype("float64"))
    _with_flag(f, "taxa_qualquer", _ratio(df[f"{prefix}_dias_qualquer"], df[days_col]))
    # Janelas de 90 dias e do mesmo mês do ano anterior usam o corte operacional (mais
    # antigo), então valem nos dois regimes.
    _with_flag(f, "taxa_90d", _ratio(df["op_pos_k100_90"], df["op_dias_90"]))
    _with_flag(
        f, "taxa_mes_ano_ant", _ratio(df["op_pos_k100_mes_ano_ant"], df["op_dias_mes_ano_ant"])
    )
    if regime == "oraculo":
        f["y_ontem"] = df["or_y_ontem"].astype("float64").fillna(0.0)
        f["pos_7d"] = df["or_pos_k100_7d"].astype("float64")
    f["log_uc"] = df["log_uc"].fillna(0.0)
    f["log_km_rede"] = np.log1p(df["comprimento_km"].fillna(0.0))
    f["log_area"] = np.log1p(df["envoltoria_km2"].fillna(0.0))
    f["frac_urbano"] = df["frac_urbano"].fillna(0.0)
    f["log_transformadores"] = np.log1p(df["n_transformadores"].fillna(0).astype("float64"))
    angle = 2 * np.pi * (df["mes_do_ano"].astype("float64") - 1) / 12
    f["mes_sen"], f["mes_cos"] = np.sin(angle), np.cos(angle)
    for d in range(1, 7):  # domingo (7) é a referência
        f[f"dia_semana_{d}"] = (df["dia_semana"] == d).astype("float32")
    rain = "op_chuva" if regime == "operacional" else "or_chuva"
    if f"{rain}_max_d1" in df:
        _with_flag(f, "log_chuva_d1", np.log1p(df[f"{rain}_max_d1"].astype("float64")))
        _with_flag(f, "log_chuva_3d", np.log1p(df[f"{rain}_max_3d"].astype("float64")))
    if "vento_pct_d1" in df:
        _with_flag(f, "vento_pct_d1", df["vento_pct_d1"].astype("float64"))
    if ceiling:
        _with_flag(f, "teto_log_chuva_janela", np.log1p(df["teto_max_janela"].astype("float64")))
        _with_flag(f, "teto_vento_pct_d0", df["teto_vento_pct_d0"].astype("float64"))
    return pd.DataFrame(f, index=df.index).astype("float32")


def fit_predict(
    model: str, x_train: pd.DataFrame, y_train: pd.Series, x_eval: pd.DataFrame
) -> npt.NDArray[np.float64]:
    """Treina `model` ('B3' ou 'M1') e devolve a probabilidade da classe positiva."""
    if model == "B3":
        clf = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=300))
    elif model == "M1":
        clf = LGBMClassifier(**LGBM_PARAMS)
    else:
        raise ValueError(f"Modelo desconhecido: {model}")
    clf.fit(x_train, y_train.to_numpy())
    proba = clf.predict_proba(x_eval)[:, 1]
    logger.info("ml.fit model=%s rows=%d features=%d", model, len(x_train), x_train.shape[1])
    return np.asarray(proba, dtype=np.float64)


def window_feature_frame(
    windows: pd.DataFrame, regime: str, label: str, p0: float, h3: npt.ArrayLike
) -> pd.DataFrame:
    """Variáveis de J1 (docs/fase1_benchmark.md §6.1), lidas no 1º dia de cada janela.

    As do M1 sem dia da semana nem meteorologia, mais a probabilidade H3 da janela.
    """
    f = feature_frame(windows, regime, label, p0)
    dropped = [c for c in f.columns if c.startswith(("dia_semana_", "log_chuva", "vento"))]
    f = f.drop(columns=dropped)
    f["h3_janela"] = np.asarray(h3, dtype=np.float32)
    return f
