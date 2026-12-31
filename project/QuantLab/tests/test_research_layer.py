"""Acceptance tests for the QuantLab research layer (Module B).

Coverage map (taskbook section 11 and the research-layer brief):

* exact numeric examples (MOM20 = 0.1, REV5 = 1 - 110/112), 120-day warmup,
  row-order invariance, strict suspension/missing handling, no cross-security
  leakage;
* score directions / percentiles / score / tie-break, insufficient universe
  (< min_names) -> empty targets, exclusion waterfall + coverage dict,
  members interval semantics (left-closed, right-open);
* three-stock Spearman = 0.5 (raw helper) and the monthly min-pairs gate,
  quintiles with stable tie-break, constant / insufficient-sample handling,
  model_id grouping, ICIR;
* labels: entry/exit alignment, Asia/Shanghai label_end, missing/suspended
  legs, delisting settlement (including a delayed pay_date and an unresolved
  delisting), future-data isolation;
* point-in-time financial features: annual report availability, correction
  versions, TTM formula, date-only vs intraday available_at;
* a small end-to-end research pipeline test: features -> scores/targets ->
  labels -> diagnostics, with future-row and label perturbation invariance.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quantlab.errors import DataValidationError, InputError
from quantlab.research import (
    EVALUABLE_LABEL_STATUSES,
    FACTOR_NAMES,
    LABEL_DELISTED_SETTLEMENT,
    LABEL_DELISTING_UNRESOLVED,
    LABEL_MISSING_ENTRY,
    LABEL_MISSING_EXIT,
    LABEL_OK,
    build_labels,
    evaluate_signals,
    make_daily_features,
    make_fundamentals,
    pearson_ic,
    score_cross_section,
    spearman_rank_ic,
    summarize_ic,
)

ALL_FACTORS = list(FACTOR_NAMES)
SIGNS = [1, 1, 1, 1, -1, -1, -1, -1]
SH = "Asia/Shanghai"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _calendar(n: int = 130, start: str = "2023-01-02") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n)


def _config(**overrides) -> dict:
    cfg = {
        "factors": list(ALL_FACTORS),
        "signs": list(SIGNS),
        "top_k": 30,
        "min_names": 30,
        "model_id": "equal_score",
    }
    cfg.update(overrides)
    return cfg


def _single_bar_frame(
    prices,
    dates,
    *,
    symbol: str = "000001.SZ",
    turnover=0.05,
    status="normal",
    is_st=False,
    adj_open=None,
) -> pd.DataFrame:
    n = len(dates)
    prices = np.asarray(prices, dtype="float64")
    if np.isscalar(turnover):
        turnover = np.full(n, float(turnover))
    if isinstance(status, str):
        status = [status] * n
    if isinstance(is_st, (bool, np.bool_)):
        is_st = [bool(is_st)] * n
    df = pd.DataFrame(
        {
            "date": list(dates),
            "symbol": symbol,
            "adj_close": prices,
            "turnover": np.asarray(turnover, dtype="float64"),
            "status": list(status),
            "is_st": list(is_st),
        }
    )
    if adj_open is not None:
        df["adj_open"] = np.asarray(adj_open, dtype="float64")
    return df


def _manual_features(symbols, signal="2024-01-31", seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = {"symbol": list(symbols), "date": pd.Timestamp(signal)}
    for name in ALL_FACTORS:
        rows[name] = rng.normal(size=len(symbols))
    df = pd.DataFrame(rows)
    df["status"] = "normal"
    df["is_st"] = False
    return df


def _random_panel(n_symbols: int = 40, n_days: int = 150, seed: int = 7):
    rng = np.random.default_rng(seed)
    dates = _calendar(n_days)
    frames = []
    for i in range(n_symbols):
        symbol = f"{i:06d}.SZ"
        returns = rng.normal(0.0005, 0.01, n_days)
        price = 10.0 * np.exp(np.cumsum(returns))
        adj_open = price * (1.0 + rng.normal(0.0, 0.003, n_days))
        frames.append(
            pd.DataFrame(
                {
                    "date": dates,
                    "symbol": symbol,
                    "adj_open": adj_open,
                    "adj_close": price,
                    "turnover": rng.uniform(0.01, 0.06, n_days),
                    "status": "normal",
                    "is_st": False,
                }
            )
        )
    return pd.concat(frames, ignore_index=True), dates


def _schedule_one(signal="2024-01-31", entry="2024-02-01", exit_="2024-03-01"):
    return pd.DataFrame(
        {
            "signal_date": pd.to_datetime([signal]),
            "entry_date": pd.to_datetime([entry]),
            "next_signal_date": pd.to_datetime(["2024-02-29"]),
            "next_entry_date": pd.to_datetime([exit_]),
        }
    )


# ===========================================================================
# 1. Price / volume features
# ===========================================================================
def test_mom20_and_rev5_exact_numeric_example():
    dates = _calendar(130)
    prices = np.full(130, 100.0)
    prices[115] = 112.0
    prices[120] = 110.0
    bars = _single_bar_frame(prices, dates)

    features = make_daily_features(bars, pd.DataFrame({"date": dates}))

    assert list(features.columns) == ["symbol", "date", *ALL_FACTORS, "status", "is_st"]
    assert len(features) == 130
    row = features.loc[features["date"] == dates[120]].iloc[0]
    assert row["symbol"] == "000001.SZ"
    # P_t = 110, P_{t-20} = 100 -> 0.1 ; P_{t-5} = 112 -> 1 - 110/112
    assert row["MOM20"] == pytest.approx(0.1, abs=1e-12)
    assert row["REV5"] == pytest.approx(0.017857142857, rel=1e-9)
    assert row["REV5"] == pytest.approx(1.0 - 110.0 / 112.0, abs=1e-12)
    # windows t-60 and t-120 also start from 100 in this fixture
    assert row["MOM60"] == pytest.approx(0.1, abs=1e-12)
    assert row["MOM120"] == pytest.approx(0.1, abs=1e-12)
    assert row["TURN20"] == pytest.approx(0.05, abs=1e-15)
    assert row["TURN60"] == pytest.approx(0.05, abs=1e-15)
    assert np.isfinite(row["VOL20"]) and row["VOL20"] > 0
    assert bool(row["is_st"]) is False
    assert row["status"] == "normal"


def test_mom120_requires_121_valid_prices():
    dates = _calendar(121)
    prices = 100.0 + np.arange(121, dtype="float64") * 0.1
    bars = _single_bar_frame(prices, dates)

    features = make_daily_features(bars, pd.DataFrame({"date": dates}))
    assert features["MOM120"].iloc[:120].isna().all()
    assert features["MOM120"].iloc[120] == pytest.approx(prices[120] / prices[0] - 1.0)

    # First valid index by strict window length.
    assert features["MOM20"].first_valid_index() == 20  # 21 prices
    assert features["MOM60"].first_valid_index() == 60  # 61 prices
    assert features["MOM120"].first_valid_index() == 120  # 121 prices
    assert features["REV5"].first_valid_index() == 5  # 6 prices
    assert features["VOL20"].first_valid_index() == 20  # 20 returns = 21 prices
    assert features["TURN20"].first_valid_index() == 19  # 20 turnover values

    # Only 120 price points: MOM120 must not exist at all.
    short = make_daily_features(bars.iloc[:120], pd.DataFrame({"date": dates[:120]}))
    assert len(short) == 120
    assert short["MOM120"].isna().all()
    assert short["MOM60"].notna().any()


def test_feature_row_order_invariance():
    bars, dates = _random_panel(n_symbols=3, n_days=130, seed=11)
    calendar = pd.DataFrame({"date": dates})
    base = make_daily_features(bars, calendar)

    rng = np.random.default_rng(5)
    shuffled = bars.iloc[rng.permutation(len(bars))].reset_index(drop=True)
    shuffled_dates = dates[rng.permutation(len(dates))]
    shuffled_calendar = pd.DataFrame({"date": shuffled_dates})
    again = make_daily_features(shuffled, shuffled_calendar)

    pd.testing.assert_frame_equal(base, again, check_exact=True)
    expected_order = base.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)
    pd.testing.assert_frame_equal(base, expected_order, check_exact=True)


def test_suspended_and_missing_bars_break_strict_windows():
    dates = _calendar(150)
    prices = np.full(150, 100.0)
    prices[115] = 112.0
    prices[120] = 110.0
    bars = _single_bar_frame(prices, dates)
    calendar = pd.DataFrame({"date": dates})
    baseline = make_daily_features(bars, calendar)

    # Suspend the day at index 118 and give it bogus "last" prices/turnover.
    suspended = bars.copy()
    suspended.loc[118, ["adj_close", "turnover", "status"]] = [999.0, 0.99, "suspended"]
    f_susp = make_daily_features(suspended, calendar)

    at_signal = f_susp.loc[f_susp["date"] == dates[120]].iloc[0]
    for name in ("MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"):
        assert pd.isna(at_signal[name]), name
    # The bogus suspended price must never be used anywhere.
    assert f_susp.loc[f_susp["date"] == dates[138], "MOM20"].iloc[0] != f_susp.loc[
        f_susp["date"] == dates[120], "MOM20"
    ].iloc[0]
    assert pd.isna(f_susp.loc[f_susp["date"] == dates[138], "MOM20"].iloc[0])
    # At t=139 the MOM20 window [119..139] no longer contains the suspended day.
    assert np.isfinite(f_susp.loc[f_susp["date"] == dates[139], "MOM20"].iloc[0])
    # Recovery after the full window, with turnover uncontaminated by 0.99.
    at_recovered = f_susp.loc[f_susp["date"] == dates[140]].iloc[0]
    # t=140 window [120..140]: P_140 = 100, P_120 = 110.
    assert at_recovered["MOM20"] == pytest.approx(100.0 / 110.0 - 1.0, abs=1e-12)
    assert at_recovered["TURN20"] == pytest.approx(0.05, abs=1e-15)

    # Dropping the row entirely (missing bar) must behave like a suspension.
    missing = bars.drop(index=118).reset_index(drop=True)
    f_missing = make_daily_features(missing, calendar)
    at_signal_missing = f_missing.loc[f_missing["date"] == dates[120]].iloc[0]
    for name in ("MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"):
        assert pd.isna(at_signal_missing[name]), name
    assert np.isfinite(f_missing.loc[f_missing["date"] == dates[139], "MOM20"].iloc[0])
    # Full-calendar panel keeps the missing day with missing status.
    missing_row = f_missing.loc[f_missing["date"] == dates[118]].iloc[0]
    assert pd.isna(missing_row["status"])
    assert pd.isna(missing_row["MOM20"])
    # No forward-fill: the 20-day windows have recovered and match the clean
    # baseline, while 60-day windows still include the missing day.
    recovered_missing = f_missing.loc[f_missing["date"] == dates[140]].iloc[0]
    recovered_base = baseline.loc[baseline["date"] == dates[140]].iloc[0]
    for name in ("MOM20", "REV5", "VOL20", "TURN20"):
        assert recovered_missing[name] == pytest.approx(recovered_base[name], abs=1e-15)
    for name in ("MOM60", "VOL60", "TURN60"):
        assert pd.isna(recovered_missing[name])


def test_features_are_per_security_without_cross_leakage():
    dates = _calendar(130)
    calendar = pd.DataFrame({"date": dates})
    a_prices = 100.0 + np.arange(130) * 0.5
    b_prices = 50.0 + np.arange(130) * 0.2
    bars_a = _single_bar_frame(a_prices, dates, symbol="000001.SZ")
    bars_b = _single_bar_frame(b_prices, dates, symbol="000002.SZ")
    # A third security only has its first 50 bars.  It must not inherit history
    # from the longer securities and must not be forward-filled.
    short_dates = dates[:50]
    bars_c = _single_bar_frame(
        80.0 + np.arange(50) * 0.1, short_dates, symbol="000003.SZ"
    )
    bars = pd.concat([bars_a, bars_b, bars_c], ignore_index=True)

    features = make_daily_features(bars, calendar)

    alone_a = make_daily_features(bars_a, calendar)
    alone_b = make_daily_features(bars_b, calendar)
    pd.testing.assert_frame_equal(
        features.loc[features["symbol"] == "000001.SZ"].reset_index(drop=True),
        alone_a,
        check_exact=True,
    )
    pd.testing.assert_frame_equal(
        features.loc[features["symbol"] == "000002.SZ"].reset_index(drop=True),
        alone_b,
        check_exact=True,
    )

    c = features.loc[features["symbol"] == "000003.SZ"].reset_index(drop=True)
    assert len(c) == 130  # full calendar panel
    c_last = c.loc[c["date"] == short_dates[-1]].iloc[0]
    assert c_last["MOM20"] == pytest.approx(
        (80.0 + 49 * 0.1) / (80.0 + 29 * 0.1) - 1.0, abs=1e-12
    )
    assert pd.isna(c_last["MOM120"])  # only 50 prices for this security
    later = c.loc[c["date"] == dates[120]].iloc[0]
    assert all(pd.isna(later[name]) for name in ALL_FACTORS)


def test_daily_features_factor_subset_and_preserved_flags():
    dates = _calendar(130)
    prices = 100.0 + np.arange(130) * 0.2
    bars = _single_bar_frame(prices, dates, is_st=True)
    bars.loc[100, "status"] = "suspended"
    features = make_daily_features(bars, dates, factors=["MOM20", "REV5"])

    assert list(features.columns) == ["symbol", "date", "MOM20", "REV5", "status", "is_st"]
    assert features.loc[features["date"] == dates[100], "status"].iloc[0] == "suspended"
    assert bool(features["is_st"].fillna(False).iloc[0]) is True
    assert features["MOM20"].iloc[100:120].isna().all()


def test_features_ignore_future_rows_and_added_future_calendar():
    bars, dates = _random_panel(n_symbols=3, n_days=160, seed=13)
    calendar = pd.DataFrame({"date": dates})
    signal = dates[130]
    base = make_daily_features(bars, calendar)

    # 1) Perturb every value strictly after the signal date.
    perturbed = bars.copy()
    after = perturbed["date"] > signal
    perturbed.loc[after, "adj_close"] = 1e9
    perturbed.loc[after, "turnover"] = 0.99
    perturbed.loc[after, "status"] = "suspended"
    perturbed.loc[after, "is_st"] = True
    f_perturbed = make_daily_features(perturbed, calendar)
    pd.testing.assert_frame_equal(
        base.loc[base["date"] <= signal].reset_index(drop=True),
        f_perturbed.loc[f_perturbed["date"] <= signal].reset_index(drop=True),
        check_exact=True,
    )

    # 2) Append extra future calendar days and bars; earlier rows stay identical.
    extra_dates = pd.bdate_range(dates[-1] + pd.offsets.BDay(1), periods=6)
    extra_frames = []
    for symbol in sorted(bars["symbol"].unique()):
        for d in extra_dates:
            extra_frames.append(
                {
                    "date": d,
                    "symbol": symbol,
                    "adj_close": 1e8,
                    "turnover": 0.9,
                    "status": "normal",
                    "is_st": False,
                }
            )
    extended = pd.concat([bars, pd.DataFrame(extra_frames)], ignore_index=True)
    extended_calendar = pd.DataFrame({"date": list(dates) + list(extra_dates)})
    f_extended = make_daily_features(extended, extended_calendar)
    pd.testing.assert_frame_equal(
        base.loc[base["date"] <= signal].reset_index(drop=True),
        f_extended.loc[f_extended["date"] <= signal].reset_index(drop=True),
        check_exact=True,
    )


def test_feature_input_validation():
    dates = _calendar(130)
    bars = _single_bar_frame(np.full(130, 100.0), dates)
    calendar = pd.DataFrame({"date": dates})

    with pytest.raises(DataValidationError):
        make_daily_features(pd.concat([bars, bars.iloc[[10]]], ignore_index=True), calendar)
    with pytest.raises(InputError):
        make_daily_features(bars, calendar, factors=["MOM20", "NOT_A_FACTOR"])
    with pytest.raises(DataValidationError):
        make_daily_features(bars, pd.DataFrame({"date": dates[:100]}))


# ===========================================================================
# 2. Cross-sectional scores / targets / coverage
# ===========================================================================
def test_score_directions_percentiles_and_targets():
    symbols = [f"{i:06d}.SZ" for i in range(40)]
    signal = "2024-01-31"
    feat = _manual_features(symbols, signal=signal, seed=21)
    cfg = _config()

    scores, targets, coverage = score_cross_section(feat, symbols, signal, cfg)

    expected = pd.DataFrame({"symbol": symbols}).set_index("symbol")
    for name, sign in zip(ALL_FACTORS, SIGNS):
        expected[name] = feat.set_index("symbol").loc[symbols, name]
        expected[f"{name}_pct"] = (expected[name] * sign).rank(
            method="average", pct=True, ascending=True
        )
    pct_cols = [f"{name}_pct" for name in ALL_FACTORS]
    expected["score"] = expected[pct_cols].mean(axis=1)
    expected["_sort"] = expected["score"].round(12)
    expected = expected.reset_index().sort_values(
        ["_sort", "symbol"], ascending=[False, True], kind="mergesort"
    )

    assert list(scores.columns) == [
        "signal_date",
        "symbol",
        *ALL_FACTORS,
        *pct_cols,
        "score",
        "score_rank",
    ]
    assert scores["symbol"].tolist() == expected["symbol"].tolist()
    assert scores["score_rank"].tolist() == list(range(1, 41))
    for name in ALL_FACTORS:
        assert np.allclose(scores[name].to_numpy(), expected[name].to_numpy())
        assert np.allclose(scores[f"{name}_pct"].to_numpy(), expected[f"{name}_pct"].to_numpy())
    assert np.allclose(scores["score"].to_numpy(), expected["score"].to_numpy())
    assert np.allclose(scores["score"], scores[pct_cols].mean(axis=1).to_numpy())
    assert ((scores["score"] >= 0) & (scores["score"] <= 1)).all()
    assert scores["signal_date"].eq(pd.Timestamp(signal)).all()

    # Direction check: high raw VOL20 is *bad*, so its percentile is the lowest.
    bs = scores.set_index("symbol")
    top_vol_symbol = feat.loc[feat["VOL20"].idxmax(), "symbol"]
    bottom_vol_symbol = feat.loc[feat["VOL20"].idxmin(), "symbol"]
    assert bs.loc[top_vol_symbol, "VOL20_pct"] == pytest.approx(1 / 40)
    assert bs.loc[bottom_vol_symbol, "VOL20_pct"] == pytest.approx(1.0)
    top_mom_symbol = feat.loc[feat["MOM20"].idxmax(), "symbol"]
    assert bs.loc[top_mom_symbol, "MOM20_pct"] == pytest.approx(1.0)

    # Targets: top 30 by score desc, symbol asc; equal weights; model id from config.
    assert list(targets.columns) == [
        "signal_date",
        "symbol",
        "rank",
        "score",
        "target_weight",
        "model_id",
    ]
    assert targets["symbol"].tolist() == expected["symbol"].tolist()[:30]
    assert targets["rank"].tolist() == list(range(1, 31))
    assert np.allclose(targets["score"].to_numpy(), expected["score"].to_numpy()[:30])
    assert np.allclose(targets["target_weight"], 1.0 / 30)
    assert targets["target_weight"].sum() == pytest.approx(1.0)
    assert targets["model_id"].eq("equal_score").all()
    assert targets["signal_date"].eq(pd.Timestamp(signal)).all()

    assert coverage["status"] == "ok"
    assert coverage["n_universe"] == 40
    assert coverage["n_eligible"] == 40
    assert coverage["n_targets"] == 30
    assert coverage["n_non_member"] == 0
    assert coverage["all_factor_coverage"] == pytest.approx(1.0)
    assert coverage["min_factor_coverage"] == pytest.approx(1.0)
    for name in ALL_FACTORS:
        assert coverage[f"coverage_{name}"] == pytest.approx(1.0)

    # The configured model_id is used verbatim in targets.
    _, custom_targets, _ = score_cross_section(
        feat, symbols, signal, {**cfg, "model_id": "my_model"}
    )
    assert custom_targets["model_id"].eq("my_model").all()

    # Flipping a sign flips that factor's percentile only.
    flipped = _config(signs=[-1, 1, 1, 1, -1, -1, -1, -1])
    scores_flip, _, _ = score_cross_section(feat, symbols, signal, flipped)
    assert scores_flip.set_index("symbol").loc[top_mom_symbol, "MOM20_pct"] == pytest.approx(
        1 / 40
    )


def test_score_tie_break_by_symbol():
    symbols = [f"{i:06d}.SZ" for i in range(31)]
    feat = _manual_features(symbols, signal="2024-01-31", seed=3)
    feat[ALL_FACTORS] = 0.5  # every percentile is the average rank = 0.5

    scores, targets, coverage = score_cross_section(
        feat, list(reversed(symbols)), "2024-01-31", _config()
    )

    ordered = sorted(symbols)
    assert scores["symbol"].tolist() == ordered
    assert scores["score_rank"].tolist() == list(range(1, 32))
    # Average rank for a 31-way tie is 16, i.e. percentile 16/31 for every factor.
    assert np.allclose(scores["score"], 16.0 / 31.0)
    assert targets["symbol"].tolist() == ordered[:30]
    assert targets["rank"].tolist() == list(range(1, 31))
    assert coverage["n_eligible"] == 31
    assert coverage["n_targets"] == 30
    assert coverage["status"] == "ok"


def test_insufficient_universe_yields_empty_targets():
    symbols = [f"{i:06d}.SZ" for i in range(29)]
    feat = _manual_features(symbols, seed=8)

    scores, targets, coverage = score_cross_section(feat, symbols, "2024-01-31", _config())

    assert len(scores) == 29
    assert scores["score_rank"].tolist() == list(range(1, 30))
    assert targets.empty
    assert list(targets.columns) == [
        "signal_date",
        "symbol",
        "rank",
        "score",
        "target_weight",
        "model_id",
    ]
    assert str(targets["signal_date"].dtype) == "datetime64[ns]"
    assert str(targets["symbol"].dtype) == "object"
    assert str(targets["rank"].dtype) == "int64"
    assert str(targets["score"].dtype) == "float64"
    assert str(targets["target_weight"].dtype) == "float64"
    assert str(targets["model_id"].dtype) == "object"
    assert coverage["status"] == "insufficient_universe"
    assert coverage["n_eligible"] == 29
    assert coverage["n_targets"] == 0
    assert coverage["n_excluded"] == 0

    # Exactly 30 eligible is enough to trade.
    extra = _manual_features(["000029.SZ"], seed=99)
    feat_30 = pd.concat([feat, extra], ignore_index=True)
    symbols_30 = symbols + ["000029.SZ"]
    scores30, targets30, coverage30 = score_cross_section(
        feat_30, symbols_30, "2024-01-31", _config()
    )
    assert len(scores30) == 30
    assert len(targets30) == 30
    assert targets30["target_weight"].sum() == pytest.approx(1.0)
    assert coverage30["status"] == "ok"
    assert coverage30["n_targets"] == 30


def test_exclusion_waterfall_and_coverage_counts():
    symbols = [f"S{i:02d}" for i in range(36)]
    feat = _manual_features(symbols, signal="2024-01-31", seed=31)
    feat["status"] = "normal"
    feat["is_st"] = False

    feat.loc[feat["symbol"] == "S00", "is_st"] = True  # ST, otherwise normal
    feat.loc[feat["symbol"] == "S01", "status"] = "suspended"  # suspended
    feat.loc[feat["symbol"] == "S02", "MOM20"] = np.nan  # missing one factor
    feat = feat.loc[feat["symbol"] != "S03"].reset_index(drop=True)  # no bar at all
    feat.loc[feat["symbol"] == "S04", "status"] = "halted"  # unknown non-normal
    feat.loc[feat["symbol"] == "S05", "status"] = "suspended"
    feat.loc[feat["symbol"] == "S05", "is_st"] = True  # suspended + ST -> not_normal

    # A signal-day row for a security outside the membership must be ignored.
    non_member = _manual_features(["S99"], signal="2024-01-31", seed=77)
    feat = pd.concat([feat, non_member], ignore_index=True)

    scores, targets, coverage = score_cross_section(feat, symbols, "2024-01-31", _config())

    assert coverage["n_universe"] == 36
    assert coverage["n_missing_bar"] == 1
    assert coverage["n_not_normal"] == 3
    assert coverage["n_suspended"] == 2
    assert coverage["n_st"] == 1
    assert coverage["n_missing_factor"] == 1
    assert coverage["n_eligible"] == 30
    assert coverage["n_excluded"] == 6
    assert coverage["n_targets"] == 30
    assert coverage["status"] == "ok"
    assert coverage["n_feature_rows"] == 36
    assert coverage["n_non_member"] == 1
    assert (
        coverage["n_missing_bar"]
        + coverage["n_not_normal"]
        + coverage["n_st"]
        + coverage["n_missing_factor"]
        + coverage["n_eligible"]
        == coverage["n_universe"]
    )
    assert coverage["coverage_MOM20"] == pytest.approx(34 / 36)
    assert coverage["coverage_REV5"] == pytest.approx(35 / 36)
    assert coverage["all_factor_coverage"] == pytest.approx(34 / 36)
    assert coverage["min_factor_coverage"] == pytest.approx(34 / 36)

    assert set(scores["symbol"]) == set(symbols[6:])
    assert "S99" not in set(scores["symbol"])
    for excluded in ("S00", "S01", "S02", "S03", "S04", "S05"):
        assert excluded not in set(scores["symbol"])
    assert targets["symbol"].isin(scores["symbol"]).all()


def test_full_panel_missing_bar_counts_as_missing_bar():
    # make_daily_features keeps a row per calendar day; a missing bar is a row
    # with missing status and NaN factors.  It must count as n_missing_bar, not
    # as an unknown non-normal trading state.
    symbols = [f"S{i:02d}" for i in range(32)]
    feat = _manual_features(symbols, signal="2024-01-31", seed=45)
    feat.loc[feat["symbol"] == "S03", ALL_FACTORS] = np.nan
    feat.loc[feat["symbol"] == "S03", "status"] = np.nan

    scores, targets, coverage = score_cross_section(feat, symbols, "2024-01-31", _config())

    assert coverage["n_universe"] == 32
    assert coverage["n_missing_bar"] == 1
    assert coverage["n_not_normal"] == 0
    assert coverage["n_missing_factor"] == 0
    assert coverage["n_eligible"] == 31
    assert coverage["n_targets"] == 30
    assert coverage["status"] == "ok"
    assert "S03" not in set(scores["symbol"])


def test_members_dataframe_left_closed_right_open():
    symbols = ["A", "B", "C", "D"]
    feat = _manual_features(symbols, signal="2024-01-31", seed=4)
    cfg = _config(top_k=2, min_names=2)
    signal = pd.Timestamp("2024-01-31")
    members = pd.DataFrame(
        {
            "symbol": ["A", "B", "C", "D"],
            "in_date": pd.to_datetime(["2024-01-31", "2024-01-01", "2024-02-01", "2024-01-01"]),
            "out_date": pd.to_datetime(["2024-02-01", "2024-01-31", None, None]),
        }
    )

    scores, targets, coverage = score_cross_section(feat, members, signal, cfg)

    # A: in_date == signal -> included.  B: out_date == signal -> excluded.
    # C: in_date after signal -> excluded.  D: open-ended -> included.
    assert set(scores["symbol"]) == {"A", "D"}
    assert len(scores) == 2
    assert set(targets["symbol"]) == {"A", "D"}
    assert coverage["n_universe"] == 2
    assert coverage["n_eligible"] == 2
    assert coverage["n_targets"] == 2

    by_list = score_cross_section(feat, ["A", "D"], signal, cfg)
    by_series = score_cross_section(feat, pd.Series(["A", "D"]), signal, cfg)
    pd.testing.assert_frame_equal(scores, by_list[0], check_exact=True)
    pd.testing.assert_frame_equal(scores, by_series[0], check_exact=True)


def test_scoring_ignores_non_member_rows_and_other_dates():
    symbols = [f"{i:06d}.SZ" for i in range(35)]
    signal = pd.Timestamp("2024-01-31")
    feat = _manual_features(symbols, signal=signal, seed=17)
    cfg = _config(top_k=30, min_names=30)

    scores, targets, coverage = score_cross_section(feat, symbols, signal, cfg)

    # Add a future date with extreme values and a non-member row at signal date.
    future = _manual_features(symbols, signal="2024-02-29", seed=44)
    future[ALL_FACTORS] = 1e9
    outsider = _manual_features(["OUTSIDE"], signal=signal, seed=55)
    extra = pd.concat([future, outsider], ignore_index=True)
    scores2, targets2, coverage2 = score_cross_section(
        pd.concat([feat, extra], ignore_index=True), symbols, signal, cfg
    )

    pd.testing.assert_frame_equal(scores, scores2, check_exact=True)
    pd.testing.assert_frame_equal(targets, targets2, check_exact=True)
    assert coverage2["n_non_member"] == 1
    assert coverage2["n_universe"] == 35
    assert coverage2["n_eligible"] == 35


def test_scoring_input_validation():
    symbols = [f"{i:06d}.SZ" for i in range(35)]
    feat = _manual_features(symbols, seed=1)
    cfg = _config()

    with pytest.raises(InputError):
        score_cross_section(feat, symbols, "2024-01-31", {"factors": ALL_FACTORS, "signs": SIGNS})
    with pytest.raises(InputError):
        score_cross_section(
            feat, symbols, "2024-01-31", _config(signs=[2, 1, 1, 1, -1, -1, -1, -1])
        )
    with pytest.raises(InputError):
        score_cross_section(feat, symbols, "2024-01-31", _config(top_k=31, min_names=30))

    dup = pd.concat([feat, feat.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataValidationError):
        score_cross_section(dup, symbols, "2024-01-31", cfg)

    overlapping = pd.DataFrame(
        {
            "symbol": ["A", "A"],
            "in_date": pd.to_datetime(["2024-01-01", "2024-01-15"]),
            "out_date": pd.to_datetime([None, None]),
        }
    )
    with pytest.raises(DataValidationError):
        score_cross_section(feat, overlapping, "2024-01-31", cfg)


# ===========================================================================
# 3. Labels
# ===========================================================================
def test_labels_entry_exit_alignment_and_aware_label_end():
    schedule = _schedule_one()
    bars = pd.DataFrame(
        [
            ("2024-01-31", "000001.SZ", 500.0, "normal"),
            ("2024-02-01", "000001.SZ", 10.0, "normal"),
            ("2024-02-15", "000001.SZ", 77.0, "normal"),
            ("2024-03-01", "000001.SZ", 11.0, "normal"),
            ("2024-01-31", "000002.SZ", 800.0, "normal"),
            ("2024-02-01", "000002.SZ", 20.0, "normal"),
            ("2024-02-15", "000002.SZ", 333.0, "normal"),
            ("2024-03-01", "000002.SZ", 18.0, "normal"),
        ],
        columns=["date", "symbol", "adj_open", "status"],
    )
    # Deliberately unsorted and with misleading signal-day prices.
    bars = bars.sample(frac=1.0, random_state=7).reset_index(drop=True)

    labels = build_labels(schedule, bars)

    assert list(labels.columns) == [
        "signal_date",
        "symbol",
        "entry_date",
        "label_end",
        "forward_return",
        "label_status",
        "label_reason",
    ]
    assert labels["symbol"].tolist() == ["000001.SZ", "000002.SZ"]
    a = labels.set_index("symbol").loc["000001.SZ"]
    b = labels.set_index("symbol").loc["000002.SZ"]
    assert a["forward_return"] == pytest.approx(11.0 / 10.0 - 1.0)
    assert b["forward_return"] == pytest.approx(18.0 / 20.0 - 1.0)
    assert a["label_status"] == LABEL_OK and b["label_status"] == LABEL_OK
    assert a["entry_date"] == pd.Timestamp("2024-02-01")
    assert a["signal_date"] == pd.Timestamp("2024-01-31")

    assert str(labels["label_end"].dtype) == "datetime64[ns, Asia/Shanghai]"
    expected_end = pd.Timestamp("2024-03-01 09:30", tz=SH)
    assert (labels["label_end"] == expected_end).all()
    assert labels["label_end"].dt.tz is not None
    assert str(labels["label_end"].dt.tz) == SH
    assert (labels["label_end"] > pd.Timestamp("2024-02-29 15:00", tz=SH)).all()

    # Not mature at 2024-02-29 00:00 (the point-in-time purge boundary).
    assert not (labels["label_end"] < pd.Timestamp("2024-02-29 00:00", tz=SH)).any()
    assert (labels["label_end"] < pd.Timestamp("2024-03-02 00:00", tz=SH)).all()

    # An `exit_date` column is accepted as a fallback for `next_entry_date`.
    alt = schedule.drop(columns=["next_entry_date"]).assign(
        exit_date=pd.to_datetime(["2024-03-01"])
    )
    alt_labels = build_labels(alt, bars)
    pd.testing.assert_frame_equal(labels, alt_labels, check_exact=True)


def test_labels_missing_and_suspended_legs_are_never_zero():
    schedule = _schedule_one()
    rows = [
        # A: completely clean
        ("2024-02-01", "A", 10.0, "normal"),
        ("2024-03-01", "A", 11.0, "normal"),
        # B: no entry bar -> missing_entry
        ("2024-03-01", "B", 7.0, "normal"),
        # C: no exit bar -> missing_exit
        ("2024-02-01", "C", 10.0, "normal"),
        # D: entry suspended -> missing_entry
        ("2024-02-01", "D", 10.0, "suspended"),
        ("2024-03-01", "D", 11.0, "normal"),
        # E: exit suspended -> missing_exit
        ("2024-02-01", "E", 10.0, "normal"),
        ("2024-03-01", "E", 11.0, "suspended"),
        # F: exit open missing -> missing_exit
        ("2024-02-01", "F", 10.0, "normal"),
        ("2024-03-01", "F", np.nan, "normal"),
        # G: entry open missing -> missing_entry
        ("2024-02-01", "G", np.nan, "normal"),
        ("2024-03-01", "G", 11.0, "normal"),
    ]
    bars = pd.DataFrame(rows, columns=["date", "symbol", "adj_open", "status"])
    labels = build_labels(schedule, bars).set_index("symbol")

    assert labels.loc["A", "label_status"] == LABEL_OK
    assert labels.loc["A", "forward_return"] == pytest.approx(0.1)

    assert labels.loc["B", "label_status"] == LABEL_MISSING_ENTRY
    assert labels.loc["B", "label_reason"] == "entry_bar_missing"
    assert labels.loc["C", "label_status"] == LABEL_MISSING_EXIT
    assert labels.loc["C", "label_reason"] == "exit_bar_missing"
    assert labels.loc["D", "label_status"] == LABEL_MISSING_ENTRY
    assert labels.loc["D", "label_reason"] == "entry_suspended"
    assert labels.loc["E", "label_status"] == LABEL_MISSING_EXIT
    assert labels.loc["E", "label_reason"] == "exit_suspended"
    assert labels.loc["F", "label_status"] == LABEL_MISSING_EXIT
    assert labels.loc["F", "label_reason"] == "exit_price_invalid"
    assert labels.loc["G", "label_status"] == LABEL_MISSING_ENTRY
    assert labels.loc["G", "label_reason"] == "entry_price_invalid"

    for symbol in ["B", "C", "D", "E", "F", "G"]:
        assert pd.isna(labels.loc[symbol, "forward_return"])
        assert labels.loc[symbol, "label_status"] != LABEL_OK
        assert labels.loc[symbol, "label_status"] not in EVALUABLE_LABEL_STATUSES
        # The planned exit timestamp is still recorded for missing legs.
        assert labels.loc[symbol, "label_end"] == pd.Timestamp("2024-03-01 09:30", tz=SH)

    # Cross-join: every bar symbol is represented, including missing-entry ones.
    assert set(labels.index) == {"A", "B", "C", "D", "E", "F", "G"}


def test_labels_delisting_settlement_with_delayed_pay_date():
    schedule = _schedule_one()
    bars = pd.DataFrame(
        [("2024-02-01", "000001.SZ", 10.0, "normal")],
        columns=["date", "symbol", "adj_open", "status"],
    )
    events = pd.DataFrame(
        [
            {
                "event_id": "E1",
                "symbol": "000001.SZ",
                "type": "delisting",
                "record_date": "2024-02-10",
                "effective_date": "2024-02-15",
                "pay_date": "2024-03-15",
                "cash_per_share": np.nan,
                "share_multiplier": np.nan,
                "settlement_price": 8.0,
            }
        ]
    )
    labels = build_labels(schedule, bars, events)
    row = labels.iloc[0]

    assert row["label_status"] == LABEL_DELISTED_SETTLEMENT
    assert row["label_status"] in EVALUABLE_LABEL_STATUSES
    assert row["label_reason"] == "delisting_settlement"
    assert row["forward_return"] == pytest.approx(8.0 / 10.0 - 1.0)
    # pay_date is after the planned exit -> label_end is pay_date 15:00.
    assert row["label_end"] == pd.Timestamp("2024-03-15 15:00", tz=SH)
    assert row["label_end"] > pd.Timestamp("2024-03-01 09:30", tz=SH)

    # A pay_date before the exit cannot bring label_end before the exit 09:30.
    events_early = events.assign(pay_date=pd.Timestamp("2024-02-20"))
    early = build_labels(schedule, bars, events_early).iloc[0]
    assert early["forward_return"] == pytest.approx(-0.2)
    assert early["label_end"] == pd.Timestamp("2024-03-01 09:30", tz=SH)

    # A usable settlement without a pay_date defaults to the planned exit time.
    events_no_pay = events.assign(pay_date=pd.NaT)
    no_pay = build_labels(schedule, bars, events_no_pay).iloc[0]
    assert no_pay["label_status"] == LABEL_DELISTED_SETTLEMENT
    assert no_pay["label_end"] == pd.Timestamp("2024-03-01 09:30", tz=SH)

    # The settlement branch does not use any exit-date open even when one exists.
    bars_with_exit = pd.concat(
        [
            bars,
            pd.DataFrame(
                [("2024-03-01", "000001.SZ", 11.0, "normal")],
                columns=["date", "symbol", "adj_open", "status"],
            ),
        ],
        ignore_index=True,
    )
    with_exit = build_labels(schedule, bars_with_exit, events).iloc[0]
    assert with_exit["forward_return"] == pytest.approx(-0.2)


def test_labels_delisting_unresolved_and_event_window():
    schedule = _schedule_one()
    bars = pd.DataFrame(
        [
            ("2024-02-01", "A", 10.0, "normal"),
            ("2024-03-01", "A", 11.0, "normal"),
        ],
        columns=["date", "symbol", "adj_open", "status"],
    )

    def _event(effective, settlement, pay="2024-03-15"):
        return pd.DataFrame(
            [
                {
                    "event_id": "E1",
                    "symbol": "A",
                    "type": "delisting",
                    "record_date": "2024-02-05",
                    "effective_date": effective,
                    "pay_date": pay,
                    "settlement_price": settlement,
                }
            ]
        )

    # Applicable delisting without a usable settlement -> unresolved, NaN, NaT.
    unresolved = build_labels(schedule, bars, _event("2024-02-15", np.nan)).iloc[0]
    assert unresolved["label_status"] == LABEL_DELISTING_UNRESOLVED
    assert unresolved["label_reason"] == "delisting_unresolved"
    assert pd.isna(unresolved["forward_return"])
    assert pd.isna(unresolved["label_end"])
    assert unresolved["label_status"] not in EVALUABLE_LABEL_STATUSES

    # Negative settlement is not "verifiable"; still unresolved.
    negative = build_labels(schedule, bars, _event("2024-02-15", -1.0)).iloc[0]
    assert negative["label_status"] == LABEL_DELISTING_UNRESOLVED
    assert pd.isna(negative["label_end"])

    # A delisting effective after the planned exit does not apply.
    after = build_labels(schedule, bars, _event("2024-03-05", 8.0)).iloc[0]
    assert after["label_status"] == LABEL_OK
    assert after["forward_return"] == pytest.approx(0.1)
    assert after["label_end"] == pd.Timestamp("2024-03-01 09:30", tz=SH)

    # A delisting effective before entry does not apply.
    before = build_labels(schedule, bars, _event("2024-01-15", 8.0)).iloc[0]
    assert before["label_status"] == LABEL_OK
    assert before["forward_return"] == pytest.approx(0.1)

    # Effective on the exit date: the exit open cannot be used; settle instead.
    on_exit = build_labels(schedule, bars, _event("2024-03-01", 8.0)).iloc[0]
    assert on_exit["label_status"] == LABEL_DELISTED_SETTLEMENT
    assert on_exit["forward_return"] == pytest.approx(-0.2)

    # A non-delisting event type is ignored by the label builder.
    dividend = _event("2024-02-15", 8.0).assign(type="dividend")
    ignored = build_labels(schedule, bars, dividend).iloc[0]
    assert ignored["label_status"] == LABEL_OK
    assert ignored["forward_return"] == pytest.approx(0.1)

    # Multiple applicable delisting events: the usable settlement is preferred.
    both = pd.concat(
        [
            _event("2024-02-15", np.nan).assign(event_id="E0"),
            _event("2024-02-20", 8.0).assign(event_id="E1"),
        ],
        ignore_index=True,
    )
    chosen = build_labels(schedule, bars, both).iloc[0]
    assert chosen["label_status"] == LABEL_DELISTED_SETTLEMENT
    assert chosen["forward_return"] == pytest.approx(-0.2)
    assert chosen["label_end"] == pd.Timestamp("2024-03-15 15:00", tz=SH)


def test_labels_ignore_rows_after_exit_and_future_events():
    schedule = _schedule_one(exit_="2024-03-01")
    bars = pd.DataFrame(
        [
            ("2024-02-01", "A", 10.0, "normal"),
            ("2024-02-20", "A", 10.5, "normal"),
            ("2024-03-01", "A", 11.0, "normal"),
            ("2024-03-05", "A", 12.0, "normal"),
            ("2024-04-01", "A", 13.0, "normal"),
        ],
        columns=["date", "symbol", "adj_open", "status"],
    )
    bars["date"] = pd.to_datetime(bars["date"])
    base = build_labels(schedule, bars)

    perturbed = bars.copy()
    future = perturbed["date"] > pd.Timestamp("2024-03-01")
    perturbed.loc[future, "adj_open"] = 1e6
    perturbed.loc[future, "status"] = "suspended"
    # A delisting effective after the exit must not affect this label.
    future_event = pd.DataFrame(
        [
            {
                "event_id": "E_FUT",
                "symbol": "A",
                "type": "delisting",
                "record_date": "2024-03-02",
                "effective_date": "2024-03-10",
                "pay_date": "2024-04-01",
                "settlement_price": 1.0,
            }
        ]
    )
    rebuilt = build_labels(schedule, perturbed, future_event)
    pd.testing.assert_frame_equal(base, rebuilt, check_exact=True)
    assert base.iloc[0]["forward_return"] == pytest.approx(0.1)

    # A schedule with an explicit symbol column restricts the output pairs.
    explicit = schedule.assign(symbol="A")
    explicit_labels = build_labels(explicit, pd.concat([bars, _single_bar_frame(
        [10.0], pd.DatetimeIndex([pd.Timestamp("2024-02-01")]), symbol="B"
    )], ignore_index=True))
    assert explicit_labels["symbol"].tolist() == ["A"]
    assert explicit_labels.iloc[0]["forward_return"] == pytest.approx(0.1)


def test_label_input_validation():
    schedule = _schedule_one()
    bars = pd.DataFrame(
        [("2024-02-01", "A", 10.0, "normal"), ("2024-03-01", "A", 11.0, "normal")],
        columns=["date", "symbol", "adj_open", "status"],
    )
    dup_bars = pd.concat([bars, bars.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataValidationError):
        build_labels(schedule, dup_bars)

    bad_sched = schedule.drop(columns=["next_entry_date"])
    with pytest.raises(DataValidationError):
        build_labels(bad_sched, bars)

    dup_sched = pd.concat([schedule, schedule], ignore_index=True)
    with pytest.raises(DataValidationError):
        build_labels(dup_sched, bars)


# ===========================================================================
# 4. Diagnostics
# ===========================================================================
def test_three_stock_spearman_worked_example_and_min_sample_gate():
    scores = pd.Series([0.9, 0.7, 0.2])
    returns = pd.Series([0.10, -0.05, 0.02])

    # The raw Spearman function gives exactly 0.5 for the worked example.
    assert spearman_rank_ic(scores, returns) == pytest.approx(0.5, abs=1e-12)
    # Pearson is finite and different (0.314...), confirming the two differ.
    assert np.isfinite(pearson_ic(scores, returns))
    assert pearson_ic(scores, returns) != pytest.approx(0.5)

    sig = pd.Timestamp("2024-01-31")
    score_frame = pd.DataFrame(
        {"signal_date": sig, "symbol": ["A", "B", "C"], "score": scores}
    )
    label_frame = pd.DataFrame(
        {
            "signal_date": sig,
            "symbol": ["A", "B", "C"],
            "forward_return": returns,
            "label_status": "ok",
        }
    )
    monthly, quintiles = evaluate_signals(score_frame, label_frame)
    assert monthly.iloc[0]["n"] == 3
    assert pd.isna(monthly.iloc[0]["pearson_ic"])
    assert pd.isna(monthly.iloc[0]["rank_ic"])
    assert monthly.iloc[0]["ic_status"] == "insufficient_sample"
    assert pd.isna(monthly.iloc[0]["q5_minus_q1"])
    assert quintiles.iloc[0]["quintile_status"] == "insufficient_sample"
    assert quintiles.iloc[0]["n"] == 3
    assert quintiles.iloc[0][["q1", "q2", "q3", "q4", "q5"]].isna().all()

    # Explicitly lowering the IC threshold exposes the 0.5 Rank IC while the
    # five-group diagnostic still needs at least five stocks.
    relaxed_ic, relaxed_q = evaluate_signals(score_frame, label_frame, min_pairs=3)
    assert relaxed_ic.iloc[0]["rank_ic"] == pytest.approx(0.5, abs=1e-12)
    assert relaxed_ic.iloc[0]["ic_status"] == "ok"
    assert pd.isna(relaxed_ic.iloc[0]["q5_minus_q1"])
    assert relaxed_q.iloc[0]["quintile_status"] == "insufficient_sample"


def test_quintile_means_q5_minus_q1_and_row_order_invariance():
    symbols = [f"S{i:02d}" for i in range(11)]
    signal = pd.Timestamp("2024-01-31")
    scores = np.arange(1.0, 12.0)
    returns = scores / 100.0

    score_frame = pd.DataFrame({"signal_date": signal, "symbol": symbols, "score": scores})
    label_frame = pd.DataFrame(
        {
            "signal_date": signal,
            "symbol": symbols,
            "forward_return": returns,
            "label_status": "ok",
        }
    )
    monthly, quintiles = evaluate_signals(score_frame, label_frame)
    q = quintiles.iloc[0]

    assert q["n"] == 11
    # pd.qcut over the 1..11 ranks produces group sizes 3,2,2,2,2.
    assert [int(q[f"n_q{g}"]) for g in range(1, 6)] == [3, 2, 2, 2, 2]
    assert q["q1"] == pytest.approx(np.mean([0.01, 0.02, 0.03]))
    assert q["q2"] == pytest.approx(np.mean([0.04, 0.05]))
    assert q["q3"] == pytest.approx(np.mean([0.06, 0.07]))
    assert q["q4"] == pytest.approx(np.mean([0.08, 0.09]))
    assert q["q5"] == pytest.approx(np.mean([0.10, 0.11]))
    assert q["q5_minus_q1"] == pytest.approx(0.105 - 0.02)
    assert q["quintile_status"] == "ok"
    assert monthly.iloc[0]["q5_minus_q1"] == pytest.approx(q["q5_minus_q1"])
    assert monthly.iloc[0]["rank_ic"] == pytest.approx(1.0)
    assert monthly.iloc[0]["pearson_ic"] == pytest.approx(1.0)
    assert monthly.iloc[0]["n"] == 11

    # Shuffling the rows must not change the mapping from score to group.
    rng = np.random.default_rng(2)
    order = rng.permutation(11)
    shuffled_m, shuffled_q = evaluate_signals(
        score_frame.iloc[order].reset_index(drop=True),
        label_frame.iloc[order].reset_index(drop=True),
    )
    pd.testing.assert_frame_equal(monthly, shuffled_m, check_exact=True)
    pd.testing.assert_frame_equal(quintiles, shuffled_q, check_exact=True)


def test_quintile_ties_break_by_symbol_and_constant_score_is_na():
    # Alphabetically shuffled input order; all scores identical.
    symbols = [f"S{i:02d}" for i in [4, 1, 9, 0, 7, 2, 8, 3, 6, 5]]
    signal = pd.Timestamp("2024-01-31")
    by_symbol = {f"S{i:02d}": i / 100.0 for i in range(10)}
    score_frame = pd.DataFrame(
        {"signal_date": signal, "symbol": symbols, "score": 0.5}
    )
    label_frame = pd.DataFrame(
        {
            "signal_date": signal,
            "symbol": symbols,
            "forward_return": [by_symbol[s] for s in symbols],
            "label_status": "ok",
        }
    )
    monthly, quintiles = evaluate_signals(score_frame, label_frame)

    assert monthly.iloc[0]["ic_status"] == "constant_score"
    assert pd.isna(monthly.iloc[0]["pearson_ic"])
    assert pd.isna(monthly.iloc[0]["rank_ic"])
    assert monthly.iloc[0]["n"] == 10

    q = quintiles.iloc[0]
    # With ties broken by symbol ascending, Q1 = S00,S01 and Q5 = S08,S09.
    assert [int(q[f"n_q{g}"]) for g in range(1, 6)] == [2, 2, 2, 2, 2]
    assert q["q1"] == pytest.approx(0.005)
    assert q["q5"] == pytest.approx(0.085)
    assert q["q5_minus_q1"] == pytest.approx(0.08)
    assert q["quintile_status"] == "ok"
    assert monthly.iloc[0]["q5_minus_q1"] == pytest.approx(0.08)


def test_constant_returns_and_small_sample_statuses():
    signal = pd.Timestamp("2024-01-31")

    # Constant returns with distinct scores: both correlations are undefined.
    symbols = [f"S{i:02d}" for i in range(6)]
    score_frame = pd.DataFrame(
        {"signal_date": signal, "symbol": symbols, "score": np.arange(1.0, 7.0)}
    )
    label_frame = pd.DataFrame(
        {
            "signal_date": signal,
            "symbol": symbols,
            "forward_return": 0.01,
            "label_status": "ok",
        }
    )
    monthly, quintiles = evaluate_signals(score_frame, label_frame)
    assert monthly.iloc[0]["ic_status"] == "constant_return"
    assert pd.isna(monthly.iloc[0]["pearson_ic"])
    assert pd.isna(monthly.iloc[0]["rank_ic"])
    assert monthly.iloc[0]["n"] == 6
    assert quintiles.iloc[0]["n_q1"] == 2
    assert quintiles.iloc[0]["q5"] == pytest.approx(0.01)
    assert quintiles.iloc[0]["q5_minus_q1"] == pytest.approx(0.0)

    # Both columns constant.
    both_scores = score_frame.assign(score=0.5)
    both_labels = label_frame.assign(forward_return=0.03)
    both_monthly, _ = evaluate_signals(both_scores, both_labels)
    assert both_monthly.iloc[0]["ic_status"] == "constant_both"
    assert pd.isna(both_monthly.iloc[0]["rank_ic"])

    # Four valid pairs: below the monthly minimum.
    four_m, four_q = evaluate_signals(
        score_frame.head(4), label_frame.head(4)
    )
    assert four_m.iloc[0]["n"] == 4
    assert four_m.iloc[0]["ic_status"] == "insufficient_sample"
    assert pd.isna(four_m.iloc[0]["rank_ic"])
    assert pd.isna(four_m.iloc[0]["q5_minus_q1"])
    assert four_q.iloc[0]["quintile_status"] == "insufficient_sample"
    assert four_q.iloc[0][["q1", "q2", "q3", "q4", "q5"]].isna().all()

    # A missing score is dropped from the valid count (but the month remains).
    extra_score = score_frame.iloc[[0]].assign(symbol="S99", score=np.nan)
    extra_label = label_frame.iloc[[0]].assign(symbol="S99")
    nan_monthly, _ = evaluate_signals(
        pd.concat([score_frame, extra_score], ignore_index=True),
        pd.concat([label_frame, extra_label], ignore_index=True),
    )
    assert nan_monthly.iloc[0]["n"] == 6


def test_evaluate_signals_model_grouping_label_filters_and_missing_months():
    symbols = [f"S{i:02d}" for i in range(10)]
    jan = pd.Timestamp("2024-01-31")
    feb = pd.Timestamp("2024-02-29")
    mar = pd.Timestamp("2024-03-29")

    labels = pd.DataFrame(
        [
            {"signal_date": m, "symbol": sym, "forward_return": (i + 1) / 100.0, "label_status": "ok"}
            for m in (jan, feb)
            for i, sym in enumerate(symbols)
        ]
    )
    # Jan S00 is missing -> n = 9.  Feb S05 settles via delisting -> still evaluable.
    labels.loc[(labels["signal_date"] == jan) & (labels["symbol"] == "S00"), "label_status"] = "missing_exit"
    labels.loc[(labels["signal_date"] == jan) & (labels["symbol"] == "S00"), "forward_return"] = np.nan
    labels.loc[(labels["signal_date"] == feb) & (labels["symbol"] == "S05"), "label_status"] = "delisted_settlement"

    score_rows = []
    for m in (jan, feb, mar):
        for i, sym in enumerate(symbols):
            score_rows.append({"signal_date": m, "symbol": sym, "model_id": "model_a", "score": float(i + 1)})
            score_rows.append({"signal_date": m, "symbol": sym, "model_id": "model_b", "score": float(10 - i)})
    scores = pd.DataFrame(score_rows)

    monthly, quintiles = evaluate_signals(scores, labels)

    assert "model_id" in monthly.columns and "model_id" in quintiles.columns
    assert len(monthly) == 6  # 2 models x 3 months (March has no labels yet)
    assert monthly["signal_date"].tolist() == [jan, jan, feb, feb, mar, mar]
    assert monthly["model_id"].tolist() == ["model_a", "model_b"] * 3
    assert quintiles["signal_date"].tolist() == [jan, jan, feb, feb, mar, mar]

    idx = monthly.set_index(["signal_date", "model_id"])
    assert idx.loc[(jan, "model_a"), "n"] == 9
    assert idx.loc[(jan, "model_b"), "n"] == 9
    assert idx.loc[(feb, "model_a"), "n"] == 10  # delisted_settlement is evaluable
    assert idx.loc[(feb, "model_b"), "n"] == 10
    assert idx.loc[(mar, "model_a"), "n"] == 0
    assert idx.loc[(mar, "model_a"), "ic_status"] == "insufficient_sample"
    assert pd.isna(idx.loc[(mar, "model_a"), "rank_ic"])

    assert idx.loc[(jan, "model_a"), "rank_ic"] == pytest.approx(1.0)
    assert idx.loc[(jan, "model_b"), "rank_ic"] == pytest.approx(-1.0)
    assert idx.loc[(feb, "model_a"), "rank_ic"] == pytest.approx(1.0)
    assert idx.loc[(feb, "model_b"), "rank_ic"] == pytest.approx(-1.0)

    qidx = quintiles.set_index(["signal_date", "model_id"])
    # Jan model_a: 9 stocks after excluding S00 -> sizes 2,2,1,2,2.
    assert [int(qidx.loc[(jan, "model_a"), f"n_q{g}"]) for g in range(1, 6)] == [2, 2, 1, 2, 2]
    assert qidx.loc[(jan, "model_a"), "q1"] == pytest.approx(0.025)
    assert qidx.loc[(jan, "model_a"), "q5"] == pytest.approx(0.095)
    assert qidx.loc[(jan, "model_a"), "q5_minus_q1"] == pytest.approx(0.07)
    assert qidx.loc[(feb, "model_a"), "q5_minus_q1"] == pytest.approx(0.08)
    assert qidx.loc[(feb, "model_b"), "q5_minus_q1"] == pytest.approx(-0.08)
    assert idx.loc[(jan, "model_a"), "q5_minus_q1"] == pytest.approx(0.07)

    # Without a model column the outputs must not gain one.
    monthly_no_model, quintiles_no_model = evaluate_signals(
        scores.loc[scores["model_id"] == "model_a"].drop(columns=["model_id"]), labels
    )
    assert "model_id" not in monthly_no_model.columns
    assert "model_id" not in quintiles_no_model.columns
    assert len(monthly_no_model) == 3
    assert monthly_no_model.set_index("signal_date").loc[jan, "n"] == 9


def test_evaluate_signals_duplicate_keys_and_label_without_status():
    signal = pd.Timestamp("2024-01-31")
    scores = pd.DataFrame(
        {"signal_date": signal, "symbol": ["A", "B", "C", "D", "E"], "score": [1, 2, 3, 4, 5]}
    )
    labels = pd.DataFrame(
        {
            "signal_date": signal,
            "symbol": ["A", "B", "C", "D", "E"],
            "forward_return": [0.01, 0.02, 0.03, 0.04, 0.05],
            "label_status": "ok",
        }
    )
    with pytest.raises(DataValidationError):
        evaluate_signals(pd.concat([scores, scores.iloc[[0]]], ignore_index=True), labels)
    with pytest.raises(DataValidationError):
        evaluate_signals(scores, pd.concat([labels, labels.iloc[[0]]], ignore_index=True))

    # If label_status is absent, finite forward returns are treated as evaluable.
    monthly, quintiles = evaluate_signals(scores, labels.drop(columns=["label_status"]))
    assert monthly.iloc[0]["n"] == 5
    assert monthly.iloc[0]["ic_status"] == "ok"
    assert quintiles.iloc[0]["quintile_status"] == "ok"


def test_summarize_ic_icir_and_zero_std():
    monthly = pd.DataFrame(
        {
            "signal_date": pd.to_datetime(
                ["2024-01-31", "2024-02-29", "2024-03-29", "2024-04-30"]
            ),
            "rank_ic": [0.5, 0.1, 0.3, np.nan],
            "pearson_ic": [0.4, 0.0, 0.2, np.nan],
        }
    )
    summary = summarize_ic(monthly).iloc[0]
    assert summary["n_months"] == 3
    assert summary["mean_rank_ic"] == pytest.approx(0.3)
    assert summary["std_rank_ic"] == pytest.approx(0.2)
    assert summary["icir"] == pytest.approx(1.5)  # mean / sample std, not annualised
    assert summary["positive_rate"] == pytest.approx(1.0)
    assert summary["mean_pearson_ic"] == pytest.approx(0.2)

    zero_std = summarize_ic(
        pd.DataFrame(
            {
                "signal_date": pd.to_datetime(["2024-01-31", "2024-02-29"]),
                "rank_ic": [0.2, 0.2],
                "pearson_ic": [0.1, 0.1],
            }
        )
    ).iloc[0]
    assert zero_std["std_rank_ic"] == pytest.approx(0.0)
    assert pd.isna(zero_std["icir"])

    one_month = summarize_ic(
        pd.DataFrame(
            {
                "signal_date": pd.to_datetime(["2024-01-31"]),
                "rank_ic": [0.2],
                "pearson_ic": [0.1],
            }
        )
    ).iloc[0]
    assert pd.isna(one_month["icir"])

    with_model = pd.concat(
        [
            monthly.assign(model_id="m1"),
            monthly.assign(model_id="m2", rank_ic=[0.2, 0.2, np.nan, np.nan]),
        ],
        ignore_index=True,
    )
    summary_models = summarize_ic(with_model).set_index("model_id")
    assert summary_models.loc["m1", "icir"] == pytest.approx(1.5)
    assert summary_models.loc["m2", "n_months"] == 2
    assert pd.isna(summary_models.loc["m2", "icir"])


# ===========================================================================
# 5. End-to-end research pipeline / no-lookahead
# ===========================================================================
def test_full_research_pipeline_and_future_perturbation_invariance():
    bars, dates = _random_panel(n_symbols=40, n_days=150, seed=7)
    calendar = pd.DataFrame({"date": dates})
    symbols = sorted(bars["symbol"].unique().tolist())
    sig1, sig2 = dates[130], dates[140]
    schedule = pd.DataFrame(
        [
            {
                "signal_date": sig1,
                "entry_date": dates[131],
                "next_signal_date": sig2,
                "next_entry_date": dates[141],
            },
            {
                "signal_date": sig2,
                "entry_date": dates[141],
                "next_signal_date": dates[148],
                "next_entry_date": dates[149],
            },
        ]
    )
    config = _config()

    features = make_daily_features(bars, calendar)
    score_parts, target_parts, coverages = [], [], []
    for sig in (sig1, sig2):
        sc, tg, cov = score_cross_section(features, symbols, sig, config)
        score_parts.append(sc)
        target_parts.append(tg)
        coverages.append(cov)
    scores = pd.concat(score_parts, ignore_index=True)
    targets = pd.concat(target_parts, ignore_index=True)
    labels = build_labels(schedule, bars)

    assert len(features) == 40 * 150
    # Labels are decoupled: no forward-return column enters features or scores.
    assert "forward_return" not in features.columns
    assert "forward_return" not in scores.columns
    assert [cov["status"] for cov in coverages] == ["ok", "ok"]
    assert [cov["n_eligible"] for cov in coverages] == [40, 40]
    assert len(scores) == 80
    assert len(targets) == 60
    assert targets.groupby("signal_date")["target_weight"].sum().to_numpy() == pytest.approx(
        [1.0, 1.0]
    )
    assert len(labels) == 80
    assert (labels["label_status"] == LABEL_OK).all()
    assert labels["label_end"].nunique() == 2
    assert labels["label_end"].dtype == pd.DatetimeTZDtype(tz=SH)

    monthly, quintiles = evaluate_signals(scores, labels)
    assert len(monthly) == 2
    assert monthly["n"].tolist() == [40, 40]
    assert (monthly["ic_status"] == "ok").all()
    assert monthly["signal_date"].tolist() == [sig1, sig2]
    assert len(quintiles) == 2
    assert (quintiles["quintile_status"] == "ok").all()
    assert (quintiles["n_q1"] == 8).all()
    assert (quintiles["n_q5"] == 8).all()

    # ---- future-label isolation ------------------------------------------
    # Labels are driven by adj_open; features/scores must not see it at all.
    opened = bars.copy()
    # A non-proportional, row-dependent shock changes entry/exit ratios.
    opened["adj_open"] = opened["adj_open"] * (
        1.0 + 0.05 * (np.arange(len(opened)) % 13)
    )
    features_same = make_daily_features(opened, calendar)
    pd.testing.assert_frame_equal(features, features_same, check_exact=True)
    rewritten_labels = build_labels(schedule, opened)
    assert not np.allclose(
        rewritten_labels["forward_return"].to_numpy(),
        labels["forward_return"].to_numpy(),
        equal_nan=True,
    )
    for sig in (sig1, sig2):
        sc2, tg2, _ = score_cross_section(features_same, symbols, sig, config)
        pd.testing.assert_frame_equal(
            sc2, scores.loc[scores["signal_date"] == sig].reset_index(drop=True), check_exact=True
        )

    # ---- future-row perturbation -----------------------------------------
    # Change everything after the last signal date and rebuild.
    perturbed = bars.copy()
    after = perturbed["date"] > sig2
    perturbed.loc[after, "adj_close"] = 1e7
    perturbed.loc[after, "turnover"] = 0.95
    perturbed.loc[after, "status"] = "suspended"
    perturbed.loc[after, "is_st"] = True
    features_after = make_daily_features(perturbed, calendar)
    pd.testing.assert_frame_equal(
        features.loc[features["date"] <= sig2].reset_index(drop=True),
        features_after.loc[features_after["date"] <= sig2].reset_index(drop=True),
        check_exact=True,
    )
    for sig, old_scores, old_targets in zip((sig1, sig2), score_parts, target_parts):
        new_scores, new_targets, _ = score_cross_section(features_after, symbols, sig, config)
        pd.testing.assert_frame_equal(new_scores, old_scores, check_exact=True)
        pd.testing.assert_frame_equal(new_targets, old_targets, check_exact=True)

    # Changing the realised labels cannot change the scores or targets.
    corrupted = labels.copy()
    corrupted["forward_return"] = -corrupted["forward_return"]
    monthly_corrupt, _ = evaluate_signals(scores, corrupted)
    assert not np.allclose(
        monthly_corrupt["rank_ic"].to_numpy(), monthly["rank_ic"].to_numpy(), equal_nan=True
    )
    scores_again = pd.concat(
        [score_cross_section(features, symbols, sig, config)[0] for sig in (sig1, sig2)],
        ignore_index=True,
    )
    pd.testing.assert_frame_equal(scores_again, scores, check_exact=True)


# ===========================================================================
# 6. Optional point-in-time financial features
# ===========================================================================
def _fund_row(symbol, report_end, available_at, version, **values) -> dict:
    row = {
        "symbol": symbol,
        "report_end": pd.Timestamp(report_end),
        "available_at": pd.Timestamp(available_at),
        "version": version,
        "net_profit_ytd": np.nan,
        "equity": np.nan,
        "revenue_ytd": np.nan,
        "assets": np.nan,
        "liabilities": np.nan,
        "ocf_ytd": np.nan,
    }
    row.update(values)
    return row


def test_fundamentals_annual_report_not_visible_before_announcement():
    signal_dates = ["2024-01-31", "2024-03-19", "2024-03-20", "2024-03-29", "2024-05-31"]
    fundamentals = pd.DataFrame(
        [
            _fund_row(
                "A",
                "2023-12-31",
                "2024-03-20 09:00",
                1,
                net_profit_ytd=100.0,
                equity=500.0,
                revenue_ytd=1000.0,
                assets=800.0,
                liabilities=300.0,
                ocf_ytd=80.0,
            )
        ]
    )
    exposures = pd.DataFrame(
        {
            "date": pd.to_datetime(signal_dates),
            "symbol": "A",
            "market_cap": 1000.0,
        }
    )
    out = make_fundamentals(fundamentals, exposures, signal_dates).set_index("date")

    for sig in ["2024-01-31", "2024-03-19"]:
        row = out.loc[pd.Timestamp(sig)]
        assert all(
            pd.isna(row[c])
            for c in (
                "EP",
                "BP",
                "SP",
                "ROE",
                "ROA",
                "DEBT_RATIO",
                "OCF_TO_ASSETS",
                "LOG_MCAP",
            )
        )
        assert pd.isna(row["report_end"])
        assert pd.isna(row["fundamental_version"])

    visible = out.loc[pd.Timestamp("2024-03-20")]
    assert visible["report_end"] == pd.Timestamp("2023-12-31")
    assert visible["EP"] == pytest.approx(0.10)
    assert visible["BP"] == pytest.approx(0.50)
    assert visible["SP"] == pytest.approx(1.00)
    assert visible["DEBT_RATIO"] == pytest.approx(300.0 / 800.0)
    assert visible["OCF_TO_ASSETS"] == pytest.approx(80.0 / 800.0)
    assert visible["LOG_MCAP"] == pytest.approx(np.log(1000.0))
    assert pd.isna(visible["ROE"])  # no prior-year balance available
    assert pd.isna(visible["ROA"])
    assert int(visible["fundamental_version"]) == 1
    assert visible["fundamental_available_at"] == pd.Timestamp("2024-03-20 09:00", tz=SH)

    assert out.loc[pd.Timestamp("2024-03-29"), "EP"] == pytest.approx(0.10)
    assert out.loc[pd.Timestamp("2024-05-31"), "EP"] == pytest.approx(0.10)

    # Financial features are an extension, not part of the eight core factors.
    assert not set(("EP", "BP", "SP", "ROE")).intersection(FACTOR_NAMES)

    # Output ordering is by (date, symbol).
    assert out.index.is_monotonic_increasing


def test_fundamentals_correction_versions_are_point_in_time():
    fundamentals = pd.DataFrame(
        [
            _fund_row(
                "A",
                "2023-12-31",
                "2024-03-20 09:00",
                1,
                net_profit_ytd=100.0,
                equity=500.0,
                revenue_ytd=1000.0,
                assets=800.0,
                liabilities=300.0,
                ocf_ytd=80.0,
            ),
            _fund_row(
                "A",
                "2023-12-31",
                "2024-05-15 09:00",
                2,
                net_profit_ytd=120.0,
                equity=520.0,
                revenue_ytd=1100.0,
                assets=820.0,
                liabilities=300.0,
                ocf_ytd=90.0,
            ),
        ]
    )
    signal_dates = ["2024-01-31", "2024-04-30", "2024-05-15", "2024-05-31"]
    exposures = pd.DataFrame(
        {"date": pd.to_datetime(signal_dates), "symbol": "A", "market_cap": 1000.0}
    )
    out = make_fundamentals(fundamentals, exposures, signal_dates).set_index("date")

    assert pd.isna(out.loc[pd.Timestamp("2024-01-31"), "EP"])

    before = out.loc[pd.Timestamp("2024-04-30")]
    assert int(before["fundamental_version"]) == 1
    assert before["EP"] == pytest.approx(0.10)
    assert before["BP"] == pytest.approx(0.50)
    assert before["SP"] == pytest.approx(1.00)
    assert before["DEBT_RATIO"] == pytest.approx(300.0 / 800.0)
    assert before["OCF_TO_ASSETS"] == pytest.approx(80.0 / 800.0)
    assert before["fundamental_available_at"] == pd.Timestamp("2024-03-20 09:00", tz=SH)

    # The correction announced at 09:00 is usable at that day's 15:00 signal.
    same_day = out.loc[pd.Timestamp("2024-05-15")]
    assert int(same_day["fundamental_version"]) == 2
    assert same_day["EP"] == pytest.approx(0.12)
    assert same_day["BP"] == pytest.approx(0.52)
    assert same_day["SP"] == pytest.approx(1.10)
    assert same_day["DEBT_RATIO"] == pytest.approx(300.0 / 820.0)
    assert same_day["OCF_TO_ASSETS"] == pytest.approx(90.0 / 820.0)
    assert same_day["fundamental_available_at"] == pd.Timestamp("2024-05-15 09:00", tz=SH)

    after = out.loc[pd.Timestamp("2024-05-31")]
    assert int(after["fundamental_version"]) == 2
    assert after["EP"] == pytest.approx(0.12)


def test_fundamentals_intraday_and_date_only_availability():
    # A: 09:00 same day, B: 16:00 after close, C: exactly 15:00, D: date-only 00:00.
    rows = [
        _fund_row("A", "2023-12-31", "2024-03-20 09:00", 1, net_profit_ytd=100.0, equity=500.0, revenue_ytd=1000.0, assets=800.0, liabilities=300.0, ocf_ytd=80.0),
        _fund_row("B", "2023-12-31", "2024-03-20 16:00", 1, net_profit_ytd=110.0, equity=510.0, revenue_ytd=1010.0, assets=810.0, liabilities=300.0, ocf_ytd=81.0),
        _fund_row("C", "2023-12-31", "2024-03-20 15:00", 1, net_profit_ytd=120.0, equity=520.0, revenue_ytd=1020.0, assets=820.0, liabilities=300.0, ocf_ytd=82.0),
        _fund_row("D", "2023-12-31", "2024-03-20 00:00", 1, net_profit_ytd=130.0, equity=530.0, revenue_ytd=1030.0, assets=830.0, liabilities=300.0, ocf_ytd=83.0),
    ]
    fundamentals = pd.DataFrame(rows)
    signal_dates = ["2024-03-20", "2024-03-21"]
    exposures = pd.DataFrame(
        [
            {"date": pd.Timestamp(d), "symbol": s, "market_cap": 1000.0}
            for d in signal_dates
            for s in ["A", "B", "C", "D"]
        ]
    )
    out = make_fundamentals(fundamentals, exposures, signal_dates).set_index(["date", "symbol"])
    day1 = pd.Timestamp("2024-03-20")
    day2 = pd.Timestamp("2024-03-21")

    assert np.isfinite(out.loc[(day1, "A"), "EP"])  # 09:00 <= 15:00
    assert out.loc[(day1, "A"), "EP"] == pytest.approx(0.10)
    assert pd.isna(out.loc[(day1, "B"), "EP"])  # 16:00 after the 15:00 signal
    assert out.loc[(day1, "C"), "EP"] == pytest.approx(0.12)  # exactly 15:00
    assert pd.isna(out.loc[(day1, "D"), "EP"])  # date-only -> next trading day

    for symbol, ep in [("A", 0.10), ("B", 0.11), ("C", 0.12), ("D", 0.13)]:
        assert out.loc[(day2, symbol), "EP"] == pytest.approx(ep)


def test_fundamentals_ttm_formula_and_ratios():
    fundamentals = pd.DataFrame(
        [
            _fund_row("A", "2022-12-31", "2023-03-01 09:00", 1, net_profit_ytd=100.0, equity=400.0, revenue_ytd=900.0, assets=700.0, liabilities=300.0, ocf_ytd=70.0),
            _fund_row("A", "2023-03-31", "2023-04-20 09:00", 1, net_profit_ytd=30.0, equity=420.0, revenue_ytd=250.0, assets=720.0, liabilities=300.0, ocf_ytd=20.0),
            _fund_row("A", "2023-12-31", "2024-03-20 09:00", 1, net_profit_ytd=110.0, equity=500.0, revenue_ytd=1000.0, assets=800.0, liabilities=300.0, ocf_ytd=80.0),
            _fund_row("A", "2024-03-31", "2024-04-25 09:00", 1, net_profit_ytd=40.0, equity=540.0, revenue_ytd=300.0, assets=850.0, liabilities=310.0, ocf_ytd=25.0),
        ]
    )
    signal_dates = ["2024-03-29", "2024-04-30"]
    exposures = pd.DataFrame(
        {"date": pd.to_datetime(signal_dates), "symbol": "A", "market_cap": 2000.0}
    )
    out = make_fundamentals(fundamentals, exposures, signal_dates).set_index("date")

    # Annual report: TTM = full-year YTD directly.
    annual = out.loc[pd.Timestamp("2024-03-29")]
    assert annual["report_end"] == pd.Timestamp("2023-12-31")
    assert annual["EP"] == pytest.approx(110.0 / 2000.0)
    assert annual["BP"] == pytest.approx(500.0 / 2000.0)
    assert annual["SP"] == pytest.approx(1000.0 / 2000.0)
    assert annual["ROE"] == pytest.approx(110.0 / ((400.0 + 500.0) / 2.0))
    assert annual["ROA"] == pytest.approx(110.0 / ((700.0 + 800.0) / 2.0))
    assert annual["DEBT_RATIO"] == pytest.approx(300.0 / 800.0)
    assert annual["OCF_TO_ASSETS"] == pytest.approx(80.0 / 800.0)
    assert annual["LOG_MCAP"] == pytest.approx(np.log(2000.0))

    # Q1 2024: TTM = FY2023 + Q1 2024 - Q1 2023 for all three flow items.
    q1 = out.loc[pd.Timestamp("2024-04-30")]
    assert q1["report_end"] == pd.Timestamp("2024-03-31")
    ttm_profit = 110.0 + 40.0 - 30.0
    ttm_revenue = 1000.0 + 300.0 - 250.0
    ttm_ocf = 80.0 + 25.0 - 20.0
    assert q1["EP"] == pytest.approx(ttm_profit / 2000.0)
    assert q1["SP"] == pytest.approx(ttm_revenue / 2000.0)
    assert q1["ROE"] == pytest.approx(ttm_profit / ((420.0 + 540.0) / 2.0))
    assert q1["ROA"] == pytest.approx(ttm_profit / ((720.0 + 850.0) / 2.0))
    assert q1["OCF_TO_ASSETS"] == pytest.approx(ttm_ocf / 850.0)
    assert q1["DEBT_RATIO"] == pytest.approx(310.0 / 850.0)
    assert q1["BP"] == pytest.approx(540.0 / 2000.0)
    assert q1["LOG_MCAP"] == pytest.approx(np.log(2000.0))


def test_fundamentals_missing_ttm_component_and_invalid_denominators():
    fundamentals = pd.DataFrame(
        [
            # NOCOMP: Q1 2024 and FY2023 exist, but prior-year Q1 2023 is missing.
            _fund_row("NOCOMP", "2023-12-31", "2024-03-20 09:00", 1, net_profit_ytd=110.0, equity=500.0, revenue_ytd=1000.0, assets=800.0, liabilities=300.0, ocf_ytd=80.0),
            _fund_row("NOCOMP", "2024-03-31", "2024-04-25 09:00", 1, net_profit_ytd=40.0, equity=540.0, revenue_ytd=300.0, assets=850.0, liabilities=310.0, ocf_ytd=25.0),
            # BAD: negative equity and zero assets.
            _fund_row("BAD", "2022-12-31", "2023-03-01 09:00", 1, net_profit_ytd=10.0, equity=-300.0, revenue_ytd=40.0, assets=0.0, liabilities=0.0, ocf_ytd=1.0),
            _fund_row("BAD", "2023-12-31", "2024-03-20 09:00", 1, net_profit_ytd=20.0, equity=-100.0, revenue_ytd=80.0, assets=0.0, liabilities=50.0, ocf_ytd=5.0),
        ]
    )
    signal_dates = ["2024-04-30"]
    exposures = pd.DataFrame(
        {
            "date": pd.to_datetime(signal_dates * 2),
            "symbol": ["NOCOMP", "BAD"],
            "market_cap": [1000.0, 100.0],
        }
    )
    out = make_fundamentals(fundamentals, exposures, signal_dates).set_index("symbol")

    nocomp = out.loc["NOCOMP"]
    # Missing prior-year Q1 cumulative -> TTM flows are unavailable, but
    # balance-sheet ratios and market-cap ratios that do not need TTM survive.
    for col in ("EP", "SP", "ROE", "ROA", "OCF_TO_ASSETS"):
        assert pd.isna(nocomp[col]), col
    assert nocomp["BP"] == pytest.approx(540.0 / 1000.0)
    assert nocomp["DEBT_RATIO"] == pytest.approx(310.0 / 850.0)
    assert nocomp["LOG_MCAP"] == pytest.approx(np.log(1000.0))

    bad = out.loc["BAD"]
    assert bad["EP"] == pytest.approx(20.0 / 100.0)
    assert bad["SP"] == pytest.approx(80.0 / 100.0)
    assert bad["BP"] == pytest.approx(-100.0 / 100.0)  # negative book is valid
    assert pd.isna(bad["ROE"])  # average equity = (-300 - 100)/2 < 0
    assert pd.isna(bad["ROA"])  # average assets = 0
    assert pd.isna(bad["DEBT_RATIO"])  # assets = 0
    assert pd.isna(bad["OCF_TO_ASSETS"])
    assert bad["LOG_MCAP"] == pytest.approx(np.log(100.0))

    # Without exposures, market-cap-based fields are NaN; book ratios survive.
    no_cap = make_fundamentals(fundamentals, None, signal_dates).set_index(["date", "symbol"])
    row = no_cap.loc[(pd.Timestamp("2024-04-30"), "NOCOMP")]
    assert pd.isna(row["EP"]) and pd.isna(row["BP"]) and pd.isna(row["SP"])
    assert pd.isna(row["LOG_MCAP"])
    assert row["DEBT_RATIO"] == pytest.approx(310.0 / 850.0)


def test_make_fundamentals_validates_keys_and_available_at():
    fundamentals = pd.DataFrame(
        [
            _fund_row("A", "2023-12-31", "2024-03-20 09:00", 1, net_profit_ytd=100.0, equity=500.0, revenue_ytd=1000.0, assets=800.0, liabilities=300.0, ocf_ytd=80.0),
        ]
    )
    exposure = pd.DataFrame({"date": pd.to_datetime(["2024-03-29"]), "symbol": "A", "market_cap": 1000.0})

    dup = pd.concat([fundamentals, fundamentals], ignore_index=True)
    with pytest.raises(DataValidationError):
        make_fundamentals(dup, exposure, ["2024-03-29"])
    with pytest.raises(DataValidationError):
        make_fundamentals(fundamentals.drop(columns=["available_at"]), exposure, ["2024-03-29"])
    with pytest.raises(DataValidationError):
        make_fundamentals(fundamentals, exposure, ["not-a-date"])
    with pytest.raises(DataValidationError):
        make_fundamentals(fundamentals, pd.concat([exposure, exposure], ignore_index=True), ["2024-03-29"])
