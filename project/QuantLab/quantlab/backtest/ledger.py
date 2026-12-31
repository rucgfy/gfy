"""Cash, position and corporate-action ledger for the backtest account.

The ledger keeps *raw* share quantities and cash.  Adjusted prices are never
mixed with cash dividends or share-count changes here.

Corporate-action timing
-----------------------
``apply_event(state, event)`` with no date applies the whole event immediately
and idempotently.  This is the convenient path for small deterministic tests.

The engine uses the phased form ``apply_event(state, event, date=day,
phase="open"|"close")``:

* at the record-date close the eligible quantity is locked;
* at the ex-date open share counts are adjusted and cash receivable is booked;
* at the pay-date open the receivable is moved to cash.

An event id is recorded in ``processed_events`` only once every applicable
stage is complete, so a repeated application can never pay or split twice.

Cost accounting
---------------
Share-count events conserve total book cost.  Bonus shares credit
``bonus = eligible_qty * (multiplier - 1)`` at zero incremental cost and the
pre-event total cost ``current_qty * avg_cost`` is spread over
``current_qty + bonus`` shares.  A holder with no record-date entitlement keeps
both quantity and average cost; if the position was sold out before the
ex-date, newly credited bonus shares start without an average cost and the
last reliable price is divided by the multiplier so a missing-quote mark uses
the ex-rights price instead of the cum price.  Reverse splits consolidate the
shares still held and scale the average cost by ``1 / multiplier``.  ``locked``
shares (T+1 buys) are only enlarged when their lock date is the record date
(or the effective date when the event has no record date); shares bought after
the record date are never enlarged.  See ``_apply_share_adjustment`` for the
exact rules and their conservation argument.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
import pandas as pd

from ..errors import InputError

__all__ = ["LedgerState", "apply_event", "mark", "normalise_event"]

_EPS = 1e-9


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _to_timestamp(value: Any) -> pd.Timestamp | None:
    if _is_missing(value):
        return None
    try:
        ts = pd.Timestamp(value)
    except Exception:
        return None
    if pd.isna(ts):
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


def _num_or_none(value: Any) -> float | None:
    if _is_missing(value):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if np.isfinite(out) else None


def _maybe_int(value: float) -> float | int:
    """Keep whole share counts as ints while preserving genuine fractions."""
    if not np.isfinite(value):
        return float(value)
    rounded = round(float(value))
    if abs(float(value) - rounded) < 1e-8:
        return int(rounded)
    return float(value)


def _as_float_dict(value: Any) -> dict[str, float]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return {str(k): float(v) for k, v in value.items()}
    if isinstance(value, pd.Series):
        return {str(k): float(v) for k, v in value.items()}
    return {str(k): float(v) for k, v in dict(value).items()}


@dataclass
class LedgerState:
    """Mutable state of the raw-price account.

    ``positions`` holds total shares (settled and unsettled).  Shares bought on
    the current trade date are additionally recorded in ``locked`` and are
    not sellable until the next trading day (T+1).  ``receivable`` aggregates
    declared but unpaid cash dividends and delisting settlements.
    """

    cash: float = 0.0
    positions: dict[str, float] = field(default_factory=dict)
    receivable: float = 0.0
    processed_events: set[str] = field(default_factory=set)
    entitlements: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_prices: dict[str, float] = field(default_factory=dict)
    stale_days: dict[str, int] = field(default_factory=dict)
    locked: dict[str, float] = field(default_factory=dict)
    lock_date: Optional[pd.Timestamp] = None
    avg_cost: dict[str, float] = field(default_factory=dict)
    trade_seq: int = 0
    order_seq: int = 0

    def __post_init__(self) -> None:
        self.cash = float(self.cash)
        self.receivable = float(self.receivable)
        if not np.isfinite(self.cash) or not np.isfinite(self.receivable):
            raise InputError("LedgerState cash/receivable must be finite")
        self.positions = _as_float_dict(self.positions)
        for symbol, qty in self.positions.items():
            if not np.isfinite(qty) or qty < -_EPS:
                raise InputError(f"invalid position quantity for {symbol}: {qty}")
        self.processed_events = {str(x) for x in (self.processed_events or set())}
        self.entitlements = dict(self.entitlements or {})
        self.last_prices = _as_float_dict(self.last_prices)
        self.stale_days = {str(k): int(v) for k, v in dict(self.stale_days or {}).items()}
        self.locked = _as_float_dict(self.locked)
        self.avg_cost = _as_float_dict(self.avg_cost)
        if self.lock_date is not None:
            self.lock_date = _to_timestamp(self.lock_date)
        self.trade_seq = int(self.trade_seq)
        self.order_seq = int(self.order_seq)

    # ------------------------------------------------------------------ T+1
    def begin_day(self, date: Any) -> "LedgerState":
        """Start a trading day: shares bought before today become sellable."""
        d = _to_timestamp(date)
        if d is None:
            raise InputError(f"invalid trading date for begin_day: {date!r}")
        if self.lock_date is None:
            self.locked = {}
            self.lock_date = d
        elif d > self.lock_date:
            self.locked = {}
            self.lock_date = d
        elif d < self.lock_date:
            raise InputError(
                f"begin_day went backwards: {d.date()} < {self.lock_date.date()}"
            )
        return self

    def release_locks(self) -> "LedgerState":
        """Explicitly make all currently held shares available to sell."""
        self.locked = {}
        return self

    def sellable_qty(self, symbol: str) -> float:
        qty = float(self.positions.get(str(symbol), 0.0))
        locked = float(self.locked.get(str(symbol), 0.0))
        return max(0.0, qty - locked)

    def clone(self) -> "LedgerState":
        return copy.deepcopy(self)


def normalise_event(event: Any) -> dict[str, Any]:
    """Convert one corporate-action row to a normalised dictionary."""
    if isinstance(event, pd.DataFrame):
        if event.empty:
            raise InputError("empty event frame")
        raw = event.iloc[0].to_dict()
    elif isinstance(event, pd.Series):
        raw = event.to_dict()
    elif isinstance(event, Mapping):
        raw = dict(event)
    elif hasattr(event, "_asdict"):
        raw = dict(event._asdict())
    else:
        raise InputError(f"cannot interpret event of type {type(event).__name__}")

    symbol_raw = raw.get("symbol")
    if _is_missing(symbol_raw):
        raise InputError("event is missing symbol")
    symbol = str(symbol_raw)
    event_type = raw.get("type", raw.get("event_type", ""))
    if _is_missing(event_type):
        event_type = ""
    event_type = str(event_type).strip()
    low = event_type.lower()

    record_date = _to_timestamp(raw.get("record_date"))
    effective_date = _to_timestamp(raw.get("effective_date"))
    pay_date = _to_timestamp(raw.get("pay_date"))
    if effective_date is None:
        effective_date = record_date if record_date is not None else pay_date

    cash = _num_or_none(raw.get("cash_per_share"))
    if cash is None:
        cash = 0.0
    if cash < 0:
        raise InputError(f"event {raw.get('event_id')!r}: cash_per_share must be non-negative")
    multiplier = _num_or_none(raw.get("share_multiplier"))
    settlement = _num_or_none(raw.get("settlement_price"))

    is_delist = any(k in low for k in ("delist", "退市", "terminate"))
    is_share_type = any(
        k in low for k in ("split", "bonus", "stock", "送", "转增", "拆")
    )
    is_cash_type = any(k in low for k in ("dividend", "cash", "派", "分红", "息"))
    if is_delist:
        is_share_type = False

    if is_share_type and multiplier is None:
        raise InputError(
            f"share event {raw.get('event_id')!r} ({event_type}) needs share_multiplier"
        )
    if multiplier is not None and (not np.isfinite(multiplier) or multiplier <= 0):
        raise InputError(
            f"share_multiplier must be positive for event {raw.get('event_id')!r}"
        )
    is_share = (not is_delist) and (
        (multiplier is not None and abs(multiplier - 1.0) > 1e-12) or is_share_type
    )
    if not is_share and multiplier is None:
        multiplier = 1.0
    if multiplier is None:
        multiplier = 1.0

    eid_raw = raw.get("event_id")
    if _is_missing(eid_raw):
        eid = (
            f"auto:{symbol}:{event_type}:{record_date}:{effective_date}:"
            f"{pay_date}:{cash}:{multiplier}"
        )
    else:
        eid = str(eid_raw)

    return {
        "event_id": eid,
        "symbol": symbol,
        "type": event_type,
        "record_date": record_date,
        "effective_date": effective_date,
        "pay_date": pay_date,
        "cash_per_share": float(cash),
        "share_multiplier": float(multiplier),
        "settlement_price": settlement,
        "is_delist": bool(is_delist),
        "is_share": bool(is_share),
        "is_cash": bool(is_cash_type or cash > 0),
    }


def _new_entitlement(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": e["event_id"],
        "symbol": e["symbol"],
        "type": e["type"],
        "record_date": e["record_date"],
        "effective_date": e["effective_date"],
        "pay_date": e["pay_date"],
        "eligible_qty": 0.0,
        "recorded": False,
        "applied": False,
        "paid": False,
        "cash_due": 0.0,
        "cash_paid": 0.0,
        "shares_added": 0.0,
        "delisted_qty": 0.0,
    }



def _locked_entitlement(
    state: LedgerState, e: dict[str, Any], locked_qty: float
) -> float:
    """Return the locked quantity that was on the register for ``e``.

    T+1 locks are released by :meth:`LedgerState.begin_day` at the start of
    each session, so a positive ``locked`` balance at the ex-date normally
    contains shares bought on the current trade date.  Only locked shares that
    were also held on the record date earn bonus shares:

    * when ``record_date`` is set, the lock qualifies only if
      ``state.lock_date == record_date``;
    * when ``record_date`` is empty, the event registers on its effective
      date, so the lock qualifies only if
      ``state.lock_date == effective_date``.

    A lock created after the record date (or on any other date) is not
    eligible and keeps its unadjusted quantity.
    """
    lock_date = state.lock_date
    if lock_date is None or locked_qty <= 0:
        return 0.0
    record_date = e.get("record_date")
    effective_date = e.get("effective_date")
    if record_date is not None:
        qualifies = lock_date == record_date
    else:
        qualifies = effective_date is not None and lock_date == effective_date
    return float(locked_qty) if qualifies else 0.0


def _apply_share_adjustment(
    state: LedgerState, e: dict[str, Any], rec: dict[str, Any]
) -> None:
    """Adjust quantity, average cost, T+1 locks and last price at the ex-date.

    Cost-allocation policy (total book cost is conserved)
    ------------------------------------------------------
    Let ``current`` be the quantity held immediately before the ex-date,
    ``eligible`` the record-date quantity stored in ``rec['eligible_qty']`` and
    ``mult`` the share multiplier.  ``avg_cost`` is the per-share book cost
    including buy-side fees as maintained by the broker.

    Bonus / split (``mult > 1``)
        ``bonus = eligible * (mult - 1)``; the bonus shares carry **zero
        incremental cost** and ``new_qty = current + bonus``.  When
        ``current > 0`` and a cost basis is present,
        ``new_avg = current * avg_cost / new_qty``, i.e. the old total book
        cost ``current * avg_cost`` is spread over every share after the
        event.  A holder with no entitlement (``eligible == 0``) keeps
        ``new_qty == current`` and ``avg_cost`` unchanged, so buying after the
        record date is not diluted.  If the position was sold out before the
        ex-date (``current == 0``), the bonus shares have no old cost basis:
        any stale ``avg_cost`` entry is removed and never inherited.

    Reverse split (``mult < 1``)
        ``new_qty = current * mult`` and
        ``new_avg = current * avg_cost / new_qty = avg_cost / mult``; total
        book cost is again unchanged.

    T+1 locks
        ``locked`` shares are only enlarged when they were on the register:
        ``new_locked = locked + locked_eligible * (mult - 1)`` for
        ``mult > 1`` (see :func:`_locked_entitlement`); locked shares bought
        after the record date keep their quantity.  For ``mult < 1`` all
        in-register locked shares consolidate: ``new_locked = locked * mult``.
        ``locked`` is clamped to ``[0, new_qty]`` so it never exceeds the
        position or becomes negative.

    Last reliable price
        Because the share unit changes, any positive ``last_prices`` value is
        divided by ``mult`` regardless of ``current``.  In particular, after a
        full sale followed by a bonus issue, the mark falls back to the
        ex-rights price instead of the cum price.

    The caller guards this function with ``rec['applied']``, so repeating the
    same event never re-applies shares, cost or price.
    """
    symbol = e["symbol"]
    mult = float(e["share_multiplier"])
    current = float(state.positions.get(symbol, 0.0))
    eligible = max(0.0, float(rec.get("eligible_qty", 0.0)))
    if abs(mult - 1.0) <= 1e-15:
        return

    if mult > 1.0:
        bonus = eligible * (mult - 1.0)
        new_qty_raw = current + bonus
    else:
        new_qty_raw = current * mult
    new_qty = _maybe_int(new_qty_raw)
    new_qty_f = float(new_qty)
    delta = new_qty_f - current
    if abs(delta) > 1e-12:
        state.positions[symbol] = new_qty_f
        rec["shares_added"] = delta

    # ---- book cost: old total cost / post-event quantity ------------------
    if current > 0.0 and new_qty_f > 0.0 and abs(delta) > 1e-12:
        if symbol in state.avg_cost:
            old_avg = float(state.avg_cost[symbol])
            old_total = current * max(old_avg, 0.0)
            state.avg_cost[symbol] = old_total / new_qty_f
    elif new_qty_f > 0.0 and current <= 0.0:
        # Bonus shares credited after a full sale: no old cost to inherit.
        state.avg_cost.pop(symbol, None)

    # ---- T+1 locked quantity ---------------------------------------------
    if symbol in state.locked:
        locked_qty = max(0.0, float(state.locked.get(symbol, 0.0)))
        if mult > 1.0:
            locked_eligible = min(
                _locked_entitlement(state, e, locked_qty), eligible
            )
            new_locked = locked_qty + locked_eligible * (mult - 1.0)
        else:
            new_locked = locked_qty * mult
        new_locked = float(_maybe_int(min(max(new_locked, 0.0), new_qty_f)))
        if new_locked > 0.0:
            state.locked[symbol] = new_locked
        else:
            state.locked.pop(symbol, None)

    # ---- last reliable price: the share unit changed ---------------------
    last_price = _num_or_none(state.last_prices.get(symbol))
    if last_price is not None and last_price > 0.0:
        state.last_prices[symbol] = last_price / mult


def _apply_effective(
    state: LedgerState, e: dict[str, Any], rec: dict[str, Any]
) -> None:
    """Apply the ex-date effect once."""
    if rec.get("applied"):
        return
    symbol = e["symbol"]
    eligible = float(rec.get("eligible_qty", 0.0))

    if e["is_delist"]:
        price = e.get("settlement_price")
        if price is None or not np.isfinite(price) or price < 0:
            raise InputError(
                f"delisting event {e['event_id']!r} needs a verifiable settlement_price"
            )
        held = float(state.positions.get(symbol, 0.0))
        proceeds = held * float(price)
        rec["delisted_qty"] = held
        rec["cash_due"] = float(rec.get("cash_due", 0.0)) + proceeds
        state.receivable += proceeds
        state.positions.pop(symbol, None)
        state.locked.pop(symbol, None)
        state.avg_cost.pop(symbol, None)
        state.stale_days.pop(symbol, None)
        rec["applied"] = True
    else:
        if e["is_share"]:
            _apply_share_adjustment(state, e, rec)
        if e["cash_per_share"] > 0:
            due = eligible * float(e["cash_per_share"])
            rec["cash_due"] = float(rec.get("cash_due", 0.0)) + due
            state.receivable += due
        rec["applied"] = True

    # A share-only (or zero-entitlement cash) event is fully settled at ex-date.
    if abs(float(rec.get("cash_due", 0.0))) <= _EPS:
        rec["paid"] = True


def _apply_payment(
    state: LedgerState, e: dict[str, Any], rec: dict[str, Any]
) -> None:
    """Move this event's receivable into cash exactly once."""
    if rec.get("paid"):
        return
    due = float(rec.get("cash_due", 0.0))
    if due <= _EPS:
        rec["paid"] = True
        return
    state.cash += due
    state.receivable -= due
    if abs(state.receivable) <= 1e-8:
        state.receivable = 0.0
    rec["cash_paid"] = due
    rec["paid"] = True


def _finalize(state: LedgerState, e: dict[str, Any], rec: dict[str, Any]) -> None:
    state.entitlements[e["event_id"]] = rec
    if rec.get("applied") and rec.get("paid"):
        state.processed_events.add(e["event_id"])


def apply_event(
    state: LedgerState,
    event: Any,
    date: Any = None,
    phase: Optional[str] = None,
) -> LedgerState:
    """Apply a corporate action to ``state`` (mutating and returning it).

    With ``date=None`` the whole event is applied immediately.  The engine
    supplies ``date`` plus ``phase='open'`` (ex-date and pay-date stages,
    plus pre-trade registration for same-day events) or ``phase='close'``
    (record-date entitlement locking).  Unsupported phases raise InputError.
    """
    e = normalise_event(event)
    eid = e["event_id"]
    if eid in state.processed_events:
        return state
    if phase not in (None, "open", "close"):
        raise InputError(f"unknown event phase {phase!r}")

    # ------------------------------------------------------------- immediate
    if date is None:
        rec = state.entitlements.get(eid)
        if rec is None:
            rec = _new_entitlement(e)
            rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
            rec["recorded"] = True
        elif not rec.get("recorded"):
            rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
            rec["recorded"] = True
        state.entitlements[eid] = rec
        _apply_effective(state, e, rec)
        _apply_payment(state, e, rec)
        _finalize(state, e, rec)
        return state

    d = _to_timestamp(date)
    if d is None:
        raise InputError(f"invalid event date: {date!r}")
    rec = state.entitlements.get(eid)

    # --------------------------------------------------------------- close
    if phase == "close":
        if e["record_date"] is not None and e["record_date"] == d:
            if rec is None:
                rec = _new_entitlement(e)
                rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
                rec["recorded"] = True
                state.entitlements[eid] = rec
            elif not rec.get("recorded"):
                rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
                rec["recorded"] = True
                state.entitlements[eid] = rec
        return state

    # ------------------------------------------------------ open / auto phase
    if rec is None:
        rec = _new_entitlement(e)
        record_now = False
        zero_entitlement = False
        if phase is None:
            if e["record_date"] is None:
                record_now = e["effective_date"] is None or e["effective_date"] <= d
            else:
                record_now = e["record_date"] <= d
        else:  # phase == "open"
            rec_date = e["record_date"]
            eff_date = e["effective_date"]
            if rec_date is None:
                record_now = eff_date is None or eff_date <= d
            elif rec_date == d and (eff_date is None or eff_date == d):
                record_now = True
            elif rec_date < d:
                # The record date passed without a recorded entitlement (for
                # example the engine started after it): no entitlement.
                record_now = True
                zero_entitlement = True
        if not record_now:
            return state
        rec["eligible_qty"] = (
            0.0
            if zero_entitlement
            else float(state.positions.get(e["symbol"], 0.0))
        )
        rec["recorded"] = True
        state.entitlements[eid] = rec
    elif not rec.get("recorded"):
        if phase is None:
            rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
            rec["recorded"] = True
            state.entitlements[eid] = rec
        else:
            rec_date = e["record_date"]
            if rec_date is None or rec_date <= d:
                rec["eligible_qty"] = float(state.positions.get(e["symbol"], 0.0))
                rec["recorded"] = True
                state.entitlements[eid] = rec
            else:
                return state

    if not rec.get("recorded"):
        return state

    if not rec.get("applied") and (
        e["effective_date"] is None or e["effective_date"] <= d
    ):
        _apply_effective(state, e, rec)

    if (
        rec.get("applied")
        and not rec.get("paid")
        and (e["pay_date"] is None or e["pay_date"] <= d)
    ):
        _apply_payment(state, e, rec)

    _finalize(state, e, rec)
    return state


# --------------------------------------------------------------------- marking
def _coerce_prices(prices: Any) -> dict[str, float]:
    if prices is None:
        return {}
    if isinstance(prices, pd.DataFrame):
        df = prices
        if "symbol" in df.columns:
            price_col = None
            for candidate in ("close", "mark_price", "price", "open"):
                if candidate in df.columns:
                    price_col = candidate
                    break
            if price_col is None:
                return {}
            out: dict[str, float] = {}
            for row in df.itertuples(index=False):
                val = _num_or_none(getattr(row, price_col))
                if val is not None and val > 0:
                    out[str(getattr(row, "symbol"))] = float(val)
            return out
        numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        if len(numeric) == 1:
            return {
                str(k): float(v)
                for k, v in df[numeric[0]].items()
                if _num_or_none(v) is not None and float(v) > 0
            }
        if len(df) == 1:
            row = df.iloc[0]
            return {
                str(k): float(v)
                for k, v in row.items()
                if _num_or_none(v) is not None and float(v) > 0
            }
        return {}
    if isinstance(prices, pd.Series):
        if prices.index.name == "symbol" or not isinstance(
            prices.index, pd.MultiIndex
        ):
            return {
                str(k): float(v)
                for k, v in prices.items()
                if _num_or_none(v) is not None and float(v) > 0
            }
        return {}
    if isinstance(prices, Mapping):
        out = {}
        for k, v in prices.items():
            if isinstance(v, Mapping):
                val = None
                for key in ("close", "mark_price", "price", "open"):
                    if key in v:
                        val = _num_or_none(v[key])
                        break
            else:
                val = _num_or_none(v)
            if val is not None and val > 0:
                out[str(k)] = float(val)
        return out
    return {}


def mark(
    state: LedgerState,
    prices: Any,
    *,
    date: Any = None,
    update_stale: bool = True,
) -> dict[str, Any]:
    """Mark held positions and compute cash/receivable/stock/equity.

    Missing or invalid prices fall back to the last reliable price and are
    never valued at zero.  With ``update_stale=True`` (the default, used for
    closes) a missing quote increments ``stale_days`` for the symbol.  Open
    marks pass ``update_stale=False`` so stale days count missing closes, not
    open snapshots.
    """
    pm = _coerce_prices(prices)
    stock_value = 0.0
    details: dict[str, dict[str, Any]] = {}
    stale_map: dict[str, int] = {}
    stale_symbols: list[str] = []

    for symbol, qty_raw in state.positions.items():
        qty = float(qty_raw)
        if qty < -_EPS:
            raise InputError(f"negative position for {symbol}: {qty}")
        if qty <= _EPS:
            continue
        quote = pm.get(symbol)
        valid = quote is not None and np.isfinite(quote) and quote > 0
        if valid:
            px = float(quote)
            if update_stale:
                state.last_prices[symbol] = px
                state.stale_days[symbol] = 0
            stale = 0
        else:
            last = _num_or_none(state.last_prices.get(symbol))
            if last is None or last <= 0:
                last = _num_or_none(state.avg_cost.get(symbol))
            if last is None or last <= 0:
                raise InputError(
                    f"no reliable price for held symbol {symbol}; cannot mark to zero"
                )
            px = float(last)
            if update_stale:
                stale = int(state.stale_days.get(symbol, 0)) + 1
                state.stale_days[symbol] = stale
            else:
                stale = int(state.stale_days.get(symbol, 0))
        value = qty * px
        stock_value += value
        stale_map[symbol] = int(stale)
        if stale > 0:
            stale_symbols.append(symbol)
        details[symbol] = {
            "qty": qty,
            "mark_price": float(px),
            "market_value": float(value),
            "stale_days": int(stale),
        }

    equity = float(state.cash) + float(state.receivable) + float(stock_value)
    out: dict[str, Any] = {
        "date": _to_timestamp(date) if date is not None else None,
        "cash": float(state.cash),
        "receivable": float(state.receivable),
        "stock_value": float(stock_value),
        "equity": float(equity),
        "stale_days": stale_map,
        "stale_symbols": sorted(stale_symbols),
        "stale": bool(stale_symbols),
        "max_stale_days": max(stale_map.values()) if stale_map else 0,
        "positions": details,
    }
    return out
