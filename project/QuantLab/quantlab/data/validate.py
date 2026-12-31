"""Validation of QuantLab normalized data tables against the shared contract.

The validator is deliberately strict where silent repair would corrupt a
research result: duplicate primary keys, overlapping membership intervals,
non-positive prices, negative turnover/volume, bad dates or unknown trading
status are *blocking* errors and raise ``DataValidationError``.  Softer issues
(e.g. suspicious turnover units, adjusted-price factor changes that may be
explained by corporate actions, missing optional tables) are recorded as
warnings and returned in the quality summary.

``validate_tables`` never de-duplicates, fills or rewrites the caller's
frames.  Normalization happens earlier, in :mod:`quantlab.data.ingest`.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

from ..artifacts import utc_now_iso
from ..errors import DataValidationError

LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1

#: Canonical table order.  ``calendar``/``members``/``bars`` are the core
#: tables of a snapshot; the remaining ones may be absent in a degraded real
#: snapshot (the taskbook allows e.g. a price-only study) and are then
#: reported as warnings.
TABLE_ORDER: tuple[str, ...] = (
    "calendar",
    "members",
    "bars",
    "security_rules",
    "events",
    "benchmark",
    "fundamentals",
    "exposures",
)
CORE_TABLES: tuple[str, ...] = ("calendar", "members", "bars")
OPTIONAL_TABLES: tuple[str, ...] = tuple(t for t in TABLE_ORDER if t not in CORE_TABLES)

#: Required columns per normalized table (contract Module A / shared tables).
SCHEMAS: dict[str, list[str]] = {
    "calendar": ["date"],
    "members": ["symbol", "in_date", "out_date"],
    "bars": [
        "date",
        "symbol",
        "open",
        "close",
        "adj_open",
        "adj_close",
        "turnover",
        "status",
        "volume",
        "is_st",
    ],
    "security_rules": [
        "date",
        "symbol",
        "buy_min",
        "buy_step",
        "sell_step",
        "limit_up",
        "limit_down",
        "has_limit",
        "can_buy_open",
        "can_sell_open",
    ],
    "events": [
        "event_id",
        "symbol",
        "type",
        "record_date",
        "effective_date",
        "pay_date",
        "cash_per_share",
        "share_multiplier",
        "settlement_price",
    ],
    "benchmark": ["date", "close", "index_code", "return_type"],
    "fundamentals": [
        "symbol",
        "report_end",
        "available_at",
        "version",
        "net_profit_ytd",
        "equity",
        "revenue_ytd",
        "assets",
        "liabilities",
        "ocf_ytd",
    ],
    "exposures": ["date", "symbol", "industry", "market_cap"],
}

#: Primary key columns.  ``out_date`` is a property of the interval, not a key.
PRIMARY_KEYS: dict[str, list[str]] = {
    "calendar": ["date"],
    "members": ["symbol", "in_date"],
    "bars": ["date", "symbol"],
    "security_rules": ["date", "symbol"],
    "events": ["event_id"],
    "benchmark": ["date"],
    "fundamentals": ["symbol", "report_end", "available_at", "version"],
    "exposures": ["date", "symbol"],
}

DATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "calendar": ("date",),
    "members": ("in_date", "out_date"),
    "bars": ("date",),
    "security_rules": ("date",),
    "events": ("record_date", "effective_date", "pay_date"),
    "benchmark": ("date",),
    "fundamentals": ("report_end",),
    "exposures": ("date",),
}

TZ_COLUMNS: dict[str, tuple[str, ...]] = {"fundamentals": ("available_at",)}

BOOL_COLUMNS: dict[str, tuple[str, ...]] = {
    "bars": ("is_st",),
    "security_rules": ("has_limit", "can_buy_open", "can_sell_open"),
}

FLOAT_COLUMNS: dict[str, tuple[str, ...]] = {
    "bars": ("open", "close", "adj_open", "adj_close", "turnover"),
    "security_rules": ("limit_up", "limit_down"),
    "events": ("cash_per_share", "share_multiplier", "settlement_price"),
    "benchmark": ("close",),
    "fundamentals": (
        "net_profit_ytd",
        "equity",
        "revenue_ytd",
        "assets",
        "liabilities",
        "ocf_ytd",
    ),
    "exposures": ("market_cap",),
}

INT_COLUMNS: dict[str, tuple[str, ...]] = {
    "bars": ("volume",),
    "security_rules": ("buy_min", "buy_step", "sell_step"),
    "fundamentals": ("version",),
}

STRING_COLUMNS: dict[str, tuple[str, ...]] = {
    name: tuple(
        c
        for c in cols
        if c not in DATE_COLUMNS.get(name, ())
        and c not in TZ_COLUMNS.get(name, ())
        and c not in BOOL_COLUMNS.get(name, ())
        and c not in FLOAT_COLUMNS.get(name, ())
        and c not in INT_COLUMNS.get(name, ())
    )
    for name, cols in SCHEMAS.items()
}

STATUS_VALUES = {"normal", "suspended"}
KNOWN_EVENT_TYPES = {"dividend", "stock_bonus", "stock_split", "split", "delisting"}
KNOWN_RETURN_TYPES = {"price", "total_return"}
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

_TS_MAX = pd.Timestamp.max
_TRUE_STRINGS = {"true", "1", "yes", "y", "t"}
_FALSE_STRINGS = {"false", "0", "no", "n", "f"}


# ---------------------------------------------------------------------------
# Schema helpers (also used by fixture / ingest)
# ---------------------------------------------------------------------------


def empty_table(name: str) -> pd.DataFrame:
    """Return an empty frame with the canonical columns and dtypes for ``name``."""

    if name not in SCHEMAS:
        raise KeyError(f"unknown table {name!r}")
    data: dict[str, pd.Series] = {}
    for c in SCHEMAS[name]:
        if c in DATE_COLUMNS.get(name, ()):
            data[c] = pd.Series([], dtype="datetime64[ns]")
        elif c in TZ_COLUMNS.get(name, ()):
            data[c] = pd.Series([], dtype="datetime64[ns, Asia/Shanghai]")
        elif c in BOOL_COLUMNS.get(name, ()):
            data[c] = pd.Series([], dtype=bool)
        elif c in INT_COLUMNS.get(name, ()):
            data[c] = pd.Series([], dtype="int64")
        elif c in FLOAT_COLUMNS.get(name, ()):
            data[c] = pd.Series([], dtype="float64")
        else:
            data[c] = pd.Series([], dtype=object)
    return pd.DataFrame(data)


def canonical_columns(name: str) -> list[str]:
    return list(SCHEMAS[name])


# ---------------------------------------------------------------------------
# Small JSON / sample helpers
# ---------------------------------------------------------------------------


def _json_scalar(value: Any) -> Any:
    """Convert a scalar to something ``json.dumps`` can serialise."""

    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        try:
            return None if pd.isna(value) else value.isoformat()
        except (TypeError, ValueError):
            return str(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else float(value)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (list, tuple)):
        return [_json_scalar(v) for v in value]
    return value


def _sample_rows(
    df: pd.DataFrame,
    mask: pd.Series,
    columns: Iterable[str],
    *,
    limit: int = 5,
    include_index: bool = False,
) -> list[dict[str, Any]]:
    cols = [c for c in columns if c in df.columns]
    if not cols or mask is None:
        return []
    sub = df.loc[mask.fillna(False), cols].head(limit)
    out: list[dict[str, Any]] = []
    for idx, row in sub.iterrows():
        sample = {c: _json_scalar(row[c]) for c in cols}
        if include_index:
            sample["row_index"] = int(idx) if isinstance(idx, (int, np.integer)) else _json_scalar(idx)
        out.append(sample)
    return out


def _sample_dicts(records: Iterable[Mapping[str, Any]], *, limit: int = 5) -> list[dict[str, Any]]:
    out = []
    for i, rec in enumerate(records):
        if i >= limit:
            break
        out.append({str(k): _json_scalar(v) for k, v in rec.items()})
    return out


# ---------------------------------------------------------------------------
# Coercion helpers used only for checking (never written back)
# ---------------------------------------------------------------------------


def _to_naive_dt(s: pd.Series) -> tuple[pd.Series, bool]:
    """Return a naive ``datetime64[ns]`` view of ``s`` and whether it had a tz."""

    if isinstance(s.dtype, pd.DatetimeTZDtype):
        return s.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None), True
    if pd.api.types.is_datetime64_any_dtype(s):
        return s, False
    try:
        parsed = pd.to_datetime(s, errors="coerce", format="mixed")
    except Exception:  # pragma: no cover - very defensive
        parsed = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        return parsed.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None), True
    if pd.api.types.is_datetime64_any_dtype(parsed):
        return parsed, False
    # Mixed offsets (or strings that only parse as UTC).
    try:
        parsed_utc = pd.to_datetime(s, errors="coerce", utc=True)
    except Exception:  # pragma: no cover - very defensive
        parsed_utc = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns, UTC]")
    if isinstance(parsed_utc.dtype, pd.DatetimeTZDtype):
        return parsed_utc.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None), True
    return pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]"), False


def _coerce_bool(s: pd.Series) -> pd.Series | None:
    """Coerce bool-like values to a nullable boolean Series, or return None."""

    if pd.api.types.is_bool_dtype(s):
        return s.astype("boolean")
    if pd.api.types.is_numeric_dtype(s):
        nonnull = s.dropna()
        if nonnull.empty or nonnull.isin([0, 1]).all():
            return s.map({0: False, 1: True}).astype("boolean")
        return None
    mapped = s.astype("string").str.strip().str.lower()
    out = mapped.map(
        {**{k: True for k in _TRUE_STRINGS}, **{k: False for k in _FALSE_STRINGS}}
    ).astype("boolean")
    return out


# ---------------------------------------------------------------------------
# Issue collector
# ---------------------------------------------------------------------------


class _Collector:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.rows: dict[str, int] = {}
        self.present: dict[str, bool] = {}

    def record(
        self,
        table: str,
        check: str,
        *,
        passed: bool,
        severity: str = "error",
        count: int = 0,
        message: str = "",
        column: str | None = None,
        samples: list[dict[str, Any]] | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "table": table,
            "check": check,
            "severity": severity,
            "passed": bool(passed),
            "count": int(count),
            "message": message,
        }
        if column is not None:
            entry["column"] = column
        self.checks.append(entry)
        if not passed:
            issue = dict(entry)
            issue["samples"] = [_json_scalar(s) for s in (samples or [])]
            self.issues.append(issue)

    def ok(self, table: str, check: str, message: str = "", severity: str = "error") -> None:
        self.record(table, check, passed=True, severity=severity, count=0, message=message or "ok")

    def err(
        self,
        table: str,
        check: str,
        message: str,
        *,
        count: int = 1,
        column: str | None = None,
        samples: list[dict[str, Any]] | None = None,
    ) -> None:
        self.record(
            table,
            check,
            passed=False,
            severity="error",
            count=count,
            message=message,
            column=column,
            samples=samples,
        )

    def warn(
        self,
        table: str,
        check: str,
        message: str,
        *,
        count: int = 1,
        column: str | None = None,
        samples: list[dict[str, Any]] | None = None,
    ) -> None:
        self.record(
            table,
            check,
            passed=False,
            severity="warning",
            count=count,
            message=message,
            column=column,
            samples=samples,
        )


# ---------------------------------------------------------------------------
# Column-level checks
# ---------------------------------------------------------------------------


def _check_datetime(
    table: str,
    df: pd.DataFrame,
    column: str,
    col: _Collector,
    *,
    tz_aware: bool = False,
    allow_nat: bool = False,
) -> pd.Series:
    """Validate a date/datetime column; return a naive datetime Series."""

    s = df[column]
    raw = s.notna()
    original_dtype = s.dtype
    vals, had_tz = _to_naive_dt(s)

    if not pd.api.types.is_datetime64_any_dtype(original_dtype):
        col.warn(
            table,
            f"date_dtype:{column}",
            f"{table}.{column} is {original_dtype}; expected datetime64[ns] (values were parsed for checking)",
            count=int(raw.sum()),
            column=column,
        )

    invalid = raw & vals.isna()
    if invalid.any():
        col.err(
            table,
            f"invalid_date:{column}",
            f"{table}.{column} contains {int(invalid.sum())} unparseable date value(s)",
            count=int(invalid.sum()),
            column=column,
            samples=_sample_rows(df, invalid, [column], limit=5),
        )

    if tz_aware and not had_tz and raw.any():
        col.err(
            table,
            f"timezone_required:{column}",
            f"{table}.{column} must be timezone-aware Asia/Shanghai (e.g. 2024-03-20T15:00:00+08:00)",
            count=int(raw.sum()),
            column=column,
            samples=_sample_rows(df, raw, [column], limit=3),
        )
    if (not tz_aware) and had_tz:
        col.err(
            table,
            f"timezone_forbidden:{column}",
            f"{table}.{column} is a trading date and must be timezone-naive",
            count=int(raw.sum()),
            column=column,
            samples=_sample_rows(df, raw, [column], limit=3),
        )

    missing = s.isna() & vals.isna()
    if missing.any():
        if allow_nat:
            col.ok(table, f"required_dates:{column}", "optional NaT values allowed")
        else:
            col.err(
                table,
                f"missing_dates:{column}",
                f"{table}.{column} has {int(missing.sum())} missing value(s)",
                count=int(missing.sum()),
                column=column,
                samples=_sample_rows(df, missing, [column], limit=5),
            )
    else:
        col.ok(table, f"required_dates:{column}", "dates present")

    if not invalid.any() and not missing.any() and not ((tz_aware and not had_tz and raw.any()) or ((not tz_aware) and had_tz)) and pd.api.types.is_datetime64_any_dtype(original_dtype):
        col.ok(table, f"datetime:{column}", "datetime values valid")

    # Date fields should be day boundaries; a time component is a unit/semantics
    # smell.  Event timestamps such as available_at legitimately carry a time.
    if not tz_aware:
        try:
            mid = vals.dropna()
            non_midnight = mid != mid.dt.normalize()
            if non_midnight.any():
                col.warn(
                    table,
                    f"date_midnight:{column}",
                    f"{table}.{column} has {int(non_midnight.sum())} value(s) with a non-midnight time component",
                    count=int(non_midnight.sum()),
                    column=column,
                    samples=_sample_rows(df, (vals.notna()) & (vals != vals.dt.normalize()), [column], limit=3),
                )
        except Exception:  # pragma: no cover - defensive
            pass
    return vals


def _check_string(
    table: str,
    df: pd.DataFrame,
    column: str,
    col: _Collector,
    *,
    symbol: bool = False,
    allow_missing: bool = False,
) -> pd.Series | None:
    """Validate a string column; preserve and report leading-zero codes."""

    s = df[column]
    numeric_like = pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s) or pd.api.types.is_datetime64_any_dtype(s)
    nonnull = s.dropna()
    if numeric_like:
        col.err(
            table,
            f"string_dtype:{column}",
            f"{table}.{column} must be a string column; numeric dtype can silently drop leading zeros",
            count=int(s.notna().sum()),
            column=column,
            samples=_sample_rows(df, s.notna(), [column], limit=5),
        )
        return None

    bad_type = pd.Series(False, index=s.index)
    for i, v in nonnull.items():
        if not isinstance(v, str):
            bad_type.loc[i] = True
    if bad_type.any():
        col.err(
            table,
            f"string_dtype:{column}",
            f"{table}.{column} contains {int(bad_type.sum())} non-string value(s)",
            count=int(bad_type.sum()),
            column=column,
            samples=_sample_rows(df, bad_type, [column], limit=5),
        )

    missing = s.isna()
    if missing.any():
        if allow_missing:
            col.warn(
                table,
                f"missing_strings:{column}",
                f"{table}.{column} has {int(missing.sum())} missing value(s)",
                count=int(missing.sum()),
                column=column,
            )
        else:
            col.err(
                table,
                f"missing_strings:{column}",
                f"{table}.{column} has {int(missing.sum())} missing value(s)",
                count=int(missing.sum()),
                column=column,
                samples=_sample_rows(df, missing, [column], limit=5),
            )

    empties = nonnull.map(lambda v: isinstance(v, str) and not v.strip())
    if empties.any():
        col.err(
            table,
            f"empty_strings:{column}",
            f"{table}.{column} has {int(empties.sum())} empty value(s)",
            count=int(empties.sum()),
            column=column,
            samples=_sample_rows(df, empties, [column], limit=5),
        )

    if symbol:
        weird = nonnull.map(lambda v: isinstance(v, str) and bool(v.strip()) and _SYMBOL_RE.match(v.strip()) is None)
        if weird.any():
            col.warn(
                table,
                f"symbol_format:{column}",
                f"{table}.{column} has {int(weird.sum())} symbol value(s) with unusual characters",
                count=int(weird.sum()),
                column=column,
                samples=_sample_rows(df, weird, [column], limit=5),
            )
        else:
            col.ok(table, f"symbol_format:{column}", "string symbols (leading zeros preserved)")

    if not bad_type.any() and not missing.any() and not empties.any() and not numeric_like:
        col.ok(table, f"string_column:{column}", "valid string column")
    return s


def _check_numeric(
    table: str,
    df: pd.DataFrame,
    column: str,
    col: _Collector,
    *,
    positive: bool = False,
    nonnegative: bool = False,
    allow_missing: bool = False,
    missing_is_warning: bool = False,
) -> pd.Series:
    """Numeric range checks; returns the coerced numeric Series."""

    s = df[column]
    num = pd.to_numeric(s, errors="coerce")
    failed = False

    bad_type = s.notna() & num.isna()
    if bad_type.any():
        failed = True
        col.err(
            table,
            f"numeric_type:{column}",
            f"{table}.{column} contains {int(bad_type.sum())} non-numeric value(s)",
            count=int(bad_type.sum()),
            column=column,
            samples=_sample_rows(df, bad_type, [column], limit=5),
        )

    missing = num.isna() & ~bad_type
    if missing.any():
        if missing_is_warning:
            col.warn(
                table,
                f"missing_values:{column}",
                f"{table}.{column} has {int(missing.sum())} missing value(s)",
                count=int(missing.sum()),
                column=column,
                samples=_sample_rows(df, missing, [column], limit=5),
            )
        elif not allow_missing:
            failed = True
            col.err(
                table,
                f"missing_values:{column}",
                f"{table}.{column} has {int(missing.sum())} missing value(s)",
                count=int(missing.sum()),
                column=column,
                samples=_sample_rows(df, missing, [column], limit=5),
            )

    finite = num.notna() & np.isfinite(num.astype(float))
    nonfinite = num.notna() & ~finite
    if nonfinite.any():
        failed = True
        col.err(
            table,
            f"non_finite:{column}",
            f"{table}.{column} has {int(nonfinite.sum())} infinite value(s)",
            count=int(nonfinite.sum()),
            column=column,
            samples=_sample_rows(df, nonfinite, [column], limit=5),
        )

    if positive:
        bad = finite & (num <= 0)
        if bad.any():
            failed = True
            col.err(
                table,
                f"positive:{column}",
                f"{table}.{column} must be strictly positive; {int(bad.sum())} value(s) <= 0",
                count=int(bad.sum()),
                column=column,
                samples=_sample_rows(df, bad, [column], limit=5),
            )
    if nonnegative:
        bad = finite & (num < 0)
        if bad.any():
            failed = True
            col.err(
                table,
                f"nonnegative:{column}",
                f"{table}.{column} must be non-negative; {int(bad.sum())} value(s) < 0",
                count=int(bad.sum()),
                column=column,
                samples=_sample_rows(df, bad, [column], limit=5),
            )

    if not failed:
        kinds = []
        if positive:
            kinds.append("> 0")
        elif nonnegative:
            kinds.append(">= 0")
        col.ok(table, f"numeric:{column}", "finite numeric" + (f" ({', '.join(kinds)})" if kinds else ""))
    return num


def _check_bool(table: str, df: pd.DataFrame, column: str, col: _Collector) -> pd.Series | None:
    s = df[column]
    mapped = _coerce_bool(s)
    if mapped is None:
        col.err(
            table,
            f"bool_type:{column}",
            f"{table}.{column} must be boolean (True/False); found non-boolean values",
            count=int(s.notna().sum()),
            column=column,
            samples=_sample_rows(df, s.notna(), [column], limit=5),
        )
        return None
    invalid = s.notna() & mapped.isna()
    missing = s.isna()
    failed = False
    if invalid.any():
        failed = True
        col.err(
            table,
            f"bool_type:{column}",
            f"{table}.{column} has {int(invalid.sum())} value(s) that are not boolean",
            count=int(invalid.sum()),
            column=column,
            samples=_sample_rows(df, invalid, [column], limit=5),
        )
    if missing.any():
        failed = True
        col.err(
            table,
            f"missing_values:{column}",
            f"{table}.{column} has {int(missing.sum())} missing boolean value(s)",
            count=int(missing.sum()),
            column=column,
            samples=_sample_rows(df, missing, [column], limit=5),
        )
    if not failed:
        col.ok(table, f"boolean:{column}", "boolean values valid")
    return mapped


def _key_checks(
    table: str,
    df: pd.DataFrame,
    key_cols: list[str],
    col: _Collector,
    *,
    keys_ready: bool = True,
) -> bool:
    """Primary-key null and uniqueness checks; returns True when duplicated rows exist."""

    cols = [c for c in key_cols if c in df.columns]
    if len(cols) != len(key_cols) or not keys_ready:
        return False
    null_mask = df[cols].isna().any(axis=1)
    if null_mask.any():
        col.err(
            table,
            "primary_key_not_null",
            f"{table} primary key {key_cols} has {int(null_mask.sum())} row(s) with a null component",
            count=int(null_mask.sum()),
            column=",".join(key_cols),
            samples=_sample_rows(df, null_mask, cols, limit=5),
        )
    else:
        col.ok(table, "primary_key_not_null", f"primary key {key_cols} populated")

    dup_mask = df.duplicated(subset=cols, keep=False)
    if dup_mask.any():
        groups = df.loc[dup_mask].groupby(cols, dropna=False).size().reset_index(name="n")
        col.err(
            table,
            "primary_key_unique",
            f"{table} has duplicate primary key value(s) on {key_cols}: "
            f"{int(len(groups))} key(s) covering {int(dup_mask.sum())} row(s)",
            count=int(dup_mask.sum()),
            column=",".join(key_cols),
            samples=_sample_rows(df, dup_mask, cols, limit=8),
        )
        return True
    col.ok(table, "primary_key_unique", f"unique primary key {key_cols}")
    return False


# ---------------------------------------------------------------------------
# Per-table checks
# ---------------------------------------------------------------------------


def _check_calendar(df: pd.DataFrame, col: _Collector) -> pd.DatetimeIndex | None:
    table = "calendar"
    if not _require_columns(table, df, col):
        return None
    if len(df) == 0:
        col.err(table, "non_empty", "calendar must contain at least one trading day", count=1)
        return pd.DatetimeIndex([])
    col.ok(table, "non_empty", f"{len(df)} trading days")
    dates = _check_datetime(table, df, "date", col)
    _key_checks(table, df, ["date"], col)
    valid = dates.dropna()
    if len(valid) > 1 and not valid.is_monotonic_increasing:
        breaks = valid[valid.diff() < timedelta(0)]
        col.err(
            table,
            "sorted_ascending",
            "calendar dates are not sorted ascending",
            count=int(len(breaks)),
            column="date",
            samples=_sample_dicts(
                [{"date": d, "previous_date": valid.shift(1).loc[i]} for i, d in breaks.items()]
            ),
        )
    elif len(valid) > 0:
        col.ok(table, "sorted_ascending", "calendar sorted ascending")
    return pd.DatetimeIndex(valid.drop_duplicates().sort_values())


def _check_members(
    df: pd.DataFrame,
    col: _Collector,
    calendar_dates: pd.DatetimeIndex | None,
) -> tuple[set[str], pd.DataFrame | None]:
    table = "members"
    if not _require_columns(table, df, col):
        return set(), None
    if len(df) == 0:
        col.warn(table, "non_empty", "members table is empty: no Security is ever eligible", count=1)
    symbol = _check_string(table, df, "symbol", col, symbol=True)
    in_date = _check_datetime(table, df, "in_date", col)
    out_date = _check_datetime(table, df, "out_date", col, allow_nat=True)

    keys_ready = symbol is not None and in_date.notna().all()
    _key_checks(table, df, ["symbol", "in_date"], col, keys_ready=keys_ready)

    bad_order = out_date.notna() & in_date.notna() & (in_date >= out_date)
    if bad_order.any():
        col.err(
            table,
            "interval_order",
            f"members has {int(bad_order.sum())} interval(s) with in_date >= out_date "
            "(intervals are left-closed, right-open)",
            count=int(bad_order.sum()),
            column="in_date,out_date",
            samples=_sample_rows(df, bad_order, ["symbol", "in_date", "out_date"], limit=5),
        )
    elif in_date.notna().all():
        col.ok(table, "interval_order", "all in_date < out_date (or open-ended)")

    intervals: pd.DataFrame | None = None
    overlap_mask = pd.Series(False, index=df.index)
    if symbol is not None and in_date.notna().any():
        work = pd.DataFrame(
            {
                "symbol": symbol.astype(str).values,
                "in_date": in_date.values,
                "out_date": out_date.fillna(_TS_MAX).values,
                "_pos": np.arange(len(df)),
            }
        )
        work = work.sort_values(["symbol", "in_date", "out_date"], kind="mergesort")
        work["_prev_end"] = work.groupby("symbol", sort=False)["out_date"].shift(1)
        work["_prev_pos"] = work.groupby("symbol", sort=False)["_pos"].shift(1)
        ov = work["_prev_end"].notna() & (work["in_date"] < work["_prev_end"])
        if ov.any():
            samples = []
            for i in work.index[ov][:8]:
                cur = work.loc[i]
                prev = work.loc[int(work.loc[i, "_prev_pos"])]
                samples.append(
                    {
                        "symbol": cur["symbol"],
                        "previous_in_date": prev["in_date"],
                        "previous_out_date": prev["out_date"],
                        "in_date": cur["in_date"],
                        "out_date": cur["out_date"],
                    }
                )
            n_symbols = int(work.loc[ov, "symbol"].nunique())
            col.err(
                table,
                "membership_overlap",
                f"members intervals overlap for {n_symbols} symbol(s): "
                f"{int(ov.sum())} overlapping interval(s); intervals must be non-overlapping and left-closed/right-open",
                count=int(ov.sum()),
                column="symbol,in_date,out_date",
                samples=samples,
            )
            overlap_mask.iloc[work.loc[ov, "_pos"].to_numpy()] = True
        else:
            col.ok(table, "membership_overlap", "no overlapping membership intervals")
        intervals = work[["symbol", "in_date", "out_date", "_pos"]].copy()

    # Membership dates should be trading days of the snapshot calendar.
    if calendar_dates is not None and len(calendar_dates):
        cal_set = set(calendar_dates)
        for c, vals in (("in_date", in_date), ("out_date", out_date)):
            present = vals.notna()
            not_in_cal = present & ~vals.isin(cal_set)
            if not_in_cal.any():
                col.warn(
                    table,
                    f"date_in_calendar:{c}",
                    f"members.{c} has {int(not_in_cal.sum())} date(s) that are not trading days in calendar",
                    count=int(not_in_cal.sum()),
                    column=c,
                    samples=_sample_rows(df, not_in_cal, ["symbol", c], limit=5),
                )

    symbols = set(symbol.dropna().astype(str)) if symbol is not None else set()
    return symbols, intervals


def _check_bars(
    df: pd.DataFrame,
    col: _Collector,
    calendar_dates: pd.DatetimeIndex | None,
) -> set[str]:
    table = "bars"
    if not _require_columns(table, df, col):
        return set()
    if len(df) == 0:
        col.err(table, "non_empty", "bars table is empty", count=1)
        return set()

    symbol = _check_string(table, df, "symbol", col, symbol=True)
    dates = _check_datetime(table, df, "date", col)
    _key_checks(table, df, ["date", "symbol"], col, keys_ready=symbol is not None)

    prices: dict[str, pd.Series] = {}
    for c in ("open", "close", "adj_open", "adj_close"):
        prices[c] = _check_numeric(table, df, c, col, positive=True)

    # Adjusted vs raw price consistency: (adj_open/open) must equal (adj_close/close)
    # on a row, and the adjustment factor should be stable between corporate actions.
    try:
        ok_rows = (prices["open"] > 0) & (prices["close"] > 0) & (prices["adj_open"] > 0) & (prices["adj_close"] > 0)
        factor_open = prices["adj_open"] / prices["open"]
        factor_close = prices["adj_close"] / prices["close"]
        mismatch = ok_rows & ((factor_close / factor_open - 1.0).abs() > 1e-3)
        if mismatch.any():
            col.warn(
                table,
                "adjustment_factor_consistency",
                f"bars has {int(mismatch.sum())} row(s) where adj_open/open differs from adj_close/close by >0.1%",
                count=int(mismatch.sum()),
                column="adj_open,adj_close",
                samples=_sample_rows(df, mismatch, ["date", "symbol", "open", "close", "adj_open", "adj_close"], limit=5),
            )
        else:
            col.ok(table, "adjustment_factor_consistency", "open/close adjustment factors consistent")
        if symbol is not None:
            by_sym = pd.DataFrame({"symbol": symbol.astype(str).values, "factor": factor_close.values})
            g = by_sym.groupby("symbol")["factor"].agg(["min", "max"])
            varying = (g["max"] / g["min"] - 1.0) > 1e-3
            if varying.any():
                col.warn(
                    table,
                    "adjustment_factor_stability",
                    f"adjusted/raw close factor varies within {int(varying.sum())} symbol(s); "
                    "verify corporate actions and adjustment methodology",
                    count=int(varying.sum()),
                    column="adj_close",
                    samples=[{"symbol": str(s)} for s in g.index[varying][:8]],
                )
            else:
                col.ok(table, "adjustment_factor_stability", "constant adjustment factor per symbol")
    except Exception as exc:  # pragma: no cover - defensive
        LOGGER.debug("adjustment consistency check skipped: %s", exc)

    _check_numeric(table, df, "turnover", col, nonnegative=True, missing_is_warning=True)
    _check_numeric(table, df, "volume", col, nonnegative=True, missing_is_warning=True)

    # Turnover is a decimal fraction (0.01 == 1%), never a percent number.
    try:
        tv = pd.to_numeric(df["turnover"], errors="coerce").dropna()
        if len(tv) and float(tv.median()) > 0.5:
            col.warn(
                table,
                "turnover_units",
                f"median turnover is {float(tv.median()):.3f}; expected a decimal fraction (0.01 = 1%), "
                "check for percent units",
                count=int(len(tv)),
                column="turnover",
            )
        else:
            col.ok(table, "turnover_units", "turnover scale consistent with decimal fractions")
    except Exception:  # pragma: no cover
        pass

    status = _check_string(table, df, "status", col)
    if status is not None:
        bad_status = status.notna() & ~status.isin(STATUS_VALUES)
        if bad_status.any():
            col.err(
                table,
                "status_values",
                f"bars.status has {int(bad_status.sum())} value(s) outside {sorted(STATUS_VALUES)}",
                count=int(bad_status.sum()),
                column="status",
                samples=_sample_rows(df, bad_status, ["date", "symbol", "status"], limit=5),
            )
        else:
            col.ok(table, "status_values", "status in {normal, suspended}")

    is_st = _check_bool(table, df, "is_st", col)

    if calendar_dates is not None and len(calendar_dates):
        valid_d = dates.notna()
        not_in_cal = valid_d & ~dates.isin(set(calendar_dates))
        if not_in_cal.any():
            col.err(
                table,
                "date_in_calendar",
                f"bars has {int(not_in_cal.sum())} row(s) whose date is not a trading day in calendar",
                count=int(not_in_cal.sum()),
                column="date",
                samples=_sample_rows(df, not_in_cal, ["date", "symbol"], limit=8),
            )
        else:
            col.ok(table, "date_in_calendar", "all bar dates are calendar trading days")
    # Suspended rows with positive volume/turnover are suspicious.
    if status is not None:
        try:
            vol = pd.to_numeric(df["volume"], errors="coerce")
            turn = pd.to_numeric(df["turnover"], errors="coerce")
            susp_bad = (status == "suspended") & ((vol.fillna(0) > 0) | (turn.fillna(0) > 0))
            if susp_bad.any():
                col.warn(
                    table,
                    "suspended_activity",
                    f"bars has {int(susp_bad.sum())} suspended row(s) with positive volume or turnover",
                    count=int(susp_bad.sum()),
                    column="status",
                    samples=_sample_rows(df, susp_bad, ["date", "symbol", "status", "volume", "turnover"], limit=5),
                )
        except Exception:  # pragma: no cover
            pass

    return set(symbol.dropna().astype(str)) if symbol is not None else set()


def _check_security_rules(
    df: pd.DataFrame,
    col: _Collector,
    calendar_dates: pd.DatetimeIndex | None,
) -> tuple[set[str], set[tuple[Any, str]]]:
    table = "security_rules"
    if not _require_columns(table, df, col):
        return set(), set()
    if len(df) == 0:
        col.warn(
            table,
            "non_empty",
            "security_rules is empty: engine must use conservative execution defaults",
            count=1,
        )
        return set(), set()
    symbol = _check_string(table, df, "symbol", col, symbol=True)
    dates = _check_datetime(table, df, "date", col)
    _key_checks(table, df, ["date", "symbol"], col, keys_ready=symbol is not None)

    for c in ("buy_min", "buy_step", "sell_step"):
        _check_numeric(table, df, c, col, positive=True)
    has_limit = _check_bool(table, df, "has_limit", col)
    _check_bool(table, df, "can_buy_open", col)
    _check_bool(table, df, "can_sell_open", col)

    lim_up = _check_numeric(table, df, "limit_up", col, positive=False, allow_missing=True)
    lim_dn = _check_numeric(table, df, "limit_down", col, positive=False, allow_missing=True)
    active = has_limit.fillna(False).astype(bool) if has_limit is not None else pd.Series(False, index=df.index)
    for c, lim in (("limit_up", lim_up), ("limit_down", lim_dn)):
        bad = active & (lim.isna() | ~np.isfinite(lim.astype(float)) | (lim <= 0))
        if bad.any():
            col.err(
                table,
                f"limit_positive:{c}",
                f"{table}.{c} must be positive and present when has_limit is true; {int(bad.sum())} violation(s)",
                count=int(bad.sum()),
                column=c,
                samples=_sample_rows(df, bad, ["date", "symbol", "has_limit", c], limit=5),
            )
        elif not bad.any():
            neg = lim.notna() & (lim < 0)
            if neg.any():
                col.err(
                    table,
                    f"limit_positive:{c}",
                    f"{table}.{c} has {int(neg.sum())} negative value(s)",
                    count=int(neg.sum()),
                    column=c,
                    samples=_sample_rows(df, neg, ["date", "symbol", c], limit=5),
                )
            else:
                col.ok(table, f"limit_positive:{c}", "limit values valid")
    both = lim_up.notna() & lim_dn.notna()
    inverted = both & (lim_dn > lim_up)
    if inverted.any():
        col.err(
            table,
            "limit_order",
            f"security_rules has {int(inverted.sum())} row(s) with limit_down > limit_up",
            count=int(inverted.sum()),
            column="limit_down,limit_up",
            samples=_sample_rows(df, inverted, ["date", "symbol", "limit_down", "limit_up"], limit=5),
        )
    elif both.any():
        col.ok(table, "limit_order", "limit_down <= limit_up")

    if calendar_dates is not None and len(calendar_dates):
        not_in_cal = dates.notna() & ~dates.isin(set(calendar_dates))
        if not_in_cal.any():
            col.warn(
                table,
                "date_in_calendar",
                f"security_rules has {int(not_in_cal.sum())} row(s) on dates outside calendar",
                count=int(not_in_cal.sum()),
                column="date",
                samples=_sample_rows(df, not_in_cal, ["date", "symbol"], limit=5),
            )

    keys = set()
    if symbol is not None:
        keys = set(zip(dates.values, symbol.astype(str).values))
    return set(symbol.dropna().astype(str)) if symbol is not None else set(), keys


def _check_events(df: pd.DataFrame, col: _Collector) -> set[str]:
    table = "events"
    if not _require_columns(table, df, col):
        return set()
    if len(df) == 0:
        col.ok(table, "non_empty", "events table is empty (explicitly no events in this snapshot)")
        return set()
    event_id = _check_string(table, df, "event_id", col)
    symbol = _check_string(table, df, "symbol", col, symbol=True)
    etype = _check_string(table, df, "type", col)
    _key_checks(table, df, ["event_id"], col, keys_ready=event_id is not None)

    rec = _check_datetime(table, df, "record_date", col, allow_nat=True)
    eff = _check_datetime(table, df, "effective_date", col, allow_nat=False)
    pay = _check_datetime(table, df, "pay_date", col, allow_nat=True)

    cash = _check_numeric(table, df, "cash_per_share", col, nonnegative=True, allow_missing=True)
    mult = _check_numeric(table, df, "share_multiplier", col, positive=True, allow_missing=True)
    settle = _check_numeric(table, df, "settlement_price", col, nonnegative=True, allow_missing=True)

    both_re = rec.notna() & eff.notna()
    bad_re = both_re & (eff < rec)
    if bad_re.any():
        col.err(
            table,
            "event_date_order",
            f"events has {int(bad_re.sum())} row(s) with effective_date before record_date",
            count=int(bad_re.sum()),
            column="record_date,effective_date",
            samples=_sample_rows(df, bad_re, ["event_id", "record_date", "effective_date"], limit=5),
        )
    elif both_re.any():
        col.ok(table, "event_date_order", "record_date <= effective_date")
    both_ep = eff.notna() & pay.notna()
    bad_ep = both_ep & (pay < eff)
    if bad_ep.any():
        col.warn(
            table,
            "event_pay_order",
            f"events has {int(bad_ep.sum())} row(s) with pay_date before effective_date; verify the event definition",
            count=int(bad_ep.sum()),
            column="effective_date,pay_date",
            samples=_sample_rows(df, bad_ep, ["event_id", "effective_date", "pay_date"], limit=5),
        )

    if etype is not None:
        known = etype.isin(KNOWN_EVENT_TYPES)
        unknown = etype.notna() & ~known
        if unknown.any():
            col.warn(
                table,
                "event_type_values",
                f"events.type has {int(unknown.sum())} value(s) outside the documented set {sorted(KNOWN_EVENT_TYPES)}",
                count=int(unknown.sum()),
                column="type",
                samples=_sample_rows(df, unknown, ["event_id", "type"], limit=5),
            )
        # Type-specific fields: warn (not block) when an expected field is absent.
        t = etype.fillna("").str.lower()
        checks = [
            ("dividend", cash, "cash_per_share", lambda x: x.notna()),
            ("bonus", mult, "share_multiplier", lambda x: x.notna() & (x > 0)),
            ("split", mult, "share_multiplier", lambda x: x.notna() & (x > 0)),
            ("delist", settle, "settlement_price", lambda x: x.notna()),
        ]
        for key, s, c, valid in checks:
            sel = t.str.contains(key)
            if sel.any():
                lacking = sel & ~valid(s)
                if lacking.any():
                    col.warn(
                        table,
                        f"event_field:{c}",
                        f"events of type containing {key!r} lack a valid {c} in {int(lacking.sum())} row(s)",
                        count=int(lacking.sum()),
                        column=c,
                        samples=_sample_rows(df, lacking, ["event_id", "type", c], limit=5),
                    )
    return set(symbol.dropna().astype(str)) if symbol is not None else set()


def _check_benchmark(
    df: pd.DataFrame,
    col: _Collector,
    calendar_dates: pd.DatetimeIndex | None,
) -> None:
    table = "benchmark"
    if not _require_columns(table, df, col):
        return
    if len(df) == 0:
        col.warn(
            table,
            "non_empty",
            "benchmark is empty: only same-pool equal-weight comparison is available",
            count=1,
        )
        return
    dates = _check_datetime(table, df, "date", col)
    _key_checks(table, df, ["date"], col)
    _check_numeric(table, df, "close", col, positive=True)
    _check_string(table, df, "index_code", col)
    rt = _check_string(table, df, "return_type", col)
    if rt is not None:
        unknown = rt.notna() & ~rt.isin(KNOWN_RETURN_TYPES)
        if unknown.any():
            col.warn(
                table,
                "return_type_values",
                f"benchmark.return_type has {int(unknown.sum())} value(s) outside {sorted(KNOWN_RETURN_TYPES)}",
                count=int(unknown.sum()),
                column="return_type",
                samples=_sample_rows(df, unknown, ["date", "index_code", "return_type"], limit=5),
            )
        else:
            col.ok(table, "return_type_values", "return_type distinguishes price vs total_return")
    if len(df) > 1 and not dates.dropna().is_monotonic_increasing:
        col.warn(table, "sorted_ascending", "benchmark is not sorted by date", count=1, column="date")

    if calendar_dates is not None and len(calendar_dates):
        cal_set = set(calendar_dates)
        not_in_cal = dates.notna() & ~dates.isin(cal_set)
        if not_in_cal.any():
            col.warn(
                table,
                "date_in_calendar",
                f"benchmark has {int(not_in_cal.sum())} date(s) outside calendar",
                count=int(not_in_cal.sum()),
                column="date",
                samples=_sample_rows(df, not_in_cal, ["date", "index_code"], limit=5),
            )
        missing = cal_set - set(dates.dropna())
        if missing:
            col.warn(
                table,
                "calendar_coverage",
                f"benchmark is missing {len(missing)} calendar trading day(s)",
                count=len(missing),
                column="date",
                samples=_sample_dicts({"date": d} for d in sorted(missing)[:5]),
            )


def _check_fundamentals(df: pd.DataFrame, col: _Collector) -> set[str]:
    table = "fundamentals"
    if not _require_columns(table, df, col):
        return set()
    if len(df) == 0:
        col.warn(
            table,
            "non_empty",
            "fundamentals is empty: financial extension unavailable (price/volume research only)",
            count=1,
        )
        return set()
    symbol = _check_string(table, df, "symbol", col, symbol=True)
    report_end = _check_datetime(table, df, "report_end", col)
    available_at = _check_datetime(table, df, "available_at", col, tz_aware=True)

    version = df["version"]
    ver_missing = version.isna()
    if ver_missing.any():
        col.err(
            table,
            "missing_values:version",
            f"fundamentals.version has {int(ver_missing.sum())} missing value(s)",
            count=int(ver_missing.sum()),
            column="version",
            samples=_sample_rows(df, ver_missing, ["symbol", "report_end"], limit=5),
        )
    else:
        col.ok(table, "version_present", "version populated")

    keys_ready = symbol is not None and report_end.notna().all() and available_at.notna().all() and not ver_missing.any()
    _key_checks(
        table, df, ["symbol", "report_end", "available_at", "version"], col, keys_ready=keys_ready
    )

    # available_at must be strictly after the report period end (local date).
    try:
        avail_date = available_at.dt.normalize()
        bad_avail = available_at.notna() & report_end.notna() & (avail_date <= report_end)
        if bad_avail.any():
            col.err(
                table,
                "available_after_report_end",
                f"fundamentals has {int(bad_avail.sum())} row(s) where available_at is not after report_end; "
                "point-in-time data would leak the report before it existed",
                count=int(bad_avail.sum()),
                column="report_end,available_at",
                samples=_sample_rows(df, bad_avail, ["symbol", "report_end", "available_at", "version"], limit=5),
            )
        elif available_at.notna().any():
            col.ok(table, "available_after_report_end", "available_at after report_end for all rows")
    except Exception:  # pragma: no cover - defensive
        pass

    # A restatement must use a new version; same report+version with two availability times is suspicious.
    if symbol is not None and report_end.notna().all() and not ver_missing.any():
        try:
            g = (
                pd.DataFrame(
                    {
                        "symbol": symbol.astype(str).values,
                        "report_end": report_end.values,
                        "version": version.values,
                        "available_at": available_at.values,
                    }
                )
                .groupby(["symbol", "report_end", "version"], dropna=False)["available_at"]
                .nunique()
            )
            reused = g > 1
            if reused.any():
                col.warn(
                    table,
                    "version_reuse",
                    f"fundamentals reuses the same version with different available_at for {int(reused.sum())} report(s); "
                    "restatements should increment version",
                    count=int(reused.sum()),
                    column="version",
                    samples=[{"symbol": str(i[0]), "report_end": _json_scalar(i[1]), "version": _json_scalar(i[2])} for i in g.index[reused][:5]],
                )
            else:
                col.ok(table, "version_reuse", "one availability time per (symbol, report_end, version)")
        except Exception:  # pragma: no cover
            pass

    nums: dict[str, pd.Series] = {}
    for c in ("net_profit_ytd", "equity", "revenue_ytd", "assets", "liabilities", "ocf_ytd"):
        nums[c] = _check_numeric(table, df, c, col, allow_missing=True, missing_is_warning=True)

    # Accounting identity: assets = liabilities + equity (tolerance for rounding).
    try:
        have = nums["assets"].notna() & nums["liabilities"].notna() & nums["equity"].notna()
        diff = (nums["assets"] - (nums["liabilities"] + nums["equity"])).abs()
        tol = np.maximum(1.0, 1e-5 * nums["assets"].abs())
        bad = have & (diff > tol)
        if bad.any():
            col.warn(
                table,
                "accounting_identity",
                f"fundamentals has {int(bad.sum())} row(s) where assets != liabilities + equity (tolerance exceeded)",
                count=int(bad.sum()),
                column="assets,liabilities,equity",
                samples=_sample_rows(df, bad, ["symbol", "report_end", "version", "assets", "liabilities", "equity"], limit=5),
            )
        elif have.any():
            col.ok(table, "accounting_identity", "assets == liabilities + equity within tolerance")
    except Exception:  # pragma: no cover - defensive
        pass
    return set(symbol.dropna().astype(str)) if symbol is not None else set()


def _check_exposures(
    df: pd.DataFrame,
    col: _Collector,
    calendar_dates: pd.DatetimeIndex | None,
) -> tuple[set[str], set[tuple[Any, str]]]:
    table = "exposures"
    if not _require_columns(table, df, col):
        return set(), set()
    if len(df) == 0:
        col.warn(table, "non_empty", "exposures is empty: sector/market-cap neutralization unavailable", count=1)
        return set(), set()
    symbol = _check_string(table, df, "symbol", col, symbol=True)
    dates = _check_datetime(table, df, "date", col)
    _key_checks(table, df, ["date", "symbol"], col, keys_ready=symbol is not None)
    _check_string(table, df, "industry", col)
    _check_numeric(table, df, "market_cap", col, positive=True)

    if calendar_dates is not None and len(calendar_dates):
        not_in_cal = dates.notna() & ~dates.isin(set(calendar_dates))
        if not_in_cal.any():
            col.warn(
                table,
                "date_in_calendar",
                f"exposures has {int(not_in_cal.sum())} row(s) on dates outside calendar",
                count=int(not_in_cal.sum()),
                column="date",
                samples=_sample_rows(df, not_in_cal, ["date", "symbol"], limit=5),
            )
    keys = set()
    if symbol is not None:
        keys = set(zip(dates.values, symbol.astype(str).values))
    return set(symbol.dropna().astype(str)) if symbol is not None else set(), keys


# ---------------------------------------------------------------------------
# Cross-table checks
# ---------------------------------------------------------------------------


def _coverage_warning(
    table: str,
    df: pd.DataFrame,
    bar_keys: pd.MultiIndex,
    col: _Collector,
) -> None:
    if "date" not in df.columns or "symbol" not in df.columns or len(df) == 0:
        return
    try:
        own = pd.MultiIndex.from_arrays([df["date"].values, df["symbol"].astype(str).values])
        missing = bar_keys.difference(own)
        if len(missing):
            col.warn(
                table,
                "bar_coverage",
                f"{table} is missing {len(missing)} (date, symbol) key(s) present in bars",
                count=int(len(missing)),
                column="date,symbol",
                samples=[
                    {"date": _json_scalar(k[0]), "symbol": str(k[1])} for k in list(missing[:5])
                ],
            )
        extra = own.difference(bar_keys)
        if len(extra):
            col.warn(
                table,
                "extra_keys",
                f"{table} has {len(extra)} (date, symbol) key(s) not present in bars",
                count=int(len(extra)),
                column="date,symbol",
                samples=[{"date": _json_scalar(k[0]), "symbol": str(k[1])} for k in list(extra[:5])],
            )
        if not len(missing) and not len(extra):
            col.ok(table, "bar_coverage", "one row per bar (date, symbol)")
    except Exception as exc:  # pragma: no cover - defensive
        LOGGER.debug("coverage check skipped for %s: %s", table, exc)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _require_columns(table: str, df: pd.DataFrame, col: _Collector) -> bool:
    missing = [c for c in SCHEMAS[table] if c not in df.columns]
    if missing:
        col.err(
            table,
            "required_columns",
            f"{table} is missing required column(s): {missing}",
            count=len(missing),
            column=",".join(missing),
            samples=[{"missing_columns": ",".join(missing)}],
        )
        return False
    col.ok(table, "required_columns", "all required columns present")
    return True


def _build_quality(
    collector: _Collector,
    tables: Mapping[str, pd.DataFrame],
    *,
    rejects_path: str | None,
) -> dict[str, Any]:
    errors = [i for i in collector.issues if i["severity"] == "error"]
    warnings = [i for i in collector.issues if i["severity"] == "warning"]
    table_info: dict[str, Any] = {}
    for t in TABLE_ORDER:
        present = bool(collector.present.get(t, False))
        table_info[t] = {
            "present": present,
            "rows": int(collector.rows.get(t, 0)),
            "required_columns": list(SCHEMAS[t]) if present else [],
            "errors": sum(1 for i in errors if i["table"] == t),
            "warnings": sum(1 for i in warnings if i["table"] == t),
        }
    quality: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "ok": len(errors) == 0,
        "checked_at": utc_now_iso(),
        "tables": table_info,
        "row_counts": {t: int(collector.rows.get(t, 0)) for t in TABLE_ORDER if collector.present.get(t, False)},
        "checks": collector.checks,
        "errors": errors,
        "warnings": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "n_checks": len(collector.checks),
        "n_checks_passed": sum(1 for c in collector.checks if c["passed"]),
        "rejects_path": rejects_path,
        "reports": {"rejects": rejects_path} if rejects_path else {},
    }
    return quality


def _write_rejects(issues: list[dict[str, Any]], reject_dir: str | Path) -> Path:
    target = Path(reject_dir)
    target.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for issue in issues:
        samples = issue.get("samples") or [{}]
        for j, sample in enumerate(samples):
            rows.append(
                {
                    "table": issue["table"],
                    "check": issue["check"],
                    "severity": issue["severity"],
                    "column": issue.get("column") or "",
                    "message": issue["message"],
                    "sample_index": j,
                    "key": json.dumps(sample, ensure_ascii=False, default=str, sort_keys=True),
                }
            )
    out = pd.DataFrame(
        rows,
        columns=["table", "check", "severity", "column", "message", "sample_index", "key"],
    )
    path = target / "rejects.csv"
    out.to_csv(path, index=False, encoding="utf-8")
    return path


def validate_tables(
    tables: Mapping[str, pd.DataFrame],
    *,
    reject_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Validate a mapping of normalized tables and return a JSON-able quality report.

    Parameters
    ----------
    tables:
        Mapping table name -> DataFrame.  ``calendar``, ``members`` and ``bars``
        are required; the other five tables may be omitted (warnings) or be
        empty typed frames.
    reject_dir:
        Optional directory.  When any blocking or warning issue exists, a
        row-level ``rejects.csv`` is written there (never for a clean snapshot).

    Raises
    ------
    DataValidationError
        When any blocking issue is found.  The exception carries ``.quality``,
        ``.issues`` and ``.rejects`` attributes for callers such as ``ingest``.
    """

    if not isinstance(tables, Mapping):
        raise DataValidationError("validate_tables expects a mapping of table name -> DataFrame")

    collector = _Collector()
    frames: dict[str, pd.DataFrame] = {}
    for t in TABLE_ORDER:
        raw = tables.get(t)
        if raw is None:
            collector.present[t] = False
            continue
        if not isinstance(raw, pd.DataFrame):
            collector.present[t] = False
            collector.err(t, "table_type", f"{t} must be a pandas DataFrame, got {type(raw).__name__}", count=1)
            continue
        collector.present[t] = True
        collector.rows[t] = int(len(raw))
        frames[t] = raw

    for t in CORE_TABLES:
        if t not in frames:
            collector.err(
                t,
                "table_present",
                f"required table {t!r} is missing or not a DataFrame",
                count=1,
                samples=[{"missing_table": t}],
            )
    for t in OPTIONAL_TABLES:
        if t not in frames and not any(i["table"] == t and i["check"] == "table_type" for i in collector.issues):
            collector.warn(
                t,
                "table_present",
                f"optional table {t!r} is absent from the snapshot; downstream capabilities are degraded",
                count=1,
                samples=[{"missing_table": t}],
            )

    calendar_dates: pd.DatetimeIndex | None = None
    if "calendar" in frames:
        calendar_dates = _check_calendar(frames["calendar"], collector)

    member_symbols: set[str] = set()
    if "members" in frames:
        member_symbols, _ = _check_members(frames["members"], collector, calendar_dates)

    bar_symbols: set[str] = set()
    bar_keys: pd.MultiIndex | None = None
    if "bars" in frames:
        bar_symbols = _check_bars(frames["bars"], collector, calendar_dates)
        try:
            bar_keys = pd.MultiIndex.from_arrays(
                [frames["bars"]["date"].values, frames["bars"]["symbol"].astype(str).values]
            )
        except Exception:  # pragma: no cover - missing columns already reported
            bar_keys = None

    rule_symbols: set[str] = set()
    if "security_rules" in frames:
        rule_symbols, _ = _check_security_rules(frames["security_rules"], collector, calendar_dates)
    event_symbols: set[str] = set()
    if "events" in frames:
        event_symbols = _check_events(frames["events"], collector)
    if "benchmark" in frames:
        _check_benchmark(frames["benchmark"], collector, calendar_dates)
    fundamental_symbols: set[str] = set()
    if "fundamentals" in frames:
        fundamental_symbols = _check_fundamentals(frames["fundamentals"], collector)
    exposure_symbols: set[str] = set()
    if "exposures" in frames:
        exposure_symbols, _ = _check_exposures(frames["exposures"], collector, calendar_dates)

    # Cross-table symbol coverage (warnings; the fixture is complete, real data may not be).
    if bar_symbols:
        for label, syms in (
            ("members", member_symbols),
            ("security_rules", rule_symbols),
            ("events", event_symbols),
            ("fundamentals", fundamental_symbols),
            ("exposures", exposure_symbols),
        ):
            if not syms:
                continue
            unknown = sorted(syms - bar_symbols)
            if unknown:
                collector.warn(
                    label,
                    "symbol_in_bars",
                    f"{label} references {len(unknown)} symbol(s) that never appear in bars",
                    count=len(unknown),
                    column="symbol",
                    samples=[{"symbol": s} for s in unknown[:5]],
                )
        if member_symbols:
            never_member = sorted(bar_symbols - member_symbols)
            if never_member:
                collector.warn(
                    "bars",
                    "symbols_never_members",
                    f"bars has {len(never_member)} symbol(s) that are never in members; they can only be used for history/warmup",
                    count=len(never_member),
                    column="symbol",
                    samples=[{"symbol": s} for s in never_member[:5]],
                )
            missing_members = sorted(member_symbols - bar_symbols)
            if missing_members:
                collector.warn(
                    "members",
                    "symbols_without_bars",
                    f"members has {len(missing_members)} symbol(s) with no bars at all",
                    count=len(missing_members),
                    column="symbol",
                    samples=[{"symbol": s} for s in missing_members[:5]],
                )

    if bar_keys is not None and len(bar_keys):
        if "security_rules" in frames:
            _coverage_warning("security_rules", frames["security_rules"], bar_keys, collector)
        if "exposures" in frames:
            _coverage_warning("exposures", frames["exposures"], bar_keys, collector)

    quality = _build_quality(collector, frames, rejects_path=None)
    rejects: pd.DataFrame | None = None
    if collector.issues and reject_dir is not None:
        rejects = _issues_frame(collector.issues)
        path = _write_rejects(collector.issues, reject_dir)
        quality["rejects_path"] = str(path)
        quality["reports"] = {"rejects": str(path)}

    errors = quality["errors"]
    if errors:
        head = "; ".join(f"{e['table']}.{e['check']}: {e['message']}" for e in errors[:4])
        more = f" (+{len(errors) - 4} more)" if len(errors) > 4 else ""
        detail_lines = [
            f"[{e['severity']}] {e['table']}.{e['check']} ({e.get('column', '-')}): {e['message']} "
            f"[count={e['count']}]"
            for e in errors
        ]
        exc = DataValidationError(
            f"data validation failed with {len(errors)} blocking issue(s): {head}{more}",
            detail="\n".join(detail_lines),
        )
        exc.quality = quality  # type: ignore[attr-defined]
        exc.issues = collector.issues  # type: ignore[attr-defined]
        exc.rejects = rejects  # type: ignore[attr-defined]
        raise exc

    return quality


def _issues_frame(issues: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for issue in issues:
        samples = issue.get("samples") or [{}]
        for j, sample in enumerate(samples):
            rows.append(
                {
                    "table": issue["table"],
                    "check": issue["check"],
                    "severity": issue["severity"],
                    "column": issue.get("column") or "",
                    "message": issue["message"],
                    "sample_index": j,
                    "key": json.dumps(sample, ensure_ascii=False, default=str, sort_keys=True),
                }
            )
    return pd.DataFrame(rows, columns=["table", "check", "severity", "column", "message", "sample_index", "key"])


__all__ = [
    "SCHEMA_VERSION",
    "TABLE_ORDER",
    "CORE_TABLES",
    "OPTIONAL_TABLES",
    "SCHEMAS",
    "PRIMARY_KEYS",
    "DATE_COLUMNS",
    "TZ_COLUMNS",
    "BOOL_COLUMNS",
    "FLOAT_COLUMNS",
    "INT_COLUMNS",
    "STRING_COLUMNS",
    "STATUS_VALUES",
    "KNOWN_EVENT_TYPES",
    "KNOWN_RETURN_TYPES",
    "empty_table",
    "canonical_columns",
    "validate_tables",
]
