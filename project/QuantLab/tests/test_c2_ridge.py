"""Tests for the C2 Ridge wrapper (pre-specified interaction control).

Coverage:
* zero interaction column -> C2 predictions match baseline Ridge (same path, same
  selected alpha, same validation IC) within numerical tolerance;
* the extra INTERACTION feature really is used (9-feature cfg, all-zero vs real
  interaction, model_trials and fold audit);
* schema/ids: predictions use PREDICTION_COLUMNS with model_id ridge_c2, trials
  use MODEL_TRIAL_COLUMNS with model_id ridge_c2;
* validation errors, input/cfg purity, determinism, unestimable folds;
* end-to-end seed-501 nonlinear market through the real scorer/label/fold path.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.config import load_config
from quantlab.data.calendar import build_schedule
from quantlab.errors import InputError
from quantlab.experiments import c2_ridge
from quantlab.experiments.c2_ridge import (
    C2_FACTOR,
    C2_INTERACTION_COLUMN,
    C2_MODEL_ID,
    run_c2_cv,
    run_c2_predictions,
)
from quantlab.experiments.phase2_dgp import build_market
from quantlab.models import (
    MODEL_TRIAL_COLUMNS,
    PREDICTION_COLUMNS,
    make_folds,
    run_model_cv,
)
from quantlab.pipeline import _compute_scores_for_schedule, _score_panel
from quantlab.research.interaction import attach_interaction_feature
from quantlab.research.labels import build_labels

TZ = "Asia/Shanghai"
FACTORS = ["MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"]
SYMBOLS = [f"S{i:02d}" for i in range(20)]
BASELINE_PLAN = (
    [(2018, month) for month in range(1, 13)]
    + [(2019, month) for month in range(1, 13)]
    + [(2020, month) for month in range(1, 7)]
)


def make_config(*, ridge_alphas: list[float] | None = None) -> dict:
    return {
        "seed": 42,
        "timezone": TZ,
        "factors": list(FACTORS),
        "signs": [1] * len(FACTORS),
        "models": ["ridge", "lightgbm"],
        "models_config": {
            "ridge_alphas": [0.1, 1.0, 10.0] if ridge_alphas is None else list(ridge_alphas),
            "lgbm_num_leaves": [7, 15],
            "lgbm_n_estimators": 100,
            "lgbm_learning_rate": 0.05,
            "lgbm_random_state": 42,
            "lgbm_n_jobs": 1,
            "lgbm_deterministic": True,
            "lgbm_force_col_wise": True,
        },
    }


def label_end_for(signal_date: pd.Timestamp, months_ahead: int = 2) -> pd.Timestamp:
    total = int(signal_date.year) * 12 + (int(signal_date.month) - 1) + months_ahead
    year, month0 = divmod(total, 12)
    return pd.Timestamp(year=year, month=month0 + 1, day=1, hour=9, minute=30, tz=TZ)


def build_panel(
    *,
    seed: int = 7,
    noise: float = 0.7,
    interaction_weight: float = 0.0,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (8-factor score panel, labels, panel with INTERACTION_pct)."""

    rng = np.random.default_rng(seed)
    symbols = list(SYMBOLS)
    score_rows: list[dict] = []
    base_signal: list[float] = []
    for year, month in BASELINE_PLAN:
        sig = pd.Timestamp(year=year, month=month, day=28)
        raw = pd.DataFrame(rng.normal(size=(len(symbols), len(FACTORS))), columns=FACTORS)
        pct = raw.rank(method="average", pct=True)
        signal = (
            0.5 * pct["MOM20"].to_numpy()
            - 0.4 * pct["MOM60"].to_numpy()
            + 0.3 * pct["MOM120"].to_numpy()
        )
        for i, symbol in enumerate(symbols):
            row = {"signal_date": sig, "symbol": symbol}
            row.update({f"{f}_pct": float(pct[f].iloc[i]) for f in FACTORS})
            score_rows.append(row)
            base_signal.append(float(signal[i]))
    score = pd.DataFrame(score_rows)
    attached = attach_interaction_feature(score)
    interaction = attached[C2_INTERACTION_COLUMN].to_numpy(dtype=float)
    signal_arr = np.asarray(base_signal, dtype=float)
    forward = (
        signal_arr + float(interaction_weight) * interaction
        + rng.normal(0.0, float(noise), size=len(signal_arr))
    )
    label_rows: list[dict] = []
    for i, row in score.iterrows():
        sig = pd.Timestamp(row["signal_date"])
        label_rows.append(
            {
                "signal_date": sig,
                "symbol": str(row["symbol"]),
                "label_end": label_end_for(sig),
                "forward_return": float(forward[i]),
                "label_status": "ok",
            }
        )
    return score, pd.DataFrame(label_rows), attached


@pytest.fixture(scope="module")
def baseline() -> dict:
    config = make_config()
    score, labels, attached = build_panel(seed=7, noise=0.7, interaction_weight=0.0)
    folds = make_folds(labels, config, years=[2020])
    base_cfg = {**config, "models": ["ridge"]}
    preds, trials, audit = run_model_cv(score, labels, folds, base_cfg)
    return {
        "config": config,
        "score": score,
        "labels": labels,
        "attached": attached,
        "folds": folds,
        "base_preds": preds,
        "base_trials": trials,
        "base_audit": audit,
    }


@pytest.fixture(scope="module")
def interaction_case() -> dict:
    config = make_config()
    score, labels, attached = build_panel(seed=13, noise=0.7, interaction_weight=2.0)
    folds = make_folds(labels, config, years=[2020])
    base_cfg = {**config, "models": ["ridge"]}
    base_preds, base_trials, base_audit = run_model_cv(score, labels, folds, base_cfg)
    c2_preds, c2_trials = run_c2_predictions(attached, labels, folds, config)
    return {
        "config": config,
        "score": score,
        "labels": labels,
        "attached": attached,
        "folds": folds,
        "base_preds": base_preds,
        "base_trials": base_trials,
        "base_audit": base_audit,
        "c2_preds": c2_preds,
        "c2_trials": c2_trials,
    }


# ---------------------------------------------------------------------------
# (d) Zero interaction column -> same predictions as baseline Ridge
# ---------------------------------------------------------------------------
def test_c2_zero_interaction_equals_base_ridge(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]
    base_preds = baseline["base_preds"]
    base_trials = baseline["base_trials"]
    assert len(folds) == 1 and folds[0]["test_year"] == 2020

    zero_panel = score.copy()
    zero_panel[C2_INTERACTION_COLUMN] = 0.0
    zero_snapshot = zero_panel.copy(deep=True)
    config_snapshot = {k: (list(v) if isinstance(v, list) else v) for k, v in config.items()}
    c2_preds, c2_trials = run_c2_predictions(zero_panel, labels, folds, config)

    # Inputs are not mutated.
    pd.testing.assert_frame_equal(zero_panel, zero_snapshot, check_exact=True)
    assert config["factors"] == config_snapshot["factors"] == FACTORS
    assert config["models"] == config_snapshot["models"] == ["ridge", "lightgbm"]

    # Schema and ids.
    assert list(c2_preds.columns) == PREDICTION_COLUMNS
    assert list(c2_trials.columns) == MODEL_TRIAL_COLUMNS
    assert set(c2_preds["model_id"]) == {C2_MODEL_ID}
    assert set(c2_trials["model_id"]) == {C2_MODEL_ID}
    assert len(c2_preds) == len(base_preds) == 120
    assert set(c2_preds["symbol"]) == set(SYMBOLS)
    assert not c2_preds.duplicated(["model_id", "signal_date", "symbol"]).any()
    assert c2_preds.equals(
        c2_preds.sort_values(["model_id", "signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    )

    merged = c2_preds.merge(
        base_preds, on=["signal_date", "symbol"], suffixes=("_c2", "_base"), validate="one_to_one"
    )
    assert len(merged) == 120
    np.testing.assert_allclose(
        merged["score_c2"].to_numpy(dtype=float),
        merged["score_base"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-12,
    )
    pd.testing.assert_series_equal(
        merged["training_cutoff_c2"], merged["training_cutoff_base"], check_names=False
    )

    # Same validation-selection evidence as the baseline Ridge path, only the
    # report-level model id differs.
    expected_trials = base_trials.reset_index(drop=True).copy()
    expected_trials["model_id"] = C2_MODEL_ID
    pd.testing.assert_frame_equal(
        c2_trials.reset_index(drop=True), expected_trials, check_exact=False, rtol=1e-12, atol=1e-12
    )
    assert int(c2_trials["selected"].sum()) == 1


# ---------------------------------------------------------------------------
# C2 really uses the ninth feature and reuses the shared Ridge path
# ---------------------------------------------------------------------------
def test_c2_uses_nine_features_and_interaction_changes_predictions(
    interaction_case: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = interaction_case["config"]
    attached = interaction_case["attached"]
    labels = interaction_case["labels"]
    folds = interaction_case["folds"]
    base_preds = interaction_case["base_preds"]
    base_trials = interaction_case["base_trials"]
    c2_preds = interaction_case["c2_preds"]
    c2_trials = interaction_case["c2_trials"]

    assert list(attached.columns).count(C2_INTERACTION_COLUMN) == 1
    assert float(attached[C2_INTERACTION_COLUMN].std(ddof=1)) > 0.5
    assert float(attached[C2_INTERACTION_COLUMN].abs().max()) <= 3.0
    assert C2_FACTOR == "INTERACTION" and C2_INTERACTION_COLUMN == "INTERACTION_pct"

    merged = c2_preds.merge(
        base_preds, on=["signal_date", "symbol"], suffixes=("_c2", "_base"), validate="one_to_one"
    )
    assert len(merged) == 120
    assert not np.allclose(
        merged["score_c2"].to_numpy(dtype=float),
        merged["score_base"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-8,
    ), "the real interaction column must move C2 predictions"
    assert not np.allclose(
        c2_trials["val_mean_rank_ic"].to_numpy(dtype=float),
        base_trials["val_mean_rank_ic"].to_numpy(dtype=float),
        equal_nan=True,
    ), "validation selection must see the interaction column"

    # All-zero interaction on the same labels reproduces baseline Ridge, so the
    # difference above is attributable to the ninth column, not the wrapper.
    zero_panel = attached.assign(**{C2_INTERACTION_COLUMN: 0.0})
    zero_preds, zero_trials = run_c2_predictions(zero_panel, labels, folds, config)
    zero_merged = zero_preds.merge(
        base_preds, on=["signal_date", "symbol"], suffixes=("_zero", "_base"), validate="one_to_one"
    )
    np.testing.assert_allclose(
        zero_merged["score_zero"].to_numpy(dtype=float),
        zero_merged["score_base"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-12,
    )
    real_vs_zero = c2_preds.merge(
        zero_preds, on=["signal_date", "symbol"], suffixes=("_real", "_zero"), validate="one_to_one"
    )
    assert not np.allclose(
        real_vs_zero["score_real"].to_numpy(dtype=float),
        real_vs_zero["score_zero"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-8,
    )

    # Spy on the trainer call: the wrapper must pass 9 factors and ridge only,
    # and the panel handed to run_model_cv must already contain INTERACTION_pct.
    captured: dict = {}
    real_run_model_cv = c2_ridge.run_model_cv

    def spy(score_panel, labels_arg, folds_arg, cfg_arg):
        captured["factors"] = list(cfg_arg["factors"])
        captured["models"] = list(cfg_arg["models"])
        captured["has_interaction"] = C2_INTERACTION_COLUMN in score_panel.columns
        captured["n_feature_cols"] = len(cfg_arg["factors"])
        return real_run_model_cv(score_panel, labels_arg, folds_arg, cfg_arg)

    monkeypatch.setattr(c2_ridge, "run_model_cv", spy)
    again_preds, again_trials = run_c2_predictions(attached, labels, folds, config)
    assert captured == {
        "factors": [*FACTORS, C2_FACTOR],
        "models": ["ridge"],
        "has_interaction": True,
        "n_feature_cols": 9,
    }
    # Deterministic on the same inputs.
    pd.testing.assert_frame_equal(again_preds, c2_preds, check_exact=True)
    pd.testing.assert_frame_equal(again_trials, c2_trials, check_exact=True)
    assert config["factors"] == FACTORS and config["models"] == ["ridge", "lightgbm"]

    # Trials are the shared Ridge grid: three alphas, exactly one selected.
    assert len(c2_trials) == 3
    assert c2_trials.groupby("test_year")["selected"].sum().eq(1).all()
    assert set(c2_trials["param_value"]) == {0.1, 1.0, 10.0}
    assert (c2_trials["param_name"] == "alpha").all()
    selected = c2_trials.loc[c2_trials["selected"]].iloc[0]
    assert selected["status"] == "selected"
    assert selected["val_months"] == 10 and selected["val_rows"] == 200 and selected["train_rows"] == 200


# ---------------------------------------------------------------------------
# Validation and error paths
# ---------------------------------------------------------------------------
def test_c2_validation_errors(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]
    with_interaction = score.assign(**{C2_INTERACTION_COLUMN: 0.0})

    with pytest.raises(InputError, match="INTERACTION_pct"):
        run_c2_predictions(score, labels, folds, config)
    with pytest.raises(InputError, match="already contains"):
        run_c2_predictions(
            with_interaction, labels, folds, {**config, "factors": [*FACTORS, C2_FACTOR]}
        )
    with pytest.raises(InputError, match="factors"):
        run_c2_predictions(
            with_interaction, labels, folds, {k: v for k, v in config.items() if k != "factors"}
        )
    with pytest.raises(InputError, match="MOM20_pct"):
        run_c2_predictions(with_interaction.drop(columns=["MOM20_pct"]), labels, folds, config)
    with pytest.raises(InputError, match="non-finite"):
        run_c2_predictions(
            with_interaction.assign(**{C2_INTERACTION_COLUMN: np.nan}), labels, folds, config
        )
    with pytest.raises(InputError):
        run_c2_predictions("not a frame", labels, folds, config)  # type: ignore[arg-type]


def test_c2_unestimable_fold_keeps_schema(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    only_2020 = labels.loc[labels["signal_date"].dt.year == 2020].reset_index(drop=True)
    score_2020 = score.loc[score["signal_date"].dt.year == 2020].reset_index(drop=True)
    folds = make_folds(only_2020, config, years=[2020])
    panel = attach_interaction_feature(score_2020)

    preds, trials = run_c2_predictions(panel, only_2020, folds, config)
    assert list(preds.columns) == PREDICTION_COLUMNS
    assert len(preds) == 0
    assert list(trials.columns) == MODEL_TRIAL_COLUMNS
    assert len(trials) == 3
    assert set(trials["model_id"]) == {C2_MODEL_ID}
    assert set(trials["status"]) == {"unestimable"}
    assert not trials["selected"].any()


# ---------------------------------------------------------------------------
# Optional fold audit helper
# ---------------------------------------------------------------------------
def test_run_c2_cv_audit_matches_shared_path(interaction_case: dict) -> None:
    config = interaction_case["config"]
    attached = interaction_case["attached"]
    labels = interaction_case["labels"]
    folds = interaction_case["folds"]
    base_audit = interaction_case["base_audit"]

    preds, trials, audit = run_c2_cv(attached, labels, folds, config)
    pd.testing.assert_frame_equal(preds, interaction_case["c2_preds"], check_exact=True)
    pd.testing.assert_frame_equal(trials, interaction_case["c2_trials"], check_exact=True)
    assert audit["predicted_models"].tolist() == [C2_MODEL_ID]
    assert base_audit["predicted_models"].tolist() == ["ridge"]
    count_cols = [
        "test_year",
        "fit_asof",
        "validation_start",
        "train_rows_used",
        "val_rows_used",
        "refit_rows",
        "test_score_rows",
        "test_score_months",
        "test_score_symbols",
        "prediction_rows",
    ]
    pd.testing.assert_frame_equal(
        audit[count_cols].reset_index(drop=True),
        base_audit[count_cols].reset_index(drop=True),
        check_exact=True,
    )
    for _, row in audit.iterrows():
        selected = trials.loc[(trials["test_year"] == row["test_year"]) & trials["selected"]]
        assert len(selected) == 1
        assert float(row["ridge_alpha"]) == float(selected.iloc[0]["param_value"])
        assert float(row["ridge_val_mean_rank_ic"]) == pytest.approx(
            float(selected.iloc[0]["val_mean_rank_ic"]), abs=1e-15
        )
        assert row["ridge_status"] == "ok"
        assert int(row["prediction_rows"]) == len(preds)
    assert int(audit["test_score_rows"].iloc[0]) == 120


# ---------------------------------------------------------------------------
# End-to-end seed-501 nonlinear market through the real pipeline
# ---------------------------------------------------------------------------
def test_c2_end_to_end_seed501_nonlinear_pipeline() -> None:
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    cfg.update(
        {
            "warmup_start": "2014-01-01",
            "signal_start": "2015-01-01",
            "dev_end": "2020-06-30",
            "holdout_start": "2020-07-01",
            "holdout_end": "2020-12-31",
            "data_end": "2020-12-31",
        }
    )
    tables, meta = build_market(cfg, 501, "nonlinear", strength=0.02, validate=True)
    assert len(meta["symbols"]) == 64
    schedule = build_schedule(
        tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables, schedule, cfg)
    labels = build_labels(schedule, tables["bars"], tables["events"])
    folds = make_folds(labels, cfg, years=[2020])
    panel = attach_interaction_feature(_score_panel(scores, cfg))
    assert panel.groupby("signal_date").size().eq(60).all()
    assert panel[C2_INTERACTION_COLUMN].std(ddof=1) > 0.5

    c2_preds, c2_trials = run_c2_predictions(panel, labels, folds, cfg)
    base_preds, base_trials, _ = run_model_cv(
        panel.drop(columns=[C2_INTERACTION_COLUMN]), labels, folds, {**cfg, "models": ["ridge"]}
    )
    assert list(c2_preds.columns) == PREDICTION_COLUMNS
    assert set(c2_preds["model_id"]) == {C2_MODEL_ID}
    assert c2_preds["signal_date"].dt.year.eq(2020).all()
    assert len(c2_preds) == len(base_preds) == 240
    assert c2_preds["signal_date"].nunique() == 4
    assert c2_preds["symbol"].nunique() == 60
    assert np.isfinite(c2_preds["score"].to_numpy(dtype=float)).all()

    aligned = c2_preds.merge(
        base_preds, on=["signal_date", "symbol"], suffixes=("_c2", "_base"), validate="one_to_one"
    )
    assert len(aligned) == 240
    assert not np.allclose(
        aligned["score_c2"].to_numpy(dtype=float),
        aligned["score_base"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-8,
    )

    c2_selected = c2_trials.loc[c2_trials["selected"]].iloc[0]
    base_selected = base_trials.loc[base_trials["selected"]].iloc[0]
    # The generator drift in this market is exactly the pre-specified interaction;
    # giving it to Ridge should clearly improve validation selection on seed 501.
    assert float(c2_selected["val_mean_rank_ic"]) > 0.15
    assert float(c2_selected["val_mean_rank_ic"]) > float(base_selected["val_mean_rank_ic"]) + 0.05
    assert c2_trials["model_id"].eq(C2_MODEL_ID).all()

