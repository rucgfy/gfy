"""Open-price execution with A-share style constraints and T+1.

``fill_orders`` processes sells before buys, sizes buys from the cash that is
actually available (after sells and after reserving fees), shrinks a buy to
the largest affordable compliant lot, and records every unfilled remainder
as a reject.  Fills always use the execution-day open.  No slippage is
invented.

Two fee models are supported:

* legacy fixed bps (``cost_bps_each_side``), where ``fee = notional * bps /
  10_000`` on both sides; this is the only path used when no structured fees
  are enabled and its arithmetic is unchanged;
* a structured schedule from :mod:`quantlab.backtest.fees` (commission with
  a per-fill minimum, sell-side stamp duty by effective date, transfer fee),
  selected when the ``fees`` table is explicitly enabled.

Every fill records the total ``fee`` plus ``commission``, ``stamp_duty`` and
``transfer_fee`` components.  Under fixed bps the whole cost is booked as the
``commission`` component (stamp duty and transfer fee are zero), so the
components always sum to the total.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..errors import InputError
from ..portfolio.orders import _coerce_rule, _bool_or_none, round_sell_qty
from .fees import FeeSchedule, fee_schedule_enabled, load_fee_schedule
from .ledger import LedgerState, _maybe_int, _num_or_none, _to_timestamp

__all__ = ["fill_orders"]

_FILL_COLUMNS = [
    "trade_id",
    "order_id",
    "date",
    "symbol",
    "side",
    "fill_qty",
    "fill_price",
    "notional",
    "fee",
    "commission",
    "stamp_duty",
    "transfer_fee",
    "slippage",
    "requested_qty",
    "strategy_id",
    "signal_date",
    "execution_date",
]
_REJECT_COLUMNS = [
    "order_id",
    "date",
    "symbol",
    "side",
    "requested_qty",
    "rejected_qty",
    "reason",
    "priority",
    "strategy_id",
    "signal_date",
    "execution_date",
]
_ORDER_COLUMNS = [
    "order_id",
    "symbol",
    "side",
    "requested_qty",
    "priority",
    "signal_date",
    "execution_date",
]


def _read_bps(fees: Any) -> float:
    if fees is None:
        return 0.0
    value: Any
    if isinstance(fees, Mapping):
        value = None
        for key in ("cost_bps_each_side", "bps", "commission_bps", "fee_bps"):
            if key in fees:
                value = fees[key]
                break
        if value is None:
            return 0.0
    else:
        value = fees
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"invalid fees value {fees!r}") from exc
    if not np.isfinite(out) or out < 0:
        raise InputError(f"cost_bps_each_side must be finite and non-negative, got {out!r}")
    return out


_STRUCTURED_ONLY_KEYS = ("min_commission", "transfer_fee_bps", "stamp_duty_schedule")


def _resolve_fee_model(fees: Any) -> tuple[float, FeeSchedule | None]:
    """Return ``(legacy_bps, structured_schedule)`` for :func:`fill_orders`.

    ``fees`` may be a bare bps scalar, a legacy mapping with
    ``cost_bps_each_side``/``bps``/``commission_bps``/``fee_bps``, a
    structured fees table, an ``{"fees": {...}, "cost_bps_each_side": ...}``
    wrapper, a :class:`FeeSchedule`, or an enabled structured table nested
    under ``fees``.  A structured schedule is used only when explicitly
    enabled; otherwise the legacy fixed-bps path governs.
    """
    if fees is None:
        return 0.0, None
    if isinstance(fees, FeeSchedule):
        return 0.0, (fees if fees.enabled else None)
    if isinstance(fees, Mapping):
        if "fees" in fees:
            legacy_bps = _read_bps(fees)
            nested = fees["fees"]
            if isinstance(nested, FeeSchedule):
                return legacy_bps, (nested if nested.enabled else None)
            if isinstance(nested, Mapping):
                if fee_schedule_enabled(nested):
                    return legacy_bps, load_fee_schedule(nested)
                return legacy_bps, None
            if nested is None:
                return legacy_bps, None
            raise InputError(
                f"fees['fees'] must be a mapping or FeeSchedule, got {type(nested).__name__}"
            )
        if "enabled" in fees:
            if fee_schedule_enabled(fees):
                return 0.0, load_fee_schedule(fees)
            return _read_bps(fees), None
        if any(key in fees for key in _STRUCTURED_ONLY_KEYS):
            raise InputError(
                "fees mapping with min_commission/transfer_fee_bps/"
                "stamp_duty_schedule must set enabled=true"
            )
        return _read_bps(fees), None
    return _read_bps(fees), None


def _normalise_orders(orders: Any) -> pd.DataFrame:
    if orders is None:
        return pd.DataFrame(columns=_ORDER_COLUMNS)
    if isinstance(orders, pd.DataFrame):
        df = orders.copy()
    elif isinstance(orders, Mapping):
        df = pd.DataFrame([orders])
    else:
        try:
            df = pd.DataFrame(orders)
        except Exception as exc:  # pragma: no cover - defensive
            raise InputError(f"cannot interpret orders: {exc}") from exc
    if df.empty:
        return pd.DataFrame(columns=_ORDER_COLUMNS)
    for required in ("symbol", "side", "requested_qty"):
        if required not in df.columns:
            raise InputError(f"orders must contain {required!r}")
    df["symbol"] = df["symbol"].astype(str)
    df["side"] = df["side"].astype(str).str.strip().str.lower()
    df["requested_qty"] = pd.to_numeric(df["requested_qty"], errors="coerce")
    if "priority" not in df.columns:
        df["priority"] = 0.0
    df["priority"] = pd.to_numeric(df["priority"], errors="coerce")
    for col in ("order_id", "signal_date", "execution_date"):
        if col not in df.columns:
            df[col] = None
    return df


def _normalise_market_open(market_open: Any) -> dict[str, dict[str, Any]]:
    """Return symbol -> {open, status, rule fields...}."""
    out: dict[str, dict[str, Any]] = {}
    if market_open is None:
        return out
    if isinstance(market_open, pd.DataFrame):
        df = market_open.copy()
        if "symbol" in df.columns:
            for row in df.to_dict("records"):
                info = {k: v for k, v in row.items() if k not in ("symbol", "date")}
                out[str(row["symbol"])] = info
            return out
        if "open" in df.columns:
            # Index carries the symbol.
            for symbol, row in df.iterrows():
                info = {
                    k: v
                    for k, v in row.items()
                    if k not in ("symbol", "date")
                }
                out[str(symbol)] = info
            return out
        if len(df) == 1:
            row = df.iloc[0]
            for key, value in row.items():
                out[str(key)] = {"open": value}
            return out
        return out
    if isinstance(market_open, pd.Series):
        for symbol, value in market_open.items():
            val = _num_or_none(value)
            out[str(symbol)] = {"open": val}
        return out
    if isinstance(market_open, Mapping):
        for symbol, value in market_open.items():
            if isinstance(value, pd.Series):
                info = value.to_dict()
            elif isinstance(value, Mapping):
                info = dict(value)
            elif hasattr(value, "_asdict"):
                info = dict(value._asdict())
            else:
                info = {"open": value}
            out[str(symbol)] = info
        return out
    return out


def _status_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower()


def _is_normal_status(value: Any) -> bool:
    text = _status_text(value)
    return text in ("", "normal", "trading", "正常")


def _tradability_reason(
    info: Mapping[str, Any],
    side: str,
    price: float,
    rule: Mapping[str, Any] | None = None,
) -> str | None:
    """Return a reject reason if this side cannot trade at this open."""
    if not _is_normal_status(info.get("status")):
        return "suspended"
    if rule is None:
        rule = _coerce_rule(info)
    flag = _bool_or_none(
        info.get("can_buy_open") if side == "buy" else info.get("can_sell_open")
    )
    if flag is False:
        return "cannot_buy_open" if side == "buy" else "cannot_sell_open"
    if flag is True:
        return None
    # No explicit flag: fall back to the opening limit price when available.
    has_limit = _bool_or_none(info.get("has_limit"))
    limit_up = rule.get("limit_up")
    limit_down = rule.get("limit_down")
    if has_limit is None:
        has_limit = bool(
            (limit_up is not None and np.isfinite(limit_up))
            or (limit_down is not None and np.isfinite(limit_down))
        )
    if has_limit:
        if side == "buy" and limit_up is not None and price >= limit_up - 1e-9:
            return "limit_up"
        if side == "sell" and limit_down is not None and price <= limit_down + 1e-9:
            return "limit_down"
    return None


def _affordable_buy_qty(
    cash: float,
    price: float,
    buy_min: int,
    buy_step: int,
    fee_for_notional: Callable[[float], float],
    fee_rate: float,
    cushion: float = 0.0,
) -> int:
    """Largest compliant buy quantity whose notional + fee <= cash.

    ``fee_rate`` is the bps-only buy cost expressed as a decimal.  It only
    seeds the search near the answer; every candidate is verified with
    ``fee_for_notional``, which also accounts for the minimum commission and
    cent rounding, and the loop shrinks by compliant steps until the exact
    total fits.
    """
    if cash <= 0 or price <= 0:
        return 0
    buy_min = int(buy_min) if buy_min and buy_min > 0 else 0
    buy_step = int(buy_step) if buy_step and buy_step > 0 else 1
    max_q = int(math.floor((cash + cushion) / (price * (1.0 + fee_rate)) + 1e-12))
    if max_q <= 0:
        return 0
    if buy_min > 0:
        if max_q < buy_min:
            return 0
        q = buy_min + ((max_q - buy_min) // buy_step) * buy_step
    else:
        q = (max_q // buy_step) * buy_step
    if q <= 0:
        return 0

    while q > 0:
        notional = q * price
        if notional + fee_for_notional(notional) <= cash + 1e-12:
            return int(q)
        if q <= buy_min:
            return 0
        q -= buy_step
    return 0


def _id_prefix(strategy_id: Any) -> str:
    if strategy_id is None or str(strategy_id) == "":
        return ""
    return f"{strategy_id}-"


def _empty_df(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in columns})


def fill_orders(
    orders: Any,
    market_open: Any,
    state: LedgerState,
    fees: Any,
    *,
    trade_date: Any = None,
    strategy_id: Any = None,
) -> tuple[pd.DataFrame, pd.DataFrame, LedgerState]:
    """Fill orders at the execution open.

    Parameters
    ----------
    orders:
        Planned orders with at least ``symbol, side, requested_qty``.  The
        planner's ``priority`` field is used to sequence buys (descending,
        then symbol ascending).  Sells are processed first in symbol order.
    market_open:
        Mapping symbol -> open price, or symbol -> dict/Series of
        ``open,status,can_buy_open,can_sell_open,has_limit,limit_up,
        limit_down,buy_min,buy_step,sell_step``; a DataFrame with a symbol
        column is accepted too.
    state:
        Mutable :class:`LedgerState`.  It is updated in place and returned.
    fees:
        Legacy: a bare bps number or ``{"cost_bps_each_side": x}`` (aliases
        ``bps``, ``commission_bps``, ``fee_bps``).  Structured:
        ``{"fees": {...}, "cost_bps_each_side": ...}`` where the nested table
        is loaded by :func:`quantlab.backtest.fees.load_fee_schedule` (an
        enabled :class:`FeeSchedule` is accepted too); a top-level mapping
        with ``enabled: true`` is also accepted.  The legacy bps value is
        ignored for fees when structured fees are enabled.
    trade_date:
        Execution date (used for T+1 unlocks and trade/reject date labels).
        If omitted, a single execution_date/date column on the orders is used.
        Structured fees additionally require a valid date for every fill.
    strategy_id:
        Optional prefix for generated order/trade ids and an output column.

    Returns
    -------
    (fills_df, rejects_df, state)
        Partially filled orders produce a fill plus a reject row for the
        unfilled remainder.  Orders that fail a check produce one reject row.
    """
    if not isinstance(state, LedgerState):
        raise InputError("fill_orders expects a LedgerState instance")
    bps, schedule = _resolve_fee_model(fees)
    df = _normalise_orders(orders)
    mo = _normalise_market_open(market_open)

    # Resolve the execution date and release prior-day T+1 locks.
    td = _to_timestamp(trade_date) if trade_date is not None else None
    if trade_date is not None and td is None:
        raise InputError(f"invalid trade_date: {trade_date!r}")
    if td is None and not df.empty:
        for col in ("execution_date", "date"):
            if col in df.columns:
                vals = pd.Series(df[col]).dropna()
                ts = [_to_timestamp(x) for x in vals]
                ts = [x for x in ts if x is not None]
                uniq = sorted(set(ts))
                if len(uniq) == 1:
                    td = uniq[0]
                    break
                if len(uniq) > 1:
                    raise InputError(
                        "fill_orders expects orders for one execution date; "
                        "call it once per trading day"
                    )
    if td is not None:
        if state.lock_date is None:
            state.lock_date = td
        elif td > state.lock_date:
            state.locked = {}
            state.lock_date = td
        elif td < state.lock_date:
            raise InputError(
                f"trade_date {td.date()} is before ledger lock date {state.lock_date.date()}"
            )

    if df.empty:
        return _empty_df(_FILL_COLUMNS), _empty_df(_REJECT_COLUMNS), state

    if schedule is not None and td is None:
        raise InputError(
            "structured fees require a trade_date: pass trade_date=... or "
            "give every order a single execution_date/date column"
        )

    if schedule is None:
        def fee_parts(side: str, notional: float) -> dict[str, float]:
            fee = notional * bps / 10000.0
            return {
                "commission": float(fee),
                "stamp_duty": 0.0,
                "transfer_fee": 0.0,
                "total": float(fee),
            }

        buy_rate = bps / 10000.0
        buy_cushion = 0.0
    else:
        def fee_parts(side: str, notional: float) -> dict[str, float]:
            return schedule.fee_for_fill(side, notional, td)

        bitem = (schedule.commission_bps + schedule.transfer_fee_bps) / 10000.0
        buy_rate = float(bitem)
        # Two cent-rounded components can each round down by < 0.005; start
        # the affordability search this much above the linear estimate.
        buy_cushion = 0.02

    # Assign deterministic ids in the order given; engine supplies all ids.
    date_tag = f"{td:%Y%m%d}-" if td is not None else ""
    ids: list[str] = []
    for raw_id in df["order_id"].tolist():
        if raw_id is None or (isinstance(raw_id, float) and np.isnan(raw_id)) or pd.isna(raw_id):
            state.order_seq += 1
            ids.append(
                f"{_id_prefix(strategy_id)}{date_tag}O{state.order_seq:06d}"
            )
        else:
            ids.append(str(raw_id))
    df["order_id"] = ids

    fills: list[dict[str, Any]] = []
    rejects: list[dict[str, Any]] = []
    prefix = _id_prefix(strategy_id)

    def trade_meta(order: Mapping[str, Any]) -> dict[str, Any]:
        sig = order.get("signal_date")
        exe = order.get("execution_date")
        return {
            "signal_date": _to_timestamp(sig) if sig is not None and not pd.isna(sig) else pd.NaT,
            "execution_date": _to_timestamp(exe) if exe is not None and not pd.isna(exe) else pd.NaT,
        }

    def reject_row(
        order: Mapping[str, Any], requested: float, rejected: float, reasons: list[str]
    ) -> dict[str, Any]:
        meta = trade_meta(order)
        return {
            "order_id": order["order_id"],
            "date": td,
            "symbol": order["symbol"],
            "side": order["side"],
            "requested_qty": requested,
            "rejected_qty": rejected,
            "reason": ";".join(dict.fromkeys(reasons)),
            "priority": order.get("priority"),
            "strategy_id": strategy_id,
            **meta,
        }

    def add_fill(
        order: Mapping[str, Any], qty: int, price: float
    ) -> dict[str, Any]:
        notional = float(qty) * float(price)
        parts = fee_parts(str(order["side"]), notional)
        fee = float(parts["total"])
        state.trade_seq += 1
        meta = trade_meta(order)
        row = {
            "trade_id": f"{prefix}{date_tag}T{state.trade_seq:06d}",
            "order_id": order["order_id"],
            "date": td,
            "symbol": order["symbol"],
            "side": order["side"],
            "fill_qty": int(qty),
            "fill_price": float(price),
            "notional": notional,
            "fee": fee,
            "commission": float(parts["commission"]),
            "stamp_duty": float(parts["stamp_duty"]),
            "transfer_fee": float(parts["transfer_fee"]),
            "slippage": 0.0,
            "requested_qty": order["requested_qty"],
            "strategy_id": strategy_id,
            **meta,
        }
        fills.append(row)
        return row

    valid = df.loc[df["side"].isin(["buy", "sell"])].copy()
    invalid = df.loc[~df["side"].isin(["buy", "sell"])].copy()
    if not invalid.empty:
        for order in invalid.to_dict("records"):
            req = _num_or_none(order.get("requested_qty")) or 0.0
            rejects.append(reject_row(order, req, req, ["invalid_side"]))

    valid = valid.loc[
        valid["requested_qty"].notna() & (valid["requested_qty"] > 0)
    ].copy()
    zero_requests = df.loc[
        df["side"].isin(["buy", "sell"])
        & ~(df["requested_qty"].notna() & (df["requested_qty"] > 0))
    ]
    if not zero_requests.empty:
        for order in zero_requests.to_dict("records"):
            req = _num_or_none(order.get("requested_qty")) or 0.0
            rejects.append(reject_row(order, req, req, ["invalid_qty"]))

    sells = valid.loc[valid["side"] == "sell"].sort_values(
        ["symbol"], kind="mergesort"
    )
    buys = valid.loc[valid["side"] == "buy"].copy()
    buys["_priority_sort"] = buys["priority"].fillna(-np.inf).astype(float)
    buys = buys.sort_values(
        ["_priority_sort", "symbol"], ascending=[False, True], kind="mergesort"
    ).drop(columns="_priority_sort")

    def execute_sell(order: Mapping[str, Any]) -> None:
        symbol = order["symbol"]
        requested = float(order["requested_qty"])
        info = mo.get(symbol)
        price = _num_or_none(info.get("open")) if info is not None else None
        if info is None or price is None:
            rejects.append(reject_row(order, requested, requested, ["missing_open"]))
            return
        if price <= 0:
            rejects.append(reject_row(order, requested, requested, ["invalid_open"]))
            return
        rule = _coerce_rule(info)
        blocked = _tradability_reason(info, "sell", price, rule=rule)
        if blocked is not None:
            rejects.append(reject_row(order, requested, requested, [blocked]))
            return

        position = float(state.positions.get(symbol, 0.0))
        locked = float(state.locked.get(symbol, 0.0))
        available = max(0.0, position - locked)
        if available <= 1e-9:
            reason = "t1_locked" if locked > 1e-9 else "insufficient_position"
            rejects.append(reject_row(order, requested, requested, [reason]))
            return

        if "target_qty" in order and not pd.isna(order.get("target_qty")):
            target_for_round = float(order["target_qty"])
        else:
            target_for_round = max(0.0, position - requested)
        cap_qty = min(requested, available)
        qty = round_sell_qty(
            cap_qty, position, target_for_round, int(rule["sell_step"])
        )
        qty = min(int(qty), int(math.floor(available + 1e-9)))
        if qty <= 0:
            if requested > available + 1e-9:
                reason = "t1_locked" if locked > 1e-9 else "insufficient_position"
            else:
                reason = "not_board_lot"
            rejects.append(reject_row(order, requested, requested, [reason]))
            return

        fill_row = add_fill(order, qty, price)
        notional = fill_row["notional"]
        fee = fill_row["fee"]
        state.cash += notional - fee
        new_pos = position - qty
        if new_pos <= 1e-9:
            state.positions.pop(symbol, None)
            state.locked.pop(symbol, None)
            state.stale_days.pop(symbol, None)
            state.avg_cost.pop(symbol, None)
        else:
            state.positions[symbol] = float(_maybe_int(new_pos))
        state.last_prices[symbol] = float(price)
        state.stale_days[symbol] = 0

        remainder = requested - qty
        if remainder > 1e-9:
            reasons: list[str] = []
            if requested > available + 1e-9:
                reasons.append("t1_locked" if locked > 1e-9 else "insufficient_position")
            if remainder > max(0.0, requested - available) + 1e-9:
                reasons.append("not_board_lot")
            rejects.append(reject_row(order, requested, remainder, reasons or ["partial_fill"]))

    def execute_buy(order: Mapping[str, Any]) -> None:
        symbol = order["symbol"]
        requested = float(order["requested_qty"])
        info = mo.get(symbol)
        price = _num_or_none(info.get("open")) if info is not None else None
        if info is None or price is None:
            rejects.append(reject_row(order, requested, requested, ["missing_open"]))
            return
        if price <= 0:
            rejects.append(reject_row(order, requested, requested, ["invalid_open"]))
            return
        rule = _coerce_rule(info)
        blocked = _tradability_reason(info, "buy", price, rule=rule)
        if blocked is not None:
            rejects.append(reject_row(order, requested, requested, [blocked]))
            return

        buy_min = int(rule["buy_min"])
        buy_step = int(rule["buy_step"])
        req_int = int(math.floor(requested + 1e-9))
        if req_int <= 0:
            rejects.append(reject_row(order, requested, requested, ["invalid_qty"]))
            return
        reasons: list[str] = []
        if req_int < buy_min:
            rejects.append(reject_row(order, requested, requested, ["below_buy_min"]))
            return
        if buy_min > 0:
            compliant = buy_min + ((req_int - buy_min) // buy_step) * buy_step
        else:
            compliant = (req_int // buy_step) * buy_step
        if compliant < req_int:
            reasons.append("not_board_lot")
        if compliant <= 0:
            rejects.append(reject_row(order, requested, requested, reasons or ["below_buy_min"]))
            return

        affordable = _affordable_buy_qty(
            float(state.cash),
            float(price),
            buy_min,
            buy_step,
            lambda n: fee_parts("buy", n)["total"],
            buy_rate,
            buy_cushion,
        )
        qty = min(compliant, affordable)
        if qty <= 0:
            reasons.append("insufficient_cash")
            rejects.append(reject_row(order, requested, requested, reasons))
            return
        if qty < compliant:
            reasons.append("insufficient_cash")

        fill_row = add_fill(order, int(qty), price)
        notional = fill_row["notional"]
        fee = fill_row["fee"]
        total_cost = notional + fee
        state.cash -= total_cost
        if state.cash < 0 and state.cash > -1e-7:
            state.cash = 0.0
        if state.cash < -1e-7:
            raise AssertionError(
                f"broker overdraft: cash={state.cash} after buying {symbol} qty={qty}"
            )

        old_qty = float(state.positions.get(symbol, 0.0))
        old_avg = float(state.avg_cost.get(symbol, 0.0))
        new_qty = old_qty + qty
        state.positions[symbol] = float(_maybe_int(new_qty))
        state.locked[symbol] = float(_maybe_int(float(state.locked.get(symbol, 0.0)) + qty))
        if state.lock_date is None and td is not None:
            state.lock_date = td
        state.avg_cost[symbol] = (
            (old_qty * old_avg + total_cost) / new_qty if new_qty > 0 else total_cost
        )
        state.last_prices[symbol] = float(price)
        state.stale_days[symbol] = 0

        remainder = requested - qty
        if remainder > 1e-9:
            rejects.append(reject_row(order, requested, remainder, reasons or ["partial_fill"]))

    for order in sells.to_dict("records"):
        execute_sell(order)
    for order in buys.to_dict("records"):
        execute_buy(order)

    # Drop zero quantities so downstream position tables stay clean.
    for symbol in [s for s, q in state.positions.items() if abs(float(q)) <= 1e-9]:
        state.positions.pop(symbol, None)
    for symbol in [s for s, q in state.locked.items() if abs(float(q)) <= 1e-9]:
        state.locked.pop(symbol, None)
    state.cash = max(0.0, float(state.cash))
    state.receivable = 0.0 if abs(state.receivable) <= 1e-8 else float(state.receivable)

    fills_df = (
        pd.DataFrame(fills, columns=_FILL_COLUMNS)
        if fills
        else _empty_df(_FILL_COLUMNS)
    )
    rejects_df = (
        pd.DataFrame(rejects, columns=_REJECT_COLUMNS)
        if rejects
        else _empty_df(_REJECT_COLUMNS)
    )
    return fills_df, rejects_df, state
