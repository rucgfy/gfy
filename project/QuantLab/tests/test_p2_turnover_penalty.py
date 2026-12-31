"""Tests for P2.4 v2.1 actual-holdings turnover-penalised minimum variance (synthetic only).

Coverage:
(a) fixed grid / constants / thread env set before numeric imports;
(b) actual signal-close w_prev (qty, cash/receivable, dropped names, odd lots, stale marks);
(c) hand-worked 3-stock example, explicit fallback, feasibility, initial-build constant;
(d) first build / dropped names / lot rounding on sim42;
(e) true future-invariance tests: SIM0034 2020-03-02 open +3% and future price/status/rules
    perturbations leave the current target and requested_qty unchanged while fills may change;
(f) controlled market with suspension and odd-lot holdings;
(g) generated v2.1 artefact contracts, ledger identity, benchmark and GPU-probe evidence.

Pure-memory tests run without runs/ or reports/.  Tests needing demo-clean-01 inputs or
generated v2.1 artefacts are skipped when those directories are absent (clean-env friendly).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "p2_turnover_penalty.py"
RUN_DIR = ROOT / "runs" / "synthetic_v2_1" / "p2_turnover_actual"
TABLES_DIR = ROOT / "reports" / "synthetic_v2_1" / "tables"
FIGURES_DIR = ROOT / "reports" / "synthetic_v2_1" / "figures"
FIGURE = FIGURES_DIR / "p2_turnover_tradeoff.png"
REV_FIGURE = FIGURES_DIR / "p2_turnover_wprev_revision.png"
PERF_DIR = ROOT / "reports" / "synthetic_v2_1" / "performance"
BENCH_DIR = RUN_DIR / "benchmark"


def _load_p2():
    spec = importlib.util.spec_from_file_location("p2_turnover_penalty", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


p2 = _load_p2()
DEMO_READY = (ROOT / "runs" / "demo-clean-01" / "manifest.json").exists() and (ROOT / "data" / "processed" / "synthetic" / "sim42" / "bars.parquet").exists()
ARTIFACTS_READY = (RUN_DIR / "run_manifest.json").exists() and (TABLES_DIR / "p2_turnover_summary.csv").exists()
BENCH_READY = (BENCH_DIR / "p2_turnover_benchmark.json").exists() and (TABLES_DIR / "p2_turnover_benchmark_summary.csv").exists()
GPU_PROBE_READY = (PERF_DIR / "p2_turnover_gpu_probe.json").exists()


def _demo_short_inp(inp, n_periods: int = 2):
    out = dict(inp)
    out["dev_dates"] = [pd.Timestamp(x) for x in inp["dev_dates"]][:n_periods]
    out["dev_sched"] = inp["dev_sched"].iloc[:n_periods].reset_index(drop=True)
    return out


def _probe_inp(inp, n_periods: int = 2, *, bars=None, rules=None):
    out = _demo_short_inp(inp, n_periods)
    market = dict(inp["market"])
    if bars is not None:
        market["bars"] = bars
    if rules is not None:
        market["security_rules"] = rules
    out["market"] = market
    return out


def _target_rows(bundle, sd, lam):
    t = bundle["targets_all"]
    return t.loc[(t["signal_date"] == pd.Timestamp(sd)) & (t["lambda"] == float(lam))].set_index("symbol")


# ---------------------------------------------------------------------------
# pure-memory contract tests
# ---------------------------------------------------------------------------
def test_lambda_grid_and_fixed_inputs():
    assert p2.LAMBDA_GRID == (0.0, 0.25, 0.5, 1.0, 2.0, 4.0)
    assert list(p2.LAMBDA_GRID) == sorted(p2.LAMBDA_GRID)
    assert p2.CAP == 0.05
    assert p2.TOP_K == 30
    assert p2.INITIAL_CASH == 10_000_000.0
    assert p2.COST_BPS_EACH_SIDE == 5.0
    assert p2.EXPECTED_DEV_PERIODS == 58
    assert p2._lambda_strategy_id(0.0) == "E2_turn_lam0"
    assert p2._lambda_strategy_id(0.25) == "E2_turn_lam0_25"
    assert p2._lambda_strategy_id(1.0) == "E2_turn_lam1"
    assert p2.strategy_meta("E2_turn_lam2")["family"] == "E2_turn"
    assert p2.strategy_meta("E2_turn_lam2")["lambda"] == 2.0
    assert p2.strategy_meta("E2_min_variance")["lambda"] == 0.0
    assert "ACTUAL signal-close" in p2.W_PREV_DEFINITION
    assert p2.RUN_DIR.name == "p2_turnover_actual"
    assert p2.REPORT_PATH.name == "p2_turnover_penalty_v2_1.md"


def test_thread_env_set_before_numeric_imports():
    assert p2.THREAD_ENV_KEYS == ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")
    for key in p2.THREAD_ENV_KEYS:
        assert os.environ.get(key) == "1"
    src = SCRIPT.read_text(encoding="utf-8")
    assert src.index("for _thread_key in THREAD_ENV_KEYS") < src.index("import numpy as np")
    assert src.index("matplotlib.use") > src.index("for _thread_key in THREAD_ENV_KEYS")


def test_actual_prev_weights_dropped_cash_odd_lot_and_stale():
    snapshot = {
        "equity": 1000.0,
        "cash": 100.0,
        "receivable": 50.0,
        "stock_value": 850.0,
        "positions": {
            "A": {"qty": 150.0, "mark_price": 3.0, "market_value": 450.0, "stale_days": 0},
            "B": {"qty": 33.0, "mark_price": 9.0, "market_value": 297.0, "stale_days": 2},
            "C": {"qty": 100.0, "mark_price": 1.0, "market_value": 100.0, "stale_days": 1},
            "D": {"qty": 3.0, "mark_price": 1.0, "market_value": 3.0, "stale_days": 0},
        },
        "stale_symbols": ["B", "C"],
    }
    act = p2.compute_actual_prev_weights(snapshot, ["A", "B"])
    np.testing.assert_allclose(act["w_prev"], [0.45, 0.297], atol=1e-15)
    np.testing.assert_allclose(act["actual_qty"], [150.0, 33.0], atol=0.0)
    assert act["dropped_weight"] == pytest.approx(0.103, abs=1e-15)
    assert act["cash_weight"] == pytest.approx(0.15, abs=1e-15)
    assert act["cash_only_weight"] == pytest.approx(0.10, abs=1e-15)
    assert act["receivable_weight"] == pytest.approx(0.05, abs=1e-15)
    assert act["wprev_sum"] == pytest.approx(0.747, abs=1e-15)
    assert act["weight_identity_error"] == pytest.approx(0.0, abs=1e-15)
    assert act["n_dropped_held"] == 2
    assert act["n_stale_held"] == 2
    assert {r["symbol"]: r["stale_days"] for r in act["dropped_rows"]} == {"C": 1, "D": 0}
    # odd-lot quantities are carried exactly; stale marks are the engine mark prices
    assert act["actual_mark_price"][1] == 9.0
    assert act["actual_stale_days"][1] == 2
    with pytest.raises(ValueError):
        p2.compute_actual_prev_weights({**snapshot, "equity": 0.0}, ["A"])


def test_hand_example_penalty_shrinks_toward_previous_and_raises_risk():
    df, inputs = p2.build_hand_example()
    assert len(df) == len(p2.LAMBDA_GRID) == 6
    assert df["lambda"].tolist() == list(p2.LAMBDA_GRID)
    assert df["lambda"].iloc[0] == 0.0
    assert np.allclose(df["sum_weight"].to_numpy(), 1.0, atol=1e-9)
    w_cols = [c for c in df.columns if c.startswith("w_") and not c.startswith("w_prev")]
    assert w_cols == ["w_1", "w_2", "w_3"]
    weights = df[w_cols].to_numpy(float)
    assert (weights >= -1e-12).all()
    assert (weights <= inputs["cap"] + 1e-9).all()
    assert (df["solver_feasible"].astype(bool)).all()
    assert not df["solver_fallback"].astype(bool).any()
    cov = np.asarray(inputs["covariance_daily"], dtype=float)
    w_prev = np.asarray(inputs["w_prev"], dtype=float)
    scale = float(inputs["scale_value"])
    e2w, _ = p2.solve_min_variance_pure(cov, float(inputs["cap"]))
    np.testing.assert_allclose(weights[0], e2w, atol=1e-8)
    np.testing.assert_allclose(w_prev, [0.60, 0.30, 0.10], atol=0.0)
    t0 = 0.5 * np.abs(e2w - w_prev).sum()
    for _, row in df.iterrows():
        w = np.array([row["w_1"], row["w_2"], row["w_3"]], dtype=float)
        lam = float(row["lambda"])
        risk = float(w @ cov @ w)
        turnover = 0.5 * float(np.abs(w - w_prev).sum())
        objective = risk + lam * scale * turnover
        assert risk == pytest.approx(float(row["risk_daily"]), abs=1e-15)
        assert risk == pytest.approx(float(row["risk_manual"]), abs=1e-15)
        assert turnover == pytest.approx(float(row["one_way_turnover"]), abs=1e-10)
        assert turnover == pytest.approx(float(row["turnover_manual"]), abs=1e-10)
        assert objective == pytest.approx(float(row["objective"]), abs=1e-12)
        assert objective == pytest.approx(float(row["objective_manual"]), abs=1e-12)
    turnover = df["one_way_turnover"].to_numpy(float)
    risk = df["risk_daily"].to_numpy(float)
    assert np.all(np.diff(turnover) <= 1e-9)
    assert np.all(np.diff(risk) >= -1e-12)
    assert turnover[-1] < turnover[0] - 0.20
    assert risk[-1] > risk[0] * 1.5
    assert df["turnover_reduction_fraction_vs_lambda0"].iloc[-1] > 0.5
    assert np.all(np.diff(df["w_1"].to_numpy(float)) > 0)
    assert df["w_1"].iloc[-1] > df["w_1"].iloc[0] + 0.30
    assert df["w_2"].iloc[-1] < df["w_2"].iloc[0] - 0.30


def test_solver_fallback_is_explicit_and_not_silent():
    df, inputs = p2.build_hand_example()
    cov = np.asarray(inputs["covariance_daily"], dtype=float)
    w_prev = np.asarray(inputs["w_prev"], dtype=float)
    cap = float(inputs["cap"])
    scale = float(inputs["scale_value"])
    e2w, _ = p2.solve_min_variance_pure(cov, cap)
    calls = []

    def failing_runner(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("injected solver failure")

    info = p2.solve_turnover_penalized(cov, w_prev, cap, 1.0, scale, e2w, solver_runner=failing_runner)
    assert info["fallback"] is True
    assert info["feasible"] is False
    assert info["used_mode"] == "e2_fallback"
    assert "injected solver failure" in str(info["fallback_reason"])
    assert len(info["attempts"]) == 2 and len(calls) == 2
    np.testing.assert_allclose(info["weights"], e2w, atol=1e-12)
    assert info["objective_le_e2"] is True
    risk = float(e2w @ cov @ e2w)
    assert info["risk_daily"] == pytest.approx(risk, abs=1e-15)


def test_solver_lambda_penalised_solution_is_feasible():
    df, inputs = p2.build_hand_example()
    cov = np.asarray(inputs["covariance_daily"], dtype=float)
    w_prev = np.asarray(inputs["w_prev"], dtype=float)
    cap = float(inputs["cap"])
    scale = float(inputs["scale_value"])
    e2w, _ = p2.solve_min_variance_pure(cov, cap)
    info = p2.solve_turnover_penalized(cov, w_prev, cap, 1.0, scale, e2w)
    w = np.asarray(info["weights"], dtype=float)
    assert info["feasible"] is True and info["fallback"] is False
    assert w.sum() == pytest.approx(1.0, abs=1e-9)
    assert w.min() >= -1e-9 and w.max() <= cap + 1e-8
    assert info["t_gap"] <= 1e-5
    assert info["objective_le_e2"] is True
    assert info["turnover_proxy_target"] <= 0.5 * np.abs(e2w - w_prev).sum() + 1e-9


def test_initial_build_penalty_is_constant():
    df, inputs = p2.build_hand_example()
    cov = np.asarray(inputs["covariance_daily"], dtype=float)
    cap = float(inputs["cap"])
    scale = float(inputs["scale_value"])
    e2w, _ = p2.solve_min_variance_pure(cov, cap)
    info = p2.solve_turnover_penalized(cov, np.zeros(3), cap, 4.0, scale, e2w, c_non_d=0.0)
    assert info["used_mode"] == "initial_build_e2"
    assert info["fallback"] is False
    np.testing.assert_allclose(info["weights"], e2w, atol=1e-12)
    assert info["turnover_proxy_target"] == pytest.approx(0.5)


def test_non_d_dropped_cost_is_constant_in_objective():
    df, inputs = p2.build_hand_example()
    cov = np.asarray(inputs["covariance_daily"], dtype=float)
    w_prev = np.asarray(inputs["w_prev"], dtype=float)
    cap = float(inputs["cap"])
    scale = float(inputs["scale_value"])
    e2w, _ = p2.solve_min_variance_pure(cov, cap)
    a = p2.solve_turnover_penalized(cov, w_prev, cap, 2.0, scale, e2w, c_non_d=0.0)
    b = p2.solve_turnover_penalized(cov, w_prev, cap, 2.0, scale, e2w, c_non_d=0.20)
    np.testing.assert_allclose(a["weights"], b["weights"], atol=1e-7)
    assert b["turnover_proxy_target"] - a["turnover_proxy_target"] == pytest.approx(0.10, abs=1e-12)
    assert b["penalty_term"] - a["penalty_term"] == pytest.approx(2.0 * scale * 0.10, abs=1e-12)
    assert b["objective"] - a["objective"] == pytest.approx(2.0 * scale * 0.10, abs=1e-12)


# ---------------------------------------------------------------------------
# sim42 input / actual-holdings / invariance tests
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not DEMO_READY, reason="runs/demo-clean-01 baseline and sim42 snapshot are required")
def test_input_snapshot_and_dev_schedule():
    inp = p2.load_inputs()
    assert len(inp["dev_dates"]) == 58
    assert str(pd.Timestamp(inp["dev_dates"][0]).date()) == "2020-01-31"
    assert str(pd.Timestamp(inp["dev_dates"][-1]).date()) == "2024-10-31"
    assert len(inp["dev_sched"]) == 58
    assert str(pd.Timestamp(inp["dev_sched"]["entry_date"].iloc[0]).date()) == "2020-02-03"
    assert str(pd.Timestamp(inp["dev_sched"]["next_entry_date"].iloc[-1]).date()) == "2024-12-02"
    assert inp["events_empty"] is True
    assert all(row["match"] for row in inp["hash_rows"] if row["match"] is not None)
    for sd, dg in inp["d_by_date"].items():
        assert len(dg) == 30
        assert abs(float(dg["target_weight"].sum()) - 1.0) <= 1e-12
        assert np.allclose(dg["target_weight"].to_numpy(float), 1.0 / 30.0, atol=1e-12)
    assert "E2_turn_lam0" in p2.STRATEGY_ORDER
    assert len(p2.STRATEGY_ORDER) == 9


@pytest.mark.skipif(not DEMO_READY, reason="runs/demo-clean-01 baseline and sim42 snapshot are required")
def test_e2_lambda0_recompute_matches_existing_on_first_and_mid_dates():
    from quantlab.portfolio.weights import _history_window, _min_variance_weights
    inp = p2.load_inputs()
    for sd in (inp["dev_dates"][0], inp["dev_dates"][28], inp["dev_dates"][-1]):
        names = inp["d_by_date"][sd]["symbol"].tolist()
        window, reason, _ = _history_window(inp["history"], names, p2.COV_WINDOW, sd)
        assert window is not None, reason
        w, why, _ = _min_variance_weights(window, p2.CAP)
        assert w is not None, why
        existing = inp["targets_by_date"]["E2_min_variance"][sd].to_numpy(float)
        assert float(np.max(np.abs(w - existing))) <= p2.E2_TARGET_TOL


@pytest.mark.skipif(not DEMO_READY, reason="runs/demo-clean-01 baseline and sim42 snapshot are required")
def test_build_targets_actual_signal_close_holdings_and_first_build():
    inp = p2.load_inputs()
    short = _demo_short_inp(inp, 2)
    bundle = p2.build_targets(short, verbose=False, collect_snapshots=True)
    targets = bundle["targets_all"]
    solver = bundle["solver_log"]
    s0, s1 = pd.Timestamp(short["dev_dates"][0]), pd.Timestamp(short["dev_dates"][1])
    assert len(targets) == 6 * 2 * 30 and len(solver) == 6 * 2
    sums = targets.groupby(["lambda", "signal_date"])["target_weight"].sum()
    assert np.allclose(sums.to_numpy(float), 1.0, atol=1e-7)
    assert targets["target_weight"].min() >= -1e-10
    assert targets["target_weight"].max() <= p2.CAP + 1e-8
    # first build: all-cash account, w_prev=0, dropped=0, cash=1, existing E2 targets for every lambda
    t0 = targets.loc[targets["signal_date"] == s0]
    assert t0["is_initial_build"].astype(bool).all()
    assert np.allclose(t0["w_prev"].to_numpy(float), 0.0, atol=1e-15)
    assert np.allclose(t0["dropped_weight"].to_numpy(float), 0.0, atol=1e-15)
    assert np.allclose(t0["cash_weight"].to_numpy(float), 1.0, atol=1e-12)
    s0_init = solver.loc[solver["signal_date"] == s0]
    assert len(s0_init) == 6 and (s0_init["used_mode"] == "initial_build_e2").all()
    assert np.allclose(s0_init["turnover_proxy_target"].to_numpy(float), 0.5, atol=1e-12)
    for lam in p2.LAMBDA_GRID:
        got = _target_rows(bundle, s0, lam)["target_weight"].reindex(inp["d_by_date"][s0]["symbol"]).to_numpy(float)
        exp = inp["targets_by_date"]["E2_min_variance"][s0].to_numpy(float)
        np.testing.assert_allclose(got, exp, atol=1e-12)
    # t=1: actual holdings from the entry-0 fills, including dropped names and lot rounding
    t1 = targets.loc[targets["signal_date"] == s1]
    g1_4 = _target_rows(bundle, s1, 4.0)
    assert g1_4["dropped_weight"].iloc[0] == pytest.approx(0.3004347840451511, abs=1e-10)
    assert g1_4["n_dropped_held"].iloc[0] == 8
    assert g1_4["cash_weight"].iloc[0] == pytest.approx(0.0011893836966727614, abs=1e-12)
    assert g1_4["w_prev"].sum() == pytest.approx(0.6983758322581761, abs=1e-10)
    assert abs(float(g1_4["w_prev"].sum()) + float(g1_4["dropped_weight"].iloc[0]) + float(g1_4["cash_weight"].iloc[0]) - 1.0) <= 1e-12
    assert g1_4.index.isin(inp["d_by_date"][s1]["symbol"]).all()
    assert np.allclose(g1_4["actual_qty"].to_numpy(float) % 100.0, 0.0, atol=1e-9)  # 100-share lots in sim42
    # independent prefix replay with existing E2 targets gives the same actual signal-close weights
    e2fr = inp["baseline_target_frames"]["E2_min_variance"]
    res1 = p2.run_strategy(
        inp["dev_sched"].iloc[:1], e2fr.loc[e2fr["signal_date"] == s0], inp["market"], inp["config"],
        strategy_id="test_prefix", initial_cash=p2.INITIAL_CASH,
    )
    snap = p2.ledger_signal_snapshot(res1["nav_daily"], res1["positions"], s1)
    names1 = inp["d_by_date"][s1]["symbol"].astype(str).tolist()
    act = p2.compute_actual_prev_weights(snap, names1)
    np.testing.assert_allclose(g1_4["w_prev"].reindex(names1).to_numpy(float), act["w_prev"], atol=1e-12)
    assert float(g1_4["dropped_weight"].iloc[0]) == pytest.approx(act["dropped_weight"], abs=1e-12)
    assert float(g1_4["cash_weight"].iloc[0]) == pytest.approx(act["cash_weight"], abs=1e-12)
    # actual holdings (round lots / cash) differ from the previous target weights: old drift is not used
    prior = _target_rows(bundle, s0, 4.0)["target_weight"].reindex(names1).fillna(0.0).to_numpy(float)
    assert float(np.max(np.abs(g1_4["w_prev"].to_numpy(float) - prior))) > 1e-4
    # lambda=0 uses existing E2 targets exactly; lambda>0 solved with actual w_prev and dropped cost
    for sd in (s0, s1):
        got0 = _target_rows(bundle, sd, 0.0)["target_weight"].reindex(inp["d_by_date"][sd]["symbol"]).to_numpy(float)
        exp = inp["targets_by_date"]["E2_min_variance"][sd].to_numpy(float)
        np.testing.assert_allclose(got0, exp, atol=1e-12)
    assert not solver["fallback"].astype(bool).any()
    assert solver.loc[(solver["lambda"] > 0) & (~solver["is_initial_build"]), "used_mode"].eq("turnover_penalized").all()
    assert solver.loc[(solver["lambda"] > 0) & (~solver["is_initial_build"]), "solver_nit"].notna().all()
    # documented bug evidence: old lambda=4 target changed with the future open; v2.1 is pinned to actual holdings
    before = json.loads(p2.BEFORE_FAILURE_PATH.read_text(encoding="utf-8"))
    assert before["max_abs_target_change_by_lambda"]["4.0"] > 1e-4
    assert before["lambda4_after"] - before["lambda4_before"] > 1e-4
    sim0034_new = float(g1_4.loc["SIM0034", "target_weight"])
    assert abs(sim0034_new - before["lambda4_before"]) > 5e-4
    assert abs(sim0034_new - before["lambda4_after"]) > 1e-3
    assert g1_4.loc["SIM0034", "w_prev"] == pytest.approx(0.0468086941427468, abs=1e-10)


@pytest.mark.skipif(not DEMO_READY, reason="runs/demo-clean-01 baseline and sim42 snapshot are required")
def test_future_invariance_sim0034_open_plus3():
    inp = p2.load_inputs()
    short = _demo_short_inp(inp, 2)
    s0, s1 = pd.Timestamp(short["dev_dates"][0]), pd.Timestamp(short["dev_dates"][1])
    entry1 = pd.Timestamp(short["dev_sched"]["entry_date"].iloc[1])
    base = p2.build_targets(short, verbose=False, collect_snapshots=True)
    bars = inp["market"]["bars"].copy()
    bars["date"] = pd.to_datetime(bars["date"]).dt.normalize()
    mask = (bars["date"] == entry1) & (bars["symbol"].astype(str) == "SIM0034")
    assert int(mask.sum()) == 1
    for col in ("open", "adj_open"):
        bars.loc[mask, col] = bars.loc[mask, col].astype(float) * 1.03
    pert = p2.build_targets(_probe_inp(inp, 2, bars=bars), verbose=False, collect_snapshots=True)
    max_target_diff = 0.0
    max_wprev_diff = 0.0
    max_plan_diff = 0.0
    for lam in p2.LAMBDA_GRID:
        dt, dw = p2._max_abs_weight_diff(base["targets_all"], pert["targets_all"], s1, lam)
        max_target_diff = max(max_target_diff, dt)
        max_wprev_diff = max(max_wprev_diff, dw)
        p0 = base["planned_by_lambda"][lam].get(1)
        p1 = pert["planned_by_lambda"][lam].get(1)
        idx = sorted(set(p0["symbol"]) | set(p1["symbol"])) if p0 is not None and p1 is not None else []
        a = p0.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p0 is not None and len(p0) else pd.Series(dtype=float)
        b = p1.set_index("symbol")["requested_qty"].reindex(idx).fillna(0.0).astype(float) if p1 is not None and len(p1) else pd.Series(dtype=float)
        max_plan_diff = max(max_plan_diff, float(np.max(np.abs(a.to_numpy() - b.to_numpy()))) if len(idx) else 0.0)
    assert max_target_diff <= 1e-12
    assert max_wprev_diff <= 1e-12
    assert max_plan_diff <= 1e-9
    # later fills may change: lambda=0 trades SIM0034 at entry 2020-03-02; lambda=4 does not (target=w_prev)
    sched2 = inp["dev_sched"].iloc[:2].reset_index(drop=True)
    sim_market = dict(inp["market"])
    sim_market["bars"] = bars
    frame0 = p2.engine_frame_from_targets(base["targets_all"], 0.0)
    base_res0 = p2.run_strategy(sched2, frame0, inp["market"], inp["config"], strategy_id="test_sim_base0", initial_cash=p2.INITIAL_CASH)
    pert_res0 = p2.run_strategy(sched2, frame0, sim_market, inp["config"], strategy_id="test_sim_pert0", initial_cash=p2.INITIAL_CASH)
    req0, side_mm0, _ = p2._order_diff(base_res0, pert_res0, s1)
    trade0 = p2._trade_diff(base_res0, pert_res0, entry1)
    assert req0 <= 1e-9 and side_mm0 == 0
    assert trade0["n_trades_changed"] > 0 and trade0["max_abs_notional_diff"] > 0.0
    frame4 = p2.engine_frame_from_targets(base["targets_all"], 4.0)
    base_res4 = p2.run_strategy(sched2, frame4, inp["market"], inp["config"], strategy_id="test_sim_base4", initial_cash=p2.INITIAL_CASH)
    pert_res4 = p2.run_strategy(sched2, frame4, sim_market, inp["config"], strategy_id="test_sim_pert4", initial_cash=p2.INITIAL_CASH)
    req4, side_mm4, _ = p2._order_diff(base_res4, pert_res4, s1)
    assert req4 <= 1e-9 and side_mm4 == 0
    # target on the earlier signal date also unchanged
    for lam in p2.LAMBDA_GRID:
        dt0, _ = p2._max_abs_weight_diff(base["targets_all"], pert["targets_all"], s0, lam)
        assert dt0 <= 1e-12
    # before-bug evidence present
    before = json.loads(p2.BEFORE_FAILURE_PATH.read_text(encoding="utf-8"))
    assert before["lambda4_after"] != before["lambda4_before"]
    assert before["max_abs_target_change_by_lambda"]["0.0"] == 0.0


@pytest.mark.skipif(not DEMO_READY, reason="runs/demo-clean-01 baseline and sim42 snapshot are required")
def test_future_price_status_rules_perturbation_keeps_targets_and_requested_qty():
    inp = p2.load_inputs()
    short = _demo_short_inp(inp, 2)
    s1 = pd.Timestamp(short["dev_dates"][1])
    entry1 = pd.Timestamp(short["dev_sched"]["entry_date"].iloc[1])
    base = p2.build_targets(short, verbose=False, collect_snapshots=True)
    bars = inp["market"]["bars"].copy()
    bars["date"] = pd.to_datetime(bars["date"]).dt.normalize()
    future_mask = bars["date"] > s1
    for col in ("open", "close", "adj_open", "adj_close"):
        bars.loc[future_mask, col] = bars.loc[future_mask, col].astype(float) * 1.05
    if "status" not in bars.columns:
        bars["status"] = "normal"
    symbols = sorted(bars["symbol"].astype(str).unique())
    bars.loc[future_mask & bars["symbol"].astype(str).isin(symbols[:5]), "status"] = "suspended"
    rules = inp["market"]["security_rules"].copy()
    rule_cols = ["date", "symbol", "buy_min", "buy_step", "sell_step", "limit_up", "limit_down", "has_limit", "can_buy_open", "can_sell_open"]
    for c in rule_cols:
        if c not in rules.columns:
            rules[c] = np.nan
    new_rows = []
    for sym in symbols[:3]:
        new_rows.append({"date": s1 + pd.DateOffset(days=1), "symbol": sym, "buy_min": 100, "buy_step": 100, "sell_step": 100, "limit_up": np.nan, "limit_down": np.nan, "has_limit": False, "can_buy_open": False, "can_sell_open": False})
    rules = pd.concat([rules, pd.DataFrame(new_rows, columns=rule_cols)], ignore_index=True)
    fut_market = dict(inp["market"])
    fut_market["bars"] = bars
    fut_market["security_rules"] = rules
    fut = p2.build_targets(_probe_inp(inp, 2, bars=bars, rules=rules), verbose=False, collect_snapshots=True)
    max_target = 0.0
    max_wprev = 0.0
    max_plan = 0.0
    for lam in p2.LAMBDA_GRID:
        dt, dw = p2._max_abs_weight_diff(base["targets_all"], fut["targets_all"], s1, lam)
        max_target = max(max_target, dt)
        max_wprev = max(max_wprev, dw)
        p0 = base["planned_by_lambda"][lam].get(1)
        p1 = fut["planned_by_lambda"][lam].get(1)
        a = p0.set_index("symbol")["requested_qty"].astype(float) if p0 is not None and len(p0) else pd.Series(dtype=float)
        b = p1.set_index("symbol")["requested_qty"].astype(float) if p1 is not None and len(p1) else pd.Series(dtype=float)
        idx = sorted(set(a.index) | set(b.index))
        max_plan = max(max_plan, float(np.max(np.abs(a.reindex(idx).fillna(0.0).to_numpy(float) - b.reindex(idx).fillna(0.0).to_numpy(float)))) if idx else 0.0)
    assert max_target <= 1e-12
    assert max_wprev <= 1e-12
    assert max_plan <= 1e-9
    sched2 = inp["dev_sched"].iloc[:2].reset_index(drop=True)
    for lam in p2.LAMBDA_GRID:
        frame = p2.engine_frame_from_targets(base["targets_all"], lam)
        r0 = p2.run_strategy(sched2, frame, inp["market"], inp["config"], strategy_id=f"test_fut_base_{lam:g}", initial_cash=p2.INITIAL_CASH)
        r1 = p2.run_strategy(sched2, frame, fut_market, inp["config"], strategy_id=f"test_fut_pert_{lam:g}", initial_cash=p2.INITIAL_CASH)
        req, side_mm, _ = p2._order_diff(r0, r1, s1)
        assert req <= 1e-9 and side_mm == 0
        if lam == 4.0:
            trade = p2._trade_diff(r0, r1, entry1)
            assert trade["n_trades_changed"] > 0
            assert len(r1["rejects"]) != len(r0["rejects"])


# ---------------------------------------------------------------------------
# controlled small market: suspension + odd-lot holdings
# ---------------------------------------------------------------------------
def _controlled_market():
    dates = pd.bdate_range("2020-01-02", periods=12)
    d = {i: pd.Timestamp(x) for i, x in enumerate(dates)}
    rows = []
    for i, dt in enumerate(dates):
        for sym, px in (("A", 10.0), ("B", 20.0), ("C", 30.0)):
            if sym == "B" and i >= 8:
                rows.append({"date": dt, "symbol": sym, "open": np.nan, "close": np.nan, "adj_open": np.nan, "adj_close": np.nan, "status": "suspended"})
            else:
                rows.append({"date": dt, "symbol": sym, "open": px, "close": px, "adj_open": px, "adj_close": px, "status": "normal"})
    bars = pd.DataFrame(rows)
    rules = pd.DataFrame([
        {"date": dates[0], "symbol": sym, "buy_min": 1, "buy_step": 1, "sell_step": 1, "limit_up": np.nan, "limit_down": np.nan, "has_limit": False, "can_buy_open": True, "can_sell_open": True}
        for sym in ("A", "B", "C")
    ])
    schedule = pd.DataFrame([
        {"signal_date": d[2], "entry_date": d[3], "next_signal_date": d[8], "next_entry_date": d[9]},
        {"signal_date": d[8], "entry_date": d[9], "next_signal_date": d[10], "next_entry_date": d[11]},
    ])
    config = {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0, "top_k": 3, "max_weight": 0.05}
    target0 = pd.DataFrame({
        "signal_date": d[2],
        "symbol": ["A", "B", "C"],
        "rank": [1, 2, 3],
        "score": [0.4, 0.31, 0.25],
        "target_weight": [0.38, 0.31, 0.25],
    })
    return {"dates": d, "bars": bars, "rules": rules, "schedule": schedule, "config": config, "target0": target0, "market": {"bars": bars, "security_rules": rules}}


def test_controlled_suspension_and_odd_lot_wprev_engine_integration():
    mkt = _controlled_market()
    d = mkt["dates"]
    s1 = d[8]
    replay = p2.ActualAccountReplay(mkt["schedule"], mkt["market"], mkt["config"], 100_000.0, strategy_id="test_ctrl")
    snap0 = replay.advance_to_signal(0)
    assert snap0["positions"] == {} and snap0["equity"] == 100_000.0
    replay.submit_target(0, mkt["target0"])
    snap1 = replay.advance_to_signal(1)
    # odd-lot holdings created by 1-share lot rules; B is suspended on the signal close
    pos = snap1["positions"]
    assert set(pos) == {"A", "B", "C"}
    assert int(pos["B"]["qty"]) == 1550 and int(pos["B"]["stale_days"]) == 1
    assert pos["B"]["mark_price"] == pytest.approx(20.0, abs=1e-12)  # last_prices fallback
    assert int(pos["C"]["qty"]) == 833  # odd lot (not a multiple of 100)
    assert int(pos["C"]["qty"]) % 100 != 0
    assert int(pos["A"]["qty"]) == 3800
    act = p2.compute_actual_prev_weights(snap1, ["A", "C"])
    eq = float(snap1["equity"])
    assert act["n_dropped_held"] == 1 and act["n_stale_held"] == 1
    assert act["dropped_weight"] == pytest.approx(1550 * 20.0 / eq, abs=1e-12)
    assert act["w_prev"][0] == pytest.approx(3800 * 10.0 / eq, abs=1e-12)
    assert act["w_prev"][1] == pytest.approx(833 * 30.0 / eq, abs=1e-12)
    assert act["dropped_rows"][0]["symbol"] == "B" and act["dropped_rows"][0]["stale_days"] == 1
    assert act["weight_identity_error"] == pytest.approx(0.0, abs=1e-12)
    # canonical engine run with the same target and schedule matches the snapshot at the signal close
    res = p2.run_strategy(mkt["schedule"], mkt["target0"], mkt["market"], mkt["config"], strategy_id="test_ctrl", initial_cash=100_000.0)
    led = p2.ledger_signal_snapshot(res["nav_daily"], res["positions"], s1)
    assert led["equity"] == pytest.approx(snap1["equity"], abs=1e-9)
    assert led["cash"] == pytest.approx(snap1["cash"], abs=1e-9)
    assert set(led["positions"]) == set(pos)
    for sym in pos:
        assert led["positions"][sym]["qty"] == pytest.approx(pos[sym]["qty"], abs=1e-9)
        assert led["positions"][sym]["mark_price"] == pytest.approx(pos[sym]["mark_price"], abs=1e-12)
        assert led["positions"][sym]["market_value"] == pytest.approx(pos[sym]["market_value"], abs=1e-9)
        assert int(led["positions"][sym]["stale_days"]) == int(pos[sym]["stale_days"])
    act_led = p2.compute_actual_prev_weights(led, ["A", "C"])
    np.testing.assert_allclose(act_led["w_prev"], act["w_prev"], atol=1e-12)
    assert act_led["dropped_weight"] == pytest.approx(act["dropped_weight"], abs=1e-12)


# ---------------------------------------------------------------------------
# generated artefact contracts (skip before the formal run)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not ARTIFACTS_READY, reason="P2.4 v2.1 artefacts not generated; run scripts/p2_turnover_penalty.py first")
def test_generated_artifacts_contract():
    summary = pd.read_csv(TABLES_DIR / "p2_turnover_summary.csv")
    lam = pd.read_csv(TABLES_DIR / "p2_turnover_lambda_summary.csv")
    period = pd.read_csv(TABLES_DIR / "p2_turnover_period_metrics.csv")
    solver = pd.read_csv(TABLES_DIR / "p2_turnover_solver_log.csv")
    repro = pd.read_csv(TABLES_DIR / "p2_turnover_baseline_reproduction.csv")
    tva = pd.read_csv(TABLES_DIR / "p2_turnover_target_vs_actual.csv")
    wprev = pd.read_csv(TABLES_DIR / "p2_turnover_wprev_revision.csv")
    rev = pd.read_csv(TABLES_DIR / "p2_turnover_revision_comparison.csv")
    cons = pd.read_csv(TABLES_DIR / "p2_turnover_incremental_consistency.csv")
    fut = pd.read_csv(TABLES_DIR / "p2_turnover_future_invariance.csv")
    cfg = json.loads((TABLES_DIR / "p2_turnover_config.json").read_text(encoding="utf-8"))
    man = json.loads((RUN_DIR / "run_manifest.json").read_text(encoding="utf-8"))
    assert isinstance(cfg, dict)
    assert cfg["lambda_grid"] == list(p2.LAMBDA_GRID)
    assert cfg["lambda_grid_fixed_ex_ante"] is True
    assert cfg["no_holdout_used"] is True
    assert cfg["n_periods"] == 58
    assert cfg["synthetic_only"] is True
    assert "合成数据" in cfg["disclaimer"]
    assert cfg["thread_env"] == {k: "1" for k in p2.THREAD_ENV_KEYS}
    assert "ACTUAL signal-close" in cfg["w_prev_definition"]
    assert cfg["actual_account_replay"]["one_process_per_lambda"] is True
    assert man["synthetic_only"] is True
    assert man["settings"]["n_holdout_periods_used"] == 0
    assert man["settings"]["lambda_grid"] == list(p2.LAMBDA_GRID)
    assert man["code_stable_during_run"] is True
    assert man["code_fingerprint_start"] == man["code_fingerprint_end"] == "d7f6bd2f9bdd6a757cba716c72115bbaa1a7250da9baf0f69caaa4a0667369bc"
    assert man["e2_reproduction"]["all_baseline_checks_passed"] is True
    assert man["e2_reproduction"]["n_checks"] == man["e2_reproduction"]["n_passed"]
    assert man["solver"]["n_fallbacks"] == 0 and man["solver"]["n_infeasible"] == 0
    assert man["consistency"]["incremental_vs_canonical_all_passed"] is True
    assert man["consistency"]["max_abs_equity_diff"] == 0.0
    assert man["future_invariance"]["all_passed"] is True
    for key in ("sim0034_target_diffs_by_lambda", "future_target_diffs_by_lambda"):
        assert max(man["future_invariance"][key].values()) <= 1e-12
    assert set(summary["strategy_id"]) == set(p2.STRATEGY_ORDER)
    assert len(summary) == 9
    assert summary["family"].value_counts().to_dict() == {"E2_turn": 6, "D": 1, "E1": 1, "E2": 1}
    assert lam["lambda"].tolist() == list(p2.LAMBDA_GRID)
    assert lam["strategy_id"].tolist() == [p2._lambda_strategy_id(v) for v in p2.LAMBDA_GRID]
    assert np.allclose(lam.loc[lam["lambda"] == 0.0, "delta_future_vol_pp"].to_numpy(), 0.0, atol=1e-12)
    assert np.allclose(lam.loc[lam["lambda"] == 0.0, "delta_actual_turnover_pp"].to_numpy(), 0.0, atol=1e-12)
    assert period.groupby("strategy_id").size().eq(58).all()
    assert period["signal_date"].min() == "2020-01-31" and period["signal_date"].max() == "2024-10-31"
    assert (pd.to_datetime(period["signal_date"]) < "2025-01-01").all()
    assert period["realized_vol_ann"].notna().all() and (period["realized_vol_ann"] > 0).all()
    assert period["target_turnover_proxy"].notna().all() and period["actual_turnover"].notna().all()
    targets = pd.read_parquet(RUN_DIR / "targets" / "targets_all_lambda.parquet")
    sums = targets.groupby(["lambda", "signal_date"])["target_weight"].sum()
    assert len(sums) == 6 * 58
    assert np.allclose(sums.to_numpy(float), 1.0, atol=1e-7)
    assert targets["target_weight"].min() >= -1e-10 and targets["target_weight"].max() <= p2.CAP + 1e-8
    assert (pd.to_datetime(targets["signal_date"]) < "2025-01-01").all()
    # actual w_prev identity and current-D symbol sets
    idg = targets.groupby(["lambda", "signal_date"]).agg(_w=("w_prev", "sum"), _d=("dropped_weight", "first"), _c=("cash_weight", "first"))
    assert float((idg["_w"] + idg["_d"] + idg["_c"] - 1.0).abs().max()) <= 1e-9
    base = pd.read_parquet(RUN_DIR / "targets" / "targets_existing_baselines.parquet")
    d = base.loc[base["strategy_id"] == "D_lightgbm"]
    d_sets = d.groupby("signal_date")["symbol"].apply(frozenset)
    for value in p2.LAMBDA_GRID:
        got = targets.loc[targets["lambda"] == value].groupby("signal_date")["symbol"].apply(frozenset)
        assert got.index.equals(d_sets.index)
        assert all(got.loc[sd] == d_sets.loc[sd] for sd in got.index)
    # lambda=0 and initial builds use existing E2 targets exactly
    for sd in targets["signal_date"].unique():
        got0 = targets.loc[(targets["signal_date"] == sd) & (targets["lambda"] == 0.0)].set_index("symbol")["target_weight"]
        exp = base.loc[(base["strategy_id"] == "E2_min_variance") & (base["signal_date"] == sd)].set_index("symbol")["target_weight"].reindex(got0.index).fillna(0.0)
        np.testing.assert_allclose(got0.to_numpy(float), exp.to_numpy(float), atol=1e-12)
    init = targets.loc[targets["is_initial_build"].astype(bool)]
    assert len(init) == 6 * 30
    assert np.allclose(init["w_prev"].to_numpy(float), 0.0, atol=1e-15)
    assert np.allclose(init["dropped_weight"].to_numpy(float), 0.0, atol=1e-15)
    assert np.allclose(init["cash_weight"].to_numpy(float), 1.0, atol=1e-12)
    # solver contract
    assert len(solver) == 6 * 58
    assert solver["feasible"].astype(bool).all()
    assert not solver["fallback"].astype(bool).any()
    assert solver["objective_le_e2"].astype(bool).all()
    assert solver["solver_warning"].fillna("").str.len().max() == 0
    solver_calls = solver.loc[(solver["lambda"] > 0) & (~solver["is_initial_build"].astype(bool))]
    assert len(solver_calls) == 5 * 57
    assert solver_calls["solver_nit"].notna().all() and (solver_calls["n_attempts"] == 1).all()
    assert solver.loc[solver["sum_err"].notna(), "sum_err"].max() <= 1e-7
    assert solver.loc[solver["t_gap"].notna(), "t_gap"].max() <= 1e-5
    non_init = solver.loc[~solver["is_initial_build"].astype(bool)]
    assert (non_init["dropped_weight_const"] > 0).mean() > 0.9
    assert (non_init["n_dropped"] > 0).mean() > 0.9
    lhs = non_init["turnover_proxy_target"].to_numpy(float)
    rhs = non_init["turnover_proxy_variable"].to_numpy(float) + 0.5 * non_init["dropped_weight_const"].to_numpy(float)
    assert np.allclose(lhs, rhs, atol=1e-10)
    assert (non_init["n_stale_held"] == 0).all()  # sim42 has no suspension
    assert np.allclose(non_init["turnover_dropped_const"], 0.5 * non_init["dropped_weight_const"], atol=1e-12)
    init_solver = solver.loc[solver["is_initial_build"].astype(bool)]
    assert len(init_solver) == 6
    assert np.allclose(init_solver["turnover_proxy_target"].to_numpy(float), 0.5, atol=1e-12)
    assert (init_solver["used_mode"] == "initial_build_e2").all()
    # E2 recompute / lambda=0 baseline / baseline reproduction
    e2_checks = pd.read_csv(RUN_DIR / "e2_recompute_checks.csv")
    assert len(e2_checks) == 58 and e2_checks["passed"].astype(bool).all()
    assert e2_checks["e2_recompute_max_abs_diff"].max() <= p2.E2_TARGET_TOL
    assert len(repro) >= 80 and repro["passed"].astype(bool).all()
    assert set(repro["strategy_id"]) >= {"D_lightgbm", "E1_inverse_vol", "E2_min_variance", "E2_turn_lam0"}
    # every check must meet its own tolerance; tight baseline/solver checks are <= 1e-4
    assert (repro.loc[repro["max_abs_diff"].notna(), "max_abs_diff"] <= repro.loc[repro["max_abs_diff"].notna(), "tolerance"]).all()
    assert repro.loc[repro["tolerance"] <= 1e-4, "max_abs_diff"].max() <= 1e-4
    s_idx = summary.set_index("strategy_id")
    for col in ("future_vol_ann_mean", "annualized_return", "sharpe_ratio", "max_drawdown", "actual_turnover_excl_initial", "total_fees", "total_return"):
        assert float(s_idx.loc["E2_turn_lam0", col]) == pytest.approx(float(s_idx.loc["E2_min_variance", col]), abs=1e-9 if col != "total_fees" else 1e-5)
    # actual-holdings findings on this single path (fixed grid, no optimum claim)
    lam_path = summary.loc[summary["family"] == "E2_turn"].sort_values("lambda")
    actual = lam_path["actual_turnover_excl_initial"].to_numpy(float)
    target_proxy = lam_path["target_turnover_proxy_excl_initial"].to_numpy(float)
    assert np.all(np.diff(actual) <= 1e-12)
    assert np.all(np.diff(target_proxy) <= 1e-12)
    assert actual[-1] < actual[0] - 0.05
    assert target_proxy[-1] < target_proxy[0] - 0.05
    assert float(lam_path["total_fees"].iloc[-1]) < float(lam_path["total_fees"].iloc[0]) - 50_000.0
    vol = lam_path["future_vol_ann_mean"].to_numpy(float)
    assert np.max(np.abs(vol - vol[0])) < 0.001
    assert abs(float(s_idx.loc["E2_turn_lam0", "future_vol_ann_mean"]) - float(s_idx.loc["E2_min_variance", "future_vol_ann_mean"])) < 1e-12
    assert float(s_idx.loc["E2_min_variance", "future_vol_ann_mean"]) > float(s_idx.loc["D_lightgbm", "future_vol_ann_mean"])
    assert float(s_idx.loc["E2_min_variance", "sharpe_ratio"]) > float(s_idx.loc["D_lightgbm", "sharpe_ratio"])
    # target proxy vs actual turnover (actual holdings definition)
    tva_idx = tva.set_index("strategy_id")
    assert tva["target_vs_actual_turnover_mean_abs_diff"].max() < 0.01
    assert tva["target_vs_actual_turnover_corr"].min() > 0.99
    assert (tva_idx.loc[[p2._lambda_strategy_id(v) for v in p2.LAMBDA_GRID], "recorded_wprev_vs_ledger_max_abs_diff"] <= 1e-12).all()
    assert tva["avg_dropped_weight_excl_initial"].max() > 0.4
    # revision table: old results retained as record; new actual-holdings values differ for positive lambda
    assert len(rev) >= 100 and set(rev["strategy_id"]) >= {"E2_turn_lam0", "E2_turn_lam4"}
    old4 = rev.loc[(rev["strategy_id"] == "E2_turn_lam4") & (rev["metric"] == "actual_turnover_excl_initial")].iloc[0]
    assert old4["old_value"] == pytest.approx(0.498856, abs=1e-6)
    assert old4["new_value"] != pytest.approx(old4["old_value"], abs=1e-6)
    old0 = rev.loc[(rev["strategy_id"] == "E2_turn_lam0") & (rev["metric"] == "actual_turnover_excl_initial")].iloc[0]
    assert old0["new_value"] == pytest.approx(old0["old_value"], abs=1e-9)
    # w_prev revision: old theory vs old actual / new actual and new theory vs new actual are non-zero
    assert {"old_theory_vs_old_actual_tv_mean", "old_theory_vs_new_actual_tv_mean", "new_theory_vs_new_actual_tv_mean"} <= set(wprev.columns)
    assert wprev["old_theory_vs_old_actual_tv_mean"].min() > 0.001
    assert wprev["new_theory_vs_new_actual_tv_mean"].min() > 0.001
    assert wprev.loc[wprev["lambda"] == 4.0, "old_target_vs_new_target_tv_mean"].iloc[0] > 1e-4
    # incremental consistency / future invariance / hand example
    assert len(cons) == 6 and cons["passed"].astype(bool).all()
    for col in ("max_abs_equity_diff", "max_abs_qty_diff", "max_abs_wprev_diff", "max_abs_requested_qty_diff"):
        assert cons[col].max() <= 1e-9
    assert len(fut) >= 19 and fut["passed"].astype(bool).all()
    hand = pd.read_csv(TABLES_DIR / "p2_turnover_hand_example.csv")
    hand_inputs = json.loads((TABLES_DIR / "p2_turnover_hand_example_inputs.json").read_text(encoding="utf-8"))
    assert len(hand) == 6
    assert hand["one_way_turnover"].iloc[-1] < hand["one_way_turnover"].iloc[0] - 0.2
    assert hand["risk_ann_vol"].iloc[-1] > hand["risk_ann_vol"].iloc[0]
    assert hand_inputs["scale_rule"] == p2.SCALE_RULE and hand_inputs["lambda_grid"] == list(p2.LAMBDA_GRID)
    assert FIGURE.exists() and FIGURE.stat().st_size > 20_000
    assert REV_FIGURE.exists() and REV_FIGURE.stat().st_size > 20_000
    # config, inputs, manifest outputs, per-strategy dirs
    assert json.loads((RUN_DIR / "config.json").read_text(encoding="utf-8")) == cfg
    input_manifest = pd.read_csv(TABLES_DIR / "p2_turnover_inputs_manifest.csv")
    assert set(input_manifest["role"]) >= {"market_snapshot", "demo_config", "demo_schedule", "demo_targets", "p2_script", "p2_tests", "v2_before_failure_probe", "code_component"}
    assert input_manifest.loc[input_manifest["expected_sha256"].notna(), "match"].astype(bool).all()
    assert (RUN_DIR / "solver_log.csv").exists()
    assert (RUN_DIR / "ledger" / "nav_daily.parquet").exists()
    assert (RUN_DIR / "ledger" / "monthly_returns.parquet").exists()
    nav = pd.read_parquet(RUN_DIR / "ledger" / "nav_daily.parquet")
    assert nav["strategy_id"].nunique() == 9
    assert (pd.to_datetime(nav["date"]) <= pd.Timestamp("2024-11-29")).all()
    assert len(man["outputs"]) > 100
    for lam in p2.LAMBDA_GRID:
        sdir = RUN_DIR / "strategies" / p2._lambda_strategy_id(lam)
        for name in ("nav_daily", "monthly_returns", "positions", "trades", "orders", "cashflows", "open_equity_marks", "terminal_open", "rejects"):
            assert (sdir / "ledger" / f"{name}.parquet").exists()
        assert (sdir / "targets.parquet").exists() and (sdir / "solver_log.csv").exists()
        assert (sdir / "consistency_checks.json").exists() and (sdir / "timing.json").exists() and (sdir / "worker.log").exists()


@pytest.mark.skipif(not ARTIFACTS_READY, reason="P2.4 v2.1 artefacts not generated")
def test_ledger_and_targets_files_are_consistent():
    targets = pd.read_parquet(RUN_DIR / "targets" / "targets_all_lambda.parquet")
    generated = pd.read_parquet(RUN_DIR / "targets" / "targets_generated_engine.parquet")
    assert set(generated["strategy_id"]) == {p2._lambda_strategy_id(v) for v in p2.LAMBDA_GRID}
    assert (generated["target_weight"] > 0).all()
    for sid, grp in generated.groupby("strategy_id"):
        lam = p2.strategy_meta(sid)["lambda"]
        sums = grp.groupby("signal_date")["target_weight"].sum()
        assert np.allclose(sums.to_numpy(float), 1.0, atol=1e-7)
        assert len(sums) == 58
        src = targets.loc[targets["lambda"] == lam, ["signal_date", "symbol"]]
        merged = grp[["signal_date", "symbol"]].merge(src, on=["signal_date", "symbol"], how="left", indicator=True)
        assert (merged["_merge"] == "both").all()
    mr = pd.read_parquet(RUN_DIR / "ledger" / "monthly_returns.parquet")
    assert mr.groupby("strategy_id").size().eq(58).all()
    assert mr["return"].notna().all() and (mr["fees"] >= 0).all() and (mr["turnover"] >= 0).all()
    assert (mr["end_equity"] > 0).all()
    term = pd.read_parquet(RUN_DIR / "ledger" / "terminal_open.parquet")
    for sid, grp in mr.groupby("strategy_id"):
        grp = grp.sort_values("signal_date")
        comp = float(np.prod(1.0 + grp["return"].to_numpy(float)))
        end_eq = float(term.loc[term["strategy_id"] == sid, "equity"].iloc[0])
        assert end_eq / p2.INITIAL_CASH == pytest.approx(comp, rel=1e-9, abs=1e-9)
        assert float(grp["end_equity"].iloc[-1]) == pytest.approx(end_eq, rel=1e-9)
    # per-strategy ledger frames agree with the combined ledger for one lambda
    sid = "E2_turn_lam4"
    combined_nav = pd.read_parquet(RUN_DIR / "ledger" / "nav_daily.parquet")
    combined_nav = combined_nav.loc[combined_nav["strategy_id"] == sid].sort_values("date").reset_index(drop=True)
    per_nav = pd.read_parquet(RUN_DIR / "strategies" / sid / "ledger" / "nav_daily.parquet").sort_values("date").reset_index(drop=True)
    assert len(combined_nav) == len(per_nav)
    np.testing.assert_allclose(combined_nav["equity"].to_numpy(float), per_nav["equity"].to_numpy(float), atol=1e-9)
    per_mr = pd.read_parquet(RUN_DIR / "strategies" / sid / "ledger" / "monthly_returns.parquet")
    comb_mr = pd.read_parquet(RUN_DIR / "ledger" / "monthly_returns.parquet")
    comb_mr = comb_mr.loc[comb_mr["strategy_id"] == sid].sort_values("signal_date").reset_index(drop=True)
    np.testing.assert_allclose(comb_mr["return"].to_numpy(float), per_mr.sort_values("signal_date")["return"].to_numpy(float), atol=1e-12)


@pytest.mark.skipif(not BENCH_READY, reason="P2.4 v2.1 benchmark artefacts not generated")
def test_benchmark_artifacts_contract():
    summary = pd.read_csv(TABLES_DIR / "p2_turnover_benchmark_summary.csv")
    runs = pd.read_csv(TABLES_DIR / "p2_turnover_benchmark_runs.csv")
    eq = pd.read_csv(TABLES_DIR / "p2_turnover_benchmark_equivalence.csv")
    payload = json.loads((BENCH_DIR / "p2_turnover_benchmark.json").read_text(encoding="utf-8"))
    assert {1, 2, 4}.issubset(set(summary["worker_count"].astype(int)))
    assert (summary["warm_n"] >= 3).all()
    assert (runs.loc[runs["phase"] == "cold"].groupby("worker_count").size() >= 1).all()
    assert (runs.loc[runs["phase"] == "warm"].groupby("worker_count").size() >= 3).all()
    assert summary["warm_wall_s_median"].notna().all()
    assert payload["synthetic_only"] is True
    assert "No GPU benchmark was run" in payload["benchmark_note"]
    assert isinstance(payload["invariance_probe_included"], bool)
    if len(eq):
        assert eq["passed"].astype(bool).all()
        assert float(pd.to_numeric(eq["max_abs_diff"], errors="coerce").max()) <= 1e-12
    for name in ("p2_turnover_benchmark.json", "p2_turnover_benchmark_runs.csv", "p2_turnover_benchmark_phases.csv", "p2_turnover_benchmark_equivalence.csv", "p2_turnover_benchmark_summary.csv"):
        assert (BENCH_DIR / name).exists()
    assert (TABLES_DIR / "p2_turnover_benchmark_summary.csv").exists()
    assert (TABLES_DIR / "p2_turnover_benchmark_equivalence.csv").exists()
    # child code fingerprints recorded; worker processes are fresh spawn children
    assert set(payload["code_fingerprints"].keys()) >= {str(k) for k in summary["worker_count"].astype(int)}
    for k, fp in payload["code_fingerprints"].items():
        assert fp["start"] == fp["end"]


@pytest.mark.skipif(not GPU_PROBE_READY, reason="P2.4 GPU probe evidence not generated")
def test_gpu_probe_evidence_and_no_fake_gpu_speedup():
    probe = json.loads((PERF_DIR / "p2_turnover_gpu_probe.json").read_text(encoding="utf-8"))
    assert probe["selection_conclusion"]["gpu_used_for_p2_turnover"] is False
    assert probe["selection_conclusion"]["gpu_benchmark_run"] is False
    assert "no GPU speedup" in probe["selection_conclusion"]["reason"] or "no speedup" in probe["selection_conclusion"]["reason"]
    assert probe["lightgbm_probes"]["gpu"]["ok"] is False
    assert probe["lightgbm_probes"]["cuda"]["ok"] is False
    assert "not enabled" in probe["lightgbm_probes"]["gpu"]["error"]
    assert "not enabled" in probe["lightgbm_probes"]["cuda"]["error"]
    assert "NVIDIA GeForce RTX 4060" in probe["nvidia_smi_query"]["stdout"]
    assert probe["lightgbm_cpu_probe"]["ok"] is True
    assert (PERF_DIR / "nvidia_smi.txt").exists()
    assert (PERF_DIR / "p2_turnover_gpu_probe.txt").exists()

