"""Forward labels: open-to-open adjusted returns and their information end time.

``build_labels`` is only for training/evaluation.  It must never be joined into
the signal-construction path.  The contract is:

* ``forward_return = exit_adj_open / entry_adj_open - 1`` where entry/exit are
  the schedule's planned ``entry_date`` and exit date (``next_entry_date``,
  falling back to ``exit_date``).
* ``label_end`` is the time at which the label becomes fully known: the exit
  date at 09:30 Asia/Shanghai, or later when a delisting settlement is paid.
* Missing entry/exit prices are reported as ``missing_entry`` /
  ``missing_exit`` with a NaN return; they are never filled with zero.
* A delisting effective during the holding period is settled only when a
  verifiable ``settlement_price`` exists.  The label status is then
  ``delisted_settlement`` (the return is computed against the settlement
  price) and ``label_end = max(exit 09:30, pay_date 15:00)``.  Without a usable
  settlement the row is ``delisting_unresolved`` with NaN return and NaT
  ``label_end`` so it can never pass a training purge.

``label_reason`` is an additive audit column explaining the status.  The
evaluable label statuses are exported as :data:`EVALUABLE_LABEL_STATUSES`:
``{"ok", "delisted_settlement"}``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from quantlab.errors import DataValidationError, InputError

from ._common import (
    SHANGHAI_TZ,
    coerce_numeric,
    ensure_columns,
    ensure_dataframe,
    ensure_unique,
    normalize_symbols,
    to_naive_dates,
)

LABEL_OK = "ok"
LABEL_MISSING_ENTRY = "missing_entry"
LABEL_MISSING_EXIT = "missing_exit"
LABEL_DELISTED_SETTLEMENT = "delisted_settlement"
LABEL_DELISTING_UNRESOLVED = "delisting_unresolved"

EVALUABLE_LABEL_STATUSES: frozenset[str] = frozenset(
    {LABEL_OK, LABEL_DELISTED_SETTLEMENT}
)

LABEL_COLUMNS: tuple[str, ...] = (
    "signal_date",
    "symbol",
    "entry_date",
    "label_end",
    "forward_return",
    "label_status",
    "label_reason",
)

# Audit reasons (more specific than the status).
REASON_NORMAL_EXIT = "normal_exit"
REASON_ENTRY_BAR_MISSING = "entry_bar_missing"
REASON_ENTRY_SUSPENDED = "entry_suspended"
REASON_ENTRY_STATUS_NOT_NORMAL = "entry_status_not_normal"
REASON_ENTRY_PRICE_INVALID = "entry_price_invalid"
REASON_EXIT_BAR_MISSING = "exit_bar_missing"
REASON_EXIT_SUSPENDED = "exit_suspended"
REASON_EXIT_STATUS_NOT_NORMAL = "exit_status_not_normal"
REASON_EXIT_PRICE_INVALID = "exit_price_invalid"
REASON_DELISTING_SETTLEMENT = "delisting_settlement"
REASON_DELISTING_UNRESOLVED = "delisting_unresolved"


def _empty_labels() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "signal_date": pd.Series([], dtype="datetime64[ns]"),
            "symbol": pd.Series([], dtype=object),
            "entry_date": pd.Series([], dtype="datetime64[ns]"),
            "label_end": pd.Series([], dtype="datetime64[ns, Asia/Shanghai]"),
            "forward_return": pd.Series([], dtype="float64"),
            "label_status": pd.Series([], dtype=object),
            "label_reason": pd.Series([], dtype=object),
        }
    )


def _leg_flags(
    present: pd.Series,
    status: pd.Series,
    price: pd.Series,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (ok, present, normal, suspended, price_ok) boolean arrays."""

    present_a = present.notna().to_numpy(dtype=bool)
    status_text = status.astype(object)
    normal = status_text.eq("normal").fillna(False).to_numpy(dtype=bool)
    suspended = status_text.eq("suspended").fillna(False).to_numpy(dtype=bool)
    price_a = price.to_numpy(dtype="float64")
    price_ok = np.isfinite(price_a) & (price_a > 0.0)
    ok = present_a & normal & price_ok
    return ok, present_a, normal, suspended, price_ok


def _leg_reasons(
    prefix: str,
    ok: np.ndarray,
    present: np.ndarray,
    normal: np.ndarray,
    suspended: np.ndarray,
    price_ok: np.ndarray,
) -> np.ndarray:
    conditions = [
        ~present,
        present & ~normal & suspended,
        present & ~normal,
        present & normal & ~price_ok,
    ]
    choices = [
        f"{prefix}_bar_missing",
        f"{prefix}_suspended",
        f"{prefix}_status_not_normal",
        f"{prefix}_price_invalid",
    ]
    return np.select(conditions, choices, default="normal_exit").astype(object)


def build_labels(
    schedule: pd.DataFrame,
    bars: pd.DataFrame,
    events: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build forward labels for every schedule signal.

    Parameters
    ----------
    schedule:
        DataFrame with ``signal_date, entry_date`` and an exit column
        (``next_entry_date`` preferred, ``exit_date`` accepted).  If a
        ``symbol`` column is present those exact pairs are labelled; otherwise
        the product of each signal row and every symbol present in ``bars`` is
        labelled (missing-entry securities remain visible as
        ``missing_entry``).
    bars:
        Daily bars with ``date, symbol, adj_open`` and, when available,
        ``status``.  Entry/exit legs require a ``normal`` status and a positive
        finite adjusted open; a suspended or missing leg is a missing label.
    events:
        Optional event table.  Only ``type == "delisting"`` rows with
        ``effective_date`` inside ``[entry_date, exit_date]`` matter.  A usable
        ``settlement_price`` is finite and non-negative.

    Returns
    -------
    DataFrame with columns ``signal_date, symbol, entry_date, label_end,
    forward_return, label_status, label_reason`` sorted by
    ``signal_date, symbol``.  ``signal_date`` and ``entry_date`` are naive
    dates; ``label_end`` is tz-aware ``Asia/Shanghai``.

    Notes
    -----
    * ``delisted_settlement`` uses ``settlement_price / entry_adj_open - 1``.
      The input has no adjustment-factor table, so this assumes the settlement
      price is on the same per-share basis as the entry adjusted open (true for
      fixtures without an intervening split/dividend).  The exit-date open is
      not used in that branch.
    * If a usable settlement has no ``pay_date`` the label becomes knowable at
      the planned exit 09:30, i.e. ``label_end = exit 09:30``.
    * A delisting event with a valid settlement takes precedence over an exit
      bar even if one exists.  An unresolved applicable delisting takes
      precedence over the exit bar as well.
    """

    ensure_dataframe(schedule, table="schedule")
    ensure_dataframe(bars, table="bars")

    # ---- schedule ---------------------------------------------------------
    if "entry_date" not in schedule.columns:
        raise DataValidationError("schedule missing required column 'entry_date'")
    if "next_entry_date" in schedule.columns:
        exit_col = "next_entry_date"
    elif "exit_date" in schedule.columns:
        exit_col = "exit_date"
    else:
        raise DataValidationError(
            "schedule must contain 'next_entry_date' (preferred) or 'exit_date'"
        )
    if "signal_date" not in schedule.columns:
        raise DataValidationError("schedule missing required column 'signal_date'")

    sched = schedule.copy()
    sched["signal_date"] = to_naive_dates(sched["signal_date"], name="schedule.signal_date")
    sched["entry_date"] = to_naive_dates(sched["entry_date"], name="schedule.entry_date")
    sched["_exit_date"] = to_naive_dates(sched[exit_col], name=f"schedule.{exit_col}")
    if bool(sched["signal_date"].isna().any()):
        raise DataValidationError("schedule.signal_date contains missing dates")
    if bool(sched["entry_date"].isna().any()):
        raise DataValidationError("schedule.entry_date contains missing dates")
    if bool(sched["_exit_date"].isna().any()):
        raise DataValidationError(f"schedule.{exit_col} contains missing dates")

    has_symbol = "symbol" in sched.columns
    if has_symbol:
        sched["symbol"] = normalize_symbols(sched["symbol"], name="schedule.symbol")
        dup = sched.duplicated(subset=["signal_date", "symbol"], keep=False)
        if bool(dup.any()):
            examples = sched.loc[dup, ["signal_date", "symbol"]].head(3).to_dict("records")
            raise DataValidationError(
                f"schedule: duplicate keys on ['signal_date', 'symbol'], e.g. {examples}"
            )
    else:
        dup = sched["signal_date"].duplicated(keep=False)
        if bool(dup.any()):
            examples = sched.loc[dup, "signal_date"].drop_duplicates().head(3).tolist()
            raise DataValidationError(
                "schedule has duplicate signal_date rows without a symbol column; "
                f"cannot determine target symbols, e.g. {examples}"
            )

    # ---- bars -------------------------------------------------------------
    ensure_columns(bars, ["date", "symbol", "adj_open"], table="bars")
    b = bars.copy()
    b["date"] = to_naive_dates(b["date"], name="bars.date")
    if bool(b["date"].isna().any()):
        raise DataValidationError("bars.date contains missing dates")
    b["symbol"] = normalize_symbols(b["symbol"], name="bars.symbol")
    b["adj_open"] = coerce_numeric(b["adj_open"], name="bars.adj_open")
    if "status" in b.columns:
        b["_status"] = b["status"].astype(object)
    else:
        b["_status"] = "normal"
    ensure_unique(b, ["symbol", "date"], table="bars")

    # ---- events (delistings only) ----------------------------------------
    ev: pd.DataFrame | None = None
    if events is not None:
        ensure_dataframe(events, table="events")
        if len(events) > 0:
            ensure_columns(events, ["symbol", "type", "effective_date"], table="events")
            e = events.copy()
            e["_type"] = e["type"].map(
                lambda v: str(v).strip().lower() if pd.notna(v) else ""
            )
            e = e.loc[e["_type"] == "delisting"].copy()
            if len(e) > 0:
                e["symbol"] = normalize_symbols(e["symbol"], name="events.symbol")
                e["effective_date"] = to_naive_dates(
                    e["effective_date"], name="events.effective_date"
                )
                if bool(e["effective_date"].isna().any()):
                    raise DataValidationError("events.effective_date contains missing dates")
                if "pay_date" in e.columns:
                    e["_pay_date"] = to_naive_dates(e["pay_date"], name="events.pay_date")
                else:
                    e["_pay_date"] = pd.Series(pd.NaT, index=e.index, dtype="datetime64[ns]")
                if "settlement_price" in e.columns:
                    e["_settlement"] = coerce_numeric(
                        e["settlement_price"], name="events.settlement_price"
                    )
                else:
                    e["_settlement"] = np.nan
                settlement_arr = e["_settlement"].to_numpy(dtype="float64")
                e["_settlement_ok"] = np.isfinite(settlement_arr) & (settlement_arr >= 0.0)
                if "event_id" in e.columns:
                    e["_event_order"] = e["event_id"].astype(str)
                else:
                    e["_event_order"] = pd.Series(
                        [f"{i:08d}" for i in range(len(e))], index=e.index, dtype=object
                    )
                ev = e[
                    [
                        "symbol",
                        "effective_date",
                        "_pay_date",
                        "_settlement",
                        "_settlement_ok",
                        "_event_order",
                    ]
                ].copy()

    # ---- base (signal x symbol) ------------------------------------------
    if has_symbol:
        base = sched[["signal_date", "entry_date", "_exit_date", "symbol"]].copy()
    else:
        symbols = sorted(b["symbol"].unique().tolist())
        if not symbols:
            return _empty_labels()
        cross = pd.DataFrame({"symbol": symbols, "_join": 1})
        base = sched[["signal_date", "entry_date", "_exit_date"]].assign(_join=1).merge(
            cross, on="_join", how="inner"
        )
        base = base.drop(columns=["_join"])
    if base.empty:
        return _empty_labels()
    base = base.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    base["_row_id"] = np.arange(len(base), dtype="int64")

    # ---- join entry / exit opens -----------------------------------------
    bar_view = b[["date", "symbol", "adj_open", "_status"]].copy()
    entry = bar_view.rename(
        columns={"date": "entry_date", "adj_open": "_entry_open", "_status": "_entry_status"}
    )
    entry["_entry_present"] = True
    exit_view = bar_view.rename(
        columns={"date": "_exit_date", "adj_open": "_exit_open", "_status": "_exit_status"}
    )
    exit_view["_exit_present"] = True

    base = base.merge(entry, on=["entry_date", "symbol"], how="left", validate="many_to_one")
    base = base.merge(exit_view, on=["_exit_date", "symbol"], how="left", validate="many_to_one")
    base = base.reset_index(drop=True)

    entry_ok, entry_present, entry_normal, entry_suspended, entry_price_ok = _leg_flags(
        base["_entry_present"], base["_entry_status"], base["_entry_open"]
    )
    exit_ok, exit_present, exit_normal, exit_suspended, exit_price_ok = _leg_flags(
        base["_exit_present"], base["_exit_status"], base["_exit_open"]
    )
    entry_reasons = _leg_reasons(
        "entry", entry_ok, entry_present, entry_normal, entry_suspended, entry_price_ok
    )
    exit_reasons = _leg_reasons(
        "exit", exit_ok, exit_present, exit_normal, exit_suspended, exit_price_ok
    )

    # ---- applicable delisting events -------------------------------------
    n = len(base)
    has_delist = np.zeros(n, dtype=bool)
    delist_ok = np.zeros(n, dtype=bool)
    base["_pay_date"] = pd.Series(pd.NaT, index=base.index, dtype="datetime64[ns]")
    base["_settlement"] = np.nan

    if ev is not None and len(ev) > 0:
        candidates = base[["_row_id", "symbol", "entry_date", "_exit_date"]].merge(
            ev, on="symbol", how="inner"
        )
        in_window = (candidates["effective_date"] >= candidates["entry_date"]) & (
            candidates["effective_date"] <= candidates["_exit_date"]
        )
        candidates = candidates.loc[in_window]
        if len(candidates) > 0:
            # Prefer a usable settlement, then the earliest effective date, then event id.
            candidates = candidates.sort_values(
                ["_row_id", "_settlement_ok", "effective_date", "_event_order"],
                ascending=[True, False, True, True],
                kind="mergesort",
            )
            chosen = candidates.drop_duplicates(subset=["_row_id"], keep="first")
            chosen_idx = chosen["_row_id"].to_numpy(dtype="int64")
            has_delist[chosen_idx] = True
            delist_ok[chosen_idx] = chosen["_settlement_ok"].to_numpy(dtype=bool)
            base.loc[chosen_idx, "_pay_date"] = chosen["_pay_date"].to_numpy()
            base.loc[chosen_idx, "_settlement"] = chosen["_settlement"].to_numpy(dtype="float64")

    # ---- status / reason / return ----------------------------------------
    entry_missing = ~entry_ok
    unresolved = entry_ok & has_delist & ~delist_ok
    settled = entry_ok & has_delist & delist_ok
    normal_ok = entry_ok & ~has_delist & exit_ok
    exit_missing = entry_ok & ~has_delist & ~exit_ok

    conditions = [entry_missing, unresolved, settled, normal_ok, exit_missing]
    statuses = [
        LABEL_MISSING_ENTRY,
        LABEL_DELISTING_UNRESOLVED,
        LABEL_DELISTED_SETTLEMENT,
        LABEL_OK,
        LABEL_MISSING_EXIT,
    ]
    reasons = [
        entry_reasons,
        REASON_DELISTING_UNRESOLVED,
        REASON_DELISTING_SETTLEMENT,
        REASON_NORMAL_EXIT,
        exit_reasons,
    ]
    label_status = np.select(conditions, statuses, default=LABEL_MISSING_EXIT).astype(object)
    label_reason = np.select(conditions, reasons, default=REASON_EXIT_BAR_MISSING).astype(object)

    entry_open = base["_entry_open"].to_numpy(dtype="float64")
    exit_open = base["_exit_open"].to_numpy(dtype="float64")
    settlement = base["_settlement"].to_numpy(dtype="float64")

    forward_return = np.full(n, np.nan, dtype="float64")
    m_ok = label_status == LABEL_OK
    forward_return[m_ok] = exit_open[m_ok] / entry_open[m_ok] - 1.0
    m_settled = label_status == LABEL_DELISTED_SETTLEMENT
    forward_return[m_settled] = settlement[m_settled] / entry_open[m_settled] - 1.0

    # ---- label_end --------------------------------------------------------
    exit_ts = base["_exit_date"].dt.tz_localize(SHANGHAI_TZ) + pd.Timedelta(
        9 * 60 + 30, unit="m"
    )
    pay_ts = base["_pay_date"].dt.tz_localize(SHANGHAI_TZ) + pd.Timedelta(15 * 60, unit="m")
    settle_ts = pd.concat(
        [exit_ts.rename("_exit_ts"), pay_ts.rename("_pay_ts")], axis=1
    ).max(axis=1)

    label_end = exit_ts.copy()
    label_end.loc[label_status == LABEL_DELISTED_SETTLEMENT] = settle_ts.loc[
        label_status == LABEL_DELISTED_SETTLEMENT
    ]
    label_end.loc[label_status == LABEL_DELISTING_UNRESOLVED] = pd.NaT
    label_end = label_end.astype("datetime64[ns, Asia/Shanghai]")

    out = pd.DataFrame(
        {
            "signal_date": base["signal_date"].to_numpy(dtype="datetime64[ns]"),
            "symbol": base["symbol"].to_numpy(dtype=object),
            "entry_date": base["entry_date"].to_numpy(dtype="datetime64[ns]"),
        }
    )
    out["label_end"] = label_end.reset_index(drop=True)
    out["forward_return"] = forward_return
    out["label_status"] = label_status
    out["label_reason"] = label_reason

    out = out.sort_values(["signal_date", "symbol"], kind="mergesort").reset_index(drop=True)
    return out[list(LABEL_COLUMNS)]
