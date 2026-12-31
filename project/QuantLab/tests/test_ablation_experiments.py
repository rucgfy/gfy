"""Tests for the S1.5 factor ablation and category-equal experiments.

Covers:
* hand-calculated B_cat (four categories x 25%) scores and top-k selection;
* deterministic tie-break and min_names guard;
* controlled variant configuration (only factors/signs change);
* 6-month circular block bootstrap wiring;
* artifact contract and full-variant D/C equality against runs/demo-01
  (artifact tests skip when the experiment has not been run).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.artifacts import hash_object
from quantlab.config import config_for_manifest, load_config
from quantlab.errors import DataValidationError, InputError
from quantlab.experiments import ablation as ab
from quantlab.research.category_equal import (
    CATEGORY_EQUAL_FACTORS,
    CATEGORY_FACTORS,
    category_equal_targets,
    compute_category_equal_scores,
    select_category_equal_top_k,
)

ROOT = Path(__file__).resolve().parents[1]
ABLATION_DIR = ROOT / "runs" / "s1_5" / "ablation"
BASE_FACTORS = ["MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"]
BASE_SIGNS = [1, 1, 1, 1, -1, -1, -1, -1]
ABLATION_VARIANTS = ["full", "remove_momentum", "remove_reversal", "remove_volatility", "remove_turnover"]
ALL_VARIANTS = ABLATION_VARIANTS + ["category_equal"]


def _config(**overrides) -> dict:
    cfg = {
        "factors": list(BASE_FACTORS),
        "signs": list(BASE_SIGNS),
        "top_k": 2,
        "min_names": 5,
    }
    cfg.update(overrides)
    return cfg


def _hand_frame() -> pd.DataFrame:
    """Five names whose B_cat and B_full rankings deliberately differ.

    Raw values encode the desired direction-adjusted percentile ranks: for
    positive-sign factors higher raw = higher pct; for negative-sign factors
    lower (more negative) raw = higher pct.  For 5 names the pcts are
    0.2/0.4/0.6/0.8/1.0.
    """

    rows = {
        "symbol": ["A", "B", "C", "D", "E"],
        "MOM20": [5, 2, 3, 4, 1],
        "MOM60": [1, 5, 2, 4, 3],
        "MOM120": [1, 5, 3, 4, 2],
        "REV5": [5, 1, 2, 3, 4],
        "VOL20": [-5, -1, -2, -3, -4],
        "VOL60": [-5, -2, -1, -3, -4],
        "TURN20": [-5, -1, -2, -3, -4],
        "TURN60": [-5, -1, -2, -3, -4],
    }
    return pd.DataFrame(rows).assign(signal_date=pd.Timestamp("2020-01-31"))


# ---------------------------------------------------------------------------
# Hand-calculated category-equal scoring
# ---------------------------------------------------------------------------
def test_category_factors_cover_canonical_eight_factors():
    assert CATEGORY_EQUAL_FACTORS == tuple(BASE_FACTORS)
    assert CATEGORY_FACTORS["momentum"] == ("MOM20", "MOM60", "MOM120")
    assert CATEGORY_FACTORS["reversal"] == ("REV5",)
    assert CATEGORY_FACTORS["volatility"] == ("VOL20", "VOL60")
    assert CATEGORY_FACTORS["turnover"] == ("TURN20", "TURN60")


def test_category_equal_scores_hand_calculated():
    scores = compute_category_equal_scores(_hand_frame(), _config())
    by_symbol = scores.set_index("symbol")

    # Category means (all pcts are exact multiples of 0.2):
    # momentum = mean(MOM20, MOM60, MOM120); others single/average as below.
    momentum = {"A": 1.4 / 3, "B": 0.8, "C": 1.6 / 3, "D": 0.8, "E": 1.2 / 3}
    reversal = {"A": 1.0, "B": 0.2, "C": 0.4, "D": 0.6, "E": 0.8}
    volatility = {"A": 1.0, "B": 0.3, "C": 0.3, "D": 0.6, "E": 0.8}
    turnover = {"A": 1.0, "B": 0.2, "C": 0.4, "D": 0.6, "E": 0.8}
    for symbol in "ABCDE":
        assert by_symbol.loc[symbol, "momentum_score"] == pytest.approx(momentum[symbol], abs=1e-12)
        assert by_symbol.loc[symbol, "reversal_score"] == pytest.approx(reversal[symbol], abs=1e-12)
        assert by_symbol.loc[symbol, "volatility_score"] == pytest.approx(volatility[symbol], abs=1e-12)
        assert by_symbol.loc[symbol, "turnover_score"] == pytest.approx(turnover[symbol], abs=1e-12)
        expected = 0.25 * (momentum[symbol] + reversal[symbol] + volatility[symbol] + turnover[symbol])
        assert by_symbol.loc[symbol, "score"] == pytest.approx(round(expected, 12), abs=1e-12)

    # Explicit totals: A=(1.4/3+3)/4, E=0.7, D=0.65, C=0.408333..., B=0.375.
    expected_scores = {
        "A": 0.866666666667,
        "E": 0.700000000000,
        "D": 0.650000000000,
        "C": 0.408333333333,
        "B": 0.375000000000,
    }
    for symbol, expected in expected_scores.items():
        assert by_symbol.loc[symbol, "score"] == pytest.approx(expected, abs=1e-11)
    assert list(scores["symbol"]) == ["A", "E", "D", "C", "B"]
    assert list(scores["score_rank"].astype(int)) == [1, 2, 3, 4, 5]


def test_category_equal_differs_from_eight_column_equal_weight():
    scores = compute_category_equal_scores(_hand_frame(), _config())
    pct_cols = [f"{factor}_pct" for factor in BASE_FACTORS]
    b_full = scores[pct_cols].mean(axis=1).round(12)
    full_map = dict(zip(scores["symbol"], b_full))
    # B_full = mean of all eight direction-adjusted percentiles.
    assert full_map["A"] == pytest.approx((1.0 + 0.2 + 0.2 + 1.0 * 5) / 8, abs=1e-12)
    assert full_map["B"] == pytest.approx((0.4 + 1.0 + 1.0 + 0.2 + 0.2 + 0.4 + 0.2 + 0.2) / 8, abs=1e-12)
    assert full_map["C"] == pytest.approx((0.6 + 0.4 + 0.6 + 0.4 + 0.4 + 0.2 + 0.4 + 0.4) / 8, abs=1e-12)
    assert full_map["D"] == pytest.approx((0.8 + 0.8 + 0.8 + 0.6 * 5) / 8, abs=1e-12)
    assert full_map["E"] == pytest.approx((0.2 + 0.6 + 0.4 + 0.8 * 5) / 8, abs=1e-12)
    full_order = sorted(full_map, key=lambda s: (-full_map[s], s))
    cat_order = sorted(dict(zip(scores["symbol"], scores["score"])), key=lambda s: (-scores.set_index("symbol").loc[s, "score"], s))
    assert full_order[:3] == ["A", "D", "E"]
    assert cat_order[:3] == ["A", "E", "D"]
    assert full_order[:2] != cat_order[:2]


def test_category_equal_top_k_hand_calculated():
    cfg = _config()
    scores, targets = category_equal_targets(_hand_frame(), cfg, model_id="B_cat")
    assert list(targets.columns) == ["signal_date", "symbol", "rank", "score", "target_weight", "model_id"]
    assert len(targets) == 2
    assert list(targets["symbol"]) == ["A", "E"]
    assert list(targets["rank"].astype(int)) == [1, 2]
    assert targets["target_weight"].tolist() == pytest.approx([0.5, 0.5])
    assert (targets["model_id"] == "B_cat").all()
    assert targets["score"].tolist() == pytest.approx([0.866666666667, 0.7], abs=1e-11)
    # B_full top-2 would be A and D; B_cat top-2 is A and E.
    pct = [f"{f}_pct" for f in BASE_FACTORS]
    b_full = scores.assign(b_full=scores[pct].mean(axis=1)).sort_values(
        ["b_full", "symbol"], ascending=[False, True], kind="mergesort"
    )
    assert list(b_full["symbol"].head(2)) == ["A", "D"]
    assert list(scores["symbol"].head(2)) == ["A", "E"]


def test_category_equal_uses_exact_float_tie_break():
    cfg = {**_config(), "top_k": 2, "min_names": 4}
    frame = pd.DataFrame(
        {
            "signal_date": [pd.Timestamp("2020-01-31")] * 4,
            "symbol": ["S4", "S1", "S3", "S2"],
            **{factor: [1.0, 1.0, 1.0, 1.0] for factor in BASE_FACTORS},
        }
    )
    scores, targets = category_equal_targets(frame, cfg, model_id="B_cat")
    # All names have identical ranks -> identical score 0.625; symbol asc wins.
    assert scores["score"].tolist() == pytest.approx([0.625] * 4)
    assert list(scores["symbol"]) == ["S1", "S2", "S3", "S4"]
    assert list(scores["score_rank"].astype(int)) == [1, 2, 3, 4]
    assert list(targets["symbol"]) == ["S1", "S2"]
    assert targets["target_weight"].tolist() == pytest.approx([0.5, 0.5])


def test_category_equal_min_names_guard():
    cfg = _config(min_names=6, top_k=2)
    scores = compute_category_equal_scores(_hand_frame(), cfg)
    assert len(scores) == 5  # scores are still computed for diagnostics
    targets = select_category_equal_top_k(scores, cfg, model_id="B_cat")
    assert targets.empty
    assert list(targets.columns) == ["signal_date", "symbol", "rank", "score", "target_weight", "model_id"]
    _, wrapped = category_equal_targets(_hand_frame(), cfg, model_id="B_cat")
    assert wrapped.empty


def test_category_equal_multi_month_ranking_is_per_date():
    frame = _hand_frame()
    second = frame.assign(signal_date=pd.Timestamp("2020-02-28"))
    second["MOM20"] = second["MOM20"][::-1].to_numpy()
    both = pd.concat([frame, second], ignore_index=True)
    scores = compute_category_equal_scores(both, _config(min_names=5, top_k=2))
    assert len(scores) == 10
    assert scores.groupby("signal_date")["score_rank"].agg(list).to_dict() == {
        pd.Timestamp("2020-01-31"): [1, 2, 3, 4, 5],
        pd.Timestamp("2020-02-28"): [1, 2, 3, 4, 5],
    }
    # Every date must have its own percentile computation; the second date has a
    # different MOM20 ordering, so the category scores are not copied across dates.
    first_a = scores[(scores["signal_date"] == pd.Timestamp("2020-01-31")) & (scores["symbol"] == "A")]
    second_a = scores[(scores["signal_date"] == pd.Timestamp("2020-02-28")) & (scores["symbol"] == "A")]
    assert not np.isclose(first_a["momentum_score"].iloc[0], second_a["momentum_score"].iloc[0])


def test_category_equal_input_validation():
    frame = _hand_frame()
    with pytest.raises(InputError):
        compute_category_equal_scores(frame.drop(columns=["REV5"]), _config())
    with pytest.raises(InputError):
        compute_category_equal_scores(frame, _config(factors=["MOM20", "MOM60", "MOM120"], signs=[1, 1, 1]))
    bad = frame.copy()
    bad.loc[0, "MOM20"] = np.nan
    with pytest.raises(DataValidationError):
        compute_category_equal_scores(bad, _config())
    dup = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataValidationError):
        compute_category_equal_scores(dup, _config())
    with pytest.raises(InputError):
        select_category_equal_top_k(frame, _config(), top_k=6, min_names=5)


# ---------------------------------------------------------------------------
# Controlled variant configuration
# ---------------------------------------------------------------------------
def test_build_variant_config_only_changes_factors_and_signs():
    base = load_config(ROOT / "configs" / "demo.toml")
    assert base["factors"] == BASE_FACTORS
    assert base["signs"] == BASE_SIGNS
    assert ab._variant_config_hash(base) == hash_object(config_for_manifest(base))

    expected = {
        "full": BASE_FACTORS,
        "remove_momentum": ["REV5", "VOL20", "VOL60", "TURN20", "TURN60"],
        "remove_reversal": ["MOM20", "MOM60", "MOM120", "VOL20", "VOL60", "TURN20", "TURN60"],
        "remove_volatility": ["MOM20", "MOM60", "MOM120", "REV5", "TURN20", "TURN60"],
        "remove_turnover": ["MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60"],
    }
    for variant, factors in expected.items():
        spec = ab.get_variant_spec(variant)
        cfg = ab.build_variant_config(base, spec)
        assert cfg["factors"] == factors
        assert len(cfg["signs"]) == len(factors)
        # Signs follow their factors in canonical order.
        sign_map = dict(zip(BASE_FACTORS, BASE_SIGNS))
        assert cfg["signs"] == [sign_map[f] for f in factors]
        for key in ("top_k", "min_names", "cost_bps_each_side", "seed", "initial_cash", "models_config", "rebalance", "execution", "stress_bps"):
            assert cfg[key] == base[key]
        # Removing factors must change the canonical effective-config hash.
        if variant != "full":
            assert ab._variant_config_hash(cfg) != ab._variant_config_hash(base)

    category_cfg = ab.build_variant_config(base, ab.CATEGORY_SPEC)
    assert category_cfg["factors"] == base["factors"]
    assert ab._variant_config_hash(category_cfg) == ab._variant_config_hash(base)
    assert ab.CATEGORY_SPEC.kind == "category_equal"
    assert {s.variant: len(ab.build_variant_config(base, s)["factors"]) for s in ab.ABLATION_SPECS} == {
        "full": 8, "remove_momentum": 5, "remove_reversal": 7, "remove_volatility": 6, "remove_turnover": 6,
    }


def test_ablation_base_config_guards_and_output_scope(tmp_path):
    base = load_config(ROOT / "configs" / "demo.toml")
    ab._validate_base_config(base)  # baseline passes
    bad = dict(base)
    bad["top_k"] = 20
    with pytest.raises(InputError):
        ab._validate_base_config(bad)
    bad2 = dict(base)
        
    bad2["cost_bps_each_side"] = 10.0
    with pytest.raises(InputError):
        ab._validate_base_config(bad2)
    with pytest.raises(InputError):
        ab.get_variant_spec("remove_everything")
    with pytest.raises(InputError):
        ab.build_variant_config(base, ab.VariantSpec("remove_all", "ablation", tuple(BASE_FACTORS), "test"))
    assert ab._resolve_output_dir("runs/s1_5/ablation") == (ROOT / "runs" / "s1_5" / "ablation").resolve()
    assert ab._resolve_output_dir("runs/s1_5/ablation/rerun-02").resolve().parent == (ROOT / "runs" / "s1_5" / "ablation").resolve()
    with pytest.raises(InputError):
        ab._resolve_output_dir("runs/s1_5/events")
    with pytest.raises(InputError):
        ab._resolve_output_dir(tmp_path)
    with pytest.raises(InputError):
        ab.run_ablation(run_id="bad/id")
    with pytest.raises(InputError):
        ab.run_ablation(snapshot="sim300")
    with pytest.raises(InputError):
        ab.run_ablation(workers=8)


def test_bootstrap_settings_are_six_month_circular():
    assert ab.BSTRAP_BLOCK_LEN == 6
    assert ab.BSTRAP_N_BOOT == 10000
    rng = np.random.default_rng(0)
    values = rng.normal(size=58)
    noise = rng.normal(loc=0.0, scale=0.1, size=58)
    right = values - 0.25 + noise
    dates = list(pd.date_range("2020-01-31", periods=58, freq="ME"))
    frame = pd.DataFrame(
        {
            "signal_date": dates + dates,
            "group": ["left"] * 58 + ["right"] * 58,
            "value": np.concatenate([values, right]),
        }
    )
    row = ab._comparison_row(
        frame,
        variant="full",
        layer="ranking",
        value_col="value",
        group_col="group",
        left="left",
        right="right",
        comparison="synthetic_minus",
        seed=42,
        n_boot=500,
    )
    assert row["n_months"] == 58
    assert row["block_len"] == 6
    assert row["n_boot"] == 500
    assert row["ci_method"] == "circular_block_bootstrap"
    assert row["mean_diff"] == pytest.approx(float(np.mean(values - right)), abs=1e-12)
    assert abs(row["mean_diff"] - 0.25) < 0.05
    assert row["ci_low"] < row["mean_diff"] < row["ci_high"]


# ---------------------------------------------------------------------------
# Artifact contract (skips until the experiment has been run)
# ---------------------------------------------------------------------------
pytestmark_artifacts = pytest.mark.skipif(
    not (ABLATION_DIR / "experiment_log.csv").exists(),
    reason="ablation artifacts not generated yet; run python -m quantlab.experiments.ablation",
)


@pytestmark_artifacts
def test_experiment_log_and_tables_contract():
    log = pd.read_csv(ABLATION_DIR / "experiment_log.csv")
    required = [
        "variant", "changed_conditions", "snapshot", "seed", "config_hash", "status",
        "n_months", "started", "finished",
    ]
    for col in required:
        assert col in log.columns, col
    assert set(log["variant"]) == set(ALL_VARIANTS)
    assert (log["status"] == "run").all()
    assert (log["n_months"] == 58).all()
    assert (log["snapshot"] == "sim42").all()
    assert (log["seed"] == 42).all()
    assert log["config_hash"].astype(str).str.fullmatch(r"[0-9a-f]{64}").all()
    assert log["changed_conditions"].astype(str).str.len().gt(0).all()
    assert pd.to_datetime(log["started"], utc=True).notna().all()
    assert pd.to_datetime(log["finished"], utc=True).notna().all()
    assert (log["duration_seconds"] > 0).all()
    # Each ablation variant removes the requested factors; full/category keep all 8.
    by_variant = log.set_index("variant")
    assert by_variant.loc["remove_momentum", "n_factors"] == 5
    assert by_variant.loc["remove_reversal", "n_factors"] == 7
    assert by_variant.loc["remove_volatility", "n_factors"] == 6
    assert by_variant.loc["remove_turnover", "n_factors"] == 6
    for dropped in ("MOM20", "MOM60", "MOM120"):
        assert dropped not in by_variant.loc["remove_momentum", "factors"]
    assert by_variant.loc["category_equal", "config_hash"] == by_variant.loc["full", "config_hash"]

    summary = pd.read_csv(ABLATION_DIR / "summary.csv")
    for variant in ALL_VARIANTS:
        sub = summary.loc[summary["variant"] == variant]
        expected = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
        if variant == "category_equal":
            expected = ["A_equal_weight", "B_equal_score", "B_cat", "C_ridge", "D_lightgbm"]
        assert sorted(sub["strategy_id"]) == sorted(expected)
        assert (sub["n_months"] == 58).all()
        for col in ("annualized_return", "annualized_volatility", "max_drawdown", "mean_turnover_one_way", "total_fees"):
            assert np.isfinite(sub[col].to_numpy(dtype=float)).all(), (variant, col)
        assert (sub["total_fees"] > 0).all()
        assert (sub["mean_turnover_one_way"] > 0).all()

    comparisons = pd.read_csv(ABLATION_DIR / "comparisons.csv")
    for variant in ABLATION_VARIANTS:
        for layer in ("ranking", "economic"):
            row = comparisons[
                (comparisons["variant"] == variant)
                & (comparisons["layer"] == layer)
                & (comparisons["comparison"] == "D_minus_C")
            ]
            assert len(row) == 1, (variant, layer)
            assert int(row["n_months"].iloc[0]) == 58
            assert int(row["block_len"].iloc[0]) == 6
            assert int(row["n_boot"].iloc[0]) == 10000
            assert row["ci_low"].iloc[0] <= row["mean_diff"].iloc[0] <= row["ci_high"].iloc[0]
    for name in ("B_cat_minus_B_full", "C_minus_B_cat", "D_minus_B_cat", "D_minus_C"):
        for layer in ("ranking", "economic"):
            row = comparisons[
                (comparisons["variant"] == "category_equal")
                & (comparisons["layer"] == layer)
                & (comparisons["comparison"] == name)
            ]
            assert len(row) == 1, (name, layer)
            assert row["ci_low"].iloc[0] <= row["mean_diff"].iloc[0] <= row["ci_high"].iloc[0]

    b_diag = pd.read_csv(ABLATION_DIR / "b_diagnostics.csv")
    assert set(b_diag.loc[b_diag["model_id"] == "equal_score", "variant"]) == set(ALL_VARIANTS)
    assert ((b_diag["variant"] == "category_equal") & (b_diag["model_id"] == "B_cat")).sum() == 1
    assert np.isfinite(b_diag["mean_rank_ic"].to_numpy(dtype=float)).all()

    report = (ABLATION_DIR / "report.md").read_text(encoding="utf-8")
    assert "SYNTHETIC DATA" in report
    assert "B_cat" in report and "D−C" in report
    for name in ("experiment_log.csv", "summary.csv", "comparisons.csv", "b_diagnostics.csv", "ablation.json", "baseline_check.json", "consistency.json", "manifest.json"):
        assert (ABLATION_DIR / name).exists(), name


@pytestmark_artifacts
def test_category_equal_reuses_full_predictions_and_keeps_dc():
    summary = pd.read_csv(ABLATION_DIR / "summary.csv")
    comps = pd.read_csv(ABLATION_DIR / "comparisons.csv")
    mr = pd.read_csv(ABLATION_DIR / "monthly_returns.csv", parse_dates=["signal_date"])
    ic = pd.read_csv(ABLATION_DIR / "monthly_ic.csv", parse_dates=["signal_date"])
    shared = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"]
    full_mr = mr[(mr["variant"] == "full") & (mr["strategy_id"].isin(shared))].sort_values(["strategy_id", "signal_date"])
    cat_mr = mr[(mr["variant"] == "category_equal") & (mr["strategy_id"].isin(shared))].sort_values(["strategy_id", "signal_date"])
    assert len(full_mr) == len(cat_mr) == 4 * 58
    for col in ("return", "fees", "turnover", "nav"):
        assert np.allclose(full_mr[col].to_numpy(float), cat_mr[col].to_numpy(float), atol=1e-12, rtol=0)
    shared_models = ["equal_score", "ridge", "lightgbm"]
    full_ic = ic[(ic["variant"] == "full") & (ic["model_id"].isin(shared_models))].sort_values(["model_id", "signal_date"])
    cat_ic = ic[(ic["variant"] == "category_equal") & (ic["model_id"].isin(shared_models))].sort_values(["model_id", "signal_date"])
    assert len(full_ic) == len(cat_ic) == 3 * 58
    for col in ("rank_ic", "pearson_ic", "q5_minus_q1"):
        assert np.allclose(full_ic[col].to_numpy(float), cat_ic[col].to_numpy(float), atol=1e-12, rtol=0)
    # D-C comparisons are identical in full and category variants.
    for layer in ("ranking", "economic"):
        a = comps[(comps["variant"] == "full") & (comps["layer"] == layer) & (comps["comparison"] == "D_minus_C")].iloc[0]
        b = comps[(comps["variant"] == "category_equal") & (comps["layer"] == layer) & (comps["comparison"] == "D_minus_C")].iloc[0]
        for col in ("mean_diff", "ci_low", "ci_high", "n_months"):
            assert a[col] == pytest.approx(b[col], abs=1e-12)


@pytestmark_artifacts
def test_b_cat_top_k_matches_hand_sort_at_scale():
    scores = pd.read_parquet(ABLATION_DIR / "scores" / "category_equal.parquet")
    targets = pd.read_parquet(ABLATION_DIR / "targets" / "category_equal.parquet")
    bcat = targets[targets["strategy_id"] == "B_cat"].copy()
    cfg = load_config(ROOT / "configs" / "demo.toml")
    k = int(cfg["top_k"])
    assert len(bcat) == 58 * k
    assert bcat["symbol"].groupby(bcat["signal_date"]).nunique().eq(k).all()
    assert np.allclose(bcat["target_weight"].to_numpy(float), 1.0 / k, atol=1e-12)
    for sd, group in bcat.groupby("signal_date"):
        ranked = scores.loc[scores["signal_date"] == sd].sort_values(
            ["score", "symbol"], ascending=[False, True], kind="mergesort"
        )
        # Recompute B_cat from the raw factor values in the saved scores as a
        # second, independent check of the stored category-equal score.
        recomputed = compute_category_equal_scores(scores.loc[scores["signal_date"] == sd], cfg)
        assert np.allclose(
            np.sort(ranked["score"].to_numpy(float)),
            np.sort(recomputed["score"].to_numpy(float)),
            atol=1e-12, rtol=0,
        )
        assert list(ranked["symbol"].head(k)) == list(group.sort_values("rank")["symbol"])
        assert list(group.sort_values("rank")["rank"].astype(int)) == list(range(1, k + 1))


@pytestmark_artifacts
def test_baseline_check_and_category_consistency_passed():
    consistency = json.loads((ABLATION_DIR / "consistency.json").read_text(encoding="utf-8"))
    assert consistency["controlled"]["passed"] is True, consistency["controlled"].get("failures")
    assert consistency["category_equal"]["passed"] is True, consistency["category_equal"].get("failures")
    baseline = json.loads((ABLATION_DIR / "baseline_check.json").read_text(encoding="utf-8"))
    assert "demo-01" in baseline
    if baseline["demo-01"].get("available"):
        assert baseline["demo-01"]["passed"] is True, baseline["demo-01"].get("failures")
        assert baseline["demo-01"]["max_abs_diff_overall"] <= 1e-8
        for check in (
            "summary_dev_ABCD",
            "monthly_returns_dev_ABCD",
            "monthly_ic_dev_BCD",
            "predictions_dev_BCD",
            "scores_dev_8factors",
            "targets_B_full_eval",
            "fold_audit_dev",
            "model_trials_dev",
            "comparisons_D_minus_C",
        ):
            assert check in baseline["demo-01"]["carried_out_checks"], check
    # Hand-check the full-variant D-C numbers against runs/demo-01's saved report values.
    base_comparisons = ROOT / "runs" / "demo-01" / "metrics" / "comparisons.csv"
    if base_comparisons.exists():
        bc = pd.read_csv(base_comparisons)
        bc = bc[(bc["sample"] == "dev") & (bc["comparison"] == "lightgbm_minus_ridge")]
        ours = pd.read_csv(ABLATION_DIR / "comparisons.csv")
        ours = ours[(ours["variant"] == "full") & (ours["comparison"] == "D_minus_C")]
        for layer in ("ranking", "economic"):
            b = bc[bc["layer"] == layer].iloc[0]
            o = ours[ours["layer"] == layer].iloc[0]
            assert o["n_months"] == b["n_months"] == 58
            assert o["mean_diff"] == pytest.approx(b["mean_diff"], abs=1e-8)
            assert o["ci_low"] == pytest.approx(b["ci_low"], abs=1e-8)
            assert o["ci_high"] == pytest.approx(b["ci_high"], abs=1e-8)


@pytestmark_artifacts
def test_ablation_json_and_manifest_expose_required_evidence():
    payload = json.loads((ABLATION_DIR / "ablation.json").read_text(encoding="utf-8"))
    assert payload["disclaimer"].startswith("SYNTHETIC DATA")
    assert set(payload["key_findings"]["ablation"]) == set(ABLATION_VARIANTS)
    for variant in ABLATION_VARIANTS:
        node = payload["key_findings"]["ablation"][variant]
        assert node["D_minus_C_rank_ic"]["n_months"] == 58
        assert node["D_minus_C_rank_ic"]["block_len"] == 6
        assert node["D_minus_C_net_return"]["n_months"] == 58
        assert node["n_factors"] in (5, 6, 7, 8)
    cat = payload["key_findings"]["category_equal"]
    for name in ("B_cat_minus_B_full", "C_minus_B_cat", "D_minus_B_cat", "D_minus_C"):
        assert cat["rank_ic_comparisons"][name]["block_len"] == 6
        assert cat["economic_comparisons"][name]["block_len"] == 6
        assert cat["economic_comparisons"][name]["mean_diff_pp"] == pytest.approx(
            cat["economic_comparisons"][name]["mean_diff"] * 100.0, abs=1e-9
        )
    assert cat["b_cat_vs_b_full_top30_overlap"]["mean_overlap"] is not None
    manifest = json.loads((ABLATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["run_id"] == "ablation-01"
    assert manifest["snapshot"] == "sim42" and manifest["source_kind"] == "synthetic"
    assert manifest["status"] == "ok"
    assert manifest["n_eval_months"] == 58
    assert "outputs" in manifest and "experiment_log.csv" in manifest["outputs"]
    assert "ablation.json" in manifest["outputs"]
    # Every listed output must exist and hash-match the manifest.
    from quantlab.artifacts import sha256_file
    for rel, digest in manifest["outputs"].items():
        p = ABLATION_DIR / rel
        assert p.exists(), rel
        assert sha256_file(p) == digest, rel
    report_text = (ABLATION_DIR / "report.md").read_text(encoding="utf-8")
    assert "B_cat−B_full" in report_text
