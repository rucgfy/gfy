"""Acceptance tests for the QuantLab model layer (Module C).

Covers the contract requirements that matter most for research validity:

* purged walk-forward folds: training candidates are purged at
  ``validation_start = (Y-1)-01-01 00:00`` (taskbook 8.1, so Nov/Dec Y-2
  labels never enter training), validation candidates at
  ``fit_asof = Y-01-01 00:00`` (December validation labels are not admitted);
  resolved-delisting labels are valid;
* validation label-only model selection (immature validation labels never
  influence selection or predictions);
* test-label independence (mutating / dropping / adding test labels leaves
  predictions bit-identical; every test-year score-panel row is scored);
* deterministic same-input predictions (including shuffled row order);
* hyperparameter selection by validation mean monthly Spearman Rank IC, ties
  going to the earlier grid entry, and unestimable folds never falling back
  to test labels;
* real sklearn Pipeline / deterministic LightGBM parameters;
* clear ``InputError`` for a missing ``<factor>_pct`` column.

All frames are small synthetic fixtures built inside the tests; no generated
data under ``data/`` and no demo run artifacts are required.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.errors import InputError
from quantlab.models import (
    EVALUABLE_LABEL_STATUSES,
    FOLD_AUDIT_COLUMNS,
    MODEL_TRIAL_COLUMNS,
    PREDICTION_COLUMNS,
    make_folds,
    make_lgbm_regressor,
    make_ridge_pipeline,
    monthly_rank_ic,
    run_model_cv,
    select_top_k,
)


TZ = "Asia/Shanghai"
FACTORS = ["MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"]
PCT_COLS = [f"{f}_pct" for f in FACTORS]
SYMBOLS = [f"S{i:02d}" for i in range(20)]


# ---------------------------------------------------------------------------
# Synthetic data builders
# ---------------------------------------------------------------------------


def make_config(
    *,
    factors: list[str] | None = None,
    models: list[str] | None = None,
    ridge_alphas: list[float] | None = None,
    lgbm_num_leaves: list[int] | None = None,
) -> dict:
    """Minimal effective configuration (mirrors validated demo config values)."""

    factor_list = list(FACTORS if factors is None else factors)
    return {
        "seed": 42,
        "timezone": TZ,
        "factors": factor_list,
        "signs": [1] * len(factor_list),
        "models": ["ridge", "lightgbm"] if models is None else list(models),
        "models_config": {
            "ridge_alphas": [0.1, 1.0, 10.0] if ridge_alphas is None else list(ridge_alphas),
            "lgbm_num_leaves": [7, 15] if lgbm_num_leaves is None else list(lgbm_num_leaves),
            "lgbm_n_estimators": 100,
            "lgbm_learning_rate": 0.05,
            "lgbm_random_state": 42,
            "lgbm_n_jobs": 1,
            "lgbm_deterministic": True,
            "lgbm_force_col_wise": True,
        },
    }


def label_end_for(sig: pd.Timestamp, months_ahead: int = 2) -> pd.Timestamp:
    """Maturity at 09:30 on the first day two calendar months after the signal.

    For month-end signals this mimics the next-next-entry open: January ->
    March 1, October -> December 1, November -> January 1 09:30 of next year
    (after the January 1 00:00 fit cutoff), December -> February 1.
    """

    total = int(sig.year) * 12 + (int(sig.month) - 1) + months_ahead
    year, month0 = divmod(total, 12)
    return pd.Timestamp(
        year=year, month=month0 + 1, day=1, hour=9, minute=30, tz=TZ
    )


BASELINE_PLAN = (
    [(2018, month) for month in range(1, 13)]
    + [(2019, month) for month in range(1, 13)]
    + [(2020, month) for month in range(1, 7)]
)


def build_panel(
    plan: list[tuple[int, int]] | None = None,
    *,
    symbols: list[str] | None = None,
    seed: int = 7,
    noise: float = 0.7,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build an 8-factor score panel and its labels with a learnable signal.

    Only ``2018`` exists among the 2020 fold's training-candidate years
    (2015-2018), ``2019`` is the validation year and ``2020`` (Jan-Jun) is the
    test year.  Returns may be negative; they are forward returns, not prices.
    """

    symbols = list(SYMBOLS if symbols is None else symbols)
    plan = BASELINE_PLAN if plan is None else plan
    rng = np.random.default_rng(seed)
    score_rows: list[dict] = []
    label_rows: list[dict] = []
    for year, month in plan:
        sig = pd.Timestamp(year=year, month=month, day=28)
        raw = pd.DataFrame(
            rng.normal(size=(len(symbols), len(FACTORS))), columns=FACTORS
        )
        pct = raw.rank(method="average", pct=True)
        signal = (
            0.5 * pct["MOM20"].to_numpy()
            - 0.4 * pct["MOM60"].to_numpy()
            + 0.3 * pct["MOM120"].to_numpy()
        )
        fwd = signal + rng.normal(0.0, noise, size=len(symbols))
        for i, symbol in enumerate(symbols):
            row = {"signal_date": sig, "symbol": symbol}
            row.update({f"{f}_pct": float(pct[f].iloc[i]) for f in FACTORS})
            score_rows.append(row)
            label_rows.append(
                {
                    "signal_date": sig,
                    "symbol": symbol,
                    "label_end": label_end_for(sig),
                    "forward_return": float(fwd[i]),
                    "label_status": "ok",
                }
            )
    return pd.DataFrame(score_rows), pd.DataFrame(label_rows)


@pytest.fixture(scope="module")
def baseline() -> dict:
    """One-fold (2020) baseline run reused by several read-only tests."""

    config = make_config()
    score, labels = build_panel()
    folds = make_folds(labels, config, years=[2020])
    predictions, trials, audit = run_model_cv(score, labels, folds, config)
    return {
        "config": config,
        "score": score,
        "labels": labels,
        "folds": folds,
        "predictions": predictions,
        "trials": trials,
        "audit": audit,
    }


# ---------------------------------------------------------------------------
# Independent test-side helpers (do not call the production selection code)
# ---------------------------------------------------------------------------


def first_argmax_index(values: list[float] | np.ndarray, tol: float = 1e-12) -> int:
    """First index attaining the maximum (later value must beat by > tol)."""

    best_index = 0
    best_value = float(values[0])
    for i, value in enumerate(values):
        if float(value) > best_value + tol:
            best_index = i
            best_value = float(value)
    return best_index


def independent_monthly_ic(frame: pd.DataFrame, min_pairs: int = 5) -> np.ndarray:
    """Monthly Spearman ICs via scipy, omitting invalid months."""

    from scipy.stats import spearmanr

    work = frame.copy()
    work["month"] = pd.to_datetime(work["signal_date"]).dt.strftime("%Y-%m")
    ics: list[float] = []
    for _, group in work.groupby("month", sort=True):
        if len(group) < min_pairs:
            continue
        scores = group["score"].to_numpy(dtype=float)
        returns = group["forward_return"].to_numpy(dtype=float)
        if np.unique(scores).size < 2 or np.unique(returns).size < 2:
            continue
        ic = float(spearmanr(scores, returns).statistic)
        if np.isfinite(ic):
            ics.append(ic)
    return np.asarray(ics, dtype=float)


def expected_used_frame(
    keys: list[tuple[pd.Timestamp, str]],
    labels: pd.DataFrame,
    score: pd.DataFrame,
    cutoff: pd.Timestamp,
) -> pd.DataFrame:
    """Re-derive the feature-complete frame for keys, keeping ``label_end < cutoff``.

    The contract's cutoff is ``validation_start`` for training keys and
    ``fit_asof`` for validation keys.
    """

    key_frame = pd.DataFrame(list(keys), columns=["signal_date", "symbol"])
    merged = key_frame.merge(
        labels, on=["signal_date", "symbol"], how="left", validate="one_to_one"
    )
    merged = merged.loc[
        merged["label_status"].isin(EVALUABLE_LABEL_STATUSES)
        & merged["label_end"].notna()
        & (merged["label_end"] < cutoff)
    ]
    merged = merged.merge(
        score[["signal_date", "symbol", *PCT_COLS]],
        on=["signal_date", "symbol"],
        how="inner",
        validate="one_to_one",
    )
    merged["forward_return"] = merged["forward_return"].astype(float)
    merged = merged.loc[np.isfinite(merged["forward_return"].to_numpy(dtype=float))]
    return merged.sort_values(["signal_date", "symbol"]).reset_index(drop=True)


def rows_for_year(score: pd.DataFrame, year: int) -> pd.DataFrame:
    return (
        score.loc[score["signal_date"].dt.year == year]
        .sort_values(["signal_date", "symbol"])
        .reset_index(drop=True)
    )


def selected_trial(trials: pd.DataFrame, model_id: str) -> pd.Series:
    rows = trials.loc[(trials["model_id"] == model_id) & (trials["selected"])]
    assert len(rows) == 1, f"expected exactly one selected {model_id} candidate"
    return rows.iloc[0]


# ---------------------------------------------------------------------------
# Fold construction
# ---------------------------------------------------------------------------


def _monthly_labels(years: range) -> pd.DataFrame:
    rows = []
    for year in years:
        for month in (1, 6, 12):
            sig = pd.Timestamp(year=year, month=month, day=28)
            for symbol in ("A", "B", "C"):
                rows.append(
                    {
                        "signal_date": sig,
                        "symbol": symbol,
                        "label_end": label_end_for(sig),
                        "forward_return": 0.01,
                        "label_status": "ok",
                    }
                )
    return pd.DataFrame(rows)


def test_make_folds_default_years_structure_and_2025_holdout() -> None:
    config = make_config()
    labels = _monthly_labels(range(2014, 2026))

    folds = make_folds(labels, config)
    assert [fold["test_year"] for fold in folds] == [2020, 2021, 2022, 2023, 2024]
    assert EVALUABLE_LABEL_STATUSES == ("ok", "delisted_settlement")

    label_indexed = labels.set_index(["signal_date", "symbol"])
    assert not label_indexed.index.has_duplicates

    for fold in folds:
        year = fold["test_year"]
        assert fold["train_years"] == [year - 5, year - 4, year - 3, year - 2]
        assert fold["val_year"] == year - 1
        assert fold["fit_asof"] == pd.Timestamp(year=year, month=1, day=1, tz=TZ)
        assert fold["fit_asof"].tz is not None
        assert fold["fit_asof"].hour == 0 and fold["fit_asof"].minute == 0
        assert fold["validation_start"] == pd.Timestamp(year=year - 1, month=1, day=1, tz=TZ)
        assert fold["audit"]["validation_start"] == fold["validation_start"]

        for key in ("train_keys", "val_keys", "test_keys"):
            keys = fold[key]
            assert keys == sorted(set(keys)), f"{key} must be sorted unique tuples"
            assert all(isinstance(k, tuple) and len(k) == 2 for k in keys)
        # No label may appear in two splits of the same fold.
        assert not (set(fold["train_keys"]) & set(fold["val_keys"]))
        assert not (set(fold["train_keys"]) & set(fold["test_keys"]))
        assert not (set(fold["val_keys"]) & set(fold["test_keys"]))

        for key in fold["train_keys"]:
            row = label_indexed.loc[key]
            assert key[0].year in fold["train_years"]
            assert row["label_status"] in EVALUABLE_LABEL_STATUSES
            # Taskbook 8.1: training labels mature before the validation year.
            assert row["label_end"] < fold["validation_start"]
        for key in fold["val_keys"]:
            row = label_indexed.loc[key]
            assert key[0].year == fold["val_year"]
            assert row["label_status"] in EVALUABLE_LABEL_STATUSES
            assert row["label_end"] < fold["fit_asof"]
        for key in fold["test_keys"]:
            assert key[0].year == year

        audit = fold["audit"]
        assert audit["train_rows"] == len(fold["train_keys"])
        assert audit["val_rows"] == len(fold["val_keys"])
        assert audit["test_rows"] == len(fold["test_keys"])
        assert audit["train_candidate_rows"] == audit["train_rows"] + audit["train_excluded_rows"]
        assert audit["val_candidate_rows"] == audit["val_rows"] + audit["val_excluded_rows"]
        assert audit["train_months"] == len({(k[0].year, k[0].month) for k in fold["train_keys"]})
        assert audit["val_months"] == len({(k[0].year, k[0].month) for k in fold["val_keys"]})
        # Excluded labels are partitioned into four exclusive categories.
        assert audit["train_excluded_rows"] == (
            audit["train_excluded_unmatured_rows"]
            + audit["train_excluded_overlap_validation_rows"]
            + audit["train_excluded_missing_label_end_rows"]
            + audit["train_excluded_invalid_status_rows"]
        )
        assert audit["val_excluded_rows"] == (
            audit["val_excluded_unmatured_rows"]
            + audit["val_excluded_missing_label_end_rows"]
            + audit["val_excluded_invalid_status_rows"]
        )
        assert audit["excluded_rows"] == (
            audit["excluded_unmatured_rows"]
            + audit["excluded_overlap_validation_rows"]
            + audit["excluded_missing_label_end_rows"]
            + audit["excluded_invalid_status_rows"]
        )
        if fold["train_keys"]:
            assert audit["train_max_label_end"] < fold["validation_start"]
        if fold["val_keys"]:
            assert audit["val_max_label_end"] < fold["fit_asof"]

    # 2020 fold: 2019 December (matures 2020-02-01) is not usable validation;
    # 2018 November/December labels mature during 2019 and are not usable
    # training candidates either (validation_start = 2019-01-01).
    first = folds[0]
    assert first["validation_start"] == pd.Timestamp(year=2019, month=1, day=1, tz=TZ)
    assert first["audit"]["val_rows"] == 6  # Jan + Jun, 3 symbols
    assert first["audit"]["val_excluded_unmatured_rows"] == 3  # Dec, 3 symbols
    assert first["audit"]["val_excluded_unmatured_months"] == 1
    assert (pd.Timestamp("2019-12-28"), "A") not in set(first["val_keys"])
    assert (pd.Timestamp("2019-06-28"), "A") in set(first["val_keys"])
    # Train candidates: 2018 Jan+Jun+Dec x 3 symbols; Dec 2018 excluded.
    assert first["audit"]["train_rows"] == 33
    assert first["audit"]["train_candidate_rows"] == 36
    assert first["audit"]["train_excluded_overlap_validation_rows"] == 3
    assert first["audit"]["train_excluded_overlap_validation_months"] == 1
    assert first["audit"]["train_excluded_unmatured_rows"] == 0
    assert (pd.Timestamp("2018-12-28"), "A") not in set(first["train_keys"])
    assert (pd.Timestamp("2018-06-28"), "A") in set(first["train_keys"])
    assert first["audit"]["train_max_label_end"] == label_end_for(pd.Timestamp("2018-06-28"))

    # 2025 is the independent holdout and is produced only when asked for.
    assert 2025 not in [fold["test_year"] for fold in folds]
    holdout = make_folds(labels, config, years=[2025])
    assert len(holdout) == 1
    fold = holdout[0]
    assert fold["test_year"] == 2025
    assert fold["train_years"] == [2020, 2021, 2022, 2023]
    assert fold["val_year"] == 2024
    assert fold["fit_asof"] == pd.Timestamp(year=2025, month=1, day=1, tz=TZ)
    assert fold["validation_start"] == pd.Timestamp(year=2024, month=1, day=1, tz=TZ)
    assert fold["train_keys"] and fold["val_keys"] and fold["test_keys"]
    for key in fold["train_keys"]:
        assert key[0].year in (2020, 2021, 2022, 2023)
    for key in fold["val_keys"]:
        assert key[0].year == 2024
    for key in fold["test_keys"]:
        assert key[0].year == 2025
    # 2024 December label matures 2025-02-01, after the 2025-01-01 cutoff.
    assert (pd.Timestamp("2024-12-28"), "A") not in set(fold["val_keys"])
    assert fold["audit"]["val_excluded_unmatured_rows"] == 3
    # 2023 December label matures 2024-02-01, during validation 2024: it is
    # known at fit_asof but must not be a training candidate (taskbook 8.1).
    assert (pd.Timestamp("2023-12-28"), "A") not in set(fold["train_keys"])
    assert fold["audit"]["train_excluded_overlap_validation_rows"] == 3
    assert fold["audit"]["train_excluded_overlap_validation_months"] == 1
    assert fold["audit"]["train_max_label_end"] < fold["validation_start"]
    # Asking for both years keeps chronological fold order.
    both = make_folds(labels, config, years=[2025, 2020])
    assert [f["test_year"] for f in both] == [2020, 2025]

    # Test-year labels that are unresolved are still listed in test_keys (all
    # signals in the test year, audit only) but are not counted as evaluable.
    partial = labels.copy(deep=True)
    partial.loc[(partial["signal_date"].dt.year == 2024) & (partial["signal_date"].dt.month == 12), "label_status"] = "missing_exit"
    partial.loc[(partial["signal_date"].dt.year == 2024) & (partial["signal_date"].dt.month == 12), "label_end"] = pd.NaT
    partial_folds = make_folds(partial, config, years=[2024, 2025])
    fold_2024 = next(f for f in partial_folds if f["test_year"] == 2024)
    assert fold_2024["audit"]["test_rows"] == 9
    assert fold_2024["audit"]["test_evaluable_rows"] == 6  # 2024 Jan + Jun only
    assert fold_2024["audit"]["test_excluded_invalid_status_rows"] == 3
    assert len(fold_2024["test_keys"]) == 9  # includes the 3 non-evaluable keys
    fold_2025 = next(f for f in partial_folds if f["test_year"] == 2025)
    assert fold_2025["audit"]["val_rows"] == 6
    assert fold_2025["audit"]["val_excluded_invalid_status_rows"] == 3
    assert fold_2025["audit"]["val_candidate_rows"] == 9
    # 2023 December remains excluded from training as validation overlap.
    assert fold_2025["audit"]["train_excluded_overlap_validation_rows"] == 3


def test_fold_purge_boundary_and_audit_counts() -> None:
    """Taskbook 8.1 training purge + strict validation boundary and audit identities."""

    config = make_config()
    rows: list[dict] = []

    def add(sig: str, symbol: str, end, status: str = "ok", ret: float = 0.01) -> None:
        rows.append(
            {
                "signal_date": pd.Timestamp(sig),
                "symbol": symbol,
                "label_end": end,
                "label_status": status,
                "forward_return": ret,
            }
        )

    # --- training-candidate 2018: matured, valid labels --------------------
    for symbol in ("T1", "T2"):
        for month in (1, 6, 12):
            sig = pd.Timestamp(year=2018, month=month, day=28)
            add(str(sig.date()), symbol, label_end_for(sig))
    # resolved delisting: valid evaluable status (research-layer update)
    add("2018-06-28", "T_DELISTED", label_end_for(pd.Timestamp("2018-06-28")), "delisted_settlement")
    # an "ok" training label that matures after the 2020-01-01 cutoff: purged
    add("2018-12-28", "T_LATE", pd.Timestamp(year=2020, month=1, day=2, hour=9, minute=30, tz=TZ))
    # unresolved delisting: NaT end and non-evaluable status: excluded
    add("2018-03-28", "T_UNRESOLVED", pd.NaT, "delisting_unresolved")
    # another non-evaluable status with a real label_end: still excluded
    add("2018-04-28", "T_BADSTATUS", pd.Timestamp(year=2018, month=6, day=1, hour=9, minute=30, tz=TZ), "missing_exit")

    # --- validation-candidate 2019 -----------------------------------------
    for month in range(1, 13):
        sig = pd.Timestamp(year=2019, month=month, day=28)
        add(str(sig.date()), "V1", label_end_for(sig))
    # December 2019 label matures 2020-02-01: not usable validation
    add("2019-12-28", "V_DEC", label_end_for(pd.Timestamp("2019-12-28")))
    # boundary: label_end == fit_asof must NOT be admitted (strict '<')
    add("2019-11-28", "V_BOUNDARY", pd.Timestamp(year=2020, month=1, day=1, tz=TZ))

    # --- test-year 2020 -----------------------------------------------------
    add("2020-01-28", "E_OK", pd.Timestamp(year=2020, month=3, day=1, hour=9, minute=30, tz=TZ))
    add("2020-01-28", "E_UNRESOLVED", pd.NaT, "delisting_unresolved")
    add("2020-02-28", "E_MISSING", pd.NaT, "missing_exit")
    add("2020-02-28", "E_OK_NAT", pd.NaT, "ok")

    labels = pd.DataFrame(rows)
    fold = make_folds(labels, config, years=[2020])[0]
    fit_asof = pd.Timestamp(year=2020, month=1, day=1, tz=TZ)
    validation_start = pd.Timestamp(year=2019, month=1, day=1, tz=TZ)
    assert fold["fit_asof"] == fit_asof
    assert fold["validation_start"] == validation_start
    assert fold["audit"]["validation_start"] == validation_start
    assert fold["train_years"] == [2015, 2016, 2017, 2018]
    assert fold["val_year"] == 2019

    train_set = set(fold["train_keys"])
    val_set = set(fold["val_keys"])

    # Dec 2018 label matures 2019-02-01, *after* validation_start 2019-01-01:
    # although it is known before fit_asof, taskbook 8.1 excludes it from the
    # training candidates because its holding period overlaps validation.
    assert (pd.Timestamp("2018-12-28"), "T1") not in train_set
    assert (pd.Timestamp("2018-12-28"), "T2") not in train_set
    # Jan/Jun 2018 labels mature before validation_start -> admitted.
    assert (pd.Timestamp("2018-01-28"), "T1") in train_set
    assert (pd.Timestamp("2018-06-28"), "T1") in train_set
    # Resolved delisting is evaluable and matured -> admitted.
    assert (pd.Timestamp("2018-06-28"), "T_DELISTED") in train_set
    # Purged / excluded training rows.
    assert (pd.Timestamp("2018-12-28"), "T_LATE") not in train_set
    assert (pd.Timestamp("2018-03-28"), "T_UNRESOLVED") not in train_set
    assert (pd.Timestamp("2018-04-28"), "T_BADSTATUS") not in train_set

    # Validation admits Jan-Oct (label_end 2019-03-01 .. 2019-12-01) only.
    expected_val = {(pd.Timestamp(year=2019, month=m, day=28), "V1") for m in range(1, 11)}
    assert val_set == expected_val
    # December 2019 (matures 2020-02-01) is not used for validation.
    assert (pd.Timestamp("2019-12-28"), "V1") not in val_set
    assert (pd.Timestamp("2019-12-28"), "V_DEC") not in val_set
    # Equality at the boundary is excluded (strict '<').
    assert (pd.Timestamp("2019-11-28"), "V_BOUNDARY") not in val_set

    # test_keys = every signal in the test year (all four rows here).
    expected_test = {
        (pd.Timestamp("2020-01-28"), "E_OK"),
        (pd.Timestamp("2020-01-28"), "E_UNRESOLVED"),
        (pd.Timestamp("2020-02-28"), "E_MISSING"),
        (pd.Timestamp("2020-02-28"), "E_OK_NAT"),
    }
    assert set(fold["test_keys"]) == expected_test
    assert fold["test_keys"] == sorted(fold["test_keys"])

    # Every admitted training label is evaluable and strictly before
    # validation_start; every admitted validation label strictly before fit_asof.
    indexed = labels.set_index(["signal_date", "symbol"])
    for key in train_set:
        row = indexed.loc[key]
        assert row["label_status"] in EVALUABLE_LABEL_STATUSES
        assert pd.notna(row["label_end"]) and row["label_end"] < validation_start
    for key in val_set:
        row = indexed.loc[key]
        assert row["label_status"] in EVALUABLE_LABEL_STATUSES
        assert pd.notna(row["label_end"]) and row["label_end"] < fit_asof

    audit = fold["audit"]
    assert audit["train_candidate_rows"] == 10
    assert audit["train_rows"] == 5  # T1/T2 Jan+Jun + T_DELISTED
    assert audit["train_months"] == 2
    assert audit["train_symbols"] == 3
    assert audit["train_candidate_months"] == 5  # 2018-01,03,04,06,12
    assert audit["train_excluded_rows"] == 5
    assert audit["train_excluded_unmatured_rows"] == 1  # T_LATE (>= fit_asof)
    assert audit["train_excluded_unmatured_months"] == 1
    # T1/T2 Dec 2018: matured before fit_asof but during validation (overlap).
    assert audit["train_excluded_overlap_validation_rows"] == 2
    assert audit["train_excluded_overlap_validation_months"] == 1
    # T_UNRESOLVED has an invalid status (and NaT end): status is the primary
    # exclusion reason, so missing-label-end counts only valid-status rows.
    assert audit["train_excluded_missing_label_end_rows"] == 0
    assert audit["train_excluded_invalid_status_rows"] == 2  # T_UNRESOLVED, T_BADSTATUS
    assert audit["train_max_label_end"] == label_end_for(pd.Timestamp("2018-06-28"))
    assert audit["train_max_label_end"] < validation_start

    assert audit["val_candidate_rows"] == 14
    assert audit["val_rows"] == 10
    assert audit["val_months"] == 10
    assert audit["val_symbols"] == 1
    # V1 November + V1 December + V_DEC + V_BOUNDARY are all excluded (4).
    assert audit["val_excluded_rows"] == 4
    assert audit["val_excluded_unmatured_rows"] == 4
    assert audit["val_excluded_unmatured_months"] == 2  # 2019-11 and 2019-12
    assert audit["val_excluded_missing_label_end_rows"] == 0
    assert audit["val_excluded_invalid_status_rows"] == 0
    assert audit["val_max_label_end"] == label_end_for(pd.Timestamp("2019-10-28"))
    assert audit["val_max_label_end"] < fit_asof

    assert audit["test_rows"] == 4
    assert audit["test_months"] == 2
    assert audit["test_symbols"] == 4
    assert audit["test_evaluable_rows"] == 1  # only E_OK has valid status + end
    assert audit["test_evaluable_months"] == 1
    assert audit["test_evaluable_symbols"] == 1
    assert audit["test_excluded_rows"] == 3
    assert audit["test_excluded_invalid_status_rows"] == 2
    assert audit["test_excluded_missing_label_end_rows"] == 1

    assert audit["excluded_rows"] == 9  # 5 train + 4 validation
    assert audit["excluded_months"] == 5  # 2018-03,04,12 + 2019-11,12
    # T_LATE + V1 Nov + V1 Dec + V_DEC + V_BOUNDARY
    assert audit["excluded_unmatured_rows"] == 5
    assert audit["excluded_unmatured_months"] == 3
    # T1/T2 Dec 2018 only.
    assert audit["excluded_overlap_validation_rows"] == 2
    assert audit["excluded_overlap_validation_months"] == 1
    assert audit["excluded_missing_label_end_rows"] == 0
    assert audit["excluded_invalid_status_rows"] == 2  # T_UNRESOLVED, T_BADSTATUS

    # Identity: candidates = admitted + excluded, with excluded fully split
    # into unmatured | validation-overlap | missing label_end | invalid status.
    assert audit["train_candidate_rows"] == (
        audit["train_rows"]
        + audit["train_excluded_unmatured_rows"]
        + audit["train_excluded_overlap_validation_rows"]
        + audit["train_excluded_missing_label_end_rows"]
        + audit["train_excluded_invalid_status_rows"]
    )
    assert audit["val_candidate_rows"] == (
        audit["val_rows"]
        + audit["val_excluded_unmatured_rows"]
        + audit["val_excluded_missing_label_end_rows"]
        + audit["val_excluded_invalid_status_rows"]
    )
    assert audit["val_excluded_rows"] == (
        audit["val_excluded_unmatured_rows"]
        + audit["val_excluded_missing_label_end_rows"]
        + audit["val_excluded_invalid_status_rows"]
    )
    assert audit["excluded_rows"] == (
        audit["excluded_unmatured_rows"]
        + audit["excluded_overlap_validation_rows"]
        + audit["excluded_missing_label_end_rows"]
        + audit["excluded_invalid_status_rows"]
    )
    assert audit["test_rows"] == (
        audit["test_evaluable_rows"]
        + audit["test_excluded_invalid_status_rows"]
        + audit["test_excluded_missing_label_end_rows"]
    )


def test_make_folds_missing_label_columns_raise_input_error() -> None:
    labels = _monthly_labels(range(2018, 2021))
    with pytest.raises(InputError) as excinfo:
        make_folds(labels.drop(columns=["label_end"]), make_config())
    assert "label_end" in str(excinfo.value)
    assert "labels" in str(excinfo.value)

    duplicate = pd.concat([labels, labels.iloc[[0]]], ignore_index=True)
    with pytest.raises(InputError) as excinfo:
        make_folds(duplicate, make_config())
    assert "duplicate" in str(excinfo.value).lower()

    with pytest.raises(InputError):
        make_folds(labels, make_config(), years=["not-a-year"])


# ---------------------------------------------------------------------------
# Validation isolation and test-label independence
# ---------------------------------------------------------------------------


def test_validation_only_uses_prior_realized_labels(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]
    fold = folds[0]
    fit_asof = fold["fit_asof"]

    val_mask = labels["signal_date"].dt.year == 2019
    mature_mask = val_mask & labels["label_end"].notna() & (labels["label_end"] < fit_asof)
    immature_mask = val_mask & ~mature_mask

    assert int(immature_mask.sum()) == 40  # Nov + Dec 2019, 20 symbols each
    assert set(zip(labels.loc[immature_mask, "signal_date"], labels.loc[immature_mask, "symbol"])).isdisjoint(
        set(fold["val_keys"])
    )
    assert set(zip(labels.loc[mature_mask, "signal_date"], labels.loc[mature_mask, "symbol"])) == set(
        fold["val_keys"]
    )
    assert fold["audit"]["val_rows"] == 200
    assert fold["audit"]["val_excluded_unmatured_rows"] == 40
    assert fold["audit"]["val_excluded_unmatured_months"] == 2
    for key in fold["val_keys"]:
        assert labels.set_index(["signal_date", "symbol"]).loc[key, "label_end"] < fit_asof

    # Taskbook 8.1 training purge: Nov/Dec 2018 labels mature during validation
    # (2019) and are excluded from train_keys even though they are known at
    # fit_asof 2020-01-01.
    validation_start = fold["validation_start"]
    train_mask = labels["signal_date"].dt.year == 2018
    train_overlap_mask = train_mask & (labels["label_end"] >= validation_start) & (
        labels["label_end"] < fit_asof
    )
    assert int(train_overlap_mask.sum()) == 40  # Nov + Dec 2018, 20 symbols
    assert fold["audit"]["train_rows"] == 200  # Jan-Oct 2018 only
    assert fold["audit"]["train_excluded_overlap_validation_rows"] == 40
    assert fold["audit"]["train_excluded_overlap_validation_months"] == 2
    assert set(
        zip(labels.loc[train_overlap_mask, "signal_date"], labels.loc[train_overlap_mask, "symbol"])
    ).isdisjoint(set(fold["train_keys"]))
    for key in fold["train_keys"]:
        assert labels.set_index(["signal_date", "symbol"]).loc[key, "label_end"] < validation_start

    # Put absurd returns on both the immature validation labels and the
    # validation-overlapping training labels.  Neither may enter selection or
    # fitting (candidate fit or final refit), so predictions cannot move.
    mutated = labels.copy(deep=True)
    n_immature = int(immature_mask.sum())
    mutated.loc[immature_mask, "forward_return"] = np.where(
        np.arange(n_immature) % 2 == 0, 777.0, -777.0
    )
    n_overlap = int(train_overlap_mask.sum())
    mutated.loc[train_overlap_mask, "forward_return"] = np.where(
        np.arange(n_overlap) % 2 == 0, -555.0, 555.0
    )
    assert (mutated.loc[immature_mask, "forward_return"].abs() > 700).all()
    assert (mutated.loc[train_overlap_mask, "forward_return"].abs() > 500).all()

    preds2, trials2, audit2 = run_model_cv(score, mutated, folds, config)
    pd.testing.assert_frame_equal(preds2, baseline["predictions"])
    pd.testing.assert_frame_equal(trials2, baseline["trials"])
    pd.testing.assert_frame_equal(audit2, baseline["audit"])

    # The same mutation with folds rebuilt from the mutated labels must give
    # the same keys and the same result.
    folds2 = make_folds(mutated, config, years=[2020])
    assert folds2[0]["val_keys"] == fold["val_keys"]
    assert folds2[0]["train_keys"] == fold["train_keys"]
    assert folds2[0]["audit"]["val_excluded_unmatured_rows"] == 40
    assert folds2[0]["audit"]["train_excluded_overlap_validation_rows"] == 40
    preds3, trials3, _ = run_model_cv(score, mutated, folds2, config)
    pd.testing.assert_frame_equal(preds3, baseline["predictions"])
    pd.testing.assert_frame_equal(trials3, baseline["trials"])


def test_run_model_cv_repurges_overlapping_train_keys(baseline: dict) -> None:
    """Hand-built folds with unfiltered training keys cannot leak validation overlap.

    Taskbook 8.1 is enforced again inside ``run_model_cv``: training keys with
    ``label_end`` in ``[validation_start, fit_asof)`` are dropped, so a loose
    fold yields the same predictions/trials as the properly purged fold.
    """

    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    fold = baseline["folds"][0]
    validation_start = fold["validation_start"]
    fit_asof = fold["fit_asof"]

    # Old-style candidate pool: every evaluable label of 2018 that is matured
    # by fit_asof 2020-01-01 (includes 2018 Nov/Dec overlapping validation 2019).
    candidate_years = set(fold["train_years"])
    matured_by_fit = labels["label_end"].notna() & (labels["label_end"] < fit_asof)
    loose_mask = (
        labels["signal_date"].dt.year.isin(candidate_years)
        & matured_by_fit
        & labels["label_status"].isin(EVALUABLE_LABEL_STATUSES)
    )
    loose_train_keys = sorted(
        zip(labels.loc[loose_mask, "signal_date"], labels.loc[loose_mask, "symbol"])
    )
    assert len(loose_train_keys) == 240
    assert len(fold["train_keys"]) == 200
    overlap_keys = set(loose_train_keys) - set(fold["train_keys"])
    assert len(overlap_keys) == 40
    for sig, _ in overlap_keys:
        assert sig in {pd.Timestamp(year=2018, month=m, day=28) for m in (11, 12)}
    assert all(validation_start <= labels.set_index(["signal_date", "symbol"]).loc[k, "label_end"] < fit_asof for k in overlap_keys)

    loose_fold = dict(fold)
    loose_fold["train_keys"] = loose_train_keys
    preds, trials, audit = run_model_cv(score, labels, [loose_fold], config)

    pd.testing.assert_frame_equal(preds, baseline["predictions"])
    pd.testing.assert_frame_equal(trials, baseline["trials"])
    row = audit.iloc[0]
    assert int(row["train_keys_filtered_out"]) == 40
    assert int(row["train_keys_filtered_overlap_validation"]) == 40
    assert int(row["train_rows_used"]) == 200
    assert int(row["val_rows_used"]) == 200
    assert int(row["refit_rows"]) == 400
    assert int(row["prediction_rows"]) == len(preds)


def test_test_labels_do_not_change_predictions(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]
    baseline_preds = baseline["predictions"]
    fit_asof = folds[0]["fit_asof"]
    test_mask = labels["signal_date"].dt.year == 2020
    assert int(test_mask.sum()) == 120

    expected_test_rows = rows_for_year(score, 2020)
    expected_keys = set(zip(expected_test_rows["signal_date"], expected_test_rows["symbol"]))
    assert len(expected_keys) == 120

    def assert_coverage(preds: pd.DataFrame) -> None:
        assert list(preds.columns) == PREDICTION_COLUMNS
        assert set(preds["model_id"]) == {"ridge", "lightgbm"}
        for model_id in ("ridge", "lightgbm"):
            part = preds.loc[preds["model_id"] == model_id]
            assert len(part) == 120
            assert set(zip(part["signal_date"], part["symbol"])) == expected_keys
        assert not preds.duplicated(["model_id", "signal_date", "symbol"]).any()

    assert_coverage(baseline_preds)

    # (A) Rewrite every test-year label: huge returns, all "ok", and a
    # label_end *before* fit_asof (a deliberate attempt to make them look
    # matured).  They are test-year keys, so they must never be used.
    labels_a = labels.copy(deep=True)
    labels_a.loc[test_mask, "forward_return"] = np.linspace(-99.0, 99.0, int(test_mask.sum()))
    labels_a.loc[test_mask, "label_status"] = "ok"
    labels_a.loc[test_mask, "label_end"] = pd.Timestamp(
        year=2019, month=12, day=31, hour=9, minute=30, tz=TZ
    )
    preds_a, trials_a, audit_a = run_model_cv(score, labels_a, folds, config)
    pd.testing.assert_frame_equal(preds_a, baseline_preds)
    pd.testing.assert_frame_equal(trials_a, baseline["trials"])
    # Rebuilding folds from the mutated labels also changes nothing.
    folds_a = make_folds(labels_a, config, years=[2020])
    assert set(folds_a[0]["test_keys"]) == set(folds[0]["test_keys"])
    preds_a2, _, _ = run_model_cv(score, labels_a, folds_a, config)
    pd.testing.assert_frame_equal(preds_a2, baseline_preds)

    # (B) Drop every test-year label entirely.  Folds still exist (possibly
    # with empty test_keys) and predictions must still cover the full test
    # score panel.
    labels_b = labels.loc[~test_mask].reset_index(drop=True)
    folds_b = make_folds(labels_b, config, years=[2020])
    assert folds_b[0]["test_keys"] == []
    assert folds_b[0]["audit"]["test_rows"] == 0
    preds_b, trials_b, audit_b = run_model_cv(score, labels_b, folds_b, config)
    pd.testing.assert_frame_equal(preds_b, baseline_preds)
    pd.testing.assert_frame_equal(trials_b, baseline["trials"])
    assert_coverage(preds_b)
    # Even with the original folds (whose test_keys still list the removed
    # rows), the missing test label rows have no effect.
    preds_b2, _, _ = run_model_cv(score, labels_b, folds, config)
    pd.testing.assert_frame_equal(preds_b2, baseline_preds)

    # (C) Append a ghost test-year label for a symbol absent from score_panel.
    ghost = pd.DataFrame(
        [
            {
                "signal_date": pd.Timestamp(year=2020, month=3, day=28),
                "symbol": "GHOST",
                "label_end": pd.Timestamp(year=2020, month=5, day=1, hour=9, minute=30, tz=TZ),
                "forward_return": 123.0,
                "label_status": "ok",
            }
        ]
    )
    labels_c = pd.concat([labels, ghost], ignore_index=True)
    folds_c = make_folds(labels_c, config, years=[2020])
    assert (pd.Timestamp("2020-03-28"), "GHOST") in set(folds_c[0]["test_keys"])
    preds_c, _, _ = run_model_cv(score, labels_c, folds_c, config)
    pd.testing.assert_frame_equal(preds_c, baseline_preds)
    assert "GHOST" not in set(preds_c["symbol"])


def test_deterministic_same_input_and_shuffled_row_order(baseline: dict) -> None:
    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]
    preds0 = baseline["predictions"]
    trials0 = baseline["trials"]
    audit0 = baseline["audit"]

    # Same input twice -> identical predictions/trials/audit.
    preds1, trials1, audit1 = run_model_cv(score, labels, folds, config)
    pd.testing.assert_frame_equal(preds1, preds0, check_exact=True)
    pd.testing.assert_frame_equal(trials1, trials0, check_exact=True)
    pd.testing.assert_frame_equal(audit1, audit0, check_exact=True)

    # Shuffled rows and columns of the score panel, shuffled labels: the
    # implementation sorts internally, so the output must be identical.
    score_shuf = score.sample(frac=1.0, random_state=123).reset_index(drop=True)
    shuffled_columns = ["symbol", "signal_date"] + list(reversed(PCT_COLS))
    score_shuf = score_shuf[shuffled_columns]
    labels_shuf = labels.sample(frac=1.0, random_state=456).reset_index(drop=True)
    preds2, trials2, audit2 = run_model_cv(score_shuf, labels_shuf, folds, config)
    pd.testing.assert_frame_equal(preds2, preds0, check_exact=True)
    pd.testing.assert_frame_equal(trials2, trials0, check_exact=True)
    pd.testing.assert_frame_equal(audit2, audit0, check_exact=True)

    # The saved predictions are in canonical primary-key order.
    expected_order = preds0.sort_values(["model_id", "signal_date", "symbol"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(preds0, expected_order)


# ---------------------------------------------------------------------------
# Schema, coverage and estimator contract
# ---------------------------------------------------------------------------


def test_predictions_schema_coverage_and_training_cutoff(baseline: dict) -> None:
    preds = baseline["predictions"]
    trials = baseline["trials"]
    audit = baseline["audit"]
    fold = baseline["folds"][0]

    assert list(preds.columns) == PREDICTION_COLUMNS
    assert len(preds) == 2 * 120
    assert set(preds["model_id"]) == {"ridge", "lightgbm"}
    assert not preds.duplicated(["model_id", "signal_date", "symbol"]).any()
    assert preds["signal_date"].dt.year.eq(2020).all()
    assert np.isfinite(preds["score"].to_numpy(dtype=float)).all()

    cutoff = preds["training_cutoff"]
    assert isinstance(cutoff.dtype, pd.DatetimeTZDtype)
    assert str(cutoff.dt.tz) == TZ
    assert (cutoff == fold["fit_asof"]).all()
    assert (cutoff == pd.Timestamp(year=2020, month=1, day=1, tz=TZ)).all()
    assert str(preds["signal_date"].dtype) == "datetime64[ns]"

    # Predictions cover exactly the test-year score-panel rows, per model.
    test_rows = rows_for_year(baseline["score"], 2020)
    expected = set(zip(test_rows["signal_date"], test_rows["symbol"]))
    for model_id in ("ridge", "lightgbm"):
        part = preds.loc[preds["model_id"] == model_id]
        assert set(zip(part["signal_date"], part["symbol"])) == expected
        assert len(part) == len(test_rows) == 120

    # Trial and audit schemas.
    assert list(trials.columns) == MODEL_TRIAL_COLUMNS
    assert list(audit.columns) == FOLD_AUDIT_COLUMNS
    assert len(audit) == 1
    row = audit.iloc[0]
    assert int(row["test_year"]) == 2020
    assert row["fit_asof"] == fold["fit_asof"]
    assert row["validation_start"] == fold["validation_start"]
    assert int(row["test_score_rows"]) == 120
    assert int(row["test_score_months"]) == 6
    assert int(row["prediction_rows"]) == len(preds)
    assert row["predicted_models"] == "ridge;lightgbm"
    # Taskbook 8.1: 2018 Nov/Dec (40 rows) are excluded from training.
    assert int(row["train_rows"]) == 200
    assert int(row["train_excluded_overlap_validation_rows"]) == 40
    assert int(row["train_rows_used"]) == 200
    assert int(row["val_rows_used"]) == 200
    assert int(row["refit_rows"]) == 400  # 200 train + 200 validation
    assert int(row["train_rows_missing_features"]) == 0
    assert int(row["val_rows_missing_features"]) == 0
    assert int(row["train_rows_invalid_target"]) == 0
    assert int(row["val_rows_invalid_target"]) == 0
    assert int(row["train_keys_filtered_out"]) == 0
    assert int(row["train_keys_filtered_overlap_validation"]) == 0
    assert row["ridge_status"] == "ok"
    assert row["lightgbm_status"] == "ok"

    # Per model: exactly the argmax candidate is selected (first on ties).
    for model_id in ("ridge", "lightgbm"):
        sub = trials.loc[trials["model_id"] == model_id].sort_values("candidate_index")
        means = sub["val_mean_rank_ic"].to_numpy(dtype=float)
        assert np.isfinite(means).all()
        assert (sub["val_months"].to_numpy() == 10).all()
        expected_idx = first_argmax_index(means)
        assert sub["selected"].tolist() == [i == expected_idx for i in range(len(sub))]
        chosen = selected_trial(trials, model_id)
        assert int(chosen["candidate_index"]) == expected_idx
        assert chosen["status"] == "selected"
        if model_id == "ridge":
            assert float(row["ridge_alpha"]) == float(chosen["param_value"])
            assert float(row["ridge_val_mean_rank_ic"]) == float(chosen["val_mean_rank_ic"])
            assert int(row["ridge_val_months"]) == int(chosen["val_months"])
        else:
            assert float(row["lightgbm_num_leaves"]) == float(chosen["param_value"])
            assert float(row["lightgbm_val_mean_rank_ic"]) == float(chosen["val_mean_rank_ic"])
            assert int(row["lightgbm_val_months"]) == int(chosen["val_months"])


def test_estimator_factories_contract(baseline: dict) -> None:
    pipe = make_ridge_pipeline(0.1)
    assert isinstance(pipe, Pipeline)
    assert isinstance(pipe.named_steps["scaler"], StandardScaler)
    assert isinstance(pipe.named_steps["ridge"], Ridge)
    assert pipe.get_params()["ridge__alpha"] == 0.1

    # Defaults must be exactly the taskbook fixed parameters (random_state=42).
    defaults = make_lgbm_regressor(7)
    params = defaults.get_params()
    assert params["objective"] == "regression"
    assert params["n_estimators"] == 100
    assert params["learning_rate"] == 0.05
    assert params["random_state"] == 42
    assert params["n_jobs"] == 1
    assert params["deterministic"] is True
    assert params["force_col_wise"] is True
    assert params["num_leaves"] == 7
    # verbose=-1 is the sklearn-wrapper spelling of verbosity=-1 and suppresses
    # LightGBM's logging; accept either key depending on how the alias is stored.
    assert params.get("verbose", params.get("verbosity")) == -1
    assert "early_stopping" not in params or not params.get("early_stopping")

    # The configured values (same as demo config) produce the same fixed params.
    configured = make_lgbm_regressor(15, baseline["config"])
    cparams = configured.get_params()
    assert cparams["num_leaves"] == 15
    for key, value in {
        "objective": "regression",
        "n_estimators": 100,
        "learning_rate": 0.05,
        "random_state": 42,
        "n_jobs": 1,
        "deterministic": True,
        "force_col_wise": True,
    }.items():
        assert cparams[key] == value
    assert cparams.get("verbose", cparams.get("verbosity")) == -1

    # The Ridge candidate fitted on the baseline really uses StandardScaler.
    from sklearn.base import clone

    train_used = expected_used_frame(
        baseline["folds"][0]["train_keys"],
        baseline["labels"],
        baseline["score"],
        baseline["folds"][0]["validation_start"],  # train cutoff (taskbook 8.1)
    )
    assert len(train_used) == 200
    scaled = clone(make_ridge_pipeline(1.0))
    scaled.fit(train_used[PCT_COLS].to_numpy(dtype=float), train_used["forward_return"].to_numpy(dtype=float))
    scaler = scaled.named_steps["scaler"]
    expected_mean = train_used[PCT_COLS].to_numpy(dtype=float).mean(axis=0)
    expected_std = train_used[PCT_COLS].to_numpy(dtype=float).std(axis=0)
    np.testing.assert_allclose(scaler.mean_, expected_mean, rtol=0, atol=1e-12)
    np.testing.assert_allclose(scaler.scale_, expected_std, rtol=0, atol=1e-12)


def test_models_use_only_configured_pct_features(baseline: dict) -> None:
    """Extra columns (even a leak correlated with returns) cannot change scores."""

    score = baseline["score"]
    labels = baseline["labels"]
    config = baseline["config"]

    enriched = score.copy(deep=True)
    ret = labels[["signal_date", "symbol", "forward_return"]]
    enriched = enriched.merge(ret, on=["signal_date", "symbol"], how="left", validate="one_to_one")
    assert enriched["forward_return"].notna().all()
    enriched["extra_leak_pct"] = enriched["forward_return"] * 100.0
    enriched["score"] = enriched["forward_return"] * -50.0
    enriched["a_future_column"] = enriched["forward_return"].abs()
    enriched = enriched.drop(columns=["forward_return"])

    preds, trials, _ = run_model_cv(enriched, labels, baseline["folds"], config)
    pd.testing.assert_frame_equal(preds, baseline["predictions"])
    pd.testing.assert_frame_equal(trials, baseline["trials"])

    # Sanity check: a *configured* feature really is used.  Flipping one pct
    # column for test rows only (shared params, same training data) must move
    # test scores.
    changed = score.copy(deep=True)
    test_mask = changed["signal_date"].dt.year == 2020
    changed.loc[test_mask, "MOM20_pct"] = 1.0 - changed.loc[test_mask, "MOM20_pct"]
    preds_changed, _, _ = run_model_cv(changed, labels, baseline["folds"], config)
    for model_id in ("ridge", "lightgbm"):
        before = baseline["predictions"].loc[baseline["predictions"]["model_id"] == model_id, "score"].to_numpy()
        after = preds_changed.loc[preds_changed["model_id"] == model_id, "score"].to_numpy()
        assert not np.allclose(before, after, rtol=0, atol=1e-12), model_id


def test_config_models_subset_is_respected(baseline: dict) -> None:
    score = baseline["score"]
    labels = baseline["labels"]
    folds = baseline["folds"]

    ridge_only = make_config(models=["ridge"])
    preds, trials, audit = run_model_cv(score, labels, folds, ridge_only)
    assert set(preds["model_id"]) == {"ridge"}
    assert set(trials["model_id"]) == {"ridge"}
    assert len(preds) == 120
    assert audit.loc[0, "ridge_status"] == "ok"
    assert audit.loc[0, "lightgbm_status"] == "disabled"
    assert pd.isna(audit.loc[0, "lightgbm_num_leaves"])
    assert audit.loc[0, "predicted_models"] == "ridge"

    both = make_config()
    both.pop("models")  # absent -> both trained
    preds_b, trials_b, audit_b = run_model_cv(score, labels, folds, both)
    assert set(preds_b["model_id"]) == {"ridge", "lightgbm"}
    assert set(trials_b["model_id"]) == {"ridge", "lightgbm"}
    assert audit_b.loc[0, "predicted_models"] == "ridge;lightgbm"


# ---------------------------------------------------------------------------
# Selection, tie-breaking and unestimable folds
# ---------------------------------------------------------------------------


def test_selection_by_validation_mean_rank_ic_and_refit(baseline: dict) -> None:
    """Independently recompute candidate ICs, selection, tie-break and refit."""

    score = baseline["score"]
    labels = baseline["labels"]
    config = baseline["config"]
    fold = baseline["folds"][0]
    fit_asof = fold["fit_asof"]
    validation_start = fold["validation_start"]
    trials = baseline["trials"]
    predictions = baseline["predictions"]

    # Taskbook 8.1: training rows must mature before validation_start; the
    # 2018 Nov/Dec rows (40) are excluded even though they are < fit_asof.
    train_used = expected_used_frame(fold["train_keys"], labels, score, validation_start)
    val_used = expected_used_frame(fold["val_keys"], labels, score, fit_asof)
    test_rows = rows_for_year(score, 2020)
    assert len(train_used) == 200
    assert len(val_used) == 200
    assert len(test_rows) == 120
    assert fold["audit"]["train_excluded_overlap_validation_rows"] == 40
    assert fold["audit"]["train_max_label_end"] < validation_start
    # Refit rows are exactly the admitted train + validation union (400 rows).
    assert len(train_used) + len(val_used) == 400

    X_train = train_used[PCT_COLS].to_numpy(dtype=float)
    y_train = train_used["forward_return"].to_numpy(dtype=float)
    X_val = val_used[PCT_COLS].to_numpy(dtype=float)
    combined = pd.concat([train_used, val_used], ignore_index=True).sort_values(
        ["signal_date", "symbol"]
    ).reset_index(drop=True)
    X_refit = combined[PCT_COLS].to_numpy(dtype=float)
    y_refit = combined["forward_return"].to_numpy(dtype=float)
    X_test = test_rows[PCT_COLS].to_numpy(dtype=float)

    # ----- Ridge: candidate ICs, selection and refit predictions ------------
    ridge_trials = trials.loc[trials["model_id"] == "ridge"].sort_values("candidate_index")
    expected_ridge_means: list[float] = []
    for alpha in [0.1, 1.0, 10.0]:
        pipe = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=alpha))])
        pipe.fit(X_train, y_train)
        val_scores = pipe.predict(X_val)
        ev = pd.DataFrame(
            {
                "signal_date": val_used["signal_date"],
                "forward_return": val_used["forward_return"].to_numpy(dtype=float),
                "score": val_scores,
            }
        )
        ics = independent_monthly_ic(ev)
        assert len(ics) == 10  # Jan-Oct 2019 are matured and prior to 2020-01-01
        expected_ridge_means.append(float(ics.mean()))

    np.testing.assert_allclose(
        ridge_trials["val_mean_rank_ic"].to_numpy(dtype=float),
        np.asarray(expected_ridge_means),
        rtol=0,
        atol=1e-12,
    )
    assert ridge_trials["val_months"].tolist() == [10, 10, 10]
    assert ridge_trials["param_value"].tolist() == [0.1, 1.0, 10.0]
    ridge_best = first_argmax_index(expected_ridge_means)
    assert ridge_trials["selected"].tolist() == [i == ridge_best for i in range(3)]
    chosen_alpha = float(ridge_trials.iloc[ridge_best]["param_value"])

    final_ridge = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=chosen_alpha))])
    final_ridge.fit(X_refit, y_refit)
    expected_test_ridge = final_ridge.predict(X_test)
    actual_ridge = predictions.loc[predictions["model_id"] == "ridge"].sort_values(
        ["signal_date", "symbol"]
    ).reset_index(drop=True)
    assert set(zip(actual_ridge["signal_date"], actual_ridge["symbol"])) == set(
        zip(test_rows["signal_date"], test_rows["symbol"])
    )
    np.testing.assert_allclose(actual_ridge["score"].to_numpy(dtype=float), expected_test_ridge, rtol=0, atol=1e-10)

    # ----- LightGBM: independent candidate ICs, selection, refit -----------
    lightgbm = pytest.importorskip("lightgbm")

    def make_direct_lgbm(leaves: int):
        return lightgbm.LGBMRegressor(
            objective="regression",
            n_estimators=100,
            learning_rate=0.05,
            random_state=42,
            n_jobs=1,
            deterministic=True,
            force_col_wise=True,
            num_leaves=int(leaves),
            verbose=-1,
        )

    lgbm_trials = trials.loc[trials["model_id"] == "lightgbm"].sort_values("candidate_index")
    expected_lgbm_means: list[float] = []
    for leaves in (7, 15):
        model = make_direct_lgbm(leaves)
        model.fit(X_train, y_train)
        val_scores = np.asarray(model.predict(X_val), dtype=float)
        ev = pd.DataFrame(
            {
                "signal_date": val_used["signal_date"],
                "forward_return": val_used["forward_return"].to_numpy(dtype=float),
                "score": val_scores,
            }
        )
        ics = independent_monthly_ic(ev)
        assert len(ics) == 10
        expected_lgbm_means.append(float(ics.mean()))

    np.testing.assert_allclose(
        lgbm_trials["val_mean_rank_ic"].to_numpy(dtype=float),
        np.asarray(expected_lgbm_means),
        rtol=0,
        atol=1e-12,
    )
    assert lgbm_trials["val_months"].tolist() == [10, 10]
    assert lgbm_trials["param_value"].tolist() == [7.0, 15.0]
    lgbm_best = first_argmax_index(expected_lgbm_means)
    assert lgbm_trials["selected"].tolist() == [i == lgbm_best for i in range(2)]
    chosen_leaves = int(lgbm_trials.iloc[lgbm_best]["param_value"])

    final_lgbm = make_direct_lgbm(chosen_leaves)
    final_lgbm.fit(X_refit, y_refit)
    expected_test_lgbm = np.asarray(final_lgbm.predict(X_test), dtype=float)
    actual_lgbm = predictions.loc[predictions["model_id"] == "lightgbm"].sort_values(
        ["signal_date", "symbol"]
    ).reset_index(drop=True)
    assert set(zip(actual_lgbm["signal_date"], actual_lgbm["symbol"])) == set(
        zip(test_rows["signal_date"], test_rows["symbol"])
    )
    np.testing.assert_allclose(
        actual_lgbm["score"].to_numpy(dtype=float), expected_test_lgbm, rtol=0, atol=1e-10
    )

    # After the taskbook 8.1 training purge the baseline shows strict
    # validation wins by later grid candidates: selection cannot pass
    # vacuously with "always first".  Exact ties -> earlier candidate are
    # covered separately by test_tie_selects_first_candidate_for_distinct_hyperparameters.
    selected_indices = {
        "ridge": int(ridge_best),
        "lightgbm": int(lgbm_best),
    }
    assert any(index > 0 for index in selected_indices.values()), selected_indices
    for model_id, best_index in selected_indices.items():
        model_trials = trials.loc[trials["model_id"] == model_id].sort_values("candidate_index")
        assert model_trials["selected"].sum() == 1
        assert best_index == first_argmax_index(model_trials["val_mean_rank_ic"].to_numpy(dtype=float))


def test_tie_selects_first_candidate_for_distinct_hyperparameters() -> None:
    """One feature => all Ridge alphas give identical ranks; LGBM leaves tie too."""

    rng = np.random.default_rng(11)
    symbols = [f"S{i:02d}" for i in range(12)]
    score_rows: list[dict] = []
    label_rows: list[dict] = []
    plan = (
        [(2018, month) for month in range(1, 13)]
        + [(2019, month) for month in range(1, 13)]
        + [(2020, month) for month in range(1, 5)]
    )
    for year, month in plan:
        sig = pd.Timestamp(year=year, month=month, day=28)
        feat = rng.uniform(size=len(symbols))
        fwd = 0.30 + 0.25 * (feat - 0.5) + rng.normal(0.0, 0.01, size=len(symbols))
        for i, symbol in enumerate(symbols):
            score_rows.append(
                {"signal_date": sig, "symbol": symbol, "MOM20_pct": float(feat[i])}
            )
            label_rows.append(
                {
                    "signal_date": sig,
                    "symbol": symbol,
                    "label_end": label_end_for(sig),
                    "forward_return": float(fwd[i]),
                    "label_status": "ok",
                }
            )
    score = pd.DataFrame(score_rows)
    labels = pd.DataFrame(label_rows)
    config = make_config(factors=["MOM20"])
    folds = make_folds(labels, config, years=[2020])
    preds, trials, audit = run_model_cv(score, labels, folds, config)

    ridge = trials.loc[trials["model_id"] == "ridge"].sort_values("candidate_index")
    lgbm = trials.loc[trials["model_id"] == "lightgbm"].sort_values("candidate_index")

    # Distinct hyperparameter values, yet identical validation rankings.
    assert ridge["param_value"].tolist() == [0.1, 1.0, 10.0]
    assert lgbm["param_value"].tolist() == [7.0, 15.0]
    assert np.ptp(ridge["val_mean_rank_ic"].to_numpy(dtype=float)) <= 1e-12
    assert np.ptp(lgbm["val_mean_rank_ic"].to_numpy(dtype=float)) <= 1e-12
    assert (ridge["val_months"].to_numpy() == 10).all()
    assert (lgbm["val_months"].to_numpy() == 10).all()
    assert ridge["val_mean_rank_ic"].iloc[0] > 0.5
    assert lgbm["val_mean_rank_ic"].iloc[0] > 0.5

    # Tie -> first entry in the configured grid, not e.g. the largest alpha.
    assert ridge["selected"].tolist() == [True, False, False]
    assert lgbm["selected"].tolist() == [True, False]
    assert ridge["reason"].tolist()[1:] == ["tie_kept_earlier_candidate"] * 2
    assert lgbm["reason"].tolist()[1:] == ["tie_kept_earlier_candidate"]
    assert audit.loc[0, "ridge_alpha"] == 0.1
    assert audit.loc[0, "lightgbm_num_leaves"] == 7
    assert set(preds["model_id"]) == {"ridge", "lightgbm"}
    assert len(preds) == 2 * 12 * 4  # two models x 12 symbols x 4 test months


def test_unestimable_without_valid_validation_month(baseline: dict) -> None:
    """No matured validation label => unestimable; never substitute test data."""

    config = baseline["config"]
    score = baseline["score"]
    labels = baseline["labels"].copy(deep=True)
    fit_asof = baseline["folds"][0]["fit_asof"]

    # Force every 2019 validation label to mature exactly AT fit_asof.  The
    # strict '<' rule then leaves zero usable validation rows.
    val_mask = labels["signal_date"].dt.year == 2019
    labels.loc[val_mask, "label_end"] = fit_asof
    folds = make_folds(labels, config, years=[2020])
    fold = folds[0]
    assert fold["val_keys"] == []
    assert fold["audit"]["val_candidate_rows"] == 240
    assert fold["audit"]["val_rows"] == 0
    assert fold["audit"]["val_excluded_unmatured_rows"] == 240
    assert fold["audit"]["val_excluded_unmatured_months"] == 12
    # Training labels are untouched and still available: only 2018 Jan-Oct
    # (200 rows); Nov/Dec 2018 are the taskbook 8.1 validation-overlap purge.
    assert len(fold["train_keys"]) == 200
    assert fold["audit"]["train_excluded_overlap_validation_rows"] == 40

    preds, trials, audit = run_model_cv(score, labels, folds, config)

    assert preds.empty
    assert list(preds.columns) == PREDICTION_COLUMNS
    assert str(preds["training_cutoff"].dtype) == f"datetime64[ns, {TZ}]"
    assert preds["score"].dtype == np.dtype("float64")

    assert len(trials) == 5  # 3 ridge alphas + 2 lightgbm leaves
    assert set(trials["model_id"]) == {"ridge", "lightgbm"}
    assert not trials["selected"].any()
    assert trials["val_mean_rank_ic"].isna().all()
    assert (trials["val_months"] == 0).all()
    assert (trials["val_rows"] == 0).all()
    assert set(trials["status"]) == {"unestimable"}
    assert set(trials["reason"]) == {"no_valid_validation_month"}

    row = audit.iloc[0]
    assert row["ridge_status"] == "unestimable"
    assert row["lightgbm_status"] == "unestimable"
    assert row["ridge_reason"] == "no_valid_validation_month"
    assert row["lightgbm_reason"] == "no_valid_validation_month"
    assert pd.isna(row["ridge_alpha"])
    assert pd.isna(row["lightgbm_num_leaves"])
    assert int(row["prediction_rows"]) == 0
    assert int(row["test_score_rows"]) == 120  # test rows exist but are NOT scored
    assert row["val_rows_used"] == 0
    assert int(row["train_rows_used"]) == 200
    assert int(row["refit_rows"]) == 200  # train only; val contributes nothing

    # No training rows at all (only 2019-2020 labels) is also unestimable and
    # must not crash: half the fold candidates simply have nothing to fit on.
    labels_no_train = baseline["labels"].copy(deep=True)
    labels_no_train = labels_no_train.loc[labels_no_train["signal_date"].dt.year != 2018].reset_index(drop=True)
    folds_no_train = make_folds(labels_no_train, config, years=[2020])
    assert folds_no_train[0]["train_keys"] == []
    preds2, trials2, audit2 = run_model_cv(score, labels_no_train, folds_no_train, config)
    assert preds2.empty
    assert len(trials2) == 5
    assert not trials2["selected"].any()
    assert set(trials2["status"]) == {"unestimable"}
    assert set(trials2["reason"]) == {"no_training_rows"}
    assert audit2.loc[0, "ridge_status"] == "unestimable"
    assert audit2.loc[0, "lightgbm_status"] == "unestimable"


def test_unestimable_when_validation_month_has_fewer_than_five_pairs() -> None:
    """Months with < 5 pairs are not valid Rank IC months (taskbook section 5)."""

    # 3 symbols per month -> each validation month has only 3 pairs.
    score, labels = build_panel(symbols=["S00", "S01", "S02"])
    config = make_config(models=["ridge"])  # ridge-only keeps this case small
    folds = make_folds(labels, config, years=[2020])
    fold = folds[0]
    assert len(fold["val_keys"]) == 30  # 3 symbols x 10 matured months
    assert fold["audit"]["val_rows"] == 30

    preds, trials, audit = run_model_cv(score, labels, folds, config)
    assert preds.empty
    assert len(trials) == 3
    assert not trials["selected"].any()
    assert trials["val_mean_rank_ic"].isna().all()
    assert (trials["val_months"] == 0).all()
    assert set(trials["reason"]) == {"no_valid_validation_month"}
    assert audit.loc[0, "ridge_status"] == "unestimable"
    assert audit.loc[0, "lightgbm_status"] == "disabled"
    assert int(audit.loc[0, "val_rows_used"]) == 30
    assert int(audit.loc[0, "test_score_rows"]) == 3 * 6


def test_monthly_rank_ic_validity_and_ties() -> None:
    """Direct checks of the shared IC helper: min pairs, constants, NaNs, ties."""

    def rows(month: str, scores, returns) -> list[dict]:
        date = pd.Timestamp(month + "-28")
        return [
            {"signal_date": date, "score": s, "forward_return": r}
            for s, r in zip(scores, returns)
        ]

    frame = pd.DataFrame(
        rows("2020-01", [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6])       # perfect IC 1.0
        + rows("2020-02", [4, 3, 2, 1], [1, 2, 3, 4])                   # 4 pairs: invalid
        + rows("2020-03", [5, 5, 5, 5, 5, 5], [1, 2, 3, 4, 5, 6])       # constant score
        + rows("2020-04", [1, 2, 3, 4, 5, 6], [7, 7, 7, 7, 7, 7])       # constant return
        + rows("2020-05", [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6])       # one score NaN -> 5 pairs
    )
    frame["score"] = frame["score"].astype(float)
    frame.loc[frame["signal_date"] == pd.Timestamp("2020-05-28"), "score"] = list(
        [1.0, 2.0, 3.0, 4.0, 5.0, np.nan]
    )

    result = monthly_rank_ic(frame)
    assert list(result.columns) == ["month", "n_pairs", "rank_ic"]
    assert result["month"].tolist() == ["2020-01", "2020-05"]
    assert result["n_pairs"].tolist() == [6, 5]
    np.testing.assert_allclose(result["rank_ic"].to_numpy(dtype=float), [1.0, 1.0], rtol=0, atol=1e-12)

    # Averaged ranks for ties: scores [1,1,2,2,3,3] -> ranks [1.5,1.5,3.5,3.5,5.5,5.5].
    tie_frame = pd.DataFrame(rows("2020-06", [1, 1, 2, 2, 3, 3], [1, 2, 3, 4, 5, 6]))
    tie_result = monthly_rank_ic(tie_frame)
    assert len(tie_result) == 1
    sranks = pd.Series([1.5, 1.5, 3.5, 3.5, 5.5, 5.5])
    rranks = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    expected = float(np.corrcoef(sranks, rranks)[0, 1])
    assert tie_result["rank_ic"].iloc[0] == pytest.approx(expected, abs=1e-12)

    empty = monthly_rank_ic(pd.DataFrame(columns=["signal_date", "score", "forward_return"]))
    assert empty.empty
    assert list(empty.columns) == ["month", "n_pairs", "rank_ic"]

    with pytest.raises(InputError):
        monthly_rank_ic(frame.drop(columns=["score"]))


# ---------------------------------------------------------------------------
# Input errors and helper utilities
# ---------------------------------------------------------------------------


def test_score_panel_missing_pct_column_raises_clear_input_error(baseline: dict) -> None:
    bad = baseline["score"].drop(columns=["VOL60_pct", "TURN20_pct"])
    with pytest.raises(InputError) as excinfo:
        run_model_cv(bad, baseline["labels"], baseline["folds"], baseline["config"])
    message = str(excinfo.value)
    assert "score_panel" in message
    assert "missing" in message.lower()
    assert "VOL60_pct" in message and "TURN20_pct" in message
    assert "pct" in message.lower()

    # A missing base key column is also a clear InputError.
    with pytest.raises(InputError) as excinfo:
        run_model_cv(baseline["score"].drop(columns=["symbol"]), baseline["labels"], baseline["folds"], baseline["config"])
    assert "score_panel" in str(excinfo.value)
    assert "symbol" in str(excinfo.value)

    # Non-finite pct values on test rows are rejected rather than silently
    # producing NaN scores.
    corrupted = baseline["score"].copy(deep=True)
    test_index = corrupted.index[corrupted["signal_date"].dt.year == 2020][0]
    corrupted.loc[test_index, "MOM20_pct"] = np.nan
    with pytest.raises(InputError) as excinfo:
        run_model_cv(corrupted, baseline["labels"], baseline["folds"], baseline["config"])
    message = str(excinfo.value)
    assert "non-finite" in message and "MOM20_pct" in message

    # Duplicate score keys are ambiguous and rejected.
    duplicated = pd.concat([baseline["score"], baseline["score"].iloc[[0]]], ignore_index=True)
    with pytest.raises(InputError) as excinfo:
        run_model_cv(duplicated, baseline["labels"], baseline["folds"], baseline["config"])
    assert "duplicate" in str(excinfo.value).lower()

    # Labels without the training target are rejected.
    with pytest.raises(InputError) as excinfo:
        run_model_cv(baseline["score"], baseline["labels"].drop(columns=["forward_return"]), baseline["folds"], baseline["config"])
    assert "forward_return" in str(excinfo.value)


def test_score_panel_may_be_wider_than_labels_and_vice_versa(baseline: dict) -> None:
    """Label keys without features are excluded with audit counts; rows without labels are still scored."""

    score = baseline["score"]
    labels = baseline["labels"]
    config = baseline["config"]
    folds = baseline["folds"]

    # Drop one mature validation feature row and one mature training feature
    # row from the score panel: labels may be wider than the scored universe.
    drop_val = (pd.Timestamp("2019-05-28"), "S00")
    drop_train = (pd.Timestamp("2018-05-28"), "S01")
    drop_mask = pd.Series(list(zip(score["signal_date"], score["symbol"]))).isin([drop_val, drop_train]).to_numpy()
    score_small = score.loc[~drop_mask].reset_index(drop=True)
    assert len(score_small) == len(score) - 2
    assert not drop_mask.sum() == 0

    preds, trials, audit = run_model_cv(score_small, labels, folds, config)
    row = audit.iloc[0]
    assert int(row["train_rows"]) == 200  # Jan-Oct 2018 after taskbook 8.1 purge
    assert int(row["train_rows_missing_features"]) == 1
    assert int(row["val_rows_missing_features"]) == 1
    assert int(row["train_rows_used"]) == 199
    assert int(row["val_rows_used"]) == 199
    assert int(row["refit_rows"]) == 398
    assert int(row["test_score_rows"]) == 120
    # Both models still trained and scored the full test panel.
    assert len(preds) == 240
    assert row["ridge_status"] == "ok" and row["lightgbm_status"] == "ok"

    # Conversely, a test score-panel row without any label must still be
    # predicted: add a new test-year symbol that has features but no label.
    extra = score.loc[score["signal_date"] == pd.Timestamp("2020-01-28")].iloc[[0]].copy()
    extra["symbol"] = "NO_LABEL"
    score_extra = pd.concat([score, extra], ignore_index=True)
    preds_extra, _, audit_extra = run_model_cv(score_extra, labels, folds, config)
    assert (preds_extra["symbol"] == "NO_LABEL").sum() == 2  # one row per model
    assert int(audit_extra.loc[0, "test_score_rows"]) == 121
    assert int(audit_extra.loc[0, "test_score_symbols"]) == 21
    # Existing rows' scores are unchanged by the extra test row.
    base_only = preds_extra.loc[preds_extra["symbol"] != "NO_LABEL"].reset_index(drop=True)
    pd.testing.assert_frame_equal(base_only, baseline["predictions"])


def test_select_top_k_deterministic_tie_break() -> None:
    cutoff = pd.Timestamp(year=2020, month=1, day=1, tz=TZ)
    predictions = pd.DataFrame(
        {
            "model_id": ["ridge"] * 6 + ["ridge"] * 3 + ["lightgbm"] * 4,
            "signal_date": [pd.Timestamp("2020-01-31")] * 6
            + [pd.Timestamp("2020-02-28")] * 3
            + [pd.Timestamp("2020-01-31")] * 4,
            "symbol": ["B", "A", "C", "D", "E", "F", "A", "B", "C", "D", "B", "A", "C"],
            "score": [0.9, 0.9, 0.8, 0.7, 0.6, 0.5, 0.1, 0.2, 0.3, 0.4, 0.5, 0.5, 0.6],
            "training_cutoff": cutoff,
        }
    )
    top2 = select_top_k(predictions, 2)
    assert "rank" in top2.columns
    ridge_jan = top2.loc[(top2["model_id"] == "ridge") & (top2["signal_date"] == pd.Timestamp("2020-01-31"))]
    # Equal 0.9 scores: symbol ascending breaks the tie; rank is 1-based.
    assert ridge_jan["symbol"].tolist() == ["A", "B"]
    assert ridge_jan["rank"].tolist() == [1, 2]
    lgb_jan = top2.loc[top2["model_id"] == "lightgbm"]
    # lightgbm Jan: C=0.6, then A/B tied at 0.5 -> A before B (rank 2).
    assert lgb_jan["symbol"].tolist() == ["C", "A"]
    # Output is sorted by (model_id, signal_date, rank) with 1-based ranks.
    assert top2["rank"].tolist() == [1, 2, 1, 2, 1, 2]
    # Row order of the input must not matter.
    shuffled = predictions.sample(frac=1.0, random_state=1).reset_index(drop=True)
    pd.testing.assert_frame_equal(select_top_k(shuffled, 2), top2)

    # k larger than a group simply returns all rows for it; no padding.
    everything = select_top_k(predictions, 10)
    assert len(everything) == len(predictions)
    assert everything.loc[everything["model_id"] == "ridge", "rank"].max() == 6

    # Empty predictions stay schema-correct.
    empty = predictions.iloc[0:0].copy()
    empty_out = select_top_k(empty, 2)
    assert empty_out.empty and "rank" in empty_out.columns

    with pytest.raises(InputError):
        select_top_k(predictions, 0)
    with pytest.raises(InputError):
        select_top_k(predictions.drop(columns=["score"]), 2)
