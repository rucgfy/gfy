"""Trading-calendar helpers: monthly signal schedule and PIT universe.

Conventions
-----------
* All trading dates are timezone-naive ``datetime64[ns]`` day stamps
  (Asia/Shanghai trading dates).
* ``members`` intervals are left-closed, right-open: a symbol is a member on
  ``signal_date`` iff ``in_date <= signal_date < out_date`` (NaT = still in).
* A signal is the *last trading day of a calendar month*.  The corresponding
  entry is the next trading day; the schedule row also stores the next
  month's signal and the trading day after it.  Only months for which all
  four dates are verifiable (and <= ``data_end``) are emitted.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from ..errors import DataValidationError, InputError

LOGGER = logging.getLogger(__name__)

SCHEDULE_COLUMNS: list[str] = [
    "signal_date",
    "entry_date",
    "next_signal_date",
    "next_entry_date",
]

_REASON_DESCRIPTIONS = {
    "no_month_end_trading_day": "the month has no confirmed last trading day in the available calendar",
    "signal_before_signal_start": "the month-end signal is before signal_start",
    "signal_after_signal_end": "the month-end signal is after signal_end",
    "missing_entry": "no trading day exists after the signal date (data ends at the signal)",
    "missing_next_signal": "the following month's last trading day is not verifiable from the calendar",
    "missing_next_entry": "no trading day exists after the next signal date",
    "beyond_data_end": "a required date would be after data_end",
}


# ---------------------------------------------------------------------------
# Date / frame normalization helpers
# ---------------------------------------------------------------------------


def _as_timestamp(value: Any, name: str) -> pd.Timestamp:
    """Parse a date-like value to a timezone-naive, midnight-normalized Timestamp."""

    try:
        ts = pd.Timestamp(value)
    except Exception as exc:  # noqa: BLE001 - re-raise as InputError
        raise InputError(f"{name} must be a date (YYYY-MM-DD), got {value!r}") from exc
    if pd.isna(ts):
        raise InputError(f"{name} must be a date (YYYY-MM-DD), got {value!r}")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


def _as_calendar_index(calendar: Any, *, name: str = "calendar") -> pd.DatetimeIndex:
    """Convert a calendar frame / Series / index / iterable to a sorted naive DatetimeIndex."""

    if isinstance(calendar, pd.DataFrame):
        if "date" not in calendar.columns:
            raise DataValidationError(f"{name} DataFrame must contain a 'date' column")
        raw = calendar["date"]
    elif isinstance(calendar, pd.Series):
        raw = calendar
    elif isinstance(calendar, pd.DatetimeIndex):
        raw = pd.Series(calendar)
    else:
        raw = pd.Series(list(calendar))
    if len(raw) == 0:
        return pd.DatetimeIndex([], dtype="datetime64[ns]")

    if isinstance(raw.dtype, pd.DatetimeTZDtype):
        parsed = raw.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    elif pd.api.types.is_datetime64_any_dtype(raw):
        parsed = raw
    else:
        try:
            parsed = pd.to_datetime(raw, errors="coerce", format="mixed")
        except Exception:  # pragma: no cover - defensive
            parsed = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns]")
        if not pd.api.types.is_datetime64_any_dtype(parsed):
            parsed = pd.to_datetime(raw, errors="coerce", utc=True)
            if isinstance(parsed.dtype, pd.DatetimeTZDtype):
                parsed = parsed.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)

    if parsed.isna().any():
        raise DataValidationError(f"{name} contains {int(parsed.isna().sum())} invalid/missing date value(s)")
    out = pd.DatetimeIndex(parsed).normalize()
    if out.has_duplicates:
        dups = out[out.duplicated(keep=False)].unique()
        raise DataValidationError(
            f"{name} contains duplicate date(s): {[str(d.date()) for d in dups[:5]]}"
        )
    return out.sort_values()


def _normalized_members(members: Any) -> pd.DataFrame:
    """Normalize/validate a members table for universe selection.

    Returns a frame with ``symbol`` (str), ``in_date`` and ``out_date``
    (datetime64[ns], NaT allowed for open intervals).  Raises
    ``DataValidationError`` for missing columns, invalid dates, invalid
    intervals or overlapping intervals.
    """

    if isinstance(members, pd.DataFrame):
        frame = members.copy()
    else:
        try:
            frame = pd.DataFrame(list(members))
        except Exception as exc:  # noqa: BLE001
            raise DataValidationError(f"members must be a DataFrame of intervals: {exc}") from exc
    required = ["symbol", "in_date", "out_date"]
    missing_cols = [c for c in required if c not in frame.columns]
    if missing_cols:
        raise DataValidationError(f"members is missing required column(s): {missing_cols}")
    if len(frame) == 0:
        out = frame[required].copy()
        out["symbol"] = out["symbol"].astype(str)
        out["in_date"] = pd.to_datetime(out["in_date"], errors="coerce")
        out["out_date"] = pd.to_datetime(out["out_date"], errors="coerce")
        return out.reset_index(drop=True)

    def _naive(series: pd.Series) -> pd.Series:
        parsed = pd.to_datetime(series, errors="coerce")
        if isinstance(parsed.dtype, pd.DatetimeTZDtype):
            parsed = parsed.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
        return parsed.astype("datetime64[ns]")

    out = pd.DataFrame(
        {
            "symbol": frame["symbol"].astype(str).values,
            "in_date": _naive(frame["in_date"]).values,
            "out_date": _naive(frame["out_date"]).values,
        }
    )
    if out["in_date"].isna().any():
        bad = frame.loc[out["in_date"].isna().to_numpy(), "in_date"].head(5).tolist()
        raise DataValidationError(f"members.in_date has invalid/missing value(s): {bad}")
    bad_order = out["out_date"].notna() & (out["in_date"] >= out["out_date"])
    if bad_order.any():
        examples = out.loc[bad_order, ["symbol", "in_date", "out_date"]].head(5).to_dict("records")
        raise DataValidationError(
            "members has interval(s) with in_date >= out_date (left-closed, right-open intervals "
            f"must satisfy in_date < out_date): {examples}"
        )

    # Overlap detection after sorting by (symbol, in_date, out_date); NaT out_date -> open-ended.
    work = out.copy()
    work["_end"] = work["out_date"].fillna(pd.Timestamp.max)
    work["_pos"] = np.arange(len(work))
    work = work.sort_values(["symbol", "in_date", "_end"], kind="mergesort")
    work["_prev_end"] = work.groupby("symbol", sort=False)["_end"].shift(1)
    work["_prev_pos"] = work.groupby("symbol", sort=False)["_pos"].shift(1)
    overlap = work["_prev_end"].notna() & (work["in_date"] < work["_prev_end"])
    if overlap.any():
        samples = []
        for i in work.index[overlap][:5]:
            cur = work.loc[i]
            prev = work.loc[int(work.loc[i, "_prev_pos"])]
            samples.append(
                {
                    "symbol": cur["symbol"],
                    "previous_in_date": str(pd.Timestamp(prev["in_date"]).date()),
                    "previous_out_date": None if pd.isna(prev["out_date"]) else str(pd.Timestamp(prev["out_date"]).date()),
                    "in_date": str(pd.Timestamp(cur["in_date"]).date()),
                    "out_date": None if pd.isna(cur["out_date"]) else str(pd.Timestamp(cur["out_date"]).date()),
                }
            )
        raise DataValidationError(
            f"members intervals overlap for {int(work.loc[overlap, 'symbol'].nunique())} symbol(s) "
            f"({int(overlap.sum())} overlapping interval(s)); fix the PIT membership table: {samples}"
        )
    out = out.sort_values(["symbol", "in_date"], kind="mergesort").reset_index(drop=True)
    return out


# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------


def universe_at(members: Any, signal_date: Any) -> list[str]:
    """Return sorted symbols eligible on ``signal_date`` (left-closed, right-open).

    Detects overlapping ``members`` intervals first and raises
    ``DataValidationError`` instead of silently double-counting a symbol.
    """

    day = _as_timestamp(signal_date, "signal_date")
    frame = _normalized_members(members)
    if len(frame) == 0:
        return []
    active = (frame["in_date"] <= day) & (frame["out_date"].isna() | (day < frame["out_date"]))
    return sorted(frame.loc[active, "symbol"].astype(str).unique().tolist())


# ---------------------------------------------------------------------------
# Month-end map and schedule
# ---------------------------------------------------------------------------


def _month_end_map(dates: pd.DatetimeIndex) -> dict[pd.Period, pd.Timestamp]:
    """Map month Period -> last trading day, only for *confirmed closed* months.

    A month is confirmed closed when the available calendar reaches the month's
    calendar end, or already contains a date in a later month.  A calendar that
    stops mid-month cannot tell whether its last date is really the month's last
    trading day, so that month is excluded.
    """

    if len(dates) == 0:
        return {}
    max_date = dates.max()
    series = pd.Series(dates, index=dates)
    grouped = series.groupby(dates.to_period("M"))
    out: dict[pd.Period, pd.Timestamp] = {}
    max_period = max_date.to_period("M")
    for period, group in grouped:
        last = group.iloc[-1]
        month_end = period.to_timestamp(how="end").normalize()
        if max_date >= month_end or max_period > period:
            out[period] = last
    return out


def month_end_trading_days(calendar: Any, data_end: Any = None) -> pd.DatetimeIndex:
    """Return all confirmed month-end trading days in ``calendar`` (<= data_end)."""

    dates = _as_calendar_index(calendar)
    if len(dates) and data_end is not None:
        end = _as_timestamp(data_end, "data_end")
        dates = dates[dates <= end]
    mm = _month_end_map(dates)
    return pd.DatetimeIndex(list(mm.values()))


def build_schedule_audited(
    calendar: Any,
    signal_start: Any,
    signal_end: Any,
    data_end: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build the monthly schedule and return ``(schedule, audit)``.

    ``schedule`` has columns ``signal_date, entry_date, next_signal_date,
    next_entry_date`` (timezone-naive datetime64[ns], sorted).  Months that
    cannot be fully verified are skipped; the audit dict (also placed in
    ``schedule.attrs["audit"]`` by :func:`build_schedule`) explains each skip.
    """

    cal_dates = _as_calendar_index(calendar)
    start = _as_timestamp(signal_start, "signal_start")
    end = _as_timestamp(signal_end, "signal_end")
    if start > end:
        raise InputError(f"signal_start ({start.date()}) must not be after signal_end ({end.date()})")
    if data_end is None:
        effective_end: pd.Timestamp | None = None
    else:
        effective_end = _as_timestamp(data_end, "data_end")

    if effective_end is not None:
        dates = cal_dates[cal_dates <= effective_end]
    else:
        dates = cal_dates
    month_ends = _month_end_map(dates)
    pos = {ts: i for i, ts in enumerate(dates)}
    n_dates = len(dates)

    months = list(pd.period_range(start.to_period("M"), end.to_period("M"), freq="M"))
    rows: list[dict[str, Any]] = []
    audit_months: list[dict[str, Any]] = []

    def _iso(ts: pd.Timestamp | None) -> str | None:
        return None if ts is None else str(pd.Timestamp(ts).date())

    for period in months:
        rec: dict[str, Any] = {
            "month": str(period),
            "status": "skipped",
            "reason": None,
            "detail": None,
            "signal_date": None,
            "entry_date": None,
            "next_signal_date": None,
            "next_entry_date": None,
        }
        signal = month_ends.get(period)
        if signal is None:
            rec["reason"] = "no_month_end_trading_day"
            rec["detail"] = _REASON_DESCRIPTIONS["no_month_end_trading_day"]
            audit_months.append(rec)
            continue
        rec["signal_date"] = _iso(signal)

        if signal < start:
            rec["reason"] = "signal_before_signal_start"
            rec["detail"] = _REASON_DESCRIPTIONS["signal_before_signal_start"]
            audit_months.append(rec)
            continue
        if signal > end:
            rec["reason"] = "signal_after_signal_end"
            rec["detail"] = _REASON_DESCRIPTIONS["signal_after_signal_end"]
            audit_months.append(rec)
            continue
        if effective_end is not None and signal > effective_end:
            rec["reason"] = "beyond_data_end"
            rec["detail"] = _REASON_DESCRIPTIONS["beyond_data_end"]
            audit_months.append(rec)
            continue

        idx = pos[signal]
        if idx + 1 >= n_dates:
            rec["reason"] = "missing_entry"
            rec["detail"] = _REASON_DESCRIPTIONS["missing_entry"]
            audit_months.append(rec)
            continue
        entry = dates[idx + 1]
        rec["entry_date"] = _iso(entry)
        if effective_end is not None and entry > effective_end:
            rec["reason"] = "beyond_data_end"
            rec["detail"] = _REASON_DESCRIPTIONS["beyond_data_end"]
            audit_months.append(rec)
            continue

        next_period = period + 1
        next_signal = month_ends.get(next_period)
        if next_signal is None:
            rec["reason"] = "missing_next_signal"
            rec["detail"] = _REASON_DESCRIPTIONS["missing_next_signal"]
            audit_months.append(rec)
            continue
        if effective_end is not None and next_signal > effective_end:
            rec["next_signal_date"] = _iso(next_signal)
            rec["reason"] = "beyond_data_end"
            rec["detail"] = _REASON_DESCRIPTIONS["beyond_data_end"]
            audit_months.append(rec)
            continue
        rec["next_signal_date"] = _iso(next_signal)
        nidx = pos[next_signal]
        if nidx + 1 >= n_dates:
            rec["reason"] = "missing_next_entry"
            rec["detail"] = _REASON_DESCRIPTIONS["missing_next_entry"]
            audit_months.append(rec)
            continue
        next_entry = dates[nidx + 1]
        rec["next_entry_date"] = _iso(next_entry)
        if effective_end is not None and next_entry > effective_end:
            rec["reason"] = "beyond_data_end"
            rec["detail"] = _REASON_DESCRIPTIONS["beyond_data_end"]
            audit_months.append(rec)
            continue

        rec["status"] = "complete"
        rec["reason"] = "ok"
        rec["detail"] = "signal and both next dates are verifiable within data_end"
        audit_months.append(rec)
        rows.append(
            {
                "signal_date": signal,
                "entry_date": entry,
                "next_signal_date": next_signal,
                "next_entry_date": next_entry,
            }
        )

    schedule = pd.DataFrame(rows, columns=SCHEDULE_COLUMNS)
    for c in SCHEDULE_COLUMNS:
        schedule[c] = pd.to_datetime(schedule[c], errors="coerce").astype("datetime64[ns]")
    if len(schedule):
        schedule = schedule.sort_values("signal_date", kind="mergesort").reset_index(drop=True)

    skipped = [m for m in audit_months if m["status"] == "skipped"]
    audit: dict[str, Any] = {
        "signal_start": _iso(start),
        "signal_end": _iso(end),
        "data_end": _iso(effective_end) if effective_end is not None else _iso(cal_dates.max() if len(cal_dates) else None),
        "calendar_start": _iso(cal_dates.min()) if len(cal_dates) else None,
        "calendar_end": _iso(cal_dates.max()) if len(cal_dates) else None,
        "requested_months": len(months),
        "complete_months": len(rows),
        "skipped_months_count": len(skipped),
        "skipped_months": skipped,
        "months": audit_months,
    }
    if skipped:
        LOGGER.info(
            "build_schedule: %d complete month(s), %d skipped month(s); tail reasons: %s",
            len(rows),
            len(skipped),
            ", ".join(f"{m['month']}={m['reason']}" for m in skipped[-4:]),
        )
    return schedule, audit


def build_schedule(
    calendar: Any,
    signal_start: Any,
    signal_end: Any,
    data_end: Any = None,
) -> pd.DataFrame:
    """Build the monthly signal/entry schedule.

    For every month whose last trading day lies in ``[signal_start, signal_end]``
    we emit one row only if ``entry_date`` (next trading day), ``next_signal_date``
    (last trading day of the following month) and ``next_entry_date`` (the
    trading day after that) all exist in ``calendar`` and are ``<= data_end``.
    Incomplete tail months are skipped and explained in ``df.attrs["audit"]``
    (use :func:`build_schedule_audited` to receive the audit separately).
    """

    schedule, audit = build_schedule_audited(calendar, signal_start, signal_end, data_end=data_end)
    schedule.attrs["audit"] = audit
    return schedule


__all__ = [
    "SCHEDULE_COLUMNS",
    "universe_at",
    "build_schedule",
    "build_schedule_audited",
    "month_end_trading_days",
]
