"""Internal helpers shared by the QuantLab research layer.

The public contract for this package is documented in
``docs/IMPLEMENTATION_CONTRACT.md`` (Module B).  Everything in this module is
private; it only centralises date/symbol coercion and validation so that
features, factors, labels and diagnostics agree on exact dtypes.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

SHANGHAI_TZ = "Asia/Shanghai"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def ensure_dataframe(obj: Any, *, table: str) -> pd.DataFrame:
    if not isinstance(obj, pd.DataFrame):
        raise InputError(f"{table} must be a pandas DataFrame, got {type(obj).__name__}")
    return obj


def ensure_columns(df: pd.DataFrame, required: list[str] | tuple[str, ...], *, table: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise DataValidationError(f"{table} missing required columns: {missing}")


def ensure_unique(df: pd.DataFrame, subset: list[str] | tuple[str, ...], *, table: str) -> None:
    subset = list(subset)
    dup = df.duplicated(subset=subset, keep=False)
    if bool(dup.any()):
        examples = df.loc[dup, subset].head(3).to_dict("records")
        raise DataValidationError(
            f"{table}: duplicate keys on {subset} ({int(dup.sum())} rows), e.g. {examples}"
        )


# ---------------------------------------------------------------------------
# Date / timestamp coercion
# ---------------------------------------------------------------------------
def to_naive_dates(values: Any, *, name: str = "date") -> pd.Series:
    """Coerce to normalised, timezone-naive ``datetime64[ns]`` (Asia/Shanghai).

    The contract stores trading dates as naive dates.  Timezone-aware inputs
    are accepted for convenience and converted to their Shanghai calendar date
    first, so an instant such as ``2024-03-01 00:30+08:00`` is still
    ``2024-03-01``.
    """

    s = values if isinstance(values, pd.Series) else pd.Series(values)
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        local = s.dt.tz_convert(SHANGHAI_TZ).dt.tz_localize(None)
        return local.dt.normalize()

    try:
        parsed = pd.to_datetime(s, errors="raise")
    except Exception as exc:  # pragma: no cover - message is covered via tests on other inputs
        raise DataValidationError(f"{name}: cannot parse as dates: {exc}") from exc

    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        parsed = parsed.dt.tz_convert(SHANGHAI_TZ).dt.tz_localize(None)
    elif parsed.dtype == object:  # mixed UTC offsets, or all-None / mixed objects
        try:
            parsed = (
                pd.to_datetime(s, errors="raise", utc=True)
                .dt.tz_convert(SHANGHAI_TZ)
                .dt.tz_localize(None)
            )
        except Exception as exc:
            raise DataValidationError(f"{name}: cannot parse as dates: {exc}") from exc
    return parsed.dt.normalize()


def to_single_date(value: Any, *, name: str = "signal_date") -> pd.Timestamp:
    """Coerce a scalar date to a normalised naive ``pd.Timestamp``."""

    if value is None:
        raise InputError(f"{name} is required")
    try:
        if pd.isna(value):
            raise InputError(f"{name} must not be missing")
    except (TypeError, ValueError):
        pass
    try:
        ts = pd.Timestamp(value)
    except Exception as exc:
        raise InputError(f"{name}: cannot parse {value!r} as a date: {exc}") from exc
    if pd.isna(ts):
        raise InputError(f"{name} must not be missing")
    if ts.tzinfo is not None:
        ts = ts.tz_convert(SHANGHAI_TZ).tz_localize(None)
    return ts.normalize()


def to_shanghai_aware(values: Any, *, name: str = "available_at") -> pd.Series:
    """Coerce timestamps to tz-aware ``Asia/Shanghai`` (naive => Shanghai local)."""

    s = values if isinstance(values, pd.Series) else pd.Series(values)
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        return s.dt.tz_convert(SHANGHAI_TZ)

    try:
        parsed = pd.to_datetime(s, errors="raise")
    except Exception as exc:
        raise DataValidationError(f"{name}: cannot parse as timestamps: {exc}") from exc

    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        return parsed.dt.tz_convert(SHANGHAI_TZ)
    if parsed.dtype == object:
        try:
            parsed = pd.to_datetime(s, errors="raise", utc=True).dt.tz_convert(SHANGHAI_TZ)
        except Exception as exc:
            raise DataValidationError(f"{name}: cannot parse as timestamps: {exc}") from exc
        return parsed
    # Naive wall-clock timestamps are interpreted as Asia/Shanghai local time.
    return parsed.dt.tz_localize(SHANGHAI_TZ)


def shanghai_timestamp(day: Any, *, hour: int = 0, minute: int = 0) -> pd.Timestamp:
    """A tz-aware Asia/Shanghai timestamp on the given calendar date."""

    ts = day if isinstance(day, pd.Timestamp) else pd.Timestamp(day)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(SHANGHAI_TZ).tz_localize(None)
    return ts.normalize().tz_localize(SHANGHAI_TZ) + pd.Timedelta(hour * 60 + minute, unit="m")


# ---------------------------------------------------------------------------
# Symbol / boolean / numeric coercion
# ---------------------------------------------------------------------------
def normalize_symbols(values: Any, *, name: str = "symbol") -> pd.Series:
    """Return symbols as stripped ``object`` strings, preserving leading zeros."""

    s = values if isinstance(values, pd.Series) else pd.Series(values)
    na = s.isna()
    if bool(na.any()):
        first = s.index[na][0]
        raise DataValidationError(
            f"{name}: contains {int(na.sum())} missing value(s); first at index {first!r}"
        )
    return pd.Series(
        [str(v).strip() for v in s.tolist()],
        index=s.index,
        name=s.name,
        dtype=object,
    )


def coerce_numeric(values: Any, *, name: str = "value") -> pd.Series:
    """Coerce to float64 and map +/-inf to NaN (kept NaN as missing)."""

    s = values if isinstance(values, pd.Series) else pd.Series(values)
    try:
        out = pd.to_numeric(s, errors="coerce").astype("float64")
    except Exception as exc:
        raise DataValidationError(f"{name}: cannot coerce to numeric: {exc}") from exc
    return out.replace([np.inf, -np.inf], np.nan)


def to_nullable_bool(values: Any) -> pd.Series:
    """Best-effort conversion to pandas' nullable ``boolean`` dtype."""

    s = values if isinstance(values, pd.Series) else pd.Series(values)
    if isinstance(s.dtype, pd.BooleanDtype):
        return s
    if pd.api.types.is_bool_dtype(s):
        return s.astype("boolean")
    num = pd.to_numeric(s, errors="coerce")
    if int(num.notna().sum()) == int(s.notna().sum()):
        return num.map(lambda v: pd.NA if pd.isna(v) else bool(v != 0)).astype("boolean")
    mapped = s.map(
        lambda v: pd.NA
        if pd.isna(v)
        else str(v).strip().lower() in {"true", "1", "yes", "y", "t"}
    )
    return mapped.astype("boolean")


def extract_date_series(obj: Any, *, column: str = "date", name: str = "calendar") -> pd.Series:
    """Extract a naive date Series from a DataFrame / Series / index / iterable."""

    if isinstance(obj, pd.DataFrame):
        if column not in obj.columns:
            raise DataValidationError(f"{name} missing required column {column!r}")
        vals: Any = obj[column]
    elif isinstance(obj, pd.Series):
        vals = obj
    elif isinstance(obj, pd.DatetimeIndex):
        vals = pd.Series(obj)
    else:
        vals = pd.Series(list(obj))
    return to_naive_dates(vals, name=name)
