r"""Tests for the P2.1 price-precision / E1-E2 fallback audit (synthetic only).

Runnable with:
    .\.venv\Scripts\python.exe -m pytest tests/test_p2_price_precision.py -q

The hand-calculable cases cover (a) 2dp price rounding / floor behaviour,
(b) zero-volatility window detection (60 zero returns need 61 constant closes;
62 constant closes give both a 60-return and a 61-return window), (c) E1
inverse-vol fallback to equal weight when one selected name has 60 zero
returns, and (d) the 0.05 limit-down rounding artefact that blocks sell orders.
Data-backed tests rebuild the synthetic seed-2009 vol_regime market in memory;
they never modify original runs/phase2_minvar records.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.config import load_config
from quantlab.data.fixture import _build_tables
from quantlab.experiments.phase2_dgp import build_market
from quantlab.portfolio.weights import make_weights

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "p2_price_precision_audit.py"
RAW_2009 = ROOT / "runs" / "phase2_minvar" / "raw" / "vol_regime_2009.json"
OUT_DIR = ROOT / "runs" / "synthetic_v2" / "p2_price_precision"


def _load_module():
    spec = importlib.util.spec_from_file_location("p2_price_precision_audit", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


mod = _load_module()


# ---------------------------------------------------------------------------
# Hand-calculable tests
# ---------------------------------------------------------------------------

def test_rounding_floor_and_zero_vol_hand_calculation():
    # 0.0449 -> 0.04, 0.0451 -> 0.05, 0.0549 -> 0.05, 0.0551 -> 0.06.
    # Thus any unrounded close in (0.045, 0.055) is printed as 0.05 and can
    # sit at 0.05 for many days even while the underlying price moves.
    open_px = np.array([[0.0449, 0.0451, 0.0549, 0.0551, 0.0040]])
    close_px = open_px.copy()
    o2, c2 = mod.apply_price_precision(open_px, close_px, decimals=2, floor=0.01)
    assert np.allclose(c2, np.array([[0.04, 0.05, 0.05, 0.06, 0.01]]))
    assert np.allclose(o2, c2)
    # Unrounded keeps the potential high-precision prices (still floored at 0.01).
    oh, ch = mod.apply_price_precision(open_px, close_px, decimals=None, floor=0.01)
    assert np.allclose(ch, np.array([[0.0449, 0.0451, 0.0549, 0.0551, 0.01]]))
    assert np.allclose(oh, ch)

    # 61 constant closes -> exactly one 60-return zero window; 62 constant
    # closes -> two 60-return windows and one 61-return (62-close) window.
    c61 = np.full((61, 1), 0.05)
    z60 = mod.zero_return_windows(c61, 60)
    z61 = mod.zero_return_windows(c61, 61)
    assert z60.shape == (1, 1) and bool(z60.all())
    assert z61.shape == (0, 1)
    c62 = np.full((62, 1), 0.05)
    assert int(mod.zero_return_windows(c62, 60).sum()) == 2
    assert int(mod.zero_return_windows(c62, 61).sum()) == 1
    # One 0.06 close at the end breaks the 62-close window and the second
    # 60-return window, but the first 61 closes are still constant.
    c62b = np.vstack([np.full((61, 1), 0.05), np.array([[0.06]])])
    assert int(mod.zero_return_windows(c62b, 60).sum()) == 1
    assert int(mod.zero_return_windows(c62b, 61).sum()) == 0
    # Flat-run detection hand check.
    dates = pd.bdate_range("2024-01-01", periods=62)
    runs = mod.flat_runs(c62, dates, ["X"], min_len=60)
    assert len(runs) == 1 and runs[0]["n_closes"] == 62 and runs[0]["close"] == 0.05


def test_inverse_vol_fallback_hand_calculation():
    # 30 names, 61 daily closes before the signal date. 29 names alternate
    # 10.00 / 10.10 (non-zero vol); SIM0001 is pinned at 0.05, so its 60
    # trailing returns are all zero and inverse_vol must fall back to equal.
    dates = pd.bdate_range("2024-01-01", periods=61)
    symbols = [f"SIM{i:04d}" for i in range(1, 31)]
    prices = []
    for sym in symbols:
        if sym == "SIM0001":
            prices.append(np.full(61, 0.05))
        else:
            prices.append(np.where(np.arange(61) % 2 == 0, 10.0, 10.10))
    # make_weights expects a daily RETURN panel, not price levels.
    history = pd.DataFrame(np.column_stack(prices), index=dates, columns=symbols).pct_change(fill_method=None).iloc[1:]
    signal_date = dates[-1] + pd.offsets.BDay(1)
    scores = pd.DataFrame({"symbol": symbols, "score": np.arange(30, dtype=float)})
    weights, info = make_weights(scores, {}, history, "inverse_vol", {"max_weight": 0.05}, as_of=signal_date)
    assert info["fallback"] is True
    assert info["feasible"] is False
    assert info["fallback_reason"] == "zero_or_undefined_volatility: SIM0001"
    assert info["used_mode"] == "equal"
    assert info["trade"] is True and info["no_trade"] is False
    assert len(weights) == 30
    assert np.allclose(weights["target_weight"].to_numpy(), 1.0 / 30.0)
    assert abs(float(weights["target_weight"].sum()) - 1.0) < 1e-12

    # If the pinned name also moves, the same 30-name request succeeds.
    prices2 = []
    for sym in symbols:
        if sym == "SIM0001":
            prices2.append(np.where(np.arange(61) % 2 == 0, 5.0, 5.1))
        else:
            prices2.append(np.where(np.arange(61) % 2 == 0, 10.0, 10.10))
    history2 = pd.DataFrame(np.column_stack(prices2), index=dates, columns=symbols).pct_change(fill_method=None).iloc[1:]
    weights2, info2 = make_weights(scores, {}, history2, "inverse_vol", {"max_weight": 0.05}, as_of=signal_date)
    assert info2["feasible"] is True
    assert info2["fallback"] is False
    assert info2["used_mode"] == "inverse_vol"
    tw = weights2["target_weight"].to_numpy()
    assert abs(float(tw.sum()) - 1.0) < 1e-9
    assert (tw > 0).all() and (tw <= 0.05 + 1e-9).all()


def test_limit_down_rounding_blocks_sell_at_005_hand_calculation():
    # Original _rebuild_from_prices: limit_down = round(prev_close * 0.90, 2).
    # With prev_close = 0.05: 0.045 rounds up to 0.05, so an open at 0.05 is
    # not strictly above limit_down and can_sell_open becomes False.
    prev_close = 0.05
    limit_up = np.round(np.array([prev_close * 1.10]), 2)[0]
    limit_down = np.round(np.array([prev_close * 0.90]), 2)[0]
    assert limit_up == pytest.approx(0.06)
    assert limit_down == pytest.approx(0.05)
    assert not (0.05 > limit_down)  # sell blocked even though the price did not move
    assert 0.05 < limit_up
    # High-precision rule: prev_close * 0.90 without 2dp rounding keeps the
    # sellable band open at the same price.
    assert 0.05 > (prev_close * 0.90)


# ---------------------------------------------------------------------------
# Seed-2009 synthetic market fixture
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def s2009():
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    dates = pd.bdate_range(str(cfg["warmup_start"]), str(cfg["data_end"]))
    base, meta = _build_tables(dates, 2009, pd.Timestamp(cfg["data_end"]))
    symbols = [str(s) for s in meta["symbols"]]
    paths = mod.vol_regime_price_paths(base, meta, 2009, floor=0.01)
    o2, c2 = mod.apply_price_precision(paths["open"], paths["close"], decimals=2, floor=0.01)
    oh, ch = mod.apply_price_precision(paths["open"], paths["close"], decimals=None, floor=0.01)
    _, c4 = mod.apply_price_precision(paths["open"], paths["close"], decimals=4, floor=0.01)
    _, c6 = mod.apply_price_precision(paths["open"], paths["close"], decimals=6, floor=0.01)
    rep = mod.rebuild_tables_with_prices(base, meta, o2, c2, rule_round=2, mcap_round=2)
    bm, _ = build_market(cfg, 2009, "vol_regime")
    hp = mod.rebuild_tables_with_prices(base, meta, oh, ch, rule_round=None, mcap_round=None)
    close2 = bm["bars"].pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols).to_numpy(float)
    close_h = hp["bars"].pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols).to_numpy(float)
    return {"cfg": cfg, "dates": dates, "symbols": symbols, "meta": meta, "base": base, "paths": paths,
            "close2": close2, "close_h": close_h, "close4": c4, "close6": c6,
            "rep": rep, "bm": bm, "hp": hp}


def test_replication_matches_build_market_exactly(s2009):
    checks = mod.compare_market_tables(s2009["rep"], s2009["bm"])
    assert checks["all_ok"], checks
    # Spot check that the high-precision market keeps the same dates/symbols
    # and a coherent, unrounded rule set.
    assert len(s2009["hp"]["bars"]) == len(s2009["bm"]["bars"])
    assert bool((s2009["hp"]["security_rules"]["limit_down"] > 0).all())


def test_seed2009_sim0049_62_close_plateau_and_zero_vol(s2009):
    symbols, dates = s2009["symbols"], s2009["dates"]
    j = symbols.index("SIM0049")
    pos = list(dates).index(pd.Timestamp("2024-06-28"))
    w62 = s2009["close2"][pos - 61 : pos + 1, j]
    assert len(w62) == 62
    assert np.all(w62 == 0.05)
    w62h = s2009["close_h"][pos - 61 : pos + 1, j]
    assert np.all(np.round(w62h, 2) == 0.05)
    assert len(np.unique(w62h)) == 61
    assert w62h.min() == pytest.approx(0.045051954953471515, abs=1e-12)
    assert w62h.max() == pytest.approx(0.0534724907536138, abs=1e-12)
    assert float(w62h.std(ddof=1)) == pytest.approx(0.0019088277540099659, abs=1e-12)
    rets_r = s2009["close2"][pos - 60 : pos, j] / s2009["close2"][pos - 61 : pos - 1, j] - 1.0
    rets_h = s2009["close_h"][pos - 60 : pos, j] / s2009["close_h"][pos - 61 : pos - 1, j] - 1.0
    assert np.all(rets_r == 0.0) and int((rets_r == 0).sum()) == 60
    assert float(np.std(rets_h, ddof=1)) == pytest.approx(0.013709690989955932, abs=1e-12)
    assert int((rets_h == 0).sum()) == 1
    # Zero-vol window counts: 2009 has 86 (60-return) and 84 (61-return) in
    # the original market; high precision (unrounded, 4dp, 6dp) has none.
    assert int(mod.zero_return_windows(s2009["close2"], 60).sum()) == 86
    assert int(mod.zero_return_windows(s2009["close2"], 61).sum()) == 84
    assert int(mod.zero_return_windows(s2009["close_h"], 60).sum()) == 0
    assert int(mod.zero_return_windows(s2009["close_h"], 61).sum()) == 0
    assert int(mod.zero_return_windows(s2009["close4"], 60).sum()) == 0
    assert int(mod.zero_return_windows(s2009["close6"], 60).sum()) == 0


def test_seed2009_at_risk_signals_and_limit_rounding(s2009):
    symbols, dates, base = s2009["symbols"], s2009["dates"], s2009["base"]
    signal_dates = [pd.Timestamp("2024-05-31"), pd.Timestamp("2024-06-28")]
    rows = mod.zero_vol_at_signal_dates(s2009["close2"], dates, symbols, base["members"], signal_dates)
    assert len(rows) == 2
    assert {r["signal_date"] for r in rows} == {"2024-05-31", "2024-06-28"}
    assert all(r["symbol"] == "SIM0049" and r["window_std_60"] == 0.0 and r["const62_including_signal"] for r in rows)
    rows_h = mod.zero_vol_at_signal_dates(s2009["close_h"], dates, symbols, base["members"], signal_dates)
    assert rows_h == []
    # Original limit rules at 0.05 block sells on the entry date; high precision does not.
    bm = s2009["bm"]
    pos = list(dates).index(pd.Timestamp("2024-07-01"))
    rules = bm["security_rules"]
    m = rules["symbol"].to_numpy() == "SIM0049"
    rj = rules.loc[m].reset_index(drop=True)
    assert float(rj.loc[pos, "limit_down"]) == pytest.approx(0.05)
    assert bool(rj.loc[pos, "can_sell_open"]) is False
    assert float(rj.loc[pos, "limit_up"]) == pytest.approx(0.06)
    hp_rules = s2009["hp"]["security_rules"]
    hpr = hp_rules.loc[hp_rules["symbol"].to_numpy() == "SIM0049"].reset_index(drop=True)
    assert bool(hpr.loc[pos, "can_sell_open"]) is True
    # Original 2009 low-price rows: 1524 rows <= 0.10, 607 sell-blocked (39.8%).
    close = s2009["close2"]
    low = close.ravel() <= 0.10 + 1e-12
    assert int(low.sum()) == 1524
    cb = rules["can_buy_open"].to_numpy(bool)
    cs = rules["can_sell_open"].to_numpy(bool)
    assert int((~cs & low).sum()) == 607
    assert int((~cb & low).sum()) == 321


def test_highprec_history_eliminates_e1_fallback_trigger():
    # Use the 30 names SIM0001..SIM0029 plus SIM0049 at 2024-06-28. Under the
    # original 2dp market SIM0049 has 60 zero returns and E1 falls back; under
    # the unrounded HP market its trailing 60-return std is positive, so the
    # same request succeeds directly.
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    dates = pd.bdate_range(str(cfg["warmup_start"]), str(cfg["data_end"]))
    base, meta = _build_tables(dates, 2009, pd.Timestamp(cfg["data_end"]))
    symbols = [str(s) for s in meta["symbols"]]
    paths = mod.vol_regime_price_paths(base, meta, 2009, floor=0.01)
    _, c2 = mod.apply_price_precision(paths["open"], paths["close"], decimals=2, floor=0.01)
    _, ch = mod.apply_price_precision(paths["open"], paths["close"], decimals=None, floor=0.01)
    pos = list(dates).index(pd.Timestamp("2024-06-28"))
    names = [f"SIM{i:04d}" for i in range(1, 30)] + ["SIM0049"]
    idx = [symbols.index(s) for s in names]
    scores = pd.DataFrame({"symbol": names, "score": np.arange(30, dtype=float)})
    for label, arr in (("original", c2), ("hp", ch)):
        hist = pd.DataFrame(arr[:pos, idx], index=dates[:pos], columns=names).pct_change(fill_method=None)
        weights, info = make_weights(scores, {}, hist, "inverse_vol", {"max_weight": 0.05}, as_of=pd.Timestamp("2024-06-28"))
        if label == "original":
            assert info["fallback"] is True
            assert "SIM0049" in str(info["fallback_reason"])
            assert info["used_mode"] == "equal"
        else:
            assert info["fallback"] is False
            assert info["feasible"] is True
            assert info["used_mode"] == "inverse_vol"
            tw = weights.set_index("symbol")["target_weight"]
            assert tw["SIM0049"] > 0.0 and tw["SIM0049"] <= 0.05 + 1e-9
            assert abs(float(tw.sum()) - 1.0) < 1e-9


# ---------------------------------------------------------------------------
# Original raw-record checks
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    not (RAW_2009.exists() and (ROOT / "runs" / "phase2_minvar" / "weight_audit.csv").exists()),
    reason="v1 phase2_minvar raw records are not available",
)
def test_raw_2009_e1_fallback_and_50seed_audit():
    data = json.loads(RAW_2009.read_text(encoding="utf-8"))
    rows = [r for r in data["weight_audit"] if str(r["signal_date"]).startswith("2024-06-28")]
    e1 = [r for r in rows if r["mode"] == "inverse_vol"]
    e2 = [r for r in rows if r["mode"] == "min_variance"]
    assert len(e1) == 1 and len(e2) == 1
    assert e1[0]["fallback"] is True and e1[0]["feasible"] is False
    assert e1[0]["fallback_reason"] == "zero_or_undefined_volatility: SIM0049"
    assert e1[0]["used_mode"] == "equal"
    assert e1[0]["no_trade"] is False and e1[0]["n_names"] == 30
    assert float(e1[0]["weight_sum"]) == pytest.approx(1.0)
    assert e2[0]["fallback"] is False and e2[0]["feasible"] is True
    assert e2[0]["used_mode"] == "min_variance"

    # Across all 50 raw records: E1 has exactly one fallback (seed 2009);
    # E2 has none. The consolidated runs/phase2_minvar/weight_audit.csv only
    # contains the 2,900 E2 rows, so the raw JSON is the authoritative source.
    e1_fallbacks, e2_fallbacks = [], []
    for seed in range(2001, 2051):
        d = json.loads((ROOT / "runs" / "phase2_minvar" / "raw" / f"vol_regime_{seed}.json").read_text(encoding="utf-8"))
        for r in d["weight_audit"]:
            if r.get("fallback"):
                (e1_fallbacks if r["mode"] == "inverse_vol" else e2_fallbacks).append((seed, str(r["signal_date"])[:10], r["fallback_reason"]))
    assert e1_fallbacks == [(2009, "2024-06-28", "zero_or_undefined_volatility: SIM0049")]
    assert e2_fallbacks == []
    wt = pd.read_csv(ROOT / "runs" / "phase2_minvar" / "weight_audit.csv")
    assert len(wt) == 2900 and wt["seed"].nunique() == 50


@pytest.mark.skipif(not (OUT_DIR / "seed_market_stats_50seeds.csv").exists(), reason="run scripts/p2_price_precision_audit.py first")
def test_generated_evidence_matches_recomputation():
    s = pd.read_csv(OUT_DIR / "seed_market_stats_50seeds.csv")
    assert len(s) == 50 and bool(s["replication_exact"].all())
    assert int(s["orig_zero60_windows"].sum()) == 91
    assert int(s["orig_zero61_windows"].sum()) == 88
    assert int(s["hp_zero60_windows"].sum()) == 0
    assert int(s["hp4_zero60_windows"].sum()) == 0
    assert int(s["hp6_zero60_windows"].sum()) == 0
    assert int(s["orig_close_le_0.10_n"].sum()) == 2776
    assert int(s["orig_close_eq_0.05_n"].sum()) == 562
    assert int(s["orig_limit_low_sell_blocked"].sum()) == 1263
    assert int(s["hp_limit_low_sell_blocked"].sum()) == 1
    rep = json.loads((OUT_DIR / "seed2009_reproduction_check.json").read_text(encoding="utf-8"))
    assert rep["all_replay_equivalent"] is True
    assert rep["weight_audit_fields_equal_excluding_weight_sum"] is True
    assert rep["weight_audit_weight_sum_max_abs_diff"] < 1e-9
    assert rep["monthly_exact_equal"] is True and rep["summary_exact_equal"] is True
    dec = json.loads((OUT_DIR / "seed2009_decomposition.json").read_text(encoding="utf-8"))
    assert dec["SIM0049_event_target_weights"]["orig_E1"]["in_selected"] is True
    assert dec["SIM0049_event_target_weights"]["orig_E1"]["target_weight"] == pytest.approx(1.0 / 30.0)
    # Under unrounded prices, SIM0049 is no longer selected by D at 2024-06-28,
    # so HP E1/E2 do not hold it; this is a selection effect, not only a
    # falling-vol effect.  The three-part decomposition must add up.
    assert dec["SIM0049_event_target_weights"]["hp_E1"]["in_selected"] is False
    for m, block in dec["E1_three_part_decomposition"].items():
        assert abs(block["identity_gap"]) < 1e-12, (m, block)
    lr = dec["limit_rule_only_variant"]
    assert lr["selection_sets_equal_original"] == {"D_lightgbm": True, "E1_inverse_vol": True, "E2_min_variance": True}
    assert lr["limit_rejects_by_variant"]["original_2dp"].get("cannot_sell_open", 0) == 33
    assert lr["limit_rejects_by_variant"]["original_2dp"].get("cannot_buy_open", 0) == 3
    # Removing the 2dp rule rounding leaves only 6 genuine cannot_sell_open
    # rejects (at 0.07/0.08, true down moves); the 33 original sell rejects
    # and 3 buy rejects are therefore mostly rule-rounding artefacts.
    assert lr["limit_rejects_by_variant"]["orig_prices_hp_rules"] == {"cannot_sell_open": 6}
    assert lr["limit_rejects_by_variant"]["hp_unrounded"] == {}
    fb = pd.read_csv(OUT_DIR / "highprec_fallback_comparison.csv")
    assert int(fb["hp_e1_fallbacks"].sum()) == 0 and int(fb["hp_e2_fallbacks"].sum()) == 0
