"""Tests for the pre-specified C2 momentum x low-volatility interaction feature.

Coverage:
* hand example in reports/synthetic_v2/tables/p1_2_hand_example.csv is recomputed
  independently from its five percentile columns (including clip and zero-variance
  cases) and compared with the production helper;
* future bars and labels cannot change the current or earlier features;
* deterministic same-input output and shuffle invariance by (date, symbol);
* zero variance, non-finite inputs, clipping, validation errors, empty/single-row
  cross-sections;
* the committed 64-vs-60 generator scope diagnostic is arithmetically consistent.
"""

from __future__ import annotations

import json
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
from quantlab.errors import DataValidationError, InputError
from quantlab.experiments.phase2_dgp import build_market
from quantlab.pipeline import _compute_scores_for_schedule, _score_panel
from quantlab.research.interaction import (
    DEFAULT_CLIP,
    INTERACTION_PCT_COLUMN,
    LOW_VOL_PCT_COLUMNS,
    MOMENTUM_PCT_COLUMNS,
    REQUIRED_PCT_COLUMNS,
    attach_interaction_feature,
    compute_interaction_from_scores,
    interaction_from_components,
    zscore_cross_section,
)
from quantlab.research.labels import build_labels

TABLES = ROOT / "reports" / "synthetic_v2" / "tables"
HAND_PATH = TABLES / "p1_2_hand_example.csv"
SCOPE_CSV = TABLES / "p1_2_scope_diagnostic.csv"
SCOPE_SYMBOL_CSV = TABLES / "p1_2_scope_symbol_example.csv"
SCOPE_JSON = TABLES / "p1_2_scope_diagnostic.json"
PCT_COLS = list(REQUIRED_PCT_COLUMNS)


# ---------------------------------------------------------------------------
# Independent test-side arithmetic (does not call the production z helper)
# ---------------------------------------------------------------------------
def _independent_raw_z(values: np.ndarray) -> np.ndarray:
    x = np.asarray(values, dtype="float64")
    out = np.full(x.shape, np.nan, dtype="float64")
    finite = np.isfinite(x)
    if int(finite.sum()) < 2:
        return out
    sd = float(x[finite].std(ddof=1))
    if not np.isfinite(sd) or sd <= 1e-12:
        return out
    out[finite] = (x[finite] - float(x[finite].mean())) / sd
    return out


def _independent_z(values: np.ndarray, clip: float = 3.0) -> np.ndarray:
    raw = _independent_raw_z(values)
    out = np.zeros(raw.shape, dtype="float64")
    finite = np.isfinite(raw)
    out[finite] = np.clip(raw[finite], -float(clip), float(clip))
    return out


def _frame(signal_dates, symbols, seed: int = 2024, *, extra: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows: list[dict] = []
    for sd in pd.to_datetime(signal_dates):
        for symbol in symbols:
            # Rounding deliberately creates average-rank-style ties.
            pcts = np.round(rng.uniform(0.02, 1.0, size=5), 2)
            row = {"signal_date": pd.Timestamp(sd), "symbol": symbol}
            row.update({col: float(pcts[i]) for i, col in enumerate(PCT_COLS)})
            if extra:
                row["score"] = float(rng.normal())
                row["note"] = "keep-me"
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# (a) Hand example: independent recomputation + anchors
# ---------------------------------------------------------------------------
def test_hand_example_csv_recomputes_exactly() -> None:
    assert HAND_PATH.exists(), f"missing hand-example artifact: {HAND_PATH}"
    df = pd.read_csv(HAND_PATH)
    assert list(df["example"].unique()) == [
        "main_8_stocks",
        "zero_momentum_variance_6",
        "zero_final_variance_6",
        "clipped_20",
    ]
    assert {k: int(v) for k, v in df.groupby("example")["symbol"].count().items()} == {
        "main_8_stocks": 8,
        "zero_momentum_variance_6": 6,
        "zero_final_variance_6": 6,
        "clipped_20": 20,
    }
    assert df["clip"].eq(3.0).all()

    for example, group in df.groupby("example", sort=False):
        group = group.sort_values("symbol").reset_index(drop=True)
        # Five percentile inputs are finite for every row in every group.
        assert np.isfinite(group[PCT_COLS].to_numpy(dtype=float)).all(), example
        m = group[list(MOMENTUM_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
        v = group[list(LOW_VOL_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
        raw_m = _independent_raw_z(m)
        raw_v = _independent_raw_z(v)
        z_m = _independent_z(m)
        z_v = _independent_z(v)
        product = z_m * z_v
        raw_product = _independent_raw_z(product)
        interaction = _independent_z(product)

        np.testing.assert_allclose(group["M"].to_numpy(dtype=float), m, rtol=0.0, atol=1e-15)
        np.testing.assert_allclose(group["V"].to_numpy(dtype=float), v, rtol=0.0, atol=1e-15)
        np.testing.assert_allclose(
            group["z_M_unclipped"].to_numpy(dtype=float), raw_m, rtol=0.0, atol=1e-15, equal_nan=True
        )
        np.testing.assert_allclose(group["z_M"].to_numpy(dtype=float), z_m, rtol=0.0, atol=1e-15)
        np.testing.assert_allclose(
            group["z_V_unclipped"].to_numpy(dtype=float), raw_v, rtol=0.0, atol=1e-15, equal_nan=True
        )
        np.testing.assert_allclose(group["z_V"].to_numpy(dtype=float), z_v, rtol=0.0, atol=1e-15)
        np.testing.assert_allclose(
            group["product_zM_zV"].to_numpy(dtype=float), product, rtol=0.0, atol=1e-15
        )
        np.testing.assert_allclose(
            group["z_product_unclipped"].to_numpy(dtype=float),
            raw_product,
            rtol=0.0,
            atol=1e-15,
            equal_nan=True,
        )
        np.testing.assert_allclose(
            group["INTERACTION_pct"].to_numpy(dtype=float), interaction, rtol=0.0, atol=1e-14
        )
        expected_clip = np.zeros(len(group), dtype=bool)
        for raw in (raw_m, raw_v, raw_product):
            finite = np.isfinite(raw)
            expected_clip |= finite & (np.abs(raw) > 3.0)
        np.testing.assert_array_equal(group["clip_applied"].to_numpy(dtype=bool), expected_clip)

    # The production helper must reproduce the same hand columns from the same
    # percentile inputs, in the caller's row order.
    inp = df[["signal_date", "symbol", *PCT_COLS]].copy()
    attached = attach_interaction_feature(inp)
    assert attached["symbol"].tolist() == inp["symbol"].tolist()
    np.testing.assert_allclose(
        attached[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        df["INTERACTION_pct"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-14,
    )


def test_hand_example_anchor_values() -> None:
    df = pd.read_csv(HAND_PATH)
    main = df.loc[df["example"] == "main_8_stocks"].set_index("symbol")
    anchors = {
        "S1": 1.654651736620085,
        "S2": -1.5618675270899864,
        "S3": 0.44845701272880784,
        "S4": -0.4484570127288081,
        "S5": -0.6340254317890046,
        "S6": 0.5721692921022723,
        "S7": -0.6030973619456385,
        "S8": 0.5721692921022724,
    }
    for symbol, expected in anchors.items():
        assert main.loc[symbol, "INTERACTION_pct"] == pytest.approx(expected, abs=1e-12)
    assert main.loc["S1", "M"] == pytest.approx(23.0 / 24.0)
    assert main.loc["S1", "V"] == pytest.approx(1.0)
    assert main.loc["S1", "z_M"] == pytest.approx(1.32840686706644, abs=1e-12)
    assert main.loc["S1", "z_V"] == pytest.approx(1.4288690166235207, abs=1e-12)
    assert not main["clip_applied"].any()

    zero_m = df.loc[df["example"] == "zero_momentum_variance_6"]
    assert (zero_m["M"] == 0.5).all()
    assert (zero_m["INTERACTION_pct"] == 0.0).all()
    assert zero_m["z_V"].abs().max() > 1.0

    zero_final = df.loc[df["example"] == "zero_final_variance_6"]
    assert (zero_final["INTERACTION_pct"] == 0.0).all()
    assert zero_final["z_M"].abs().min() == pytest.approx(0.9128709291752769, abs=1e-12)
    assert zero_final["product_zM_zV"].nunique() == 1
    assert zero_final["product_zM_zV"].iloc[0] == pytest.approx(0.8333333333333334, abs=1e-12)

    clipped = df.loc[df["example"] == "clipped_20"].set_index("symbol")
    assert clipped.loc["C01", "z_M_unclipped"] == pytest.approx(4.2485291572496, abs=1e-12)
    assert clipped.loc["C01", "z_M"] == 3.0
    assert clipped.loc["C01", "z_V"] == 3.0
    assert clipped.loc["C01", "product_zM_zV"] == 9.0
    assert clipped.loc["C01", "z_product_unclipped"] == pytest.approx(4.2485291572496, abs=1e-12)
    assert clipped.loc["C01", "INTERACTION_pct"] == 3.0
    assert bool(clipped.loc["C01", "clip_applied"]) is True
    assert clipped.drop(index="C01")["INTERACTION_pct"].sub(-0.223606797749979).abs().max() < 1e-12
    assert not bool(clipped.loc["C02", "clip_applied"])


def test_interaction_from_components_matches_attach_on_five_columns() -> None:
    rng = np.random.default_rng(11)
    n = 30
    frame = pd.DataFrame(
        {
            "signal_date": pd.Timestamp("2020-01-31"),
            "symbol": [f"X{i:02d}" for i in range(n)],
            **{col: np.round(rng.uniform(0.02, 1.0, size=n), 3) for col in PCT_COLS},
        }
    )
    out = attach_interaction_feature(frame)
    m = frame[list(MOMENTUM_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    v = frame[list(LOW_VOL_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    np.testing.assert_allclose(
        interaction_from_components(m, v), out["INTERACTION_pct"].to_numpy(dtype=float), rtol=0.0, atol=1e-15
    )


# ---------------------------------------------------------------------------
# (b) Future invariance on a small real synthetic market (seed 501)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def seed501_market() -> dict:
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    cfg.update(
        {
            "warmup_start": "2018-01-01",
            "signal_start": "2019-01-01",
            "dev_end": "2020-06-30",
            "holdout_start": "2020-07-01",
            "holdout_end": "2020-12-31",
            "data_end": "2020-12-31",
        }
    )
    tables, meta = build_market(cfg, 501, "nonlinear", strength=0.02, validate=True)
    schedule = build_schedule(
        tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    features, scores, targets_b, coverage = _compute_scores_for_schedule(tables, schedule, cfg)
    panel = attach_interaction_feature(_score_panel(scores, cfg))
    labels = build_labels(schedule, tables["bars"], tables["events"])
    return {
        "cfg": cfg,
        "tables": tables,
        "meta": meta,
        "schedule": schedule,
        "features": features,
        "scores": scores,
        "panel": panel,
        "labels": labels,
    }


def test_future_bars_and_labels_do_not_change_current_or_earlier_features(
    seed501_market: dict,
) -> None:
    cfg = seed501_market["cfg"]
    tables = seed501_market["tables"]
    schedule = seed501_market["schedule"]
    panel = seed501_market["panel"]
    labels = seed501_market["labels"]
    target = pd.Timestamp("2020-01-31")
    assert target in set(pd.to_datetime(panel["signal_date"]))

    # The visible cross-section is the eligible pool (60), not all 64 simulated
    # securities that the generator uses for its latent drift.
    assert len(seed501_market["meta"]["symbols"]) == 64
    assert panel.groupby("signal_date").size().eq(60).all()

    mutated_bars = tables["bars"].copy()
    future_mask = mutated_bars["date"] > target
    assert bool(future_mask.any())
    future_dates = sorted(mutated_bars.loc[future_mask, "date"].unique())
    # Date-varying multipliers: entry and exit cannot cancel in label returns.
    factors = {pd.Timestamp(d): float(2 + 2 * (i % 3)) for i, d in enumerate(future_dates)}
    multiplier = mutated_bars.loc[future_mask, "date"].map(factors).to_numpy(dtype=float)
    for col in ("open", "close", "adj_open", "adj_close"):
        mutated_bars.loc[future_mask, col] = (
            mutated_bars.loc[future_mask, col].to_numpy(dtype=float) * multiplier
        )
    mutated_bars.loc[future_mask, "turnover"] = (
        mutated_bars.loc[future_mask, "turnover"].to_numpy(dtype=float) * 3.0
    )
    mutated_tables = {**tables, "bars": mutated_bars}

    features2, scores2, targets_b2, coverage2 = _compute_scores_for_schedule(
        mutated_tables, schedule, cfg
    )
    panel2 = attach_interaction_feature(_score_panel(scores2, cfg))
    labels2 = build_labels(schedule, mutated_bars, tables["events"])

    # Raw features on the target signal date and every earlier date are unchanged.
    fcols = ["date", "symbol", *cfg["factors"]]
    f_early = (
        seed501_market["features"].loc[lambda f: f["date"] <= target, fcols]
        .sort_values(["date", "symbol"], kind="mergesort")
        .reset_index(drop=True)
    )
    f_early2 = (
        features2.loc[lambda f: f["date"] <= target, fcols]
        .sort_values(["date", "symbol"], kind="mergesort")
        .reset_index(drop=True)
    )
    pd.testing.assert_frame_equal(f_early, f_early2, check_exact=True)

    # Scores, percentiles and the interaction on the target and earlier dates are
    # bit-identical; later signal dates do respond to the mutated future bars.
    compare_cols = ["signal_date", "symbol", *[f"{f}_pct" for f in cfg["factors"]], "score", INTERACTION_PCT_COLUMN]
    p_early = (
        panel.loc[panel["signal_date"] <= target, compare_cols]
        .sort_values(["signal_date", "symbol"], kind="mergesort")
        .reset_index(drop=True)
    )
    p_early2 = (
        panel2.loc[panel2["signal_date"] <= target, compare_cols]
        .sort_values(["signal_date", "symbol"], kind="mergesort")
        .reset_index(drop=True)
    )
    expected_early_rows = int((pd.to_datetime(schedule["signal_date"]) <= target).sum()) * 60
    assert len(p_early) == expected_early_rows == 780
    pd.testing.assert_frame_equal(p_early, p_early2, check_exact=True)

    later = panel["signal_date"] > target
    assert bool(later.any())
    later2 = panel2["signal_date"] > target
    assert not np.allclose(
        panel.loc[later, INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        panel2.loc[later2, INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
    )

    # Future labels change materially once the future bars are altered, while the
    # current and earlier features above stay identical.  The feature path only
    # receives score rows, never labels, so labels cannot influence it.
    current = labels["signal_date"] == target
    current2 = labels2["signal_date"] == target
    # build_labels covers all 64 simulated securities, not just the 60 members.
    assert int(current.sum()) == 64
    assert not np.allclose(
        labels.loc[current, "forward_return"].to_numpy(dtype=float),
        labels2.loc[current2, "forward_return"].to_numpy(dtype=float),
    )
    early_labels = labels.loc[labels["signal_date"] <= target, "forward_return"].to_numpy(dtype=float)
    early_labels2 = labels2.loc[labels2["signal_date"] <= target, "forward_return"].to_numpy(dtype=float)
    assert not np.allclose(early_labels, early_labels2)
    assert np.isfinite(early_labels).all() and np.isfinite(early_labels2).all()
    # Extra sanity: the mutated labels are not accidentally still the old ones.
    assert not np.allclose(labels2.loc[current2, "forward_return"].to_numpy(dtype=float), 0.0)


# ---------------------------------------------------------------------------
# (c) Determinism, shuffle invariance, purity
# ---------------------------------------------------------------------------
def test_attach_is_deterministic_shuffle_invariant_and_pure() -> None:
    dates = pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31", "2020-04-30"])
    symbols = [f"T{i:02d}" for i in range(25)]
    frame = _frame(dates, symbols, seed=77, extra=True)
    frame = frame.sample(frac=1.0, random_state=9).reset_index(drop=True)
    original = frame.copy(deep=True)

    first = attach_interaction_feature(frame)
    second = attach_interaction_feature(frame)
    pd.testing.assert_frame_equal(first, second, check_exact=True)

    # Input is not mutated, extra columns and row order are preserved.
    pd.testing.assert_frame_equal(frame, original)
    assert INTERACTION_PCT_COLUMN not in frame.columns
    assert list(first.columns) == [*frame.columns, INTERACTION_PCT_COLUMN]
    assert first["symbol"].tolist() == frame["symbol"].tolist()
    assert first["signal_date"].tolist() == frame["signal_date"].tolist()
    assert first["note"].tolist() == ["keep-me"] * len(frame)
    assert np.isfinite(first[INTERACTION_PCT_COLUMN].to_numpy(dtype=float)).all()

    # Shuffle the rows: values aligned by (signal_date, symbol) are identical.
    shuffled = frame.sample(frac=1.0, random_state=123).reset_index(drop=True)
    third = attach_interaction_feature(shuffled)
    assert third["symbol"].tolist() == shuffled["symbol"].tolist()
    assert third["signal_date"].tolist() == shuffled["signal_date"].tolist()
    left = first.sort_values(["signal_date", "symbol"]).reset_index(drop=True)
    right = third.sort_values(["signal_date", "symbol"]).reset_index(drop=True)
    assert left["symbol"].tolist() == right["symbol"].tolist()
    np.testing.assert_array_equal(
        left[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        right[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
    )

    # Changing one signal date cannot affect other dates.
    changed = frame.copy(deep=True)
    last_date = dates[-1]
    mask = changed["signal_date"] == last_date
    # Flip only the momentum percentiles: 1 - pct reverses their ranks, so z(M)
    # flips sign while z(V) is unchanged and the interaction does change.
    changed.loc[mask, list(MOMENTUM_PCT_COLUMNS)] = 1.0 - changed.loc[
        mask, list(MOMENTUM_PCT_COLUMNS)
    ]
    fourth = attach_interaction_feature(changed)
    early = fourth.loc[fourth["signal_date"] < last_date].sort_values(["signal_date", "symbol"]).reset_index(drop=True)
    early_base = first.loc[first["signal_date"] < last_date].sort_values(["signal_date", "symbol"]).reset_index(drop=True)
    np.testing.assert_array_equal(
        early[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        early_base[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
    )
    assert not np.allclose(
        fourth.loc[fourth["signal_date"] == last_date, INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        first.loc[first["signal_date"] == last_date, INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
    )

    # The documented alias is the same function and an existing interaction
    # column is recomputed in the returned copy.
    assert compute_interaction_from_scores is attach_interaction_feature
    overwrite_input = frame.assign(**{INTERACTION_PCT_COLUMN: -999.0})
    overwritten = compute_interaction_from_scores(overwrite_input)
    np.testing.assert_allclose(
        overwritten[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        first[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        rtol=0.0,
        atol=0.0,
    )
    assert (overwrite_input[INTERACTION_PCT_COLUMN] == -999.0).all()


# ---------------------------------------------------------------------------
# z helper, clipping, zero variance, non-finite inputs
# ---------------------------------------------------------------------------
def test_zscore_cross_section_clips_at_three_for_large_cross_section() -> None:
    values = np.array([1.0] + [0.0] * 19)
    sd = float(values.std(ddof=1))
    z = zscore_cross_section(values, clip=3.0)
    assert z[0] == 3.0
    np.testing.assert_allclose(z[1:], np.full(19, -0.05 / sd), rtol=0.0, atol=1e-15)
    assert z.max() <= 3.0 and z.min() >= -3.0

    z_small = zscore_cross_section(values, clip=1.0)
    assert z_small[0] == 1.0
    np.testing.assert_allclose(z_small[1:], np.full(19, -0.05 / sd), rtol=0.0, atol=1e-15)

    z_tiny = zscore_cross_section(values, clip=0.1)
    np.testing.assert_allclose(z_tiny, np.array([0.1] + [-0.1] * 19), rtol=0.0, atol=1e-15)


def test_zscore_zero_variance_and_nonfinite_rules() -> None:
    np.testing.assert_array_equal(zscore_cross_section([0.5] * 6), np.zeros(6))
    np.testing.assert_array_equal(zscore_cross_section([0.5]), np.zeros(1))
    np.testing.assert_array_equal(zscore_cross_section([1.0, 1.0 + 1e-14, 1.0]), np.zeros(3))
    np.testing.assert_array_equal(
        zscore_cross_section([np.nan, np.inf, -np.inf]), np.zeros(3)
    )
    # Finite values define mean/std; non-finite rows receive zero.
    z = zscore_cross_section([1.0, 2.0, 3.0, np.nan, np.inf])
    np.testing.assert_allclose(z, np.array([-1.0, 0.0, 1.0, 0.0, 0.0]), rtol=0.0, atol=1e-15)
    # Zero is canonicalised (no -0.0).
    assert not np.signbit(z[z == 0.0]).any()


def test_nonfinite_percentile_components_get_zero_at_that_stage() -> None:
    frame = pd.DataFrame(
        {
            "signal_date": pd.Timestamp("2020-01-31"),
            "symbol": ["N1", "N2", "N3", "N4"],
            "MOM20_pct": [0.9, 0.7, 0.5, np.nan],
            "MOM60_pct": [0.9, 0.7, 0.5, np.nan],
            "MOM120_pct": [0.9, 0.7, 0.5, np.nan],
            "VOL20_pct": [0.9, 0.3, 0.7, 0.1],
            "VOL60_pct": [0.9, 0.3, 0.7, 0.1],
        }
    )
    out = attach_interaction_feature(frame)
    m = frame[list(MOMENTUM_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    v = frame[list(LOW_VOL_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    expected = _independent_z(_independent_z(m) * _independent_z(v))
    assert np.isnan(m[3])
    np.testing.assert_allclose(
        out[INTERACTION_PCT_COLUMN].to_numpy(dtype=float), expected, rtol=0.0, atol=1e-15
    )
    # N4 contributes z(M)=0, so its product is 0 and it still enters the final z.
    assert expected[3] != 0.0
    assert out["symbol"].tolist() == ["N1", "N2", "N3", "N4"]


# ---------------------------------------------------------------------------
# (d) Validation, empty and single-row handling
# ---------------------------------------------------------------------------
def test_attach_missing_columns_and_invalid_clip_raise_input_error() -> None:
    base = _frame(["2020-01-31"], ["A", "B"], seed=1)
    with pytest.raises(InputError):
        attach_interaction_feature("not a frame")  # type: ignore[arg-type]
    for col in ("signal_date", "symbol", *PCT_COLS):
        with pytest.raises(InputError, match=col):
            attach_interaction_feature(base.drop(columns=[col]))
    for clip in (0.0, -1.0, float("nan"), float("inf"), True, "bad"):
        with pytest.raises(InputError):
            attach_interaction_feature(base, clip=clip)  # type: ignore[arg-type]
    with pytest.raises(InputError):
        zscore_cross_section([[1.0, 2.0], [3.0, 4.0]])
    with pytest.raises(InputError):
        interaction_from_components([0.1, 0.2], [0.1])


def test_attach_duplicate_and_missing_key_values_raise_data_validation_error() -> None:
    base = _frame(["2020-01-31"], ["A", "B"], seed=2)
    duplicate = pd.concat([base, base.iloc[[0]]], ignore_index=True)
    with pytest.raises(DataValidationError, match="duplicate"):
        attach_interaction_feature(duplicate)

    # Duplicate after symbol whitespace normalisation is still a duplicate.
    tricky = base.copy()
    tricky.loc[1, "symbol"] = " A "
    with pytest.raises(DataValidationError, match="duplicate"):
        attach_interaction_feature(tricky)

    missing_symbol = base.copy()
    missing_symbol.loc[1, "symbol"] = None
    with pytest.raises(DataValidationError):
        attach_interaction_feature(missing_symbol)

    empty_symbol = base.copy()
    empty_symbol.loc[1, "symbol"] = "   "
    with pytest.raises(DataValidationError):
        attach_interaction_feature(empty_symbol)

    missing_date = base.copy()
    missing_date.loc[1, "signal_date"] = pd.NaT
    with pytest.raises(DataValidationError):
        attach_interaction_feature(missing_date)

    # Same symbols on different dates are of course allowed.
    two_dates = _frame(["2020-01-31", "2020-02-28"], ["A", "B"], seed=3)
    out = attach_interaction_feature(two_dates)
    assert len(out) == 4 and out["signal_date"].nunique() == 2


def test_attach_empty_and_single_row_cross_sections() -> None:
    empty = pd.DataFrame(
        {
            "signal_date": pd.Series([], dtype="datetime64[ns]"),
            "symbol": pd.Series([], dtype="object"),
            **{col: pd.Series([], dtype="float64") for col in PCT_COLS},
        }
    )
    out = attach_interaction_feature(empty)
    assert len(out) == 0
    assert list(out.columns) == [*empty.columns, INTERACTION_PCT_COLUMN]
    assert out[INTERACTION_PCT_COLUMN].dtype == np.dtype("float64")
    assert INTERACTION_PCT_COLUMN not in empty.columns

    single = pd.DataFrame(
        {
            "signal_date": [pd.Timestamp("2020-01-31")],
            "symbol": ["ONLY"],
            "MOM20_pct": [0.8],
            "MOM60_pct": [0.6],
            "MOM120_pct": [0.4],
            "VOL20_pct": [0.9],
            "VOL60_pct": [0.1],
        }
    )
    single_out = attach_interaction_feature(single)
    assert single_out.loc[0, INTERACTION_PCT_COLUMN] == 0.0

    # Two-stock cross-sections always have a constant product (z(M) and z(V)
    # each take only +/-a), so the final z is zero by definition.
    two = pd.DataFrame(
        {
            "signal_date": [pd.Timestamp("2020-02-28")] * 2,
            "symbol": ["A", "B"],
            "MOM20_pct": [0.8, 0.2],
            "MOM60_pct": [0.8, 0.2],
            "MOM120_pct": [0.8, 0.2],
            "VOL20_pct": [0.2, 0.8],
            "VOL60_pct": [0.2, 0.8],
        }
    )
    np.testing.assert_array_equal(
        attach_interaction_feature(two)[INTERACTION_PCT_COLUMN].to_numpy(dtype=float),
        np.zeros(2),
    )

    three = pd.DataFrame(
        {
            "signal_date": [pd.Timestamp("2020-03-31")] * 3,
            "symbol": ["A", "B", "C"],
            "MOM20_pct": [0.9, 0.5, 0.1],
            "MOM60_pct": [0.9, 0.5, 0.1],
            "MOM120_pct": [0.9, 0.5, 0.1],
            "VOL20_pct": [0.9, 0.5, 0.1],
            "VOL60_pct": [0.9, 0.5, 0.1],
        }
    )
    three_out = attach_interaction_feature(three)
    m = three[list(MOMENTUM_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    v = three[list(LOW_VOL_PCT_COLUMNS)].mean(axis=1).to_numpy(dtype=float)
    expected = _independent_z(_independent_z(m) * _independent_z(v))
    assert np.abs(expected).max() > 1.0
    np.testing.assert_allclose(
        three_out[INTERACTION_PCT_COLUMN].to_numpy(dtype=float), expected, rtol=0.0, atol=1e-15
    )


# ---------------------------------------------------------------------------
# (e) 64-security generator vs 60-security eligible pool diagnostic artifact
# ---------------------------------------------------------------------------
def test_scope_artifact_documents_64_vs_60_difference() -> None:
    for path in (SCOPE_CSV, SCOPE_SYMBOL_CSV, SCOPE_JSON):
        assert path.exists(), f"missing scope diagnostic artifact: {path}"
    summary = json.loads(SCOPE_JSON.read_text(encoding="utf-8"))
    per_date = pd.read_csv(SCOPE_CSV)
    symbols = pd.read_csv(SCOPE_SYMBOL_CSV)

    assert summary["seed"] == 501 and summary["scenario"] == "nonlinear"
    assert summary["strength"] == pytest.approx(0.02)
    assert summary["dgp_universe_size"] == 64
    assert summary["n_active_members_min"] == summary["n_active_members_max"] == 60
    assert summary["n_eligible_min"] == summary["n_eligible_max"] == 60
    assert summary["n_signal_dates"] == 16
    assert per_date["n_dgp_universe"].eq(64).all()
    assert per_date["n_active_members"].eq(60).all()
    assert per_date["n_eligible"].eq(60).all()
    assert per_date["n_non_members"].eq(4).all()
    assert per_date["n_eligible_not_member"].eq(0).all()
    assert per_date["n_members_not_eligible"].eq(0).all()

    metrics = summary["metrics"]
    assert metrics["pearson_mean"] == pytest.approx(float(per_date["pearson"].mean()), abs=1e-15)
    assert metrics["spearman_mean"] == pytest.approx(float(per_date["spearman"].mean()), abs=1e-15)
    assert metrics["top30_overlap_min"] == int(per_date["top30_overlap"].min()) == 28
    assert metrics["top30_overlap_mean"] == pytest.approx(float(per_date["top30_overlap"].mean()), abs=1e-15)
    assert metrics["n_dates_top30_overlap_below_30"] == int((per_date["top30_overlap"] < 30).sum())
    assert metrics["n_dates_top30_overlap_below_30"] == 15
    assert metrics["pearson_min"] < 0.995 and metrics["pearson_mean"] > 0.995
    assert metrics["max_abs_diff_max"] == pytest.approx(0.6634110834, abs=1e-9)
    assert metrics["pool60_recompute_vs_c2_max_abs"] == 0.0
    assert per_date["pool60_recompute_vs_c2_max_abs"].eq(0.0).all()
    worst_idx = per_date["max_abs_diff"].idxmax()
    assert summary["worst_date"]["signal_date"] == per_date.loc[worst_idx, "signal_date"] == "2020-01-31"

    # The same nonlinear formula on the 60-security pool equals the production C2
    # feature; the 64-security generator drift is close but not identical.
    assert summary["price_precision"]["bars_close_equals_adj_close"] is True
    assert summary["price_precision"]["replay_close_max_abs_diff_after_rounding"] == 0.0
    assert summary["price_precision"]["replay_open_max_abs_diff_after_rounding"] == 0.0

    assert len(symbols) == 64 and symbols["symbol"].nunique() == 64
    assert int(symbols["is_active_member"].sum()) == 60
    assert int(symbols["in_eligible_pool"].sum()) == 60
    non_members = symbols.loc[~symbols["in_eligible_pool"]]
    assert sorted(non_members["symbol"].tolist()) == summary["non_member_symbols_worst_date"]
    assert non_members["c2_interaction"].isna().all()
    assert non_members["dgp_style_pool60"].isna().all()
    assert np.isfinite(non_members["z_dgp_latent"].to_numpy(dtype=float)).all()

    members = symbols.loc[symbols["in_eligible_pool"]].copy()
    assert np.isfinite(members["c2_interaction"].to_numpy(dtype=float)).all()
    np.testing.assert_allclose(
        members["dgp_style_pool60"].to_numpy(dtype=float),
        members["c2_interaction"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-15,
    )
    pearson = float(np.corrcoef(members["z_dgp_latent"], members["c2_interaction"])[0, 1])
    assert pearson == pytest.approx(summary["worst_date"]["pearson"], abs=1e-12)
    overlap = int((members["top30_dgp_eligible"] & members["top30_c2"]).sum())
    assert overlap == summary["worst_date"]["top30_overlap"] == 29
    assert int(members["top30_dgp_eligible"].sum()) == 30
    assert int(members["top30_c2"].sum()) == 30

