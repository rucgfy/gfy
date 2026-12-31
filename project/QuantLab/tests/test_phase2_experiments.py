from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.config import load_config
from quantlab.data.calendar import build_schedule
from quantlab.data.fixture import _build_tables
from quantlab.data.validate import validate_tables
from quantlab.experiments.phase2 import evaluate_market
from quantlab.experiments.phase2_analysis import analyze_calibration, endpoint_series
from quantlab.experiments.phase2_dgp import build_market
from quantlab.experiments.phase2_minvar_analysis import analyze_minvar
from quantlab.research.diagnostics import evaluate_signals, spearman_rank_ic
from quantlab.research.factors import score_cross_section
from quantlab.research.features import make_daily_features
from quantlab.research.labels import build_labels

ROOT = Path(__file__).resolve().parents[1]


def small_config() -> dict:
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    cfg["data_end"] = "2018-12-31"
    cfg["holdout_end"] = "2018-12-31"
    return cfg


def _z(x: pd.Series) -> pd.Series:
    sd = x.std(ddof=1)
    return (x - x.mean()) / sd if sd and np.isfinite(sd) else x * 0.0


def _signal_ic(tables, cfg) -> dict[str, float]:
    bars = tables["bars"]
    cal = tables["calendar"]
    sched = build_schedule(cal, "2015-01-01", "2018-12-31", data_end="2018-12-31")
    features = make_daily_features(bars, cal, factors=cfg["factors"])
    fs = features.loc[features["date"].isin(set(sched["signal_date"]))].copy()
    score_frames = []
    for sd in sched["signal_date"].tolist():
        sc, _, _ = score_cross_section(fs, tables["members"], sd, cfg)
        score_frames.append(sc)
    scores = pd.concat(score_frames, ignore_index=True)
    labels = build_labels(sched, bars, tables["events"])
    d = scores.merge(labels.loc[labels["label_status"] == "ok", ["signal_date", "symbol", "forward_return"]], on=["signal_date", "symbol"], how="inner")
    d["interaction"] = np.nan
    for sd, g in d.groupby("signal_date"):
        mom = g[["MOM20_pct", "MOM60_pct", "MOM120_pct"]].mean(axis=1)
        lowvol = g[["VOL20_pct", "VOL60_pct"]].mean(axis=1)
        prod = _z(mom) * _z(lowvol)
        d.loc[g.index, "interaction"] = _z(prod).to_numpy()
    ic_b, ic_int = [], []
    for sd, g in d.groupby("signal_date"):
        if len(g) >= 10:
            ic_b.append(spearman_rank_ic(g["score"], g["forward_return"]))
            ic_int.append(spearman_rank_ic(g["interaction"], g["forward_return"]))
    return {"b_ic": float(np.nanmean(ic_b)), "interaction_ic": float(np.nanmean(ic_int))}


def test_signal_dgp_is_deterministic_and_has_no_lookahead():
    cfg = small_config()
    a, _ = build_market(cfg, 501, "linear", strength=0.02, validate=True)
    b, _ = build_market(cfg, 501, "linear", strength=0.02, validate=True)
    pd.testing.assert_frame_equal(a["bars"], b["bars"])
    base, _ = build_market(cfg, 501, "null", validate=True)
    first_sig = pd.Timestamp("2015-01-30")
    a0 = a["bars"].loc[a["bars"]["date"] <= first_sig].sort_values(["date", "symbol"]).reset_index(drop=True)
    b0 = base["bars"].loc[base["bars"]["date"] <= first_sig].sort_values(["date", "symbol"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(a0, b0)
    after = a["bars"].loc[a["bars"]["date"] > pd.Timestamp("2015-02-02"), "close"].to_numpy()
    base_after = base["bars"].loc[base["bars"]["date"] > pd.Timestamp("2015-02-02"), "close"].to_numpy()
    assert not np.allclose(after, base_after)


def test_dgp_scenarios_validate_and_linear_nonlinear_signals_show_up():
    cfg = small_config()
    null_t, _ = build_market(cfg, 501, "null", validate=True)
    lin_t, _ = build_market(cfg, 501, "linear", strength=0.015, validate=True)
    nl_t, _ = build_market(cfg, 501, "nonlinear", strength=0.02, validate=True)
    vol_t, _ = build_market(cfg, 501, "vol_regime", validate=True)
    for t in (null_t, lin_t, nl_t, vol_t):
        q = validate_tables(t)
        assert q["ok"], q["errors"][:3]
    ic_null = _signal_ic(null_t, cfg)
    ic_lin = _signal_ic(lin_t, cfg)
    ic_nl = _signal_ic(nl_t, cfg)
    assert ic_lin["b_ic"] > ic_null["b_ic"] + 0.03
    assert ic_nl["interaction_ic"] > 0.05
    assert ic_nl["b_ic"] < ic_lin["b_ic"]


def test_vol_regime_has_persistent_volatility():
    cfg = small_config()
    def metrics(tables):
        c = tables["bars"].pivot(index="date", columns="symbol", values="close").sort_index()
        r = c.pct_change().dropna()
        sq_acf = float((r ** 2).apply(lambda s: s.autocorr(lag=1)).mean())
        lv = np.log(r.mean(axis=1).rolling(20).std().dropna().clip(lower=1e-12))
        return sq_acf, float(lv.std())
    base, _ = build_market(cfg, 501, "null", validate=True)
    vol, _ = build_market(cfg, 501, "vol_regime", validate=True)
    base_acf, base_sd = metrics(base)
    vol_acf, vol_sd = metrics(vol)
    assert base_acf < 0.05
    assert vol_acf > 0.10
    assert vol_sd > base_sd * 1.5


def _synthetic_record(scenario: str, seed: int, n: int = 8) -> dict:
    dates = pd.date_range("2020-01-31", periods=n, freq="ME").strftime("%Y-%m-%d")
    ic_rows = []
    ret_rows = []
    for i, d in enumerate(dates):
        base = 0.01 * (i + 1) / n
        ic_rows.extend([
            {"signal_date": d, "model_id": "equal_score", "rank_ic": base, "n": 60},
            {"signal_date": d, "model_id": "ridge", "rank_ic": base + 0.02, "n": 60},
            {"signal_date": d, "model_id": "lightgbm", "rank_ic": base + 0.04, "n": 60},
        ])
        ret_rows.extend([
            {"signal_date": d, "strategy_id": "A_equal_weight", "return": base, "turnover": 0.1, "fees": 1.0},
            {"signal_date": d, "strategy_id": "B_equal_score", "return": base + 0.01, "turnover": 0.2, "fees": 2.0},
            {"signal_date": d, "strategy_id": "C_ridge", "return": base + 0.02, "turnover": 0.3, "fees": 3.0},
            {"signal_date": d, "strategy_id": "D_lightgbm", "return": base + 0.03, "turnover": 0.4, "fees": 4.0},
        ])
    return {
        "meta": {"scenario": scenario, "seed": seed, "status": "ok", "n_months": n, "took_s": 0.1, "finished_utc": "2026-01-01T00:00:00+00:00"},
        "monthly_ic": ic_rows,
        "monthly_returns": ret_rows,
        "monthly_vol": [],
        "summary": [],
        "weight_audit": [],
    }


def test_endpoint_series_and_calibration_analysis(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for scenario in ("null", "linear"):
        for seed in (1, 2, 3):
            rec = _synthetic_record(scenario, seed)
            (raw / f"{scenario}_{seed}.json").write_text(json.dumps(rec), encoding="utf-8")
    s = analyze_calibration(tmp_path, n_boot=200, block_lengths=(1, 3), primary_block=3)
    assert s["scenario_seed_counts"] == {"null": 3, "linear": 3}
    assert "ic_D_minus_C" in s["calibration_verdict"]["endpoints"]
    assert (tmp_path / "rejection_rates.csv").exists()
    rec = _synthetic_record("null", 1)
    eps = endpoint_series(rec)
    assert eps["ic_D_minus_C"].mean() == pytest.approx(0.02)
    assert eps["ret_D_minus_C"].mean() == pytest.approx(0.01)


def test_minvar_analysis_detects_lower_vol(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for seed in (1, 2):
        monthly_vol = []
        monthly_returns = []
        for i in range(6):
            d = str((pd.Timestamp("2020-01-31") + pd.offsets.MonthEnd(i)).date())
            for sid, v in [("A_equal_weight", 0.20), ("D_lightgbm", 0.18), ("E1_inverse_vol", 0.17), ("E2_min_variance", 0.14)]:
                monthly_vol.append({"strategy_id": sid, "signal_date": d, "realized_vol_ann": v + 0.001 * (i + seed), "n_days": 20})
                monthly_returns.append({"strategy_id": sid, "signal_date": d, "return": 0.01})
        rec = {
            "meta": {"scenario": "vol_regime", "seed": seed, "status": "ok", "n_months": 6, "took_s": 0.1},
            "monthly_ic": [], "monthly_returns": monthly_returns, "monthly_vol": monthly_vol,
            "summary": [{"strategy_id": s, "annualized_return": 0.1, "sharpe_ratio": 0.5, "max_drawdown": 0.1, "mean_turnover_one_way": 0.2, "total_fees": 10.0, "avg_cash_weight": 0.01} for s in ("A_equal_weight", "D_lightgbm", "E1_inverse_vol", "E2_min_variance")],
            "weight_audit": [{"mode": "min_variance", "feasible": True, "fallback": False, "used_mode": "min_variance", "n_names": 30, "weight_sum": 1.0}],
        }
        (raw / f"vol_regime_{seed}.json").write_text(json.dumps(rec), encoding="utf-8")
    s = analyze_minvar(tmp_path, n_boot=200, block_len=3)
    pairs = {p["pair"]: p for p in s["primary_vol_pairs"]}
    assert pairs["E2_minus_D"]["mean_diff_ann_vol"] == pytest.approx(-0.04)
    assert pairs["E2_minus_D"]["negative_count"] == 2
    assert s["weight_audit"]["feasible_count"] == 2
