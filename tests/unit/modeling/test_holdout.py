"""Gate F1 e travas do comando de avaliação única do holdout."""

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from risco_energia_ce import cli
from risco_energia_ce.modeling.holdout import PRODUCT_MODELS, gate_f1


def result(bss: float, ci_high: float, ece: float, roc: float) -> dict[str, Any]:
    metrics = {
        "brier_skill_vs_B0": bss,
        "brier_dif_vs_B0_ic95": (ci_high - 0.01, ci_high),
        "ece": ece,
        "roc_auc": roc,
    }
    return {
        "resultados": {
            f"{h}/operacional/y_k100": {"validacao": {PRODUCT_MODELS[h]: metrics}}
            for h in ("semana", "mes")
        }
    }


def test_gate_go_conditional_and_no_go() -> None:
    assert gate_f1(result(0.2, -0.001, 0.01, 0.8))["recomendacao"] == "GO"
    # Só a calibração falha (0,04 > 0,03 na semana): CONDITIONAL.
    g = gate_f1(result(0.2, -0.001, 0.04, 0.8))
    assert g["por_horizonte"]["semana"]["recomendacao"] == "CONDITIONAL"
    assert g["por_horizonte"]["mes"]["recomendacao"] == "GO"  # limite do mês é 0,05
    assert g["recomendacao"] == "CONDITIONAL"
    # Ganho pontual, mas o intervalo da semana cruza zero: sem ganho demonstrado.
    g = gate_f1(result(0.01, 0.002, 0.01, 0.8))
    assert g["por_horizonte"]["semana"]["recomendacao"] == "NO-GO"
    assert g["por_horizonte"]["mes"]["recomendacao"] == "GO"  # no mês vale o ponto
    assert g["recomendacao"] == "NO-GO"
    assert gate_f1(result(0.2, -0.001, 0.01, 0.6))["recomendacao"] == "NO-GO"


def test_holdout_command_refuses_without_confirmation_and_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence = tmp_path / "f1_holdout.json"
    monkeypatch.setattr(cli, "HOLDOUT_EVIDENCE", evidence)
    monkeypatch.setattr(cli, "PANEL_PATH", tmp_path / "nao_existe.parquet")
    runner = CliRunner()
    out = runner.invoke(cli.app, ["holdout"])
    assert out.exit_code != 0 and "--confirmo-avaliacao-unica" in out.output
    evidence.write_text("{}", encoding="utf-8")
    out = runner.invoke(cli.app, ["holdout", "--confirmo-avaliacao-unica"])
    assert out.exit_code != 0 and "segunda avaliação" in out.output


def test_holdout_path_runs_end_to_end_on_synthetic_data() -> None:
    """Ensaio do caminho do holdout (jul–set) com dados sintéticos: nada pode quebrar no meio
    da avaliação única."""
    from datetime import date

    from risco_energia_ce.modeling.evaluation import evaluate_baselines
    from risco_energia_ce.modeling.horizons import evaluate_horizons
    from risco_energia_ce.modeling.protocol import HOLDOUT_MONTHS
    from risco_energia_ce.reporting.holdout_report import render_holdout_report
    from risco_energia_ce.reporting.horizons_report import render_horizons_report
    from tests.unit.modeling.test_horizons import panel as window_panel
    from tests.unit.modeling.test_horizons import with_ml_columns
    from tests.unit.modeling.test_ml_models import panel as daily_panel

    p = with_ml_columns(window_panel(date(2025, 11, 1), 334, {"A": 0.4, "B": 0.05, "C": 0.2}))
    horizons = evaluate_horizons(
        p, months=HOLDOUT_MONTHS, bootstrap_reps=5, allow_holdout=True, with_ml=True
    )
    gate = gate_f1(horizons)
    assert gate["recomendacao"] in {"GO", "CONDITIONAL", "NO-GO"}
    payload = {"avaliado_em": "2026-12-01T00:00:00+00:00", "gate": gate, "horizontes": horizons}
    assert "Recomendação técnica" in render_holdout_report(payload)
    assert "holdout jul–set/2026" in render_horizons_report(horizons, holdout=True)
    daily = evaluate_baselines(
        daily_panel(334), months=HOLDOUT_MONTHS, bootstrap_reps=5, allow_holdout=True, ml=True
    )
    assert {"B3", "M1"} <= set(daily["resultados"]["operacional/y_k100"]["validacao"])
