from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.experiments.net_return_stats import (
    INITIAL_CASH_DEFAULT,
    analyse_minvar_decomposition,
    analyse_records,
    bootstrap_endpoint_intervals,
    build_zero_rate_diagnostics,
    endpoint_null_basis,
    endpoint_series_from_record,
    evaluate_reference_sensitivity,
    load_raw_records,
    pair_monthly_differences,
    proportion_mcse,
    recover_ledger,
    reference_endpoint_means,
    summarize_directional,
    t_interval,
    wilson_interval,
)

ROOT = Path(__file__).resolve().parents[1]
V1_NULL_RAW = ROOT / "runs" / "phase2_calibration" / "raw"
V1_MINVAR_RAW = ROOT / "runs" / "phase2_minvar" / "raw"


def _rows_from_gross(strategy_id: str, gross_path, fees, initial_cash: float = INITIAL_CASH_DEFAULT, rate: float = 0.0005, start_month: int = 1):
    """Build monthly rows with a common gross add-back path and known fee amounts."""
    start = float(initial_cash)
    rows = []
    for i, (gross, fee) in enumerate(zip(gross_path, fees)):
        fee = float(fee)
        drag = fee / start
        net = float(gross) - drag
        end = start * (1.0 + net)
        turnover = fee / (2.0 * rate * start) if fee else 0.0
        rows.append({
            "signal_date": f"2024-{start_month + i:02d}-28",
            "strategy_id": strategy_id,
            "return": net,
            "fees": fee,
            "turnover": turnover,
            "is_initial_build": i == 0,
            "start_equity": start,
            "end_equity": end,
            "gross_return": float(gross),
            "fee_drag": drag,
        })
        start = end
    return rows


def _make_v2_like_record(seed: int) -> dict:
    strats = ["A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm", "C2_ridge_interaction"]
    models = ["equal_score", "ridge", "lightgbm", "ridge_c2"]
    months = [f"2024-{m:02d}-28" for m in range(1, 6)]
    gross_base = [0.010, -0.006, 0.008, 0.004, -0.003]
    rows = []
    summary = []
    for j, sid in enumerate(strats):
        gross_path = [g + 0.0015 * j for g in gross_base]
        fees = [5000.0 + 100.0 * j] * len(months)
        rows.extend(_rows_from_gross(sid, gross_path, fees, start_month=1))
        start = INITIAL_CASH_DEFAULT
        total_fees = 0.0
        for g, fee in zip(gross_path, fees):
            total_fees += fee
            start = start * (1.0 + g) - fee
        summary.append({"sample": "dev", "strategy_id": sid, "n_months": len(months), "total_return": start / INITIAL_CASH_DEFAULT - 1.0, "total_fees": total_fees})
    ic = []
    for m_idx, month in enumerate(months):
        for k, model in enumerate(models):
            ic.append({"signal_date": month, "model_id": model, "rank_ic": 0.03 * (k - 1.5) + 0.001 * m_idx, "n": 60})
    return {
        "meta": {
            "scenario": "null",
            "seed": int(seed),
            "strength": None,
            "status": "ok",
            "n_months": len(months),
            "initial_cash": INITIAL_CASH_DEFAULT,
            "cost_bps_each_side": 5.0,
            "identity": {"effective_config": {"initial_cash": INITIAL_CASH_DEFAULT, "cost_bps_each_side": 5.0}},
        },
        "monthly_ic": ic,
        "monthly_returns": rows,
        "summary": summary,
        "weight_audit": [],
    }


def _write_v2_like(tmp_path: Path, seeds=(9001, 9002)) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for seed in seeds:
        (raw / f"null_snone_{seed}.json").write_text(json.dumps(_make_v2_like_record(seed)), encoding="utf-8")
    return tmp_path


def test_fee_identity_and_start_equity_recovery_hand_calculated():
    rows = _rows_from_gross("A_equal_weight", [0.011, -0.0195, 0.005], [10_000.0, 5_050.0, 0.0])
    ledger, diag = recover_ledger(rows, initial_cash=10_000_000.0, cost_bps_each_side=5.0)
    np.testing.assert_allclose(ledger["start_equity"].to_numpy(), [10_000_000.0, 10_100_000.0, 9_898_000.0], rtol=0, atol=1e-6)
    np.testing.assert_allclose(ledger["end_equity"].to_numpy(), [10_100_000.0, 9_898_000.0, 9_947_490.0], rtol=0, atol=1e-6)
    np.testing.assert_allclose(ledger["fee_drag"].to_numpy(), [0.001, 0.0005, 0.0], rtol=0, atol=1e-15)
    np.testing.assert_allclose(ledger["gross_return"].to_numpy(), [0.011, -0.0195, 0.005], rtol=0, atol=1e-15)
    assert diag["max_fee_rel_error"] < 1e-12
    assert diag["max_turnover_abs_error"] < 1e-12
    assert diag["max_identity_residual"] < 1e-15
    assert diag["max_implied_rate_abs_error"] < 1e-15
    # Explicit start_equity/gross_return/fee_drag fields are cross-checked when present.
    explicit = [dict(r) for r in rows]
    ledger2, diag2 = recover_ledger(explicit, initial_cash=10_000_000.0, cost_bps_each_side=5.0)
    assert diag2["max_explicit_start_equity_abs_error"] < 1e-8
    assert diag2["max_explicit_gross_abs_error"] < 1e-15
    assert diag2["max_explicit_drag_abs_error"] < 1e-15
    assert math.isclose(float(ledger2["end_equity"].iloc[-1]), 9_947_490.0, rel_tol=0, abs_tol=1e-5)


def test_identical_portfolios_have_identically_zero_difference():
    # Identity check only: this does not estimate a nominal 5% test level.
    fees = [5_000.0, 5_000.0, 5_000.0, 5_000.0]
    gross = [0.01, -0.02, 0.015, 0.005]
    rows = _rows_from_gross("P1", gross, fees) + _rows_from_gross("P2", gross, fees)
    ledger, _diag = recover_ledger(rows, initial_cash=10_000_000.0)
    monthly, seed_rows, series = pair_monthly_differences(ledger, [("P1_minus_P2", "P1-P2", "P1", "P2")])
    assert len(monthly) == 4
    for col in ("net_diff", "gross_diff", "drag_diff", "identity_residual"):
        np.testing.assert_array_equal(monthly[col].to_numpy(), np.zeros(4))
    assert seed_rows[0]["net_diff"] == 0.0
    assert seed_rows[0]["gross_diff"] == 0.0
    assert seed_rows[0]["drag_diff"] == 0.0
    # A zero-valued difference series yields a degenerate [0, 0] bootstrap interval.
    iv = bootstrap_endpoint_intervals({"diff": np.zeros(4)}, block_len=2, n_boot=200, rng_seed=7)
    row = iv.iloc[0]
    assert row["ci_low"] == 0.0 and row["ci_high"] == 0.0
    assert bool(row["covered_zero"]) and not bool(row["positive_reject"]) and not bool(row["negative_reject"])
    summary = summarize_directional(iv.assign(condition="null"), group_cols=["endpoint", "condition"])
    assert int(summary.loc[0, "contains_zero_count"]) == 1
    assert int(summary.loc[0, "two_sided_reject_count"]) == 0
    assert set(series) == {"gross_P1_minus_P2", "drag_P1_minus_P2", "net_P1_minus_P2"}


def test_same_gross_path_with_known_fee_difference_shifts_net_return():
    gross = [0.02, -0.01, 0.015]
    rows1 = _rows_from_gross("S1", gross, [20_000.0, 10_000.0, 0.0])
    rows2 = _rows_from_gross("S2", gross, [10_000.0, 10_000.0, 0.0])
    ledger, _diag = recover_ledger(rows1 + rows2, initial_cash=10_000_000.0)
    monthly, _seed_rows, _series = pair_monthly_differences(ledger, [("S1_minus_S2", "S1-S2", "S1", "S2")])
    monthly = monthly.sort_values("signal_date").reset_index(drop=True)
    # The same return path means a zero gross difference in every month.
    np.testing.assert_allclose(monthly["gross_diff"].to_numpy(), np.zeros(3), rtol=0, atol=1e-15)
    # Net difference is exactly the negative of the fee-drag difference.
    np.testing.assert_allclose(monthly["net_diff"].to_numpy(), -monthly["drag_diff"].to_numpy(), rtol=0, atol=1e-15)
    # First month: fee difference 10,000 on equal 10,000,000 start equity -> -0.001 exactly (1bp).
    assert math.isclose(float(monthly.loc[0, "net_diff"]), -0.001, rel_tol=0, abs_tol=1e-15)
    # Second month: start equities differ (10,180,000 vs 10,190,000), so the same 10,000 fee shifts asymmetrically.
    expected_second = -(10_000.0 / 10_180_000.0 - 10_000.0 / 10_190_000.0)
    assert math.isclose(float(monthly.loc[1, "net_diff"]), expected_second, rel_tol=0, abs_tol=1e-15)
    # Third month: zero fees -> zero difference again.
    assert float(monthly.loc[2, "net_diff"]) == 0.0
    # The recovered gross path is identical for both strategies and equals the hand-specified path.
    piv = ledger.pivot(index="signal_date", columns="strategy_id", values="gross_return").sort_index()
    np.testing.assert_allclose(piv["S1"].to_numpy(), gross, rtol=0, atol=1e-15)
    np.testing.assert_allclose(piv["S2"].to_numpy(), gross, rtol=0, atol=1e-15)


def test_known_mean_non_degenerate_series_interval_covers_truth():
    rng = np.random.default_rng(12345)
    eps = rng.normal(size=60)
    x = 0.25 + eps - eps.mean()
    assert x.std(ddof=1) > 0.5
    assert math.isclose(float(x.mean()), 0.25, rel_tol=0, abs_tol=1e-12)
    iv = bootstrap_endpoint_intervals({"x": x}, block_len=6, n_boot=2000, rng_seed=20261228)
    row = iv.iloc[0]
    assert row["ci_low"] <= 0.25 <= row["ci_high"]
    assert row["ci_low"] > 0.0
    # Seeded Monte Carlo check for t intervals on a non-degenerate known-mean sample.
    rng2 = np.random.default_rng(20261228)
    coverage = 0
    reps = 200
    for _ in range(reps):
        sample = rng2.normal(loc=0.5, scale=1.0, size=60)
        ci = t_interval(sample)
        if ci["ci_low"] <= 0.5 <= ci["ci_high"]:
            coverage += 1
    rate = coverage / reps
    assert 0.90 <= rate <= 0.99


def test_wilson_and_monte_carlo_standard_error_hand_values():
    # v1 report rounded Wilson intervals: 6/100 -> [2.8%, 12.5%], 8/100 -> [4.1%, 15.0%], etc.
    checks = [(6, 0.028, 0.125), (8, 0.041, 0.150), (12, 0.070, 0.198), (14, 0.085, 0.221)]
    for k, lo_ref, hi_ref in checks:
        lo, hi = wilson_interval(k, 100)
        assert abs(lo - lo_ref) < 0.0012
        assert abs(hi - hi_ref) < 0.0012
    lo0, hi0 = wilson_interval(0, 100)
    assert lo0 <= 1e-12 and abs(hi0 - 0.0370) < 0.001
    lo100, hi100 = wilson_interval(100, 100)
    assert hi100 >= 1.0 - 1e-12 and abs(lo100 - 0.9630) < 0.001
    assert math.isclose(proportion_mcse(0.06, 100), math.sqrt(0.06 * 0.94 / 100.0), rel_tol=1e-12)
    assert proportion_mcse(0.0, 100) == 0.0 and proportion_mcse(1.0, 100) == 0.0
    assert math.isnan(proportion_mcse(0.5, 0))


def test_directional_summary_direction_counts_and_complement():
    intervals = pd.DataFrame({
        "group": ["x"] * 10,
        "endpoint": ["ep"] * 10,
        "block_len": [6] * 10,
        "n": [58] * 10,
        "mean": [0.2, 0.2, -0.2, -0.2, -0.2, -0.05, 0.0, 0.05, 0.0, 0.0],
        "ci_low": [0.1, 0.1, -0.3, -0.3, -0.3, -0.1, -0.1, -0.1, 0.0, -0.05],
        "ci_high": [0.3, 0.3, -0.1, -0.1, -0.1, 0.0, 0.1, 0.2, 0.05, 0.05],
    })
    s = summarize_directional(intervals, group_cols=["group", "endpoint", "block_len"]).iloc[0]
    assert int(s["positive_reject_count"]) == 2
    assert int(s["negative_reject_count"]) == 3
    assert int(s["two_sided_reject_count"]) == 5
    assert int(s["contains_zero_count"]) == 5
    assert int(s["positive_reject_count"]) + int(s["negative_reject_count"]) + int(s["contains_zero_count"]) == 10
    assert int(s["two_sided_reject_count"]) + int(s["contains_zero_count"]) == 10
    assert math.isclose(float(s["two_sided_reject_rate"]), 0.5)
    assert math.isclose(float(s["two_sided_reject_mcse"]), math.sqrt(0.25 / 10))
    assert float(s["two_sided_reject_wilson_low"]) < 0.5 < float(s["two_sided_reject_wilson_high"])
    # Edge interval [0, 0.05] contains zero and is not a strict positive rejection.
    assert pd.isna(s["mean_estimate_across_seeds"]) is False


def test_endpoint_series_and_null_basis_for_ic_and_returns():
    rec = _make_v2_like_record(9001)
    series = endpoint_series_from_record(rec)
    assert len(series) == 20
    assert "ic_D_minus_C" in series and "ret_D_minus_C" in series and "ret_C2_minus_C" in series
    assert len(series["ret_D_minus_C"]) == 5
    assert endpoint_null_basis("ic_D_minus_C", "null") == "zero_mean_justified_under_no_signal_dgp"
    assert endpoint_null_basis("ret_D_minus_C", "null") == "zero_mean_not_established_net_return"
    assert "zero_mean_not_established" in endpoint_null_basis("gross_D_minus_C", "null")
    assert "zero_mean_not_established" in endpoint_null_basis("drag_D_minus_C", "null")
    assert endpoint_null_basis("ic_D_minus_C", "linear_s0.003") == "alternative_signal_dgp_not_a_null"


def test_reference_mean_sensitivity_hand_example():
    ref_seed_means = [0.12, 0.13, 0.14, 0.12, 0.13, 0.14, 0.13, 0.13]
    ti = t_interval(ref_seed_means)
    ref_stats = pd.DataFrame([{
        "scenario": "null",
        "condition": "null",
        "endpoint": "ret_D_minus_C",
        "n_ref_seeds": ti["n"],
        "ref_mean": ti["mean"],
        "ref_sd_across_seeds": ti["sd"],
        "ref_mcse": ti["se"],
        "ref_ci_low": ti["ci_low"],
        "ref_ci_high": ti["ci_high"],
        "ref_ci_halfwidth": 0.5 * (ti["ci_high"] - ti["ci_low"]),
        "n_months_mean": 5.0,
    }])
    eval_intervals = pd.DataFrame([
        {"scenario": "null", "condition": "null", "endpoint": "ret_D_minus_C", "block_len": 6, "seed": 1, "mean": 0.15, "ci_low": -0.05, "ci_high": 0.35, "n": 5},
        {"scenario": "null", "condition": "null", "endpoint": "ret_D_minus_C", "block_len": 6, "seed": 2, "mean": 0.20, "ci_low": 0.10, "ci_high": 0.30, "n": 5},
        {"scenario": "null", "condition": "null", "endpoint": "ret_D_minus_C", "block_len": 6, "seed": 3, "mean": 0.30, "ci_low": 0.20, "ci_high": 0.40, "n": 5},
        {"scenario": "null", "condition": "null", "endpoint": "ret_D_minus_C", "block_len": 6, "seed": 4, "mean": 0.19, "ci_low": 0.13, "ci_high": 0.25, "n": 5},
    ])
    default = evaluate_reference_sensitivity(ref_stats, eval_intervals, block_lengths=(6,))
    assert len(default) == 1
    assert not bool(default.loc[0, "reference_precision_adequate"])
    assert default.loc[0, "coverage_status"] == "覆盖率尚未确认"
    adequate = evaluate_reference_sensitivity(ref_stats, eval_intervals, min_ref_seeds=8, ratio_max=0.25, block_lengths=(6,))
    row = adequate.iloc[0]
    assert bool(row["reference_precision_adequate"])
    assert "参考精度达标" in row["coverage_status"]
    assert int(row["eval_contains_ref_point_count"]) == 3
    assert int(row["eval_covers_ref_ci_count"]) == 2
    assert int(row["eval_intersects_ref_ci_count"]) == 3
    assert int(row["eval_contains_zero_count"]) == 1
    assert abs(float(row["ref_precision_ratio"]) - (float(row["ref_ci_halfwidth"]) / float(row["eval_mean_ci_halfwidth"]))) < 1e-12
    not_independent = evaluate_reference_sensitivity(ref_stats, eval_intervals, min_ref_seeds=8, independence_ok=False, block_lengths=(6,))
    assert not bool(not_independent.loc[0, "reference_precision_adequate"])
    assert not_independent.loc[0, "coverage_status"] == "覆盖率尚未确认"


def test_v2_like_records_end_to_end(tmp_path):
    raw_dir = _write_v2_like(tmp_path)
    records, diag = load_raw_records(raw_dir)
    assert diag["n_files_scanned"] == 2 and len(records) == 2
    assert {r["condition"] for r in records} == {"null"}
    assert all(r["seed"] in (9001, 9002) for r in records)
    res = analyse_records(records, n_boot=100, block_lengths=(1, 3), primary_block=1)
    assert res["diagnostics"]["n_records"] == 2
    assert res["counts"]["n_null_records"] == 2
    assert len(res["directional_null"]) == 20 * 2
    assert len(res["decomposition_endpoints"]) == 10 * 3 * 2
    assert len(res["pair_aggregate"]) == 10
    assert len(res["zero_rate_diagnostics"]) == 20
    assert len(res["pair_seed"]) == 2 * 10
    for col in (
        "max_fee_rel_error",
        "max_turnover_abs_error",
        "max_identity_residual",
    ):
        assert res["diagnostics"][col] < 1e-9
    # Explicit JSON start/end equity fields are rounded at ~1e-8 yuan in the synthetic fixture.
    assert res["diagnostics"]["max_explicit_start_equity_abs_error"] < 1e-6
    assert res["diagnostics"]["max_explicit_gross_abs_error"] < 1e-12
    assert res["diagnostics"]["max_fee_rel_error"] < 1e-12
    assert res["diagnostics"]["max_identity_residual"] < 1e-12
    assert res["settings"]["initial_cash_source"] == "meta"
    assert res["settings"]["cost_bps_each_side_source"] == "meta"
    ret_rows = res["directional_null"].loc[res["directional_null"]["endpoint"].str.startswith("ret_")]
    assert ret_rows["zero_null_basis"].str.contains("not_established").all()
    ic_rows = res["directional_null"].loc[res["directional_null"]["endpoint"].str.startswith("ic_")]
    assert ic_rows["zero_null_basis"].str.contains("justified").all()
    # Reference means can be built from the same v2-like records; both net and gross/drag endpoints exist.
    ref_stats, ref_diag = reference_endpoint_means(records, pairs=__import__("quantlab.experiments.net_return_stats", fromlist=["PAIR_DEFS"]).PAIR_DEFS, initial_cash=INITIAL_CASH_DEFAULT, cost_bps_each_side=5.0)
    assert ref_diag["n_records"] == 2
    assert len(ref_stats) == 40
    assert set(ref_stats["n_ref_seeds"]) == {2}


@pytest.mark.skipif(not V1_NULL_RAW.exists(), reason="v1 phase2 raw records are not available")
def test_v1_null_reference_decomposition_and_directional_counts():
    records, diag = load_raw_records(ROOT / "runs" / "phase2_calibration")
    assert diag["n_records_loaded"] == 300
    nulls = [r for r in records if r["condition"] == "null"]
    assert len(nulls) == 100
    res = analyse_records(nulls, n_boot=10000, block_lengths=(6,), primary_block=6)
    agg = res["pair_aggregate"].set_index("pair")
    expected_bp = {
        "D_minus_C": (-0.027, 0.590, -0.617),
        "D_minus_A": (1.528, 4.361, -2.833),
        "C_minus_A": (1.555, 3.771, -2.216),
        "B_minus_A": (-0.309, 2.531, -2.840),
    }
    for pair, (gross_ref, drag_ref, net_ref) in expected_bp.items():
        row = agg.loc[pair]
        assert round(float(row["gross_diff_mean"]) * 1e4, 3) == pytest.approx(gross_ref, abs=0.0011)
        assert round(float(row["drag_diff_mean"]) * 1e4, 3) == pytest.approx(drag_ref, abs=0.0011)
        assert round(float(row["net_diff_mean"]) * 1e4, 3) == pytest.approx(net_ref, abs=0.0011)
    directional = res["directional_null"].set_index(["endpoint", "block_len"])
    expected_counts = {
        ("ic_D_minus_C", 6): (4, 4, 8, 92),
        ("ret_D_minus_C", 6): (2, 4, 6, 94),
        ("ret_C_minus_A", 6): (3, 9, 12, 88),
        ("ret_B_minus_A", 6): (5, 9, 14, 86),
    }
    for key, (pos, neg, two, zero) in expected_counts.items():
        row = directional.loc[key]
        assert (int(row["positive_reject_count"]), int(row["negative_reject_count"]), int(row["two_sided_reject_count"]), int(row["contains_zero_count"])) == (pos, neg, two, zero)
    assert res["diagnostics"]["n_records"] == 100
    assert res["diagnostics"]["max_fee_rel_error"] < 1e-12
    assert res["diagnostics"]["max_turnover_abs_error"] < 1e-12
    assert res["diagnostics"]["max_identity_residual"] < 1e-12
    # Cross-check against the existing v1 rejection-rate table for the null L=6 rows.
    v1_table = ROOT / "reports" / "tables" / "phase2_rejection_rates.csv"
    if v1_table.exists():
        ex = pd.read_csv(v1_table, keep_default_na=False)
        ex = ex[(ex["scenario"] == "null") & (ex["block_len"].astype(int) == 6)]
        merged = ex.merge(res["directional_null"], on=["endpoint", "block_len"], suffixes=("_ex", "_new"))
        assert len(merged) == 12
        assert (merged["reject_count"].astype(int) == merged["two_sided_reject_count"].astype(int)).all()
        assert (merged["positive_reject_count_ex"].astype(int) == merged["positive_reject_count_new"].astype(int)).all()
        assert (merged["negative_reject_count_ex"].astype(int) == merged["negative_reject_count_new"].astype(int)).all()


@pytest.mark.skipif(not V1_MINVAR_RAW.exists(), reason="v1 minvar raw records are not available")
def test_v1_minvar_descriptive_decomposition():
    records, diag = load_raw_records(ROOT / "runs" / "phase2_minvar")
    assert diag["n_records_loaded"] == 50
    res = analyse_minvar_decomposition(records)
    assert res["diagnostics"]["n_records"] == 50
    assert len(res["seed"]) == 50 * 6
    assert len(res["aggregate"]) == 6
    assert set(res["aggregate"]["n_seeds"]) == {50}
    assert res["diagnostics"]["max_fee_rel_error"] < 1e-12
    assert res["diagnostics"]["max_identity_residual"] < 1e-12
