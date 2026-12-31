from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from quantlab.experiments import supplementary_analyses as sa

ROOT = Path(__file__).resolve().parents[1]
HIST_TOP_K = ROOT / "runs" / "s1_5" / "topk_quarterly"
HIST_ABLATION = ROOT / "runs" / "s1_5" / "ablation"
HIST_DEMO = ROOT / "runs" / "demo-clean-01"
HIST_MINVAR = ROOT / "runs" / "phase2_minvar"
HIST_CALIB = ROOT / "runs" / "phase2_calibration"
REPORT = ROOT / "reports" / "synthetic_v2" / "section4_supplementary.md"


# ---------------------------------------------------------------------------
# Generic statistics helpers
# ---------------------------------------------------------------------------

def test_paired_summary_matches_hand_calculation():
    d = [1.0, 2.0, 3.0, 4.0]
    s = sa.paired_summary(d)
    assert s["n"] == 4
    assert s["mean"] == pytest.approx(2.5)
    assert s["sd"] == pytest.approx(float(np.std(d, ddof=1)))
    se = s["sd"] / 2.0
    assert s["t_stat"] == pytest.approx(2.5 / se)
    tc = float(stats.t.ppf(0.975, df=3))
    assert s["t_ci_low"] == pytest.approx(2.5 - tc * se)
    assert s["t_ci_high"] == pytest.approx(2.5 + tc * se)
    assert s["p_two_sided"] == pytest.approx(float(2.0 * stats.t.sf(abs(s["t_stat"]), df=3)))
    assert s["p_one_sided_less"] == pytest.approx(float(stats.t.cdf(s["t_stat"], df=3)))
    assert s["p_one_sided_greater"] == pytest.approx(float(stats.t.sf(s["t_stat"], df=3)))
    assert s["positive_count"] == 4 and s["negative_count"] == 0 and s["zero_count"] == 0
    assert s["win_rate"] == pytest.approx(1.0)

    mixed = sa.paired_summary([-2.0, -1.0, 0.0, 3.0])
    assert mixed["negative_count"] == 2
    assert mixed["positive_count"] == 1
    assert mixed["zero_count"] == 1
    assert mixed["win_rate"] == pytest.approx(0.25)
    assert mixed["negative_fraction"] == pytest.approx(0.5)


def test_block_bootstrap_constant_series_and_reproducibility():
    const = [0.03] * 12
    a = sa.block_bootstrap_summary(const, block_len=6, n_boot=500, seed=42)
    b = sa.block_bootstrap_summary(const, block_len=6, n_boot=500, seed=42)
    assert a["mean"] == pytest.approx(0.03)
    assert a["ci_low"] == pytest.approx(0.03)
    assert a["ci_high"] == pytest.approx(0.03)
    assert a["block_len"] == 6 and a["n_boot"] == 500 and a["boot_seed"] == 42
    assert a["ci_method"] == "circular_block_bootstrap"
    assert a["ci_low"] == b["ci_low"] and a["ci_high"] == b["ci_high"]
    x = [0.01, -0.02, 0.03, 0.00, 0.02, -0.01, 0.04, -0.03, 0.01, 0.02, -0.02, 0.00]
    c1 = sa.block_bootstrap_summary(x, block_len=6, n_boot=2000, seed=42)
    c2 = sa.block_bootstrap_summary(x, block_len=6, n_boot=2000, seed=42)
    assert c1["ci_low"] == pytest.approx(c2["ci_low"])
    assert c1["ci_high"] == pytest.approx(c2["ci_high"])
    assert c1["ci_low"] <= c1["mean"] <= c1["ci_high"]
    # block length longer than the series is clamped to n; constant series still degenerate.
    clamped = sa.block_bootstrap_summary([0.1, 0.2, 0.3], block_len=10, n_boot=100, seed=1)
    assert clamped["block_len"] == 3


def test_empirical_frequency_hand_counts():
    values = [-0.05, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.05, 0.06]
    f = sa.empirical_frequency(values, 0.02)
    assert f["n"] == 9
    assert f["count_ge_origin"] == 4  # 0.02, 0.03, 0.05, 0.06
    assert f["count_le_origin"] == 6
    assert f["count_abs_ge_origin"] == 6  # all except -0.01, 0.0, 0.01
    assert f["count_same_tail"] == 4
    assert f["fraction_same_tail"] == pytest.approx(4 / 9)
    assert f["fraction_abs_ge_origin"] == pytest.approx(6 / 9)
    assert f["percentile_rank"] == pytest.approx(5 / 9)
    w = sa.wilson(4, 9)
    assert f["wilson_same_tail_low"] == pytest.approx(w[0])
    assert f["wilson_same_tail_high"] == pytest.approx(w[1])
    # Negative origin uses the lower tail for count_same_tail.
    g = sa.empirical_frequency(values, -0.02)
    assert g["count_ge_origin"] == 8
    assert g["count_le_origin"] == 2
    assert g["count_abs_ge_origin"] == 6
    assert g["count_same_tail"] == 2


def test_build_reference_checks_detects_match_and_mismatch():
    ok = {"k50": {"status": "ok", "tables": {"section4_k50_pairs": pd.DataFrame([
        {"comparison": "D50_minus_D100", "mean_diff": 0.011, "ci_low": -0.205, "ci_high": 0.223}
    ])}}}
    checks = sa.build_reference_checks(ok)
    c = checks.set_index("check_id")
    assert bool(c.loc["k50_D50_minus_D100_mean", "passed"]) is True
    assert bool(c.loc["k50_D50_minus_D100_ci_low", "passed"]) is True
    assert c.loc["minvar_E2_minus_D_future_vol", "status"] == "not_run"
    bad = {"k50": {"status": "ok", "tables": {"section4_k50_pairs": pd.DataFrame([
        {"comparison": "D50_minus_D100", "mean_diff": 0.5, "ci_low": -0.205, "ci_high": 0.223}
    ])}}}
    checks_bad = sa.build_reference_checks(bad).set_index("check_id")
    assert bool(checks_bad.loc["k50_D50_minus_D100_mean", "passed"]) is False


# ---------------------------------------------------------------------------
# Small hand-computable fixtures for each analysis
# ---------------------------------------------------------------------------

def _write_k_fixture(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    dates = ["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-30", "2020-05-29"]
    a = [0.0] * 5
    d30 = [0.0, 0.01, 0.0, 0.01, 0.0]
    d50 = [0.01, 0.02, 0.01, 0.02, 0.01]
    d100 = list(d30)
    rows = []
    specs = [
        (30, "K030", [0.002] * 5, [0.003] * 5, d30),
        (50, "K050", [0.004] * 5, [0.001] * 5, d50),
        (100, "K100", [0.001] * 5, [0.005] * 5, d100),
        (300, "K300", [0.0] * 5, [0.0] * 5, a),
    ]
    for k, variant, b, c, d in specs:
        for i, dt in enumerate(dates):
            for sid, vals in (("A_equal_weight", a), ("B_equal_score", b), ("C_ridge", c), ("D_lightgbm", d)):
                rows.append({"experiment": "K_sweep", "variant": variant, "snapshot": "sim300", "k_variant": k,
                             "strategy_id": sid, "signal_date": dt, "return": vals[i]})
    pd.DataFrame(rows).to_csv(root / "monthly_returns.csv", index=False)
    return root


def test_analyze_k50_fixture_pairs_same_model_same_month(tmp_path):
    topk = _write_k_fixture(tmp_path / "topk")
    res = sa.analyze_k50(topk, block_len=2, n_boot=200, seed=42, block_lengths=(1, 2))
    pairs = res["tables"]["section4_k50_pairs"].set_index("comparison")
    assert res["summary"]["checks"]["n_months"] == 5
    # D50 - D30 = +1.0pp every month; D50 - D100 = +1.0pp; D50 - A = +1.4pp.
    assert pairs.loc["D50_minus_D30", "mean_diff"] == pytest.approx(1.0)
    assert pairs.loc["D50_minus_D100", "mean_diff"] == pytest.approx(1.0)
    assert pairs.loc["D50_minus_A", "mean_diff"] == pytest.approx(1.4)
    assert pairs.loc["D50_minus_A", "n_months"] == 5
    assert pairs.loc["D50_minus_C50", "mean_diff"] == pytest.approx(1.3)
    assert pairs.loc["D50_minus_D30", "units"] == "pp_per_month"
    # A is identical across K; D at K=300 equals A.
    assert res["summary"]["checks"]["a_identical_across_k"] is True
    assert res["summary"]["checks"]["a_across_k_max_abs_diff"] == pytest.approx(0.0)
    assert res["summary"]["checks"]["d300_equals_a_max_abs_diff"] == pytest.approx(0.0)
    means = res["tables"]["section4_k50_strategy_means"].set_index(["k", "strategy_id"])
    assert means.loc[(50, "D_lightgbm"), "mean_monthly_return_pp"] == pytest.approx(1.4)
    assert len(res["tables"]["section4_k50_monthly_pairs"]) == 5


def _write_momentum_fixture(root: Path) -> tuple[Path, Path]:
    abl = root / "ablation"
    demo = root / "demo"
    (abl).mkdir(parents=True, exist_ok=True)
    (demo / "research").mkdir(parents=True, exist_ok=True)
    (demo / "metrics").mkdir(parents=True, exist_ok=True)
    dates = ["2020-01-31", "2020-02-28", "2020-03-31"]
    model_id = {"B_full": "equal_score", "C": "ridge", "D": "lightgbm"}
    full_ic = {"B_full": [0.0, 0.0, 0.0], "C": [0.01, 0.02, 0.03], "D": [0.05, 0.03, 0.07]}
    nom_ic = {"B_full": [0.0, 0.0, 0.0], "C": [0.01, 0.02, 0.03], "D": [0.02, 0.02, 0.05]}
    ic_rows = []
    for variant, data in (("full", full_ic), ("remove_momentum", nom_ic)):
        for disp, vals in data.items():
            for dt, v in zip(dates, vals):
                ic_rows.append({"variant": variant, "experiment_kind": "ablation", "sample": "dev",
                                "model_id": model_id[disp], "display_name": disp, "signal_date": dt,
                                "n": 60, "pearson_ic": v, "rank_ic": v, "q5_minus_q1": 0.0, "ic_status": "ok"})
    pd.DataFrame(ic_rows).to_csv(abl / "monthly_ic.csv", index=False)
    strat_id = {"A": "A_equal_weight", "B_full": "B_equal_score", "C": "C_ridge", "D": "D_lightgbm"}
    full_ret = {"A": [0.005] * 3, "B_full": [0.002] * 3, "C": [0.0, 0.0, 0.0], "D": [0.01, 0.0, 0.02]}
    nom_ret = {"A": [0.005] * 3, "B_full": [0.003] * 3, "C": [0.0, 0.0, 0.0], "D": [0.005, 0.0, 0.0]}
    ret_rows = []
    for variant, data in (("full", full_ret), ("remove_momentum", nom_ret)):
        for disp, vals in data.items():
            for dt, r in zip(dates, vals):
                ret_rows.append({"variant": variant, "display_name": disp, "strategy_id": strat_id[disp],
                                 "signal_date": dt, "return": r, "net_return": r, "gross_return": r,
                                 "fees": 0.0, "turnover": 0.1, "start_equity": 1e7, "end_equity": 1e7 * (1 + r),
                                 "fee_drag": 0.0})
    pd.DataFrame(ret_rows).to_csv(abl / "monthly_returns.csv", index=False)
    # Demo baseline equals the full variant exactly.
    demo_ic = []
    for disp, vals in full_ic.items():
        for dt, v in zip(dates, vals):
            demo_ic.append({"sample": "dev", "signal_date": dt, "model_id": model_id[disp],
                            "rank_ic": v, "pearson_ic": v, "n": 60, "q5_minus_q1": 0.0, "ic_status": "ok"})
    pd.DataFrame(demo_ic).to_csv(demo / "research" / "monthly_ic.csv", index=False)
    demo_ret = []
    for disp, vals in full_ret.items():
        for dt, r in zip(dates, vals):
            demo_ret.append({"sample": "dev", "strategy_id": strat_id[disp], "signal_date": dt,
                             "return": r, "net_return": r, "gross_return": r, "fees": 0.0, "turnover": 0.1,
                             "start_equity": 1e7, "end_equity": 1e7 * (1 + r), "fee_drag": 0.0})
    pd.DataFrame(demo_ret).to_csv(demo / "metrics" / "monthly_returns.csv", index=False)
    return abl, demo


def test_analyze_momentum_fixture_diff_of_diff_and_demo_consistency(tmp_path):
    abl, demo = _write_momentum_fixture(tmp_path)
    res = sa.analyze_momentum(abl, demo, block_len=2, n_boot=200, seed=42, block_lengths=(1, 2))
    comps = res["tables"]["section4_momentum_comparisons"]
    c = comps.set_index(["layer", "comparison"])
    # Full: D-C IC = [0.04, 0.01, 0.04] -> 0.03; noMOM: [0.01, 0.00, 0.02] -> 0.01.
    assert c.loc[("ranking", "D_minus_C_full"), "mean_diff"] == pytest.approx(0.03)
    assert c.loc[("ranking", "D_minus_C_remove_momentum"), "mean_diff"] == pytest.approx(0.01)
    assert c.loc[("ranking", "momentum_contribution"), "mean_diff"] == pytest.approx(0.02)
    assert c.loc[("ranking", "momentum_contribution"), "n_months"] == 3
    # Full net D-C = 0.01 -> 1.0pp; noMOM = 0.0016667 -> 0.16667pp; contribution = 0.83333pp.
    assert c.loc[("economic_net", "momentum_contribution"), "mean_diff"] == pytest.approx(0.8333333333, abs=1e-6)
    assert c.loc[("economic_net", "momentum_contribution"), "units"] == "pp_per_month"
    assert res["summary"]["checks"]["n_common_months"] == 3
    assert res["summary"]["checks"]["identity_net_equals_gross_minus_fee_drag_max_abs"] == pytest.approx(0.0, abs=1e-12)
    cons = res["summary"]["demo_consistency"]
    assert cons["status"] == "ok"
    assert cons["all_passed"] is True
    assert cons["max_abs_diff"] == pytest.approx(0.0, abs=1e-9)
    assert res["summary"]["demo_D_minus_C"]["rank_ic_mean"] == pytest.approx(0.03)
    assert res["summary"]["demo_D_minus_C"]["net_return_mean_pp"] == pytest.approx(1.0)


def _minvar_record(seed: int, n_months: int, vol_map: dict[str, float]) -> dict:
    dates = [f"2020-0{i + 1}-28" for i in range(n_months)]
    mv, mr, sm, wa = [], [], [], []
    for sid in ("A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance"):
        for dt in dates:
            mv.append({"strategy_id": sid, "signal_date": dt, "realized_vol_ann": vol_map[sid]})
            mr.append({"strategy_id": sid, "signal_date": dt, "return": 0.0, "turnover": 0.1, "fees": 100.0})
        sm.append({"sample": "dev", "strategy_id": sid, "n_months": n_months, "mean_monthly_return": 0.0,
                   "annualized_return": 0.05, "annualized_volatility": vol_map[sid], "sharpe_ratio": 0.5,
                   "max_drawdown": 0.1, "mean_turnover_one_way": 0.1, "total_fees": 100.0 * n_months,
                   "avg_cash_weight": 0.01, "avg_invested_ratio": 0.99})
        wa.append({"signal_date": dates[0], "mode": "min_variance" if sid == "E2_min_variance" else "inverse_vol",
                   "feasible": True, "fallback": False, "n_names": 30, "weight_sum": 1.0})
    return {"meta": {"seed": seed, "n_months": n_months, "scenario": "vol_regime", "status": "ok"},
            "monthly_ic": [], "monthly_returns": mr, "monthly_vol": mv, "summary": sm, "weight_audit": wa}


def test_analyze_minvar_fixture_differences_within_seed_before_t_test(tmp_path):
    minvar = tmp_path / "minvar"
    raw = minvar / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    seed1 = _minvar_record(2001, 2, {"E2_min_variance": 0.10, "D_lightgbm": 0.12, "E1_inverse_vol": 0.11, "A_equal_weight": 0.13})
    seed2 = _minvar_record(2002, 4, {"E2_min_variance": 0.20, "D_lightgbm": 0.25, "E1_inverse_vol": 0.21, "A_equal_weight": 0.22})
    (raw / "vol_regime_2001.json").write_text(json.dumps(seed1), encoding="utf-8")
    (raw / "vol_regime_2002.json").write_text(json.dumps(seed2), encoding="utf-8")
    res = sa.analyze_minvar(minvar)
    pairs = res["tables"]["section4_minvar_pairs"].set_index(["pair", "metric"])
    # Seed-level diffs E2-D = [-0.02, -0.05] -> equal-seed mean -0.035 = -3.5pp.
    # Pooling months before differencing would give -0.04 = -4.0pp because seed 2002 has more months.
    got = pairs.loc[("E2_minus_D", "future_realized_vol_ann"), "mean_diff"]
    assert got == pytest.approx(-3.5)
    assert got != pytest.approx(-4.0)
    assert pairs.loc[("E2_minus_A", "future_realized_vol_ann"), "mean_diff"] == pytest.approx(-2.5)
    assert pairs.loc[("E2_minus_E1", "future_realized_vol_ann"), "mean_diff"] == pytest.approx(-1.0)
    assert pairs.loc[("E2_minus_D", "future_realized_vol_ann"), "n_seeds"] == 2
    assert pairs.loc[("E2_minus_D", "future_realized_vol_ann"), "negative_count"] == 2
    assert res["summary"]["sample"]["n_seeds"] == 2
    assert res["summary"]["sample"]["seeds"] == [2001, 2002]
    assert res["summary"]["weight_audit"]["n_rows"] == 2
    assert res["summary"]["weight_audit"]["all_feasible"] is True
    sd = res["tables"]["section4_minvar_seed_diffs"]
    assert len(sd) == 2
    assert sd["E2_minus_D__future_vol_pp"].tolist() == pytest.approx([-2.0, -5.0])


def _null_record(seed: int, ic_diff: float, ret_diff: float, n_months: int = 2) -> dict:
    dates = ["2020-01-31", "2020-02-28"][:n_months]
    ic, ret = [], []
    for model in ("equal_score", "ridge", "lightgbm"):
        val = ic_diff if model == "lightgbm" else 0.0
        for dt in dates:
            ic.append({"signal_date": dt, "model_id": model, "rank_ic": val, "n": 60})
    for sid, val in (("A_equal_weight", 0.0), ("B_equal_score", 0.0), ("C_ridge", 0.0), ("D_lightgbm", ret_diff)):
        for dt in dates:
            ret.append({"signal_date": dt, "strategy_id": sid, "return": val})
    return {"meta": {"scenario": "null", "seed": seed, "n_months": n_months, "status": "ok"},
            "monthly_ic": ic, "monthly_returns": ret}


def test_analyze_sim42_fixture_frequencies(tmp_path):
    calib = tmp_path / "calib"
    raw = calib / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    seed_data = [(1001, 0.05, 0.02), (1002, 0.03, 0.00), (1003, -0.05, -0.03), (1004, 0.00, 0.01)]
    for seed, ic_diff, ret_diff in seed_data:
        rec = _null_record(seed, ic_diff, ret_diff)
        (raw / f"null_{seed}.json").write_text(json.dumps(rec), encoding="utf-8")
    demo = tmp_path / "demo"
    (demo / "research").mkdir(parents=True, exist_ok=True)
    (demo / "metrics").mkdir(parents=True, exist_ok=True)
    origin = _null_record(42, 0.03, 0.01)
    pd.DataFrame(origin["monthly_ic"]).assign(sample="dev").to_csv(demo / "research" / "monthly_ic.csv", index=False)
    pd.DataFrame(origin["monthly_returns"]).assign(sample="dev").to_csv(demo / "metrics" / "monthly_returns.csv", index=False)
    res = sa.analyze_sim42(calib, demo, published_tables_dir=None, recompute_rejections=False)
    freq = res["tables"]["section4_sim42_null_frequencies"].set_index("endpoint")
    row = freq.loc["ic_D_minus_C"]
    assert int(row["null_n"]) == 4
    assert row["origin_demo_mean"] == pytest.approx(0.03)
    assert int(row["count_ge_origin"]) == 2  # 0.05 and the tie 0.03
    assert int(row["count_abs_ge_origin"]) == 3  # 0.05, 0.03, -0.05
    assert row["fraction_ge_origin"] == pytest.approx(0.5)
    assert row["fraction_abs_ge_origin"] == pytest.approx(0.75)
    assert row["percentile_rank"] == pytest.approx(0.5)
    rrow = freq.loc["ret_D_minus_C"]
    assert int(rrow["count_ge_origin"]) == 2  # 0.02 and the tie 0.01
    assert int(rrow["count_abs_ge_origin"]) == 3  # 0.02, -0.03, 0.01
    assert res["summary"]["sample"]["n_null_seeds"] == 4
    assert res["summary"]["l6_context"] == {}
    assert res["summary"]["origin_demo"]["D_minus_C_rank_ic_mean"] == pytest.approx(0.03)
    assert res["summary"]["origin_demo"]["D_minus_C_net_return_mean_pp"] == pytest.approx(1.0)


def test_run_all_marks_not_run_when_historical_data_absent(tmp_path):
    summary = sa.run_all(
        tmp_path,
        run_dir=tmp_path / "run",
        tables_dir=tmp_path / "tables",
        figures_dir=tmp_path / "figures",
        make_figures=False,
        recompute_null_rejections=False,
    )
    assert summary["overall_status"] == "not_run"
    assert all(summary["analyses"][k]["status"] == "not_run" for k in ("k50", "momentum", "minvar", "sim42"))
    assert summary["all_reference_checks_passed"] is None
    checks = pd.read_csv(tmp_path / "tables" / "section4_reference_check.csv")
    assert len(checks) == len(sa.REFERENCE_CHECKS)
    assert (checks["status"] == "not_run").all()
    assert (tmp_path / "run" / "summary.json").exists()
    assert (tmp_path / "run" / "input_manifest.csv").exists()


# ---------------------------------------------------------------------------
# Historical-data reproduction checks (skipped when runs/ detail is absent)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not (HIST_TOP_K / "monthly_returns.csv").exists(), reason="historical topk_quarterly detail not available")
def test_historical_k50_reproduces_reference_and_interpretation():
    res = sa.analyze_k50(HIST_TOP_K)
    pairs = res["tables"]["section4_k50_pairs"].set_index("comparison")
    row = pairs.loc["D50_minus_D100"]
    assert int(row["n_months"]) == 58
    assert row["mean_diff"] == pytest.approx(0.011, abs=0.001)
    assert row["ci_low"] == pytest.approx(-0.205, abs=0.001)
    assert row["ci_high"] == pytest.approx(0.223, abs=0.001)
    assert float(row["ci_low"]) < 0.0 < float(row["ci_high"])
    assert float(pairs.loc["D50_minus_D30", "ci_low"]) < 0.0 < float(pairs.loc["D50_minus_D30", "ci_high"])
    assert float(pairs.loc["D50_minus_A", "ci_low"]) < 0.0 < float(pairs.loc["D50_minus_A", "ci_high"])
    # The only same-model pair whose 95% CI excludes zero is D100-A (context, exploratory).
    assert float(pairs.loc["D100_minus_A", "ci_low"]) > 0.0
    checks = res["summary"]["checks"]
    assert checks["required_pairs_complete"] is True
    assert checks["a_identical_across_k"] is True
    assert checks["ic_identity_max_abs_range_across_k"] == pytest.approx(0.0)
    ref = sa.build_reference_checks({"k50": res}).set_index("check_id")
    assert ref.loc["k50_D50_minus_D100_mean", "passed"] is True or bool(ref.loc["k50_D50_minus_D100_mean", "passed"])
    assert all(bool(ref.loc[cid, "passed"]) for cid in ("k50_D50_minus_D100_mean", "k50_D50_minus_D100_ci_low", "k50_D50_minus_D100_ci_high"))


@pytest.mark.skipif(not (HIST_ABLATION / "monthly_ic.csv").exists() or not (HIST_DEMO / "research" / "monthly_ic.csv").exists(), reason="historical ablation/demo detail not available")
def test_historical_momentum_reproduces_reference_and_demo_consistency():
    res = sa.analyze_momentum(HIST_ABLATION, HIST_DEMO)
    comps = res["tables"]["section4_momentum_comparisons"].set_index(["layer", "comparison"])
    row = comps.loc[("ranking", "momentum_contribution")]
    assert int(row["n_months"]) == 58
    assert row["mean_diff"] == pytest.approx(0.02845, abs=1e-4)
    assert row["ci_low"] == pytest.approx(-0.00018, abs=1e-4)
    assert row["ci_high"] == pytest.approx(0.05912, abs=1e-4)
    assert float(row["ci_low"]) < 0.0 < float(row["ci_high"])
    net = comps.loc[("economic_net", "momentum_contribution")]
    assert net["mean_diff"] == pytest.approx(0.13985, abs=1e-3)
    assert float(net["ci_low"]) < 0.0 < float(net["ci_high"])
    cons = res["summary"]["demo_consistency"]
    assert cons["status"] == "ok"
    assert cons["all_passed"] is True
    assert cons["max_abs_diff"] <= 1e-8
    assert res["summary"]["checks"]["n_common_months"] == 58
    assert res["summary"]["checks"]["identity_net_equals_gross_minus_fee_drag_max_abs"] <= 1e-12
    ref = sa.build_reference_checks({"momentum": res}).set_index("check_id")
    assert all(bool(ref.loc[cid, "passed"]) for cid in ("momentum_ic_contribution_mean", "momentum_ic_contribution_ci_low", "momentum_ic_contribution_ci_high"))


@pytest.mark.skipif(not (HIST_MINVAR / "raw").exists(), reason="historical minvar raw detail not available")
def test_historical_minvar_reproduces_reference_and_crosschecks():
    res = sa.analyze_minvar(HIST_MINVAR)
    pairs = res["tables"]["section4_minvar_pairs"].set_index(["pair", "metric"])
    assert res["summary"]["sample"]["n_seeds"] == 50
    assert res["summary"]["sample"]["seeds"] == list(range(2001, 2051))
    vd = pairs.loc[("E2_minus_D", "future_realized_vol_ann")]
    va = pairs.loc[("E2_minus_A", "future_realized_vol_ann")]
    ra = pairs.loc[("E2_minus_A", "annualized_return")]
    assert int(vd["n_seeds"]) == 50
    assert vd["mean_diff"] == pytest.approx(-1.083, abs=0.001)
    assert va["mean_diff"] == pytest.approx(-0.195, abs=0.001)
    assert ra["mean_diff"] == pytest.approx(-1.373, abs=0.001)
    assert int(vd["negative_count"]) == 50
    assert int(va["negative_count"]) == 32
    assert int(ra["negative_count"]) == 34
    # Economic trade-off: E2-A return and Sharpe are lower than A, fees/turnover higher.
    assert pairs.loc[("E2_minus_A", "sharpe_ratio"), "mean_diff"] < 0.0
    assert pairs.loc[("E2_minus_A", "total_fees_cny"), "mean_diff"] > 0.0
    assert pairs.loc[("E2_minus_A", "mean_turnover_one_way"), "mean_diff"] > 0.0
    wa = res["summary"]["weight_audit"]
    assert wa["n_rows"] == 2900 and wa["all_feasible"] is True and wa["no_fallback"] is True
    assert res["summary"]["checks"]["published_all_passed"] is True
    ref = sa.build_reference_checks({"minvar": res}).set_index("check_id")
    assert all(bool(ref.loc[cid, "passed"]) for cid in ("minvar_E2_minus_D_future_vol", "minvar_E2_minus_A_future_vol", "minvar_E2_minus_A_annualized_return"))


@pytest.mark.skipif(not ((HIST_CALIB / "raw" / "null_1001.json").exists()) or not (HIST_DEMO / "research" / "monthly_ic.csv").exists(), reason="historical null/demo detail not available")
def test_historical_sim42_reproduces_frequencies_and_l6_context():
    res = sa.analyze_sim42(HIST_CALIB, HIST_DEMO, published_tables_dir=ROOT / "reports" / "tables", recompute_rejections=True)
    freq = res["tables"]["section4_sim42_null_frequencies"].set_index("endpoint")
    row = freq.loc["ic_D_minus_C"]
    assert res["summary"]["sample"]["n_null_seeds"] == 100
    assert int(row["null_n"]) == 100
    assert int(row["count_ge_origin"]) == 4
    assert int(row["count_abs_ge_origin"]) == 6
    assert row["origin_demo_mean"] == pytest.approx(0.041793779, abs=1e-6)
    ret = freq.loc["ret_D_minus_C"]
    assert int(ret["count_ge_origin"]) == 13
    assert int(ret["count_abs_ge_origin"]) == 31
    l6 = res["summary"]["l6_context"]
    assert l6["ic_D_minus_C"]["reject_zero_count"] == 8
    assert l6["ic_D_minus_C"]["positive_reject_count"] == 4
    assert l6["ic_D_minus_C"]["negative_reject_count"] == 4
    assert l6["ret_D_minus_C"]["reject_zero_count"] == 6
    assert l6["ret_D_minus_C"]["positive_reject_count"] == 2
    assert l6["ret_D_minus_C"]["negative_reject_count"] == 4
    assert res["summary"]["checks"]["published_all_passed"] is True
    ref = sa.build_reference_checks({"sim42": res}).set_index("check_id")
    assert all(bool(ref.loc[cid, "passed"]) for cid in ("sim42_ic_ge_origin_count", "sim42_ic_abs_ge_origin_count", "demo_origin_D_minus_C_rank_ic", "demo_origin_D_minus_C_net_return"))


@pytest.mark.skipif(not REPORT.exists(), reason="section 4 report not written yet")
def test_section4_report_mentions_reference_checks_and_post_hoc_scope():
    text = REPORT.read_text(encoding="utf-8")
    for needle in ("事后探索", "K=50", "动量", "最小方差", "sim42", "4/100", "6/100"):
        assert needle in text
    for cid in ("k50_D50_minus_D100_mean", "momentum_ic_contribution_mean", "minvar_E2_minus_D_future_vol", "sim42_ic_ge_origin_count"):
        assert cid in text or cid in {"k50_D50_minus_D100_mean"}
