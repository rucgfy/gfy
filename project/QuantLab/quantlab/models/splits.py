"""Purged walk-forward splits for the QuantLab model layer.

Contract: ``docs/IMPLEMENTATION_CONTRACT.md`` Module C and taskbook sections
8 and 11.

For an evaluation (test) year ``Y`` the fold is defined as:

* training candidates: signal years ``Y-5 .. Y-2``, purged with
  ``label_end < validation_start`` (taskbook section 8.1);
* validation candidates: signal year ``Y-1``, purged with
  ``label_end < fit_asof``;
* test signals: signal year ``Y``;
* ``validation_start = (Y-1)-01-01 00:00`` and
  ``fit_asof = Y-01-01 00:00`` in the configured exchange timezone
  (``Asia/Shanghai`` for the project configuration).

A candidate label is *evaluable* when ``label_status`` is ``"ok"`` or the
research layer's resolved-delisting status ``"delisted_settlement"``.  A
training label is admitted only when it is evaluable and
``label_end < validation_start``: November/December ``Y-2`` labels mature
during the validation year (after ``validation_start``) and are therefore
excluded from candidate training even when they are already known at
``fit_asof``.  A validation label is admitted only when evaluable and
``label_end < fit_asof``.  Both inequalities are strict: a label that becomes
knowable exactly at the cutoff is not admitted.  The final refit uses the
admitted train and validation rows together; every one of them satisfies
``label_end < fit_asof``.

``train_keys``, ``val_keys`` and ``test_keys`` are sorted, de-duplicated lists
of ``(signal_date, symbol)`` tuples (naive ``pd.Timestamp`` + ``str``), i.e. the
shared label primary key.  ``test_keys`` contains *every* label key dated in
the test year (including not-yet-evaluable ones) and is audit metadata only:
the training entry point always predicts every test-year ``score_panel`` row,
so changing or removing test labels cannot change predictions.

The returned ``audit`` mapping is a flat summary of the purge: candidate/usable
row, month and symbol counts plus the number of dropped unmatured,
validation-overlap (training only), missing-label-end and invalid-status
labels.  Excluded rows are partitioned exactly into those four categories, so
``*_excluded_rows == *_excluded_unmatured_rows +
*_excluded_overlap_validation_rows + *_excluded_missing_label_end_rows +
*_excluded_invalid_status_rows``.  Timestamps are timezone-aware
``pd.Timestamp``/``pd.NaT`` values (serialise with ``default=str``), as in
``fold_audit``.  No random row splitting is performed anywhere.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..errors import InputError

#: Evaluation years used when ``years`` is not supplied.  2025 is the
#: independent holdout and is only produced when explicitly requested.
DEFAULT_EVAL_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023, 2024)

#: ``label_status`` values whose ``forward_return`` is considered evaluable.
#: ``ok`` is the normal case; ``delisted_settlement`` is a resolved delisting
#: return supplied by the research layer.  Unresolved delisting
#: (``delisting_unresolved``) and every other status are excluded.
EVALUABLE_LABEL_STATUSES: tuple[str, ...] = ("ok", "delisted_settlement")

#: Primary-key columns shared by labels, scores and predictions.
KEY_COLUMNS: tuple[str, str] = ("signal_date", "symbol")

LABEL_REQUIRED_COLUMNS: tuple[str, ...] = (
    "signal_date",
    "symbol",
    "label_end",
    "label_status",
)


# ---------------------------------------------------------------------------
# Date / key normalisation helpers (shared with ``train.py``)
# ---------------------------------------------------------------------------


def resolve_timezone(config: Mapping[str, Any] | None = None) -> str:
    """Return the exchange timezone declared by ``config`` (default Shanghai)."""

    tz: Any = None
    if isinstance(config, Mapping):
        tz = config.get("timezone")
    tz = str(tz).strip() if tz not in (None, "") else "Asia/Shanghai"
    try:
        ZoneInfo(tz)
    except Exception as exc:  # invalid IANA name
        raise InputError(f"invalid config timezone {tz!r}: {exc}") from exc
    return tz


def _parse_datetime_values(values: Any, field: str) -> pd.Series:
    """Best-effort datetime parsing for naive/aware/mixed-offset inputs."""

    if isinstance(values, pd.Series):
        raw = values.reset_index(drop=True)
    else:
        raw = pd.Series(list(values))

    try:
        parsed = pd.to_datetime(raw, errors="coerce")
    except Exception:
        parsed = pd.Series([pd.NaT] * len(raw), dtype="datetime64[ns]")

    if pd.api.types.is_datetime64_any_dtype(parsed.dtype):
        return parsed

    # Mixed UTC offsets (or object dtype) are parsed as UTC first and then
    # converted to the exchange timezone by the caller.
    try:
        return pd.to_datetime(raw, errors="coerce", utc=True)
    except Exception as exc:
        raise InputError(f"{field} could not be parsed as datetimes: {exc}") from exc


def normalise_signal_dates(values: Any, tz: str, *, field: str = "signal_date") -> pd.Series:
    """Return exchange-local, timezone-naive dates normalised to midnight.

    Signal dates in the project are naive dates representing a trading day in
    the exchange timezone.  Aware inputs are converted to ``tz`` first and
    then made naive; the time component is dropped because all model splits
    are by whole signal day.
    """

    raw = values.reset_index(drop=True) if isinstance(values, pd.Series) else pd.Series(list(values))
    parsed = _parse_datetime_values(raw, field)
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        parsed = parsed.dt.tz_convert(tz).dt.tz_localize(None)
    else:
        parsed = pd.to_datetime(parsed, errors="coerce")

    invalid = parsed.isna().to_numpy()
    if invalid.any():
        examples = raw.loc[invalid].head(3).tolist()
        raise InputError(
            f"{field} has {int(invalid.sum())} missing or unparseable value(s); "
            f"examples: {examples!r}"
        )
    out = parsed.dt.normalize().astype("datetime64[ns]")
    return pd.Series(out.to_numpy(), name=getattr(values, "name", None))


def normalise_label_end(values: Any, tz: str, *, field: str = "label_end") -> pd.Series:
    """Return ``Asia/Shanghai`` (``tz``) timezone-aware label-end timestamps.

    Naive values are interpreted as exchange-local wall time and localised;
    aware values are converted.  ``NaT`` is preserved (an unknown maturity
    time can never satisfy ``label_end < validation_start`` or
    ``label_end < fit_asof`` and is excluded with an audit count).
    """

    raw = values.reset_index(drop=True) if isinstance(values, pd.Series) else pd.Series(list(values))
    parsed = _parse_datetime_values(raw, field)
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        out = parsed.dt.tz_convert(tz)
    else:
        out = parsed.dt.tz_localize(tz)
    out = out.dt.as_unit("ns")
    return pd.Series(out.to_numpy(), name=getattr(values, "name", None))


def prepare_labels(labels: pd.DataFrame, tz: str) -> pd.DataFrame:
    """Validate and normalise a label table without mutating the caller's frame.

    Requires ``signal_date, symbol, label_end, label_status``.  ``symbol`` is
    stringified, signal dates become naive midnight dates, label ends become
    ``tz``-aware timestamps and duplicate primary keys raise ``InputError``.
    """

    if not isinstance(labels, pd.DataFrame):
        raise InputError("labels must be a pandas DataFrame")
    missing = [c for c in LABEL_REQUIRED_COLUMNS if c not in labels.columns]
    if missing:
        raise InputError(f"labels missing required columns: {missing}")

    df = labels.copy().reset_index(drop=True)

    df["signal_date"] = normalise_signal_dates(
        df["signal_date"], tz, field="labels.signal_date"
    ).to_numpy()
    df["label_end"] = normalise_label_end(
        df["label_end"], tz, field="labels.label_end"
    ).to_numpy()

    symbol = df["symbol"]
    if symbol.isna().any():
        examples = df.loc[symbol.isna(), "signal_date"].head(3).astype(str).tolist()
        raise InputError(f"labels.symbol has missing values (e.g. at signal dates {examples})")
    symbol = symbol.astype(str).str.strip()
    if (symbol == "").any():
        raise InputError("labels.symbol has empty values")
    df["symbol"] = symbol

    status = df["label_status"]
    status_na = status.isna()
    status = status.astype("object").where(~status_na, "").astype(str).str.strip()
    df["label_status"] = status

    duplicate = df.duplicated(subset=list(KEY_COLUMNS), keep=False)
    if duplicate.any():
        examples = (
            df.loc[duplicate, list(KEY_COLUMNS)]
            .drop_duplicates()
            .head(5)
            .astype(str)
            .to_dict("records")
        )
        raise InputError(
            "labels has duplicate (signal_date, symbol) keys, e.g. "
            f"{examples}; labels must be unique on the shared primary key"
        )
    return df


def normalise_keys(keys: Any, tz: str, *, field: str = "keys") -> list[tuple[pd.Timestamp, str]]:
    """Normalise a fold key collection to a sorted, unique list of tuples.

    Accepts ``None``/empty, an iterable of ``(signal_date, symbol)`` pairs, a
    ``MultiIndex`` or a DataFrame with ``signal_date`` and ``symbol`` columns.
    """

    if keys is None:
        return []

    if isinstance(keys, pd.DataFrame):
        missing = [c for c in KEY_COLUMNS if c not in keys.columns]
        if missing:
            raise InputError(f"{field} DataFrame missing key columns: {missing}")
        pairs = list(zip(keys["signal_date"].tolist(), keys["symbol"].tolist()))
    elif isinstance(keys, pd.MultiIndex):
        pairs = [tuple(item) for item in keys.tolist()]
    elif isinstance(keys, (str, bytes)):
        raise InputError(f"{field} must be a sequence of (signal_date, symbol) pairs, not a string")
    else:
        try:
            pairs = list(keys)
        except TypeError as exc:
            raise InputError(f"{field} must be a sequence of (signal_date, symbol) pairs") from exc

    if not pairs:
        return []

    clean: list[tuple[Any, Any]] = []
    for i, item in enumerate(pairs):
        if isinstance(item, (str, bytes)):
            raise InputError(f"{field}[{i}] must be a (signal_date, symbol) pair, got {item!r}")
        if isinstance(item, Mapping):
            try:
                item = (item["signal_date"], item["symbol"])
            except KeyError as exc:
                raise InputError(f"{field}[{i}] mapping must contain signal_date and symbol") from exc
        try:
            pair = tuple(item)
        except TypeError as exc:
            raise InputError(f"{field}[{i}] must be a (signal_date, symbol) pair, got {item!r}") from exc
        if len(pair) != 2:
            raise InputError(f"{field}[{i}] must have exactly two elements, got {item!r}")
        clean.append(pair)

    date_values = pd.Series([p[0] for p in clean], dtype="object")
    symbol_values = pd.Series([p[1] for p in clean], dtype="object")
    if symbol_values.isna().any():
        raise InputError(f"{field} contains a missing symbol")
    symbols = symbol_values.astype(str).str.strip()

    dates = normalise_signal_dates(date_values, tz, field=f"{field}.signal_date")
    frame = pd.DataFrame({"signal_date": dates.to_numpy(), "symbol": symbols.to_numpy()})
    frame = frame.drop_duplicates(subset=list(KEY_COLUMNS))
    frame = frame.sort_values(list(KEY_COLUMNS), kind="mergesort").reset_index(drop=True)
    return list(zip(frame["signal_date"].tolist(), frame["symbol"].tolist()))


# ---------------------------------------------------------------------------
# Small audit helpers
# ---------------------------------------------------------------------------


def _month_count(dates: pd.Series) -> int:
    if len(dates) == 0:
        return 0
    return int(pd.PeriodIndex(pd.to_datetime(dates), freq="M").nunique())


def _keys_from_mask(df: pd.DataFrame, mask: np.ndarray) -> list[tuple[pd.Timestamp, str]]:
    if not bool(mask.any()):
        return []
    sub = df.loc[mask, list(KEY_COLUMNS)].sort_values(list(KEY_COLUMNS), kind="mergesort")
    return list(sub.itertuples(index=False, name=None))


def _split_audit(
    df: pd.DataFrame,
    candidate_mask: np.ndarray,
    usable_mask: np.ndarray,
    status_ok: np.ndarray,
    has_end: np.ndarray,
    matured: np.ndarray,
    prefix: str,
    overlap_mask: np.ndarray | None = None,
) -> dict[str, Any]:
    """Counts for one candidate split (train or validation).

    ``matured`` is ``label_end < fit_asof``.  ``usable_mask`` is the split's
    admission mask (for training it is stricter: ``label_end <
    validation_start``).  ``overlap_mask`` (training only) identifies matured
    labels excluded because their holding period overlaps the validation
    year.  The exclusion categories form an exact partition of
    ``candidate_mask & ~usable_mask``.
    """

    dates = df["signal_date"]

    invalid_status = candidate_mask & ~status_ok
    missing_end = candidate_mask & status_ok & ~has_end
    future = candidate_mask & status_ok & has_end & ~matured
    excluded = candidate_mask & ~usable_mask

    audit: dict[str, Any] = {
        f"{prefix}_candidate_rows": int(candidate_mask.sum()),
        f"{prefix}_candidate_months": _month_count(dates[candidate_mask]),
        f"{prefix}_rows": int(usable_mask.sum()),
        f"{prefix}_months": _month_count(dates[usable_mask]),
        f"{prefix}_symbols": int(df.loc[usable_mask, "symbol"].nunique()),
        f"{prefix}_excluded_rows": int(excluded.sum()),
        f"{prefix}_excluded_unmatured_rows": int(future.sum()),
        f"{prefix}_excluded_unmatured_months": _month_count(dates[future]),
    }
    if overlap_mask is not None:
        audit[f"{prefix}_excluded_overlap_validation_rows"] = int(overlap_mask.sum())
        audit[f"{prefix}_excluded_overlap_validation_months"] = _month_count(dates[overlap_mask])
    audit.update(
        {
            f"{prefix}_excluded_missing_label_end_rows": int(missing_end.sum()),
            f"{prefix}_excluded_invalid_status_rows": int(invalid_status.sum()),
        }
    )
    return audit


def _normalise_years(years: Iterable[int] | None) -> list[int]:
    if years is None:
        return list(DEFAULT_EVAL_YEARS)
    if isinstance(years, (str, bytes)):
        raise InputError("years must be an iterable of integer calendar years, e.g. [2020, 2021]")
    try:
        raw = list(years)
    except TypeError as exc:
        raise InputError("years must be an iterable of integer calendar years, e.g. [2020, 2021]") from exc
    out: list[int] = []
    for value in raw:
        if isinstance(value, (bool, np.bool_)):
            raise InputError(f"invalid year {value!r}; expected an integer calendar year")
        try:
            year = int(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"invalid year {value!r}; expected an integer calendar year") from exc
        if year != value or not 1900 <= year <= 2200:
            raise InputError(f"invalid year {value!r}; expected an integer calendar year")
        out.append(year)
    return sorted(set(out))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def make_folds(
    labels: pd.DataFrame,
    config: Mapping[str, Any] | None = None,
    years: Iterable[int] | None = None,
) -> list[dict[str, Any]]:
    """Build purged walk-forward folds from a label table.

    Parameters
    ----------
    labels:
        Label rows with ``signal_date, symbol, label_end, label_status`` (and
        normally ``forward_return``, which is not needed for splitting).
    config:
        Configuration mapping; only ``timezone`` is consulted here
        (``Asia/Shanghai`` when absent).
    years:
        Evaluation years.  Defaults to ``[2020, 2021, 2022, 2023, 2024]``;
        pass ``[2025]`` explicitly for the independent holdout.

    Returns
    -------
    list[dict]
        One mapping per test year with keys ``test_year``, ``train_years``,
        ``val_year``, ``validation_start``, ``fit_asof``, ``train_keys``,
        ``val_keys``, ``test_keys`` and ``audit``.  ``validation_start`` and
        ``fit_asof`` are timezone-aware ``pd.Timestamp`` values at
        ``(Y-1)-01-01 00:00`` and ``Y-01-01 00:00`` exchange time.

    Notes
    -----
    * Training candidates are signal years ``Y-5..Y-2``, admitted only when
      evaluable and ``label_end < validation_start`` (taskbook section 8.1).
      Nov/Dec ``Y-2`` labels mature during the validation year and are
      excluded from training even if they are already known at ``fit_asof``.
    * Validation candidates are signal year ``Y-1``, admitted only when
      evaluable and ``label_end < fit_asof``.
    * ``test_keys`` is every label key with a signal date in year ``Y``.  It
      is audit metadata only and never gates predictions.
    """

    tz = resolve_timezone(config)
    if not isinstance(labels, pd.DataFrame):
        raise InputError("labels must be a pandas DataFrame")
    df = prepare_labels(labels, tz)
    eval_years = _normalise_years(years)

    signal_year = df["signal_date"].dt.year.astype("int64").to_numpy()
    status_ok = df["label_status"].isin(EVALUABLE_LABEL_STATUSES).to_numpy(dtype=bool)
    has_end = df["label_end"].notna().to_numpy(dtype=bool)
    dates = df["signal_date"]

    folds: list[dict[str, Any]] = []
    for test_year in eval_years:
        validation_start = pd.Timestamp(
            year=int(test_year) - 1, month=1, day=1, tz=tz
        ).as_unit("ns")
        fit_asof = pd.Timestamp(year=int(test_year), month=1, day=1, tz=tz).as_unit("ns")
        train_years = [int(test_year) - i for i in (5, 4, 3, 2)]
        val_year = int(test_year) - 1

        # NaT compares False, so a missing label_end is never matured.
        # ``matured`` (< fit_asof) governs what is already knowable at model
        # selection time; the stricter ``train_matured`` (< validation_start)
        # is the taskbook 8.1 purge that keeps training labels out of the
        # validation year's holding periods.
        matured = (df["label_end"] < fit_asof).to_numpy(dtype=bool)
        train_matured = (df["label_end"] < validation_start).to_numpy(dtype=bool)

        train_candidate = np.isin(signal_year, train_years)
        val_candidate = signal_year == val_year
        test_candidate = signal_year == int(test_year)

        train_mask = train_candidate & status_ok & train_matured
        val_mask = val_candidate & status_ok & matured

        # Training labels that are already known at fit_asof but mature during
        # the validation year: excluded from training as holding-period
        # overlap with validation, even though they are usable in principle.
        train_overlap = train_candidate & status_ok & matured & ~train_matured

        train_keys = _keys_from_mask(df, train_mask)
        val_keys = _keys_from_mask(df, val_mask)
        test_keys = _keys_from_mask(df, test_candidate)

        audit: dict[str, Any] = {
            "test_year": int(test_year),
            "fit_asof": fit_asof,
            "validation_start": validation_start,
            "train_years": f"{train_years[0]}-{train_years[-1]}",
            "val_year": int(val_year),
        }
        audit.update(
            _split_audit(
                df,
                train_candidate,
                train_mask,
                status_ok,
                has_end,
                matured,
                "train",
                overlap_mask=train_overlap,
            )
        )
        audit.update(
            _split_audit(
                df, val_candidate, val_mask, status_ok, has_end, matured, "val"
            )
        )
        # For the test year "evaluable" means the label was resolved (status)
        # and carries a label_end; it is independent of fit_asof because test
        # signals necessarily mature after the fold's training cutoff.  A
        # status of "ok" means the research layer resolved the label; an
        # unresolved delisting or missing label_end is not evaluable.
        test_evaluable = status_ok & has_end
        audit.update(
            {
                "test_rows": int(test_candidate.sum()),
                "test_months": _month_count(dates[test_candidate]),
                "test_symbols": int(df.loc[test_candidate, "symbol"].nunique()),
                "test_evaluable_rows": int((test_candidate & test_evaluable).sum()),
                "test_evaluable_months": _month_count(dates[test_candidate & test_evaluable]),
                "test_evaluable_symbols": int(
                    df.loc[test_candidate & test_evaluable, "symbol"].nunique()
                ),
                "test_excluded_rows": int((test_candidate & ~test_evaluable).sum()),
                "test_excluded_invalid_status_rows": int(
                    (test_candidate & ~status_ok).sum()
                ),
                "test_excluded_missing_label_end_rows": int(
                    (test_candidate & status_ok & ~has_end).sum()
                ),
            }
        )

        # Label-end maxima of the rows actually admitted to train/validation.
        for prefix, mask in (("train", train_mask), ("val", val_mask)):
            audit[f"{prefix}_max_label_end"] = (
                df.loc[mask, "label_end"].max() if bool(mask.any()) else pd.NaT
            )

        # Fold-wide purge totals over train + validation candidates.  The four
        # exclusion categories partition ``excluded`` exactly:
        # invalid status | missing label_end | unmatured at fit_asof |
        # training label maturing during validation (overlap).
        excluded = (train_candidate & ~train_mask) | (val_candidate & ~val_mask)
        excluded_future = (
            (train_candidate | val_candidate) & status_ok & has_end & ~matured
        )
        excluded_overlap = train_overlap
        audit["excluded_rows"] = int(excluded.sum())
        audit["excluded_months"] = _month_count(dates[excluded])
        audit["excluded_unmatured_rows"] = int(excluded_future.sum())
        audit["excluded_unmatured_months"] = _month_count(dates[excluded_future])
        audit["excluded_overlap_validation_rows"] = int(excluded_overlap.sum())
        audit["excluded_overlap_validation_months"] = _month_count(dates[excluded_overlap])
        audit["excluded_missing_label_end_rows"] = int(
            ((train_candidate | val_candidate) & status_ok & ~has_end).sum()
        )
        audit["excluded_invalid_status_rows"] = int(
            ((train_candidate | val_candidate) & ~status_ok).sum()
        )

        folds.append(
            {
                "test_year": int(test_year),
                "train_years": train_years,
                "val_year": int(val_year),
                "validation_start": validation_start,
                "fit_asof": fit_asof,
                "train_keys": train_keys,
                "val_keys": val_keys,
                "test_keys": test_keys,
                "audit": audit,
            }
        )
    return folds


__all__ = [
    "DEFAULT_EVAL_YEARS",
    "EVALUABLE_LABEL_STATUSES",
    "KEY_COLUMNS",
    "LABEL_REQUIRED_COLUMNS",
    "make_folds",
    "normalise_keys",
    "normalise_label_end",
    "normalise_signal_dates",
    "prepare_labels",
    "resolve_timezone",
]
