"""Walk-forward training, hyperparameter selection and prediction.

Public entry point: :func:`run_model_cv`.

For every fold produced by :func:`quantlab.models.splits.make_folds`:

1. training rows are the fold's training keys; taskbook section 8.1 purges
   them at ``validation_start = (Y-1)-01-01 00:00`` so labels that mature
   during the validation year (Nov/Dec ``Y-2``) never enter candidate
   training.  Validation rows are the fold's validation keys with
   ``label_end < fit_asof = Y-01-01 00:00``.  Both rules are re-checked here
   as defence in depth even if a caller supplies unfiltered keys;
2. each candidate hyperparameter is fitted on the training rows only and
   scored on validation rows by the arithmetic mean of valid monthly Spearman
   Rank ICs (a valid month has >= 5 pairs and non-constant score/return);
3. the first candidate attaining the highest mean IC wins (ties keep the
   earlier grid entry); if no candidate has a valid validation month the model
   is marked ``unestimable`` and no test rows are scored;
4. the selected model is refitted once on *all* admitted train + validation
   rows (all satisfy ``label_end < fit_asof``) and used to score **every**
   test-year row of ``score_panel``.

Models only ever see the configured ``<factor>_pct`` columns (never dates,
symbols, returns or any other column).  Test labels and ``test_keys`` are
never read on the prediction path, so mutating them cannot change a
prediction.  The refit scaler/model is fitted on train+validation only.

``model_trials`` records every candidate (selected flag, validation mean IC,
valid month count, status/reason).  ``fold_audit`` has one row per test year
combining the split audit with runtime counts and the selected hyperparameter
per model.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ..errors import InputError
from .predict import (
    MIN_IC_PAIRS,
    MODEL_IDS,
    PREDICTION_COLUMNS,
    empty_predictions,
    monthly_rank_ic,
    predict_scores,
)
from .splits import (
    EVALUABLE_LABEL_STATUSES,
    make_folds,
    normalise_keys,
    normalise_signal_dates,
    prepare_labels,
    resolve_timezone,
)

try:  # importing LightGBM is optional: the taskbook requires a clean D-missing report.
    from lightgbm import LGBMRegressor as _LGBMRegressor

    _LIGHTGBM_IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover - exercised only when LightGBM is absent
    _LGBMRegressor = None  # type: ignore[assignment]
    _LIGHTGBM_IMPORT_ERROR = exc


#: Defaults mirror taskbook section 8.3 and ``quantlab.config.validate_config``.
DEFAULT_MODELS_CONFIG: dict[str, Any] = {
    "ridge_alphas": [0.1, 1.0, 10.0],
    "lgbm_num_leaves": [7, 15],
    "lgbm_n_estimators": 100,
    "lgbm_learning_rate": 0.05,
    "lgbm_random_state": 42,
    "lgbm_n_jobs": 1,
    "lgbm_deterministic": True,
    "lgbm_force_col_wise": True,
}

#: Absolute tolerance used when deciding that two validation mean ICs tie.
#: A later candidate must be strictly better by more than this to displace an
#: earlier candidate (taskbook: ties go to the earlier grid entry).
TIE_TOLERANCE: float = 1e-12

MODEL_TRIAL_COLUMNS: list[str] = [
    "test_year",
    "fit_asof",
    "model_id",
    "param_name",
    "param_value",
    "candidate_index",
    "selected",
    "val_mean_rank_ic",
    "val_months",
    "val_rows",
    "train_rows",
    "status",
    "reason",
]

#: One row per fold (test year).  Split/purge counts come from
#: ``make_folds``; runtime counts come from this module.
FOLD_AUDIT_COLUMNS: list[str] = [
    "test_year",
    "fit_asof",
    "validation_start",
    "train_years",
    "val_year",
    "train_candidate_rows",
    "train_candidate_months",
    "train_rows",
    "train_months",
    "train_symbols",
    "train_excluded_rows",
    "train_excluded_unmatured_rows",
    "train_excluded_unmatured_months",
    "train_excluded_overlap_validation_rows",
    "train_excluded_overlap_validation_months",
    "train_excluded_missing_label_end_rows",
    "train_excluded_invalid_status_rows",
    "train_max_label_end",
    "val_candidate_rows",
    "val_candidate_months",
    "val_rows",
    "val_months",
    "val_symbols",
    "val_excluded_rows",
    "val_excluded_unmatured_rows",
    "val_excluded_unmatured_months",
    "val_excluded_missing_label_end_rows",
    "val_excluded_invalid_status_rows",
    "val_max_label_end",
    "test_rows",
    "test_months",
    "test_symbols",
    "test_evaluable_rows",
    "test_evaluable_months",
    "test_evaluable_symbols",
    "test_excluded_rows",
    "test_excluded_invalid_status_rows",
    "test_excluded_missing_label_end_rows",
    "excluded_rows",
    "excluded_months",
    "excluded_unmatured_rows",
    "excluded_unmatured_months",
    "excluded_overlap_validation_rows",
    "excluded_overlap_validation_months",
    "excluded_missing_label_end_rows",
    "excluded_invalid_status_rows",
    "train_keys_missing_labels",
    "val_keys_missing_labels",
    "train_keys_filtered_out",
    "train_keys_filtered_overlap_validation",
    "val_keys_filtered_out",
    "train_rows_missing_features",
    "val_rows_missing_features",
    "train_rows_invalid_target",
    "val_rows_invalid_target",
    "train_rows_used",
    "val_rows_used",
    "refit_rows",
    "test_score_rows",
    "test_score_months",
    "test_score_symbols",
    "prediction_rows",
    "predicted_models",
    "ridge_status",
    "ridge_alpha",
    "ridge_val_mean_rank_ic",
    "ridge_val_months",
    "ridge_reason",
    "lightgbm_status",
    "lightgbm_num_leaves",
    "lightgbm_val_mean_rank_ic",
    "lightgbm_val_months",
    "lightgbm_reason",
]


# ---------------------------------------------------------------------------
# Configuration / estimator factories
# ---------------------------------------------------------------------------


def _is_bool(value: Any) -> bool:
    return isinstance(value, (bool, np.bool_))


def _as_year(value: Any, field: str) -> int:
    if value is None or _is_bool(value):
        raise InputError(f"{field} must be an integer calendar year, got {value!r}")
    try:
        year = int(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{field} must be an integer calendar year, got {value!r}") from exc
    if year != value or not 1900 <= year <= 2200:
        raise InputError(f"{field} must be an integer calendar year, got {value!r}")
    return year


def resolve_models_config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return validated model hyper-parameters with taskbook defaults.

    Accepts either a full configuration (``config["models_config"]`` or the
    legacy ``config["model_params"]``) or an already-unwrapped model-parameter
    mapping.  The fixed LightGBM parameters default to ``n_estimators=100``,
    ``learning_rate=0.05``, ``random_state=42``, ``n_jobs=1``,
    ``deterministic=True``, ``force_col_wise=True``.
    """

    if config is None:
        raw: Any = {}
    elif isinstance(config, Mapping):
        raw = config.get("models_config")
        if raw is None:
            raw = config.get("model_params")
        if raw is None:
            raw = {}
    else:
        raise InputError("model config must be a mapping")
    if not isinstance(raw, Mapping):
        raise InputError("config.models_config / model_params must be a mapping")

    merged = dict(DEFAULT_MODELS_CONFIG)
    for key in DEFAULT_MODELS_CONFIG:
        if key in raw:
            merged[key] = raw[key]

    # --- ridge alpha grid -------------------------------------------------
    alphas_raw = merged["ridge_alphas"]
    if isinstance(alphas_raw, (str, bytes)):
        raise InputError("models_config.ridge_alphas must be a sequence of numbers")
    try:
        alphas_iter = list(alphas_raw)
    except TypeError as exc:
        raise InputError("models_config.ridge_alphas must be a sequence of numbers") from exc
    if not alphas_iter:
        raise InputError("models_config.ridge_alphas must be non-empty")
    alphas: list[float] = []
    for value in alphas_iter:
        if _is_bool(value):
            raise InputError(f"ridge alpha must be a non-negative number, got {value!r}")
        try:
            alpha = float(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"ridge alpha must be a non-negative number, got {value!r}") from exc
        if not math.isfinite(alpha) or alpha < 0:
            raise InputError(f"ridge alpha must be finite and non-negative, got {value!r}")
        alphas.append(alpha)

    # --- lgbm num_leaves grid --------------------------------------------
    leaves_raw = merged["lgbm_num_leaves"]
    if isinstance(leaves_raw, (str, bytes)):
        raise InputError("models_config.lgbm_num_leaves must be a sequence of positive integers")
    try:
        leaves_iter = list(leaves_raw)
    except TypeError as exc:
        raise InputError("models_config.lgbm_num_leaves must be a sequence of positive integers") from exc
    if not leaves_iter:
        raise InputError("models_config.lgbm_num_leaves must be non-empty")
    leaves: list[int] = []
    for value in leaves_iter:
        if _is_bool(value):
            raise InputError(f"lgbm num_leaves must be a positive integer, got {value!r}")
        try:
            leaves_int = int(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"lgbm num_leaves must be a positive integer, got {value!r}") from exc
        if leaves_int != value or leaves_int <= 0:
            raise InputError(f"lgbm num_leaves must be a positive integer, got {value!r}")
        leaves.append(leaves_int)

    # --- fixed lgbm parameters --------------------------------------------
    def _positive_int(key: str) -> int:
        value = merged[key]
        if _is_bool(value):
            raise InputError(f"models_config.{key} must be a positive integer, got {value!r}")
        try:
            iv = int(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"models_config.{key} must be a positive integer, got {value!r}") from exc
        if iv != value or iv <= 0:
            raise InputError(f"models_config.{key} must be a positive integer, got {value!r}")
        return iv

    n_estimators = _positive_int("lgbm_n_estimators")
    n_jobs = _positive_int("lgbm_n_jobs")

    lr_raw = merged["lgbm_learning_rate"]
    if _is_bool(lr_raw):
        raise InputError(f"models_config.lgbm_learning_rate must be positive, got {lr_raw!r}")
    try:
        learning_rate = float(lr_raw)
    except (TypeError, ValueError) as exc:
        raise InputError(f"models_config.lgbm_learning_rate must be positive, got {lr_raw!r}") from exc
    if not math.isfinite(learning_rate) or learning_rate <= 0:
        raise InputError(f"models_config.lgbm_learning_rate must be positive, got {lr_raw!r}")

    rs_raw = merged["lgbm_random_state"]
    if _is_bool(rs_raw):
        raise InputError(f"models_config.lgbm_random_state must be an integer, got {rs_raw!r}")
    try:
        random_state = int(rs_raw)
    except (TypeError, ValueError) as exc:
        raise InputError(f"models_config.lgbm_random_state must be an integer, got {rs_raw!r}") from exc
    if random_state != rs_raw:
        raise InputError(f"models_config.lgbm_random_state must be an integer, got {rs_raw!r}")

    for flag_key in ("lgbm_deterministic", "lgbm_force_col_wise"):
        if not _is_bool(merged[flag_key]):
            raise InputError(f"models_config.{flag_key} must be a boolean, got {merged[flag_key]!r}")

    return {
        "ridge_alphas": alphas,
        "lgbm_num_leaves": leaves,
        "lgbm_n_estimators": n_estimators,
        "lgbm_learning_rate": learning_rate,
        "lgbm_random_state": random_state,
        "lgbm_n_jobs": n_jobs,
        "lgbm_deterministic": bool(merged["lgbm_deterministic"]),
        "lgbm_force_col_wise": bool(merged["lgbm_force_col_wise"]),
    }


def _coerce_models_config(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """Accept a full config, an unwrapped model-params mapping, or ``None``."""

    if value is None:
        return resolve_models_config(None)
    if not isinstance(value, Mapping):
        raise InputError("model config must be a mapping")
    if "models_config" in value or "model_params" in value:
        return resolve_models_config(value)
    return resolve_models_config({"models_config": value})


def make_ridge_pipeline(alpha: float) -> Pipeline:
    """Return the required ``StandardScaler -> Ridge`` sklearn ``Pipeline``."""

    if _is_bool(alpha):
        raise InputError(f"ridge alpha must be a non-negative number, got {alpha!r}")
    try:
        alpha_f = float(alpha)
    except (TypeError, ValueError) as exc:
        raise InputError(f"ridge alpha must be a non-negative number, got {alpha!r}") from exc
    if not math.isfinite(alpha_f) or alpha_f < 0:
        raise InputError(f"ridge alpha must be finite and non-negative, got {alpha!r}")
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("ridge", Ridge(alpha=alpha_f)),
        ]
    )


def make_lgbm_regressor(
    num_leaves: int,
    models_config: Mapping[str, Any] | None = None,
):
    """Return the deterministic LightGBM regressor for the taskbook contract.

    ``models_config`` may be a full configuration, an unwrapped model-params
    mapping, or ``None`` (taskbook defaults: ``n_estimators=100``,
    ``learning_rate=0.05``, ``random_state=42``, ``n_jobs=1``,
    ``deterministic=True``, ``force_col_wise=True``).  Logging is suppressed
    with ``verbose=-1`` and no early stopping is used.
    """

    if _LGBMRegressor is None:  # pragma: no cover
        raise InputError(f"LightGBM is not available: {_LIGHTGBM_IMPORT_ERROR}")
    if _is_bool(num_leaves):
        raise InputError(f"num_leaves must be a positive integer, got {num_leaves!r}")
    try:
        leaves = int(num_leaves)
    except (TypeError, ValueError) as exc:
        raise InputError(f"num_leaves must be a positive integer, got {num_leaves!r}") from exc
    if leaves != num_leaves or leaves <= 0:
        raise InputError(f"num_leaves must be a positive integer, got {num_leaves!r}")

    mc = _coerce_models_config(models_config)
    return _LGBMRegressor(
        objective="regression",
        n_estimators=int(mc["lgbm_n_estimators"]),
        learning_rate=float(mc["lgbm_learning_rate"]),
        random_state=int(mc["lgbm_random_state"]),
        n_jobs=int(mc["lgbm_n_jobs"]),
        deterministic=bool(mc["lgbm_deterministic"]),
        force_col_wise=bool(mc["lgbm_force_col_wise"]),
        num_leaves=int(leaves),
        verbose=-1,
    )


def _make_model(model_id: str, value: Any, models_config: Mapping[str, Any]):
    """Dispatch to the module-level factory (kept separable for tests)."""

    if model_id == "ridge":
        return make_ridge_pipeline(value)
    if model_id == "lightgbm":
        return make_lgbm_regressor(value, models_config)
    raise InputError(f"unknown model_id {model_id!r}")


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _config_factors(config: Mapping[str, Any]) -> list[str]:
    raw = config.get("factors")
    if raw is None:
        raise InputError(
            "config missing 'factors'; cannot determine the required '<factor>_pct' feature columns"
        )
    if isinstance(raw, (str, bytes)):
        raise InputError("config.factors must be a sequence of factor names")
    try:
        factors = [str(f).strip() for f in raw]
    except TypeError as exc:
        raise InputError("config.factors must be a sequence of factor names") from exc
    if not factors or any(not f for f in factors):
        raise InputError("config.factors must be a non-empty sequence of non-empty factor names")
    if len(set(factors)) != len(factors):
        raise InputError("config.factors contains duplicate names; pct feature columns would be ambiguous")
    return factors


def _enabled_models(config: Mapping[str, Any]) -> list[str]:
    raw = config.get("models")
    if raw is None:
        return list(MODEL_IDS)
    if isinstance(raw, (str, bytes)):
        raise InputError("config.models must be a sequence such as ['ridge', 'lightgbm']")
    try:
        names = [str(m) for m in raw]
    except TypeError as exc:
        raise InputError("config.models must be a sequence such as ['ridge', 'lightgbm']") from exc
    return [m for m in MODEL_IDS if m in names]


def _prepare_score_panel(
    score_panel: pd.DataFrame, tz: str, feature_cols: Sequence[str]
) -> pd.DataFrame:
    if not isinstance(score_panel, pd.DataFrame):
        raise InputError("score_panel must be a pandas DataFrame")
    missing_base = [c for c in ("signal_date", "symbol") if c not in score_panel.columns]
    if missing_base:
        raise InputError(f"score_panel missing required columns: {missing_base}")
    missing_features = [c for c in feature_cols if c not in score_panel.columns]
    if missing_features:
        raise InputError(
            "score_panel missing required factor pct columns: "
            f"{missing_features}; one '<factor>_pct' column is required for every "
            f"config.factors entry (expected {list(feature_cols)})"
        )

    df = score_panel.copy().reset_index(drop=True)
    df["signal_date"] = normalise_signal_dates(
        df["signal_date"], tz, field="score_panel.signal_date"
    ).to_numpy()

    symbol = df["symbol"]
    if symbol.isna().any():
        examples = df.loc[symbol.isna(), "signal_date"].head(3).astype(str).tolist()
        raise InputError(
            f"score_panel.symbol has missing values (e.g. at signal dates {examples})"
        )
    symbol = symbol.astype(str).str.strip()
    if (symbol == "").any():
        raise InputError("score_panel.symbol has empty values")
    df["symbol"] = symbol

    for col in feature_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    duplicate = df.duplicated(subset=["signal_date", "symbol"], keep=False)
    if duplicate.any():
        examples = (
            df.loc[duplicate, ["signal_date", "symbol"]]
            .drop_duplicates()
            .head(5)
            .astype(str)
            .to_dict("records")
        )
        raise InputError(
            "score_panel has duplicate (signal_date, symbol) rows, e.g. "
            f"{examples}; scores must be unique on the shared primary key"
        )

    df = df.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return df


def _assert_finite_features(rows: pd.DataFrame, feature_cols: Sequence[str], context: str) -> None:
    if len(rows) == 0:
        return
    arr = rows.loc[:, list(feature_cols)].to_numpy(dtype=float)
    bad = ~np.isfinite(arr)
    if not bad.any():
        return
    bad_rows = bad.any(axis=1)
    bad_cols = [feature_cols[j] for j in np.where(bad.any(axis=0))[0]]
    examples = (
        rows.loc[bad_rows, ["signal_date", "symbol"]]
        .head(3)
        .astype(str)
        .to_dict("records")
    )
    raise InputError(
        "score_panel has non-finite feature values in "
        f"{int(bad_rows.sum())} {context} row(s) (columns: {bad_cols}; "
        f"examples: {examples}); model inputs must be complete finite pct features. "
        "Restrict score_panel to the fully scored cross-section."
    )


def _coerce_aware_timestamp(value: Any, tz: str, field: str) -> pd.Timestamp:
    try:
        ts = pd.Timestamp(value)
    except Exception as exc:
        raise InputError(f"{field} is not a valid timestamp: {value!r}") from exc
    if pd.isna(ts):
        raise InputError(f"{field} must not be missing")
    if ts.tzinfo is None:
        ts = ts.tz_localize(tz)
    else:
        ts = ts.tz_convert(tz)
    return ts.as_unit("ns")


def _normalise_folds(
    folds: Any,
    tz: str,
    labels: pd.DataFrame,
    config: Mapping[str, Any],
) -> list[dict[str, Any]]:
    if folds is None:
        folds = make_folds(labels, config)
    if isinstance(folds, Mapping):
        folds = [folds]
    elif isinstance(folds, pd.DataFrame):
        folds = folds.to_dict("records")
    elif isinstance(folds, (str, bytes)) or not isinstance(folds, Iterable):
        raise InputError("folds must be a list of fold mappings or the output of make_folds")

    specs: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i, fold in enumerate(folds):
        if not isinstance(fold, Mapping):
            raise InputError(f"folds[{i}] must be a mapping, got {type(fold).__name__}")
        test_year = _as_year(fold.get("test_year"), f"folds[{i}].test_year")
        if test_year in seen:
            raise InputError(
                f"duplicate test_year {test_year} in folds; predictions would duplicate primary keys"
            )
        seen.add(test_year)

        raw_fit = fold.get("fit_asof")
        try:
            raw_fit_missing = raw_fit is None or bool(pd.isna(raw_fit))
        except (TypeError, ValueError):
            raw_fit_missing = False
        if raw_fit_missing:
            fit_asof = pd.Timestamp(year=test_year, month=1, day=1, tz=tz).as_unit("ns")
        else:
            fit_asof = _coerce_aware_timestamp(raw_fit, tz, f"folds[{i}].fit_asof")

        # Taskbook 8.1: training labels must mature before the validation year
        # starts.  make_folds stores validation_start; derive the canonical
        # (Y-1)-01-01 00:00 cutoff for hand-built folds that omit it.
        raw_val_start = fold.get("validation_start")
        try:
            raw_val_start_missing = raw_val_start is None or bool(pd.isna(raw_val_start))
        except (TypeError, ValueError):
            raw_val_start_missing = False
        if raw_val_start_missing:
            validation_start = pd.Timestamp(
                year=test_year - 1, month=1, day=1, tz=tz
            ).as_unit("ns")
        else:
            validation_start = _coerce_aware_timestamp(
                raw_val_start, tz, f"folds[{i}].validation_start"
            )
        if validation_start > fit_asof:
            raise InputError(
                f"folds[{i}].validation_start ({validation_start}) must not be after "
                f"fit_asof ({fit_asof})"
            )

        train_keys = normalise_keys(fold.get("train_keys"), tz, field=f"folds[{i}].train_keys")
        val_keys = normalise_keys(fold.get("val_keys"), tz, field=f"folds[{i}].val_keys")

        overlap = set(train_keys) & set(val_keys)
        if overlap:
            sample = sorted(overlap)[:3]
            raise InputError(
                f"folds[{i}] train_keys and val_keys overlap in {len(overlap)} key(s), e.g. {sample}"
            )
        for name, keys in (("train_keys", train_keys), ("val_keys", val_keys)):
            late = [k for k in keys if k[0].year >= test_year]
            if late:
                raise InputError(
                    f"folds[{i}].{name} contains {len(late)} key(s) dated in the test year "
                    f"{test_year} or later (e.g. {late[0][0].date()} {late[0][1]}); "
                    "train/validation keys must predate the test year"
                )

        specs.append(
            {
                "test_year": test_year,
                "fit_asof": fit_asof,
                "validation_start": validation_start,
                "train_keys": train_keys,
                "val_keys": val_keys,
                "raw": fold,
            }
        )
    specs.sort(key=lambda spec: spec["test_year"])
    return specs


# ---------------------------------------------------------------------------
# Per-fold data assembly
# ---------------------------------------------------------------------------


def _evaluable_rows(rows: pd.DataFrame, cutoff: pd.Timestamp) -> tuple[pd.DataFrame, int]:
    """Keep evaluable label rows with ``label_end < cutoff``.

    ``cutoff`` is ``validation_start`` for training candidates (taskbook 8.1)
    and ``fit_asof`` for validation candidates.  Re-applying the rule here is
    defence in depth: even if a caller supplies fold keys that contain
    immature or validation-overlapping rows, they cannot enter training.
    """

    if len(rows) == 0:
        return rows.copy(), 0
    status_ok = rows["label_status"].isin(EVALUABLE_LABEL_STATUSES).to_numpy(dtype=bool)
    matured = (rows["label_end"] < cutoff).fillna(False).to_numpy(dtype=bool)
    keep = status_ok & matured
    return rows.loc[keep].copy(), int((~keep).sum())


def _overlap_validation_count(
    rows: pd.DataFrame, validation_start: pd.Timestamp, fit_asof: pd.Timestamp
) -> int:
    """Count evaluable training rows whose ``label_end`` is in
    ``[validation_start, fit_asof)`` -- matured before fit but excluded from
    candidate training because the holding period overlaps validation."""

    if len(rows) == 0:
        return 0
    status_ok = rows["label_status"].isin(EVALUABLE_LABEL_STATUSES).to_numpy(dtype=bool)
    end = rows["label_end"]
    in_window = ((end >= validation_start) & (end < fit_asof)).fillna(False).to_numpy(dtype=bool)
    return int((status_ok & end.notna().to_numpy(dtype=bool) & in_window).sum())


def _attach_features(
    rows: pd.DataFrame, score_panel: pd.DataFrame, feature_cols: Sequence[str], context: str
) -> tuple[pd.DataFrame, int]:
    """Left-join score-panel pct features onto label rows by the shared key.

    Keys without a feature row are counted and excluded; matched rows must
    have finite pct features (otherwise ``InputError``).
    """

    if len(rows) == 0:
        out = rows.copy()
        for col in feature_cols:
            out[col] = pd.Series(dtype="float64")
        return out, 0

    base_cols = ["signal_date", "symbol", "forward_return"]
    for col in ("label_end", "label_status"):
        if col in rows.columns:
            base_cols.append(col)
    left = rows[base_cols].copy()
    right = score_panel[["signal_date", "symbol", *feature_cols]]
    merged = left.merge(
        right,
        on=["signal_date", "symbol"],
        how="left",
        sort=False,
        validate="one_to_one",
        indicator=True,
    )
    missing = int(merged["_merge"].ne("both").sum())
    matched = merged.loc[merged["_merge"].eq("both")].drop(columns=["_merge"]).copy()
    _assert_finite_features(matched, feature_cols, context)
    matched = matched.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return matched, missing


def _finite_target(rows: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    if len(rows) == 0:
        out = rows.copy()
        out["forward_return"] = pd.Series(dtype="float64")
        return out, 0
    target = pd.to_numeric(rows["forward_return"], errors="coerce").to_numpy(dtype=float)
    ok = np.isfinite(target)
    out = rows.loc[ok].copy()
    out["forward_return"] = target[ok]
    out = out.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return out, int((~ok).sum())


def _month_count(dates: pd.Series) -> int:
    if len(dates) == 0:
        return 0
    return int(pd.PeriodIndex(pd.to_datetime(dates), freq="M").nunique())


# ---------------------------------------------------------------------------
# Per-model candidate evaluation, selection and refit
# ---------------------------------------------------------------------------


def _blank_trial(
    test_year: int,
    fit_asof: pd.Timestamp,
    model_id: str,
    param_name: str,
    value: Any,
    index: int,
    train_rows: int,
) -> dict[str, Any]:
    return {
        "test_year": int(test_year),
        "fit_asof": fit_asof,
        "model_id": model_id,
        "param_name": param_name,
        "param_value": value,
        "candidate_index": int(index),
        "selected": False,
        "val_mean_rank_ic": float("nan"),
        "val_months": 0,
        "val_rows": 0,
        "train_rows": int(train_rows),
        "status": "pending",
        "reason": "",
    }


def _unestimable_summary(reason: str) -> dict[str, Any]:
    return {
        "status": "unestimable",
        "param": float("nan"),
        "val_mean_rank_ic": float("nan"),
        "val_months": 0,
        "reason": reason,
    }


def _run_one_model(
    model_id: str,
    test_year: int,
    fit_asof: pd.Timestamp,
    mc: Mapping[str, Any],
    train_used: pd.DataFrame,
    val_used: pd.DataFrame,
    test_rows: pd.DataFrame,
    feature_cols: Sequence[str],
) -> tuple[list[dict[str, Any]], dict[str, Any], pd.DataFrame]:
    """Evaluate candidates, select by validation mean monthly IC, refit, predict."""

    if model_id == "ridge":
        param_name = "alpha"
        grid: list[Any] = list(mc["ridge_alphas"])
    elif model_id == "lightgbm":
        param_name = "num_leaves"
        grid = list(mc["lgbm_num_leaves"])
    else:  # pragma: no cover - guarded by callers
        raise InputError(f"unknown model_id {model_id!r}")

    n_train = int(len(train_used))
    trials = [
        _blank_trial(test_year, fit_asof, model_id, param_name, value, i, n_train)
        for i, value in enumerate(grid)
    ]

    def _mark_all_unestimable(reason: str):
        for trial in trials:
            trial["selected"] = False
            trial["status"] = "unestimable"
            trial["reason"] = reason
        return trials, _unestimable_summary(reason), pd.DataFrame(columns=PREDICTION_COLUMNS)

    if model_id == "lightgbm" and _LGBMRegressor is None:  # pragma: no cover
        return _mark_all_unestimable(f"lightgbm_unavailable: {_LIGHTGBM_IMPORT_ERROR}")
    if n_train == 0:
        return _mark_all_unestimable("no_training_rows")
    if len(val_used) < MIN_IC_PAIRS:
        # Even the largest possible validation month cannot reach the minimum
        # pair count, so no candidate can be selected without looking at test.
        return _mark_all_unestimable("no_valid_validation_month")

    X_train = train_used.loc[:, list(feature_cols)].to_numpy(dtype=float)
    y_train = train_used["forward_return"].to_numpy(dtype=float)
    val_eval_base = pd.DataFrame(
        {
            "signal_date": val_used["signal_date"].to_numpy(),
            "forward_return": val_used["forward_return"].to_numpy(dtype=float),
        }
    )

    for trial, value in zip(trials, grid):
        try:
            model = _make_model(model_id, value, mc)
            model.fit(X_train, y_train)
            val_pred = predict_scores(model, val_used, feature_cols)
            ic_frame = monthly_rank_ic(val_eval_base.assign(score=val_pred))
            n_months = int(len(ic_frame))
            trial["val_months"] = n_months
            trial["val_rows"] = int(ic_frame["n_pairs"].sum()) if n_months else 0
            if n_months > 0:
                trial["val_mean_rank_ic"] = float(ic_frame["rank_ic"].mean())
                trial["status"] = "evaluated"
                trial["reason"] = ""
            else:
                trial["val_mean_rank_ic"] = float("nan")
                trial["val_months"] = 0
                trial["val_rows"] = 0
                trial["status"] = "unestimable"
                trial["reason"] = "no_valid_validation_month"
        except Exception as exc:  # recorded per candidate, never silently replaces a model
            trial["selected"] = False
            trial["status"] = "fit_failed"
            trial["reason"] = f"{type(exc).__name__}: {exc}"
            trial["val_mean_rank_ic"] = float("nan")
            trial["val_months"] = 0
            trial["val_rows"] = 0

    finite = [
        (i, float(trial["val_mean_rank_ic"]))
        for i, trial in enumerate(trials)
        if np.isfinite(trial["val_mean_rank_ic"])
    ]
    if not finite:
        for trial in trials:
            trial["selected"] = False
            if trial["status"] != "fit_failed":
                trial["status"] = "unestimable"
                trial["reason"] = trial["reason"] or "no_valid_validation_month"
        if all(trial["status"] == "fit_failed" for trial in trials):
            reason = "all_candidates_failed"
        else:
            reason = "no_valid_validation_month"
        return trials, _unestimable_summary(reason), pd.DataFrame(columns=PREDICTION_COLUMNS)

    # Highest validation mean monthly Rank IC wins; a later candidate must beat
    # the incumbent by more than TIE_TOLERANCE, so exact/near ties keep the
    # earlier grid entry.  ``finite`` preserves grid order.
    best_index: int | None = None
    best_mean = -math.inf
    for i, mean_ic in finite:
        if best_index is None or mean_ic > best_mean + TIE_TOLERANCE:
            best_index = i
            best_mean = mean_ic
    assert best_index is not None

    for i, trial in enumerate(trials):
        if i == best_index:
            trial["selected"] = True
            trial["status"] = "selected"
            trial["reason"] = "highest_mean_monthly_rank_ic"
        elif np.isfinite(trial["val_mean_rank_ic"]):
            trial["selected"] = False
            trial["status"] = "not_selected"
            trial["reason"] = (
                "tie_kept_earlier_candidate"
                if abs(float(trial["val_mean_rank_ic"]) - best_mean) <= TIE_TOLERANCE
                else "lower_mean_monthly_rank_ic"
            )
        else:
            trial["selected"] = False
            if trial["status"] != "fit_failed":
                trial["status"] = "unestimable"
                trial["reason"] = trial["reason"] or "no_valid_validation_month"

    best_trial = trials[best_index]
    best_value = grid[best_index]
    summary = {
        "status": "ok",
        "param": best_value,
        "val_mean_rank_ic": float(best_trial["val_mean_rank_ic"]),
        "val_months": int(best_trial["val_months"]),
        "reason": "",
    }

    if len(test_rows) == 0:
        summary["reason"] = "no_test_rows"
        return trials, summary, pd.DataFrame(columns=PREDICTION_COLUMNS)

    # Refit once on ALL admitted train + validation rows (training rows were
    # purged at validation_start, validation rows at fit_asof; both satisfy
    # label_end < fit_asof) and score every test-year row of the score panel.
    # Test labels are not consulted.
    combined = pd.concat([train_used, val_used], ignore_index=True)
    combined = combined.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    try:
        X_refit = combined.loc[:, list(feature_cols)].to_numpy(dtype=float)
        y_refit = combined["forward_return"].to_numpy(dtype=float)
        final_model = _make_model(model_id, best_value, mc)
        final_model.fit(X_refit, y_refit)
        test_pred = predict_scores(final_model, test_rows, feature_cols)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        best_trial["selected"] = False
        best_trial["status"] = "refit_failed"
        best_trial["reason"] = f"refit_failed: {detail}"
        summary["status"] = "unestimable"
        summary["reason"] = f"refit_failed: {detail}"
        return trials, summary, pd.DataFrame(columns=PREDICTION_COLUMNS)

    predictions = pd.DataFrame(
        {
            "model_id": model_id,
            "signal_date": test_rows["signal_date"].to_numpy(),
            "symbol": test_rows["symbol"].to_numpy(),
            "score": np.asarray(test_pred, dtype=float),
            "training_cutoff": fit_asof,
        }
    )
    predictions = predictions.sort_values(
        ["model_id", "signal_date", "symbol"], kind="mergesort"
    ).reset_index(drop=True)
    return trials, summary, predictions[PREDICTION_COLUMNS]


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def run_model_cv(
    score_panel: pd.DataFrame,
    labels: pd.DataFrame,
    folds: Sequence[Mapping[str, Any]] | None,
    config: Mapping[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run the purged walk-forward model selection and produce predictions.

    Parameters
    ----------
    score_panel:
        The fully scored cross-section: one row per ``(signal_date, symbol)``
        with ``signal_date``, ``symbol`` and every ``<factor>_pct`` column
        required by ``config["factors"]``.  Extra columns (scores, returns,
        dates, ...) are ignored by the models.  Feature values must be finite;
        a missing pct column raises ``InputError`` naming the column.
    labels:
        Label table with ``signal_date, symbol, label_end, label_status,
        forward_return``.  It may be wider than ``score_panel`` (label keys
        without a feature row are excluded from training/validation and
        counted in the audit).  Evaluable statuses are ``ok`` and
        ``delisted_settlement``; train/validation also require
        ``label_end < fit_asof``.
    folds:
        Output of :func:`make_folds` (or equivalent mappings).  ``None``
        rebuilds the default folds from ``labels`` and ``config``.  Only
        ``train_keys`` and ``val_keys`` are used for fitting; ``test_keys`` is
        never read on the prediction path.  Training keys are re-purged at
        ``validation_start = (Y-1)-01-01 00:00`` and validation keys at
        ``fit_asof = Y-01-01 00:00`` (taskbook 8.1); hand-built folds without
        ``validation_start`` get the canonical cutoff derived from
        ``test_year``.  The final refit uses admitted train + validation rows
        only, all of which satisfy ``label_end < fit_asof``.
    config:
        Effective configuration with ``factors``, ``models_config`` (or legacy
        ``model_params``) and optional ``models`` (subset of ``ridge`` /
        ``lightgbm``; both when absent).

    Returns
    -------
    predictions:
        Columns ``model_id, signal_date, symbol, score, training_cutoff``,
        unique on ``(model_id, signal_date, symbol)``, sorted by that key.
        ``training_cutoff`` is the fold's ``fit_asof`` timestamp
        (``Asia/Shanghai``).  Covers every test-year ``score_panel`` row for
        each estimable model -- never gated by test labels.
    model_trials:
        One row per ``(test_year, model, hyperparameter candidate)`` with
        ``selected``, ``val_mean_rank_ic``, ``val_months`` and status/reason.
    fold_audit:
        One row per test year: split/purge counts from ``make_folds`` plus
        runtime counts (rows used, missing features, invalid targets, test
        score coverage, selected hyperparameters per model).
    """

    if not isinstance(config, Mapping):
        raise InputError("config must be a mapping")
    tz = resolve_timezone(config)
    factors = _config_factors(config)
    feature_cols = [f"{factor}_pct" for factor in factors]
    mc = resolve_models_config(config)
    enabled = _enabled_models(config)

    labels_n = prepare_labels(labels, tz)
    if "forward_return" not in labels_n.columns:
        raise InputError(
            "labels missing required columns: ['forward_return'] "
            "(needed as the training target)"
        )
    score_n = _prepare_score_panel(score_panel, tz, feature_cols)
    fold_specs = _normalise_folds(folds, tz, labels_n, config)

    label_keys = list(zip(labels_n["signal_date"].tolist(), labels_n["symbol"].tolist()))
    label_pos = {key: i for i, key in enumerate(label_keys)}

    prediction_parts: list[pd.DataFrame] = []
    trial_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    signal_years = score_n["signal_date"].dt.year.to_numpy()

    for spec in fold_specs:
        test_year = int(spec["test_year"])
        fit_asof = spec["fit_asof"]
        validation_start = spec["validation_start"]
        train_keys = spec["train_keys"]
        val_keys = spec["val_keys"]

        # ---- select label rows by fold keys --------------------------------
        train_found = [k for k in train_keys if k in label_pos]
        val_found = [k for k in val_keys if k in label_pos]
        train_label_rows = labels_n.iloc[[label_pos[k] for k in train_found]].reset_index(drop=True)
        val_label_rows = labels_n.iloc[[label_pos[k] for k in val_found]].reset_index(drop=True)

        # Defence in depth: make_folds already filtered these, but re-apply
        # status + the split-specific purge.  Training must satisfy the
        # stricter taskbook 8.1 rule label_end < validation_start; validation
        # needs label_end < fit_asof.  Any supplied training key whose label
        # matured during the validation year is dropped here (and counted).
        train_evaluable, train_filtered = _evaluable_rows(train_label_rows, validation_start)
        val_evaluable, val_filtered = _evaluable_rows(val_label_rows, fit_asof)
        train_overlap_filtered = _overlap_validation_count(
            train_label_rows, validation_start, fit_asof
        )

        train_attached, train_missing_features = _attach_features(
            train_evaluable, score_n, feature_cols, f"train (test_year={test_year})"
        )
        val_attached, val_missing_features = _attach_features(
            val_evaluable, score_n, feature_cols, f"validation (test_year={test_year})"
        )
        train_used, train_invalid_target = _finite_target(train_attached)
        val_used, val_invalid_target = _finite_target(val_attached)

        # ---- test rows: EVERY score_panel row dated in the test year ------
        test_rows = score_n.loc[signal_years == test_year].reset_index(drop=True)
        test_rows = test_rows.sort_values(
            ["signal_date", "symbol"], kind="mergesort"
        ).reset_index(drop=True)
        _assert_finite_features(test_rows, feature_cols, f"test (test_year={test_year})")

        # ---- models --------------------------------------------------------
        summaries: dict[str, dict[str, Any]] = {}
        fold_prediction_rows = 0
        emitted_models: list[str] = []
        for model_id in MODEL_IDS:
            if model_id not in enabled:
                summaries[model_id] = {
                    "status": "disabled",
                    "param": float("nan"),
                    "val_mean_rank_ic": float("nan"),
                    "val_months": 0,
                    "reason": "not_enabled_in_config_models",
                }
                continue
            trials, summary, preds = _run_one_model(
                model_id,
                test_year,
                fit_asof,
                mc,
                train_used,
                val_used,
                test_rows,
                feature_cols,
            )
            trial_rows.extend(trials)
            summaries[model_id] = summary
            if len(preds) > 0:
                prediction_parts.append(preds)
                fold_prediction_rows += int(len(preds))
                emitted_models.append(model_id)

        # ---- fold audit row ------------------------------------------------
        row: dict[str, Any] = {}
        raw_audit = spec["raw"].get("audit") if isinstance(spec["raw"], Mapping) else None
        if isinstance(raw_audit, Mapping):
            row.update(raw_audit)
        row.update(
            {
                "test_year": test_year,
                "fit_asof": fit_asof,
                "validation_start": validation_start,
                "train_keys_missing_labels": int(len(train_keys) - len(train_found)),
                "val_keys_missing_labels": int(len(val_keys) - len(val_found)),
                "train_keys_filtered_out": int(train_filtered),
                "train_keys_filtered_overlap_validation": int(train_overlap_filtered),
                "val_keys_filtered_out": int(val_filtered),
                "train_rows_missing_features": int(train_missing_features),
                "val_rows_missing_features": int(val_missing_features),
                "train_rows_invalid_target": int(train_invalid_target),
                "val_rows_invalid_target": int(val_invalid_target),
                "train_rows_used": int(len(train_used)),
                "val_rows_used": int(len(val_used)),
                "refit_rows": int(len(train_used) + len(val_used)),
                "test_score_rows": int(len(test_rows)),
                "test_score_months": _month_count(test_rows["signal_date"]),
                "test_score_symbols": int(test_rows["symbol"].nunique()),
                "prediction_rows": int(fold_prediction_rows),
                "predicted_models": ";".join(emitted_models),
            }
        )
        for model_id in MODEL_IDS:
            summary = summaries[model_id]
            row[f"{model_id}_status"] = summary["status"]
            if model_id == "ridge":
                row["ridge_alpha"] = summary["param"]
            else:
                row["lightgbm_num_leaves"] = summary["param"]
            row[f"{model_id}_val_mean_rank_ic"] = summary["val_mean_rank_ic"]
            row[f"{model_id}_val_months"] = summary["val_months"]
            row[f"{model_id}_reason"] = summary["reason"]
        audit_rows.append(row)

    # ---- assemble predictions ------------------------------------------------
    if prediction_parts:
        predictions = pd.concat(prediction_parts, ignore_index=True)
        predictions = predictions.sort_values(
            ["model_id", "signal_date", "symbol"], kind="mergesort"
        ).reset_index(drop=True)
        predictions = predictions.loc[:, PREDICTION_COLUMNS].copy()
        predictions["model_id"] = predictions["model_id"].astype(str)
        predictions["signal_date"] = pd.to_datetime(predictions["signal_date"]).astype("datetime64[ns]")
        predictions["symbol"] = predictions["symbol"].astype(str)
        predictions["score"] = predictions["score"].astype("float64")
        predictions["training_cutoff"] = pd.to_datetime(
            predictions["training_cutoff"]
        ).dt.as_unit("ns")
        if predictions.duplicated(["model_id", "signal_date", "symbol"]).any():
            raise InputError(
                "internal error: predictions contain duplicate (model_id, signal_date, symbol) keys"
            )
    else:
        predictions = empty_predictions(tz)

    # ---- assemble model_trials ------------------------------------------------
    if trial_rows:
        model_trials = pd.DataFrame(trial_rows)
        for col in MODEL_TRIAL_COLUMNS:
            if col not in model_trials.columns:
                model_trials[col] = np.nan
        model_trials = model_trials.loc[:, MODEL_TRIAL_COLUMNS]
        model_trials = model_trials.sort_values(
            ["test_year", "model_id", "candidate_index"], kind="mergesort"
        ).reset_index(drop=True)
        model_trials["test_year"] = model_trials["test_year"].astype("int64")
        model_trials["candidate_index"] = model_trials["candidate_index"].astype("int64")
        model_trials["selected"] = model_trials["selected"].astype(bool)
        model_trials["val_months"] = model_trials["val_months"].astype("int64")
        model_trials["val_rows"] = model_trials["val_rows"].astype("int64")
        model_trials["train_rows"] = model_trials["train_rows"].astype("int64")
        model_trials["val_mean_rank_ic"] = model_trials["val_mean_rank_ic"].astype("float64")
    else:
        model_trials = pd.DataFrame(columns=MODEL_TRIAL_COLUMNS)

    # ---- assemble fold_audit --------------------------------------------------
    if audit_rows:
        fold_audit = pd.DataFrame(audit_rows)
        fold_audit = fold_audit.reindex(columns=FOLD_AUDIT_COLUMNS)
        fold_audit = fold_audit.sort_values("test_year", kind="mergesort").reset_index(drop=True)
        fold_audit["test_year"] = fold_audit["test_year"].astype("int64")
    else:
        fold_audit = pd.DataFrame(columns=FOLD_AUDIT_COLUMNS)

    return predictions, model_trials, fold_audit


__all__ = [
    "DEFAULT_MODELS_CONFIG",
    "FOLD_AUDIT_COLUMNS",
    "MODEL_TRIAL_COLUMNS",
    "TIE_TOLERANCE",
    "make_lgbm_regressor",
    "make_ridge_pipeline",
    "resolve_models_config",
    "run_model_cv",
]
