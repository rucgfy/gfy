"""Daily raw-price account engine shared by all strategies.

The engine receives only point-in-time schedules, target weights and market
data.  It never sees labels or future prices.  Orders are sized at the signal
close from that close's known prices and NAV, then executed at the next entry
open.

Timeline (one monthly signal)
-----------------------------
``signal_date`` close
    mark the book, lock record-date entitlements, plan orders for
    ``entry_date`` from signal-close prices, NAV and raw board-lot rules.
``entry_date`` open
    apply corporate actions, mark the pre-trade book (this is ``W_start`` for
    the new holding period), execute sells then buys at the open.
``entry_date`` close
    mark to close, record the daily NAV row and positions.
``next_entry_date`` open
    pre-trade valuation gives ``W_end`` for the period and ``W_start`` for the
    next one.  At the final ``next_entry_date`` the engine records
    ``terminal_open`` and stops: no close row is added for that date.

The period return is therefore ``W_end / W_start - 1``.  The first
``W_start`` is initial cash.  Because the next period starts from the same
pre-trade equity, compounded monthly returns equal terminal equity divided by
initial cash.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..errors import InputError
from ..portfolio.orders import _coerce_rule, normalise_rules, plan_orders, rule_for
from .broker import _is_normal_status, fill_orders
from .fees import FeeSchedule, fee_schedule_enabled, load_fee_schedule
from .ledger import LedgerState, _num_or_none, _to_timestamp, apply_event, mark, normalise_event

__all__ = ["run_strategy"]

_NAV_COLUMNS = [
    "strategy_id",
    "date",
    "phase",
    "cash",
    "receivable",
    "stock_value",
    "equity",
    "nav",
    "return",
    "drawdown",
    "fees",
    "turnover",
    "pre_trade_equity",
    "buy_notional",
    "sell_notional",
    "is_rebalance",
    "is_initial_build",
    "n_positions",
    "n_trades",
]
_POSITION_COLUMNS = [
    "strategy_id",
    "date",
    "symbol",
    "qty",
    "mark_price",
    "market_value",
    "target_weight",
    "actual_weight",
    "stale_days",
]
_OPEN_COLUMNS = [
    "strategy_id",
    "date",
    "phase",
    "is_entry",
    "is_terminal",
    "signal_date",
    "cash",
    "receivable",
    "stock_value",
    "equity",
    "nav",
    "max_stale_days",
    "n_positions",
]
_MONTHLY_COLUMNS = [
    "strategy_id",
    "signal_date",
    "start_date",
    "end_date",
    "return",
    "net_return",
    "gross_return",
    "fees",
    "turnover",
    "start_equity",
    "end_equity",
    "start_nav",
    "end_nav",
    "nav",
    "n_trades",
    "is_initial_build",
    "fee_drag",
]
_CASHFLOW_COLUMNS = [
    "strategy_id",
    "date",
    "cashflow_type",
    "event_id",
    "symbol",
    "order_id",
    "trade_id",
    "amount",
    "fee",
    "commission",
    "stamp_duty",
    "transfer_fee",
    "notional",
    "shares_delta",
    "receivable_delta",
    "cash_after",
    "receivable_after",
    "note",
]
_TERMINAL_COLUMNS = [
    "strategy_id",
    "date",
    "phase",
    "is_terminal",
    "signal_date",
    "cash",
    "receivable",
    "stock_value",
    "equity",
    "nav",
    "fees",
    "turnover",
    "max_stale_days",
    "n_positions",
]
_ORDER_OUTPUT_COLUMNS = [
    "order_id",
    "strategy_id",
    "signal_date",
    "execution_date",
    "symbol",
    "side",
    "priority",
    "target_weight",
    "requested_qty",
    "filled_qty",
    "rejected_qty",
    "target_qty",
    "current_qty",
    "price_ref",
    "status",
    "reason",
    "notional",
    "fee",
    "avg_fill_price",
    "trade_ids",
]
_TRADE_COLUMNS = [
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
_EPS = 1e-9


def _norm_dates(series: pd.Series, name: str) -> pd.Series:
    out = pd.to_datetime(series, errors="coerce")
    if getattr(out.dt, "tz", None) is not None:
        out = out.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    return out.dt.normalize()


def _to_ts_or_none(value: Any) -> pd.Timestamp | None:
    return _to_timestamp(value)


def _normalise_schedule(schedule: Any) -> pd.DataFrame:
    if not isinstance(schedule, pd.DataFrame):
        try:
            schedule = pd.DataFrame(schedule)
        except Exception as exc:  # pragma: no cover - defensive
            raise InputError(f"schedule must be a DataFrame: {exc}") from exc
    if schedule.empty:
        raise InputError("schedule is empty")
    if "signal_date" not in schedule.columns or "entry_date" not in schedule.columns:
        raise InputError("schedule needs signal_date and entry_date columns")
    df = schedule.copy()
    for col in ("signal_date", "entry_date", "next_signal_date", "next_entry_date"):
        if col in df.columns:
            df[col] = _norm_dates(df[col], col)
    df = df.sort_values("signal_date", kind="mergesort").reset_index(drop=True)
    if df["signal_date"].isna().any() or df["entry_date"].isna().any():
        raise InputError("schedule has missing signal_date/entry_date")
    if df["signal_date"].duplicated().any():
        raise InputError("schedule has duplicate signal_date rows")
    if df["entry_date"].duplicated().any():
        raise InputError("schedule has duplicate entry_date rows")
    if (df["entry_date"] <= df["signal_date"]).any():
        raise InputError("each entry_date must be after its signal_date")
    if (df["signal_date"].diff().dropna() <= pd.Timedelta(0)).any():
        raise InputError("signal dates must be strictly increasing")
    if (df["entry_date"].diff().dropna() <= pd.Timedelta(0)).any():
        raise InputError("entry dates must be strictly increasing")

    end_dates: list[pd.Timestamp] = []
    n = len(df)
    for i in range(n):
        if i < n - 1:
            end_dates.append(df.loc[i + 1, "entry_date"])
        else:
            ne = df.loc[i, "next_entry_date"] if "next_entry_date" in df.columns else pd.NaT
            if pd.isna(ne):
                raise InputError(
                    "the last schedule row needs next_entry_date as the terminal open date"
                )
            end_dates.append(pd.Timestamp(ne))
    df["end_date"] = end_dates
    if (df["end_date"] <= df["entry_date"]).any():
        raise InputError("each holding period must end after its entry date")
    if (df["end_date"].iloc[:-1].to_numpy() > df["entry_date"].iloc[1:].to_numpy()).any():
        # Non-contiguous schedules are allowed (e.g. quarterly selection), but an
        # explicit next_entry after the next selected entry would be inconsistent.
        raise InputError("schedule next_entry_date overlaps the next selected entry")
    return df


def _normalise_market(market: Any) -> tuple[pd.DataFrame, Any, pd.DataFrame | None, list[pd.Timestamp]]:
    if isinstance(market, pd.DataFrame):
        bars, rules, events, calendar = market, None, None, None
    elif isinstance(market, Mapping):
        bars = market.get("bars")
        rules = market.get("security_rules", market.get("rules"))
        events = market.get("events", market.get("corporate_actions"))
        calendar = market.get("calendar")
    else:
        bars = getattr(market, "bars", None)
        rules = getattr(market, "security_rules", getattr(market, "rules", None))
        events = getattr(market, "events", getattr(market, "corporate_actions", None))
        calendar = getattr(market, "calendar", None)
    if bars is None:
        raise InputError("market must contain bars (or a DataFrame of bars)")
    if not isinstance(bars, pd.DataFrame):
        bars = pd.DataFrame(bars)
    if bars.empty:
        raise InputError("bars is empty")
    required = {"date", "symbol", "open", "close"}
    missing = required - set(bars.columns)
    if missing:
        raise InputError(f"bars missing columns: {sorted(missing)}")
    bars = bars.copy()
    bars["date"] = _norm_dates(bars["date"], "date")
    if bars["date"].isna().any():
        raise InputError("bars has invalid dates")
    bars["symbol"] = bars["symbol"].astype(str)
    bars["open"] = pd.to_numeric(bars["open"], errors="coerce")
    bars["close"] = pd.to_numeric(bars["close"], errors="coerce")
    if "status" not in bars.columns:
        bars["status"] = "normal"
    if bars.duplicated(["date", "symbol"]).any():
        raise InputError("bars has duplicate (date, symbol) rows")
    bars = bars.sort_values(["date", "symbol"], kind="mergesort").reset_index(drop=True)

    cal_dates: list[pd.Timestamp] = []
    if calendar is not None:
        if isinstance(calendar, pd.DataFrame):
            if "date" not in calendar.columns:
                if calendar.shape[1] == 1:
                    cal = calendar.iloc[:, 0]
                else:
                    raise InputError("calendar frame needs a 'date' column")
            else:
                cal = calendar["date"]
        elif isinstance(calendar, pd.Series):
            cal = calendar
        else:
            cal = pd.Series(calendar)
        parsed = pd.to_datetime(cal, errors="coerce")
        if getattr(parsed.dt, "tz", None) is not None:
            parsed = parsed.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
        parsed = parsed.dropna().dt.normalize()
        cal_dates = sorted(set(pd.Timestamp(x) for x in parsed))
    return bars, rules, events, cal_dates


def _normalise_targets(targets: Any, schedule: pd.DataFrame) -> dict[pd.Timestamp, pd.DataFrame]:
    if targets is None:
        return {}
    if isinstance(targets, Mapping):
        frames: list[pd.DataFrame] = []
        for key, value in targets.items():
            if isinstance(value, pd.DataFrame):
                frame = value.copy()
            elif isinstance(value, Mapping):
                frame = pd.DataFrame(
                    [{"symbol": s, "target_weight": w} for s, w in value.items()]
                )
            else:
                frame = pd.DataFrame(value)
            if "signal_date" not in frame.columns:
                frame["signal_date"] = pd.Timestamp(key)
            frames.append(frame)
        if not frames:
            return {}
        df = pd.concat(frames, ignore_index=True)
    elif isinstance(targets, pd.DataFrame):
        df = targets.copy()
    else:
        try:
            df = pd.DataFrame(targets)
        except Exception as exc:  # pragma: no cover - defensive
            raise InputError(f"cannot interpret targets: {exc}") from exc
    if df.empty:
        return {}
    if "signal_date" not in df.columns:
        if len(schedule) == 1:
            df["signal_date"] = schedule.iloc[0]["signal_date"]
        else:
            raise InputError("targets need a signal_date column")
    if "symbol" not in df.columns or "target_weight" not in df.columns:
        raise InputError("targets need symbol and target_weight columns")
    df["signal_date"] = _norm_dates(df["signal_date"], "signal_date")
    if df["signal_date"].isna().any():
        raise InputError("targets contains invalid signal_date values")
    df["symbol"] = df["symbol"].astype(str)
    df["target_weight"] = pd.to_numeric(df["target_weight"], errors="coerce")
    if df["target_weight"].isna().any():
        raise InputError("targets contains missing/non-numeric target_weight values")
    if (df["target_weight"] < -1e-12).any():
        raise InputError("targets contains negative target_weight values")
    if (df["target_weight"] > 1.0 + 1e-9).any():
        raise InputError("a target_weight cannot exceed 1")
    if df.duplicated(["signal_date", "symbol"]).any():
        dups = df.loc[df.duplicated(["signal_date", "symbol"]), ["signal_date", "symbol"]]
        raise InputError(
            "duplicate (signal_date, symbol) target rows: "
            + str(dups.head(5).to_dict("records"))
        )
    # A signal frame with rows but missing/zero weights is an explicit target
    # (or explicit zero target) and must not be confused with "no target".
    sums = df.groupby("signal_date", sort=True)["target_weight"].sum()
    bad = sums[sums > 1.0 + 1e-6]
    if len(bad):
        raise InputError(
            "target weights exceed 1 for signal date(s): "
            + ", ".join(str(x.date()) for x in bad.index[:5])
        )
    out: dict[pd.Timestamp, pd.DataFrame] = {}
    for sig, grp in df.groupby("signal_date", sort=True):
        g = grp.reset_index(drop=True).copy()
        g.loc[g["target_weight"] < 0, "target_weight"] = 0.0
        out[pd.Timestamp(sig)] = g
    return out


def _empty(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in columns})


def _qty_out(value: float) -> float | int:
    if abs(float(value) - round(float(value))) < 1e-8:
        return int(round(float(value)))
    return float(value)


def _event_logrows(
    state: LedgerState,
    e: dict[str, Any],
    date: pd.Timestamp,
    before: dict[str, Any],
    strategy_id: str,
) -> list[dict[str, Any]]:
    """Describe the observed stage transition after one apply_event call."""
    eid = e["event_id"]
    after_ent = state.entitlements.get(eid)
    if after_ent is None:
        return []
    b = before.get("ent") or {}
    b_rec = bool(b.get("recorded"))
    b_app = bool(b.get("applied"))
    b_paid = bool(b.get("paid"))
    a_rec = bool(after_ent.get("recorded"))
    a_app = bool(after_ent.get("applied"))
    a_paid = bool(after_ent.get("paid"))
    cash_delta = float(state.cash - before["cash"])
    recv_delta = float(state.receivable - before["receivable"])
    qty_delta = float(state.positions.get(e["symbol"], 0.0) - before["qty"])
    symbol = e["symbol"]
    rows: list[dict[str, Any]] = []

    def add(
        ctype: str,
        *,
        amount: float = 0.0,
        shares_delta: float = 0.0,
        receivable_delta: float = 0.0,
        note: str = "",
    ) -> None:
        rows.append(
            {
                "strategy_id": strategy_id,
                "date": date,
                "cashflow_type": ctype,
                "event_id": eid,
                "symbol": symbol,
                "order_id": None,
                "trade_id": None,
                "amount": float(amount),
                "fee": 0.0,
                "commission": 0.0,
                "stamp_duty": 0.0,
                "transfer_fee": 0.0,
                "notional": 0.0,
                "shares_delta": float(shares_delta),
                "receivable_delta": float(receivable_delta),
                "cash_after": float(state.cash),
                "receivable_after": float(state.receivable),
                "note": note,
            }
        )

    if not b_rec and a_rec:
        add(
            "event_record",
            note=f"eligible_qty={float(after_ent.get('eligible_qty', 0.0)):g}",
        )
    if not b_app and a_app:
        if e["is_delist"]:
            if abs(qty_delta) > _EPS:
                add(
                    "delisting_removal",
                    shares_delta=qty_delta,
                    note=f"settlement_price={e.get('settlement_price')}",
                )
        elif e["is_share"] and abs(qty_delta) > _EPS:
            add(
                "share_adjustment",
                shares_delta=qty_delta,
                note=f"multiplier={e.get('share_multiplier')}",
            )
        if recv_delta > 1e-9:
            add(
                "delisting_receivable" if e["is_delist"] else "dividend_receivable",
                receivable_delta=recv_delta,
            )
    if not b_paid and a_paid and abs(cash_delta) > 1e-9:
        add(
            "delisting_settlement" if e["is_delist"] else "dividend_payment",
            amount=cash_delta,
            receivable_delta=recv_delta if recv_delta < -1e-9 else 0.0,
        )
    return rows


_RULE_LOOKUP_COLUMNS = (
    "buy_min",
    "buy_step",
    "sell_step",
    "limit_up",
    "limit_down",
    "has_limit",
    "can_buy_open",
    "can_sell_open",
)


def _make_rules_lookup(rules_all: Any):
    """Return ``lookup(day) -> {symbol: normalised rule}`` for as-of rules.

    Semantics match ``normalise_rules(rules_all, as_of=day)`` exactly: only
    rows dated on or before ``day`` apply, the latest dated row wins per symbol
    (same-day ties keep the later input row), and rows with an invalid date are
    ignored.  The frame is parsed and sorted once; each query then does one
    ``searchsorted`` per symbol and coerces only the selected rows, so the
    engine neither re-copies the whole rules table per day nor pre-converts
    every historical row.  Query results are memoised per day.  Unusual inputs
    (non-frames, frames without date/symbol columns, timezone-aware dates) fall
    back to the reference implementation.
    """
    if not isinstance(rules_all, pd.DataFrame):
        static = normalise_rules(rules_all)

        def lookup_static(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
            return static

        return lookup_static

    if "date" not in rules_all.columns:
        static = normalise_rules(rules_all)

        def lookup_static(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
            return static

        return lookup_static

    if "symbol" not in rules_all.columns:
        def lookup_slow(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
            return normalise_rules(rules_all, as_of=day)

        return lookup_slow

    try:
        parsed = pd.to_datetime(rules_all["date"], errors="coerce")
    except Exception:
        parsed = None
    if parsed is None or getattr(parsed.dt, "tz", None) is not None:
        def lookup_slow(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
            return normalise_rules(rules_all, as_of=day)

        return lookup_slow

    normalized_dates = parsed.dt.normalize()
    valid = normalized_dates.notna()
    keep_columns = ["symbol", "date"] + [
        c for c in dict.fromkeys(rules_all.columns) if c in _RULE_LOOKUP_COLUMNS
    ]
    frame = rules_all.loc[valid, keep_columns].copy()
    frame["date"] = normalized_dates.loc[valid]
    frame["symbol"] = frame["symbol"].map(str)
    # One stable sort reproduces normalise_rules' keep="last" tie handling.
    frame = frame.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)
    date_values = frame["date"].to_numpy(dtype="datetime64[ns]")
    rule_columns = [c for c in keep_columns if c in _RULE_LOOKUP_COLUMNS]
    column_values = [frame[c].to_numpy() for c in rule_columns]
    per_symbol: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for symbol, positions in frame.groupby("symbol", sort=True).indices.items():
        index = np.asarray(positions, dtype=np.int64)
        per_symbol[str(symbol)] = (date_values[index], index)

    def rule_at(row_position: int) -> dict[str, Any]:
        row = {
            name: values[row_position]
            for name, values in zip(rule_columns, column_values)
        }
        return _coerce_rule(row)

    snapshots: dict[pd.Timestamp, dict[str, dict[str, Any]]] = {}

    def lookup(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
        d = _to_timestamp(day)
        if d is None:
            return normalise_rules(rules_all, as_of=day)
        cached = snapshots.get(d)
        if cached is not None:
            return cached
        target = np.datetime64(d.to_datetime64())
        snapshot: dict[str, dict[str, Any]] = {}
        for symbol, (symbol_dates, positions) in per_symbol.items():
            index = int(np.searchsorted(symbol_dates, target, side="right")) - 1
            if index >= 0:
                snapshot[symbol] = rule_at(int(positions[index]))
        snapshots[d] = snapshot
        return snapshot

    return lookup


def run_strategy(
    schedule: Any,
    targets: Any,
    market: Any,
    config: Mapping[str, Any] | None,
    strategy_id: str = "strategy",
    initial_cash: float | None = None,
) -> dict[str, Any]:
    """Run one strategy through the daily raw-price account engine.

    Parameters
    ----------
    schedule:
        Evaluation signals with ``signal_date, entry_date, next_signal_date,
        next_entry_date`` (the last next_entry_date is the terminal open).
    targets:
        Long per-signal targets: ``signal_date, symbol, target_weight`` plus
        optional ``score, rank`` (used for buy priority).  A signal with no
        rows is a hold: existing positions are kept and no orders are made.
    market:
        Mapping with ``bars`` and optional ``security_rules``, ``events``,
        ``calendar``.  A bare bars DataFrame is accepted as a shortcut.
    config:
        Parsed config; uses ``initial_cash`` (unless overridden),
        ``cost_bps_each_side``, optionally a ``fees`` table (used when it is
        an explicitly enabled mapping, see :mod:`quantlab.backtest.fees`),
        and optionally ``max_weight`` (not used for sizing here; weights
        arrive pre-computed).  Without an enabled ``fees`` table the legacy
        fixed-bps cost path is unchanged.
    strategy_id:
        Label written to every output table and used as an id prefix.
    initial_cash:
        Optional override for ``config["initial_cash"]``.

    Returns
    -------
    dict with ``nav_daily, orders, trades, positions, cashflows,
    monthly_returns, terminal_open, open_equity_marks`` plus convenience
    ``rejects`` and ``info``.
    """
    cfg = dict(config or {})
    cash_arg = initial_cash if initial_cash is not None else cfg.get("initial_cash")
    try:
        ic = float(cash_arg)
    except (TypeError, ValueError) as exc:
        raise InputError("run_strategy needs initial_cash in config or as an argument") from exc
    if not np.isfinite(ic) or ic <= 0:
        raise InputError(f"initial_cash must be positive and finite, got {cash_arg!r}")
    try:
        bps = float(cfg.get("cost_bps_each_side", 0.0))
    except (TypeError, ValueError) as exc:
        raise InputError("cost_bps_each_side must be numeric") from exc
    if not np.isfinite(bps) or bps < 0:
        raise InputError("cost_bps_each_side must be finite and non-negative")
    strategy_id = "strategy" if strategy_id is None else str(strategy_id)
    fees_cfg = cfg.get("fees")
    fee_schedule: FeeSchedule | None = None
    if fee_schedule_enabled(fees_cfg):
        fee_schedule = load_fee_schedule(fees_cfg)
    fees_arg: Any = (
        {"fees": fee_schedule, "cost_bps_each_side": bps}
        if fee_schedule is not None
        else {"cost_bps_each_side": bps}
    )

    sched = _normalise_schedule(schedule)
    bars, rules_all, events_df, cal_dates = _normalise_market(market)
    target_map_by_signal = _normalise_targets(targets, sched)

    first_signal = pd.Timestamp(sched.iloc[0]["signal_date"])
    first_entry = pd.Timestamp(sched.iloc[0]["entry_date"])
    terminal = pd.Timestamp(sched.iloc[-1]["end_date"])
    signal_dates = [pd.Timestamp(x) for x in sched["signal_date"]]
    entry_dates = [pd.Timestamp(x) for x in sched["entry_date"]]
    signal_to_entry = dict(zip(signal_dates, entry_dates))
    entry_to_signal = dict(zip(entry_dates, signal_dates))
    entry_set = set(entry_dates)
    signal_set = set(signal_dates)
    if terminal <= first_entry:
        raise InputError("terminal next_entry_date must be after the first entry")
    if any(e >= terminal for e in entry_dates):
        raise InputError("every entry_date must be before the terminal open date")
    if first_entry <= first_signal:
        raise InputError("the first entry_date must be after the first signal_date")

    # ---------------------------------------------------------------- events
    events: list[dict[str, Any]] = []
    if events_df is not None:
        if not isinstance(events_df, pd.DataFrame):
            events_df = pd.DataFrame(events_df)
        if not events_df.empty:
            seen_eids: set[str] = set()
            for raw in events_df.to_dict("records"):
                ev = normalise_event(raw)
                if ev["event_id"] in seen_eids:
                    raise InputError(f"duplicate event_id in events: {ev['event_id']!r}")
                seen_eids.add(ev["event_id"])
                if (
                    ev["record_date"] is None
                    and ev["effective_date"] is None
                    and ev["pay_date"] is None
                ):
                    raise InputError(
                        f"event {ev['event_id']!r} has no record/effective/pay date"
                    )
                events.append(ev)

    def event_sort_key(ev: dict[str, Any]) -> tuple[Any, ...]:
        eff = ev["effective_date"] or ev["record_date"] or ev["pay_date"]
        if ev["is_delist"]:
            kind = 2
        elif ev["is_share"]:
            kind = 1
        elif ev["is_cash"]:
            kind = 0
        else:
            kind = 1
        rec = ev["record_date"] or pd.Timestamp.min
        return (eff, kind, rec, ev["event_id"])

    events.sort(key=event_sort_key)

    state = LedgerState(cash=ic)

    # Events whose record date (or undated effective date) is on/before the
    # first signal happened before we held any shares.  Mark them finished so
    # they can never grant rights to a later purchase.
    for ev in events:
        rec_date = ev["record_date"]
        if rec_date is not None and rec_date <= first_signal:
            state.processed_events.add(ev["event_id"])
        elif rec_date is None and ev["effective_date"] is not None and ev["effective_date"] <= first_signal:
            state.processed_events.add(ev["event_id"])

    # ------------------------------------------------------------- calendar
    date_set: set[pd.Timestamp] = set()
    for d in cal_dates:
        if first_signal <= d <= terminal:
            date_set.add(d)
    for d in bars["date"].unique():
        ts = pd.Timestamp(d)
        if first_signal <= ts <= terminal:
            date_set.add(ts)
    date_set.update(signal_dates)
    date_set.update(entry_dates)
    date_set.add(first_signal)
    date_set.add(terminal)
    loop_dates = sorted(date_set)

    bars_by_date = {pd.Timestamp(k): g for k, g in bars.groupby("date", sort=False)}
    # Precompute open/close mark maps once for every date: the per-day loop
    # below then only looks them up instead of re-scanning a DataFrame slice.
    if "status" in bars.columns:
        status_text = bars["status"].astype("string").str.strip().str.lower()
        _normal_mask = (
            status_text.isna() | status_text.isin(["", "normal", "trading", "正常"])
        ).fillna(False).to_numpy(dtype=bool)
    else:
        _normal_mask = np.ones(len(bars), dtype=bool)
    _bar_symbols = bars["symbol"].to_numpy()
    _bar_closes = bars["close"].to_numpy(dtype=float, copy=False)
    _bar_opens = bars["open"].to_numpy(dtype=float, copy=False)
    _close_ok = np.isfinite(_bar_closes)
    _open_ok = np.isfinite(_bar_opens)
    daily_maps_cache: dict[pd.Timestamp, tuple[dict[str, float], dict[str, float], dict[str, float]]] = {}
    for _day_value, _positions in bars.groupby("date", sort=False).indices.items():
        _close_raw: dict[str, float] = {}
        _close_mark: dict[str, float] = {}
        _open_mark: dict[str, float] = {}
        for _pos in _positions:
            _c_ok = bool(_close_ok[_pos])
            _o_ok = bool(_open_ok[_pos])
            _is_normal = bool(_normal_mask[_pos])
            if not (_c_ok or (_is_normal and _o_ok)):
                continue
            _name = str(_bar_symbols[_pos])
            if _c_ok:
                _close_raw[_name] = float(_bar_closes[_pos])
                if _is_normal:
                    _close_mark[_name] = float(_bar_closes[_pos])
            if _is_normal and _o_ok:
                _open_mark[_name] = float(_bar_opens[_pos])
        daily_maps_cache[pd.Timestamp(_day_value)] = (_close_raw, _close_mark, _open_mark)

    rules_lookup = _make_rules_lookup(rules_all)

    def rules_at(day: pd.Timestamp) -> dict[str, dict[str, Any]]:
        return rules_lookup(day)

    # ------------------------------------------------------------- outputs
    nav_rows: list[dict[str, Any]] = []
    position_rows: list[dict[str, Any]] = []
    open_rows: list[dict[str, Any]] = []
    cashflow_rows: list[dict[str, Any]] = []
    all_planned: list[pd.DataFrame] = []
    fills_all: list[pd.DataFrame] = []
    rejects_all: list[pd.DataFrame] = []
    pending: dict[pd.Timestamp, dict[str, Any]] = {}
    current_target: dict[str, float] = {}
    open_by_date: dict[pd.Timestamp, float] = {}
    terminal_row: dict[str, Any] | None = None
    last_nav: float | None = None
    peak = 1.0
    initial_build_done = False
    # Empty frames are read-only templates, reused instead of rebuilt daily.
    empty_trades = _empty(_TRADE_COLUMNS)
    empty_plan = _empty(_plan_columns())

    cashflow_rows.append(
        {
            "strategy_id": strategy_id,
            "date": first_signal,
            "cashflow_type": "initial_capital",
            "event_id": None,
            "symbol": None,
            "order_id": None,
            "trade_id": None,
            "amount": float(ic),
            "fee": 0.0,
            "commission": 0.0,
            "stamp_duty": 0.0,
            "transfer_fee": 0.0,
            "notional": 0.0,
            "shares_delta": 0.0,
            "receivable_delta": 0.0,
            "cash_after": float(ic),
            "receivable_after": 0.0,
            "note": "initial funding",
        }
    )

    def process_event(
        ev: dict[str, Any], day: pd.Timestamp, phase: str
    ) -> None:
        eid = ev["event_id"]
        if eid in state.processed_events:
            return
        before = {
            "cash": float(state.cash),
            "receivable": float(state.receivable),
            "qty": float(state.positions.get(ev["symbol"], 0.0)),
            "ent": copy.deepcopy(state.entitlements.get(eid)),
        }
        apply_event(state, ev, date=day, phase=phase)
        cashflow_rows.extend(_event_logrows(state, ev, day, before, strategy_id))

    for day in loop_dates:
        state.begin_day(day)
        g = bars_by_date.get(day)

        # 1. corporate actions: ex-date adjustments and payments before open
        for ev in events:
            if ev["event_id"] in state.processed_events:
                continue
            dates = [
                d
                for d in (ev["record_date"], ev["effective_date"], ev["pay_date"])
                if d is not None
            ]
            if dates and min(dates) > day:
                continue
            process_event(ev, day, "open")

        _maps = daily_maps_cache.get(day)
        if _maps is None:
            close_raw, close_mark, open_mark = {}, {}, {}
        else:
            close_raw, close_mark, open_mark = _maps
        is_entry = day in entry_set
        is_terminal = day == terminal

        opened: dict[str, Any] | None = None
        if day >= first_entry:
            opened = mark(state, open_mark, date=day, update_stale=False)
            open_by_date[day] = float(opened["equity"])
            sig_for_open = entry_to_signal.get(day)
            if is_terminal:
                sig_for_open = signal_dates[-1]
            open_rows.append(
                {
                    "strategy_id": strategy_id,
                    "date": day,
                    "phase": "open",
                    "is_entry": bool(is_entry),
                    "is_terminal": bool(is_terminal),
                    "signal_date": sig_for_open,
                    "cash": opened["cash"],
                    "receivable": opened["receivable"],
                    "stock_value": opened["stock_value"],
                    "equity": opened["equity"],
                    "nav": float(opened["equity"] / ic),
                    "max_stale_days": opened["max_stale_days"],
                    "n_positions": len(opened["positions"]),
                }
            )

        if is_terminal:
            if opened is None:  # pragma: no cover - first_entry < terminal guard
                raise InputError("terminal open could not be valued")
            terminal_row = {
                "strategy_id": strategy_id,
                "date": day,
                "phase": "terminal_open",
                "is_terminal": True,
                "signal_date": signal_dates[-1],
                "cash": opened["cash"],
                "receivable": opened["receivable"],
                "stock_value": opened["stock_value"],
                "equity": opened["equity"],
                "nav": float(opened["equity"] / ic),
                "fees": 0.0,
                "turnover": 0.0,
                "max_stale_days": opened["max_stale_days"],
                "n_positions": len(opened["positions"]),
            }
            break

        # 2-4. entry open: pre-trade equity is W_start, then execute orders.
        day_fills = empty_trades
        day_fees = 0.0
        day_turnover = 0.0
        pre_trade_equity = float("nan")
        day_is_initial = False
        if is_entry:
            if opened is None:  # pragma: no cover
                raise InputError(f"entry date {day.date()} has no pre-trade valuation")
            pre_trade_equity = float(opened["equity"])
            pend = pending.pop(day, None)
            if pend is not None:
                orders_plan: pd.DataFrame = pend["orders"]
                if not orders_plan.empty:
                    market_open: dict[str, dict[str, Any]] = {}
                    if g is not None:
                        rmap = rules_at(day)
                        for row in g.itertuples(index=False):
                            sym = str(row.symbol)
                            rr = rule_for(rmap, sym)
                            market_open[sym] = {
                                "open": _num_or_none(row.open),
                                "status": getattr(row, "status", "normal"),
                                "can_buy_open": rr.get("can_buy_open"),
                                "can_sell_open": rr.get("can_sell_open"),
                                "has_limit": rr.get("has_limit"),
                                "limit_up": rr.get("limit_up"),
                                "limit_down": rr.get("limit_down"),
                                "buy_min": rr.get("buy_min"),
                                "buy_step": rr.get("buy_step"),
                                "sell_step": rr.get("sell_step"),
                            }
                    fills_today, rejects_today, state = fill_orders(
                        orders_plan,
                        market_open,
                        state,
                        fees_arg,
                        trade_date=day,
                        strategy_id=strategy_id,
                    )
                    day_fills = fills_today
                    if not fills_today.empty:
                        fills_all.append(fills_today)
                    if not rejects_today.empty:
                        rejects_all.append(rejects_today)
                    buy_n = float(
                        fills_today.loc[fills_today["side"] == "buy", "notional"].sum()
                    ) if not fills_today.empty else 0.0
                    sell_n = float(
                        fills_today.loc[fills_today["side"] == "sell", "notional"].sum()
                    ) if not fills_today.empty else 0.0
                    day_fees = (
                        float(fills_today["fee"].sum()) if not fills_today.empty else 0.0
                    )
                    if pre_trade_equity > 0:
                        day_turnover = (buy_n + sell_n) / (2.0 * pre_trade_equity)
                    day_is_initial = bool(buy_n > 0 and not initial_build_done)
                    if day_is_initial:
                        initial_build_done = True
                    # Trade cashflows; reconstruct cash_after through the fill order.
                    # state.cash is post-trade; recover pre-trade cash from fill amounts.
                    total_cash_delta = sell_n - buy_n - day_fees
                    running_cash = float(state.cash) - total_cash_delta
                    for f in fills_today.itertuples(index=False):
                        notional = float(f.notional)
                        fee = float(f.fee)
                        if str(f.side) == "buy":
                            amount = -(notional + fee)
                            shares_delta = float(f.fill_qty)
                            ctype = "trade_buy"
                        else:
                            amount = notional - fee
                            shares_delta = -float(f.fill_qty)
                            ctype = "trade_sell"
                        running_cash += amount
                        cashflow_rows.append(
                            {
                                "strategy_id": strategy_id,
                                "date": day,
                                "cashflow_type": ctype,
                                "event_id": None,
                                "symbol": str(f.symbol),
                                "order_id": f.order_id,
                                "trade_id": f.trade_id,
                                "amount": amount,
                                "fee": fee,
                                "commission": float(f.commission),
                                "stamp_duty": float(f.stamp_duty),
                                "transfer_fee": float(f.transfer_fee),
                                "notional": notional,
                                "shares_delta": shares_delta,
                                "receivable_delta": 0.0,
                                "cash_after": running_cash,
                                "receivable_after": float(state.receivable),
                                "note": "",
                            }
                        )
                    if abs(running_cash - float(state.cash)) > 1e-5:
                        raise AssertionError(
                            f"trade cashflow reconstruction mismatch: {running_cash} vs {state.cash}"
                        )
                if pend.get("has_targets", False):
                    current_target = dict(pend["target_map"])

        # 5. close mark, NAV row, positions, record-date entitlement locking
        cm = mark(state, close_mark, date=day)
        equity = float(cm["equity"])
        nav = float(equity / ic)
        ret = 0.0 if last_nav is None else float(nav / last_nav - 1.0)
        peak = max(peak, nav, 1.0)
        drawdown = float(nav / peak - 1.0)
        fees_today = day_fees
        buy_today = (
            float(day_fills.loc[day_fills["side"] == "buy", "notional"].sum())
            if not day_fills.empty
            else 0.0
        )
        sell_today = (
            float(day_fills.loc[day_fills["side"] == "sell", "notional"].sum())
            if not day_fills.empty
            else 0.0
        )
        nav_rows.append(
            {
                "strategy_id": strategy_id,
                "date": day,
                "phase": "close",
                "cash": cm["cash"],
                "receivable": cm["receivable"],
                "stock_value": cm["stock_value"],
                "equity": equity,
                "nav": nav,
                "return": ret,
                "drawdown": drawdown,
                "fees": fees_today,
                "turnover": float(day_turnover),
                "pre_trade_equity": pre_trade_equity,
                "buy_notional": buy_today,
                "sell_notional": sell_today,
                "is_rebalance": bool(is_entry),
                "is_initial_build": bool(day_is_initial),
                "n_positions": int(len(cm["positions"])),
                "n_trades": int(len(day_fills)),
            }
        )
        last_nav = nav

        for sym, det in cm["positions"].items():
            mv = float(det["market_value"])
            position_rows.append(
                {
                    "strategy_id": strategy_id,
                    "date": day,
                    "symbol": sym,
                    "qty": _qty_out(det["qty"]),
                    "mark_price": float(det["mark_price"]),
                    "market_value": mv,
                    "target_weight": float(current_target.get(sym, 0.0)),
                    "actual_weight": float(mv / equity) if equity > 0 else float("nan"),
                    "stale_days": int(det["stale_days"]),
                }
            )

        # Record-date entitlements are locked using positions at today's close.
        for ev in events:
            if ev["event_id"] in state.processed_events:
                continue
            if ev["record_date"] is not None and ev["record_date"] == day:
                process_event(ev, day, "close")

        # 6. a signal at today's close plans orders for the next entry open.
        if day in signal_set and day in signal_to_entry:
            sig_targets = target_map_by_signal.get(day)
            if sig_targets is not None and not sig_targets.empty:
                # Weight frames can carry the portfolio fallback decision.  A
                # "retain"/"none" target means hold the existing book; treating
                # it as a real target list would force unwanted rebalancing.
                skip_signal = False
                if "used_mode" in sig_targets.columns:
                    modes = {
                        str(v).strip().lower()
                        for v in sig_targets["used_mode"].dropna().unique()
                    }
                    if modes and modes <= {"retain", "none"}:
                        skip_signal = True
                if not skip_signal:
                    entry_day = signal_to_entry[day]
                    close_prices = dict(state.last_prices)
                    close_prices.update(close_raw)
                    rmap = rules_at(day)
                    plan = plan_orders(
                        sig_targets,
                        dict(state.positions),
                        close_prices,
                        equity,
                        rmap,
                        signal_date=day,
                        execution_date=entry_day,
                    )
                    if not plan.empty:
                        order_ids: list[str] = []
                        for _ in range(len(plan)):
                            state.order_seq += 1
                            order_ids.append(
                                f"{strategy_id}-{day:%Y%m%d}-O{state.order_seq:06d}"
                            )
                        plan = plan.copy()
                        plan.insert(0, "order_id", order_ids)
                        plan.insert(1, "strategy_id", strategy_id)
                        plan.insert(2, "signal_date", day)
                        plan.insert(3, "execution_date", entry_day)
                        all_planned.append(plan)
                    pending[entry_day] = {
                        "orders": plan if not plan.empty else empty_plan,
                        "has_targets": True,
                        "target_map": {
                            str(r.symbol): float(r.target_weight)
                            for r in sig_targets.itertuples(index=False)
                        },
                        "signal_date": day,
                    }

        # 7. internal conservation check for this close row
        if cm["cash"] < -1e-6:
            raise AssertionError(f"negative cash on {day.date()}: {cm['cash']}")
        if abs(cm["cash"] + cm["receivable"] + cm["stock_value"] - cm["equity"]) > 1e-5 * max(
            1.0, abs(cm["equity"])
        ):
            raise AssertionError(f"accounting identity violated on {day.date()}")
        if any(float(q) < -1e-9 for q in state.positions.values()):
            raise AssertionError(f"short position on {day.date()}")

    if terminal_row is None:  # pragma: no cover
        raise InputError("engine did not reach the terminal open")
    if pending:
        raise InputError(
            "there are pending orders for entry dates after the terminal open: "
            + str(sorted(str(d.date()) for d in pending.keys()))
        )

    # --------------------------------------------------------------- frames
    nav_daily = pd.DataFrame(nav_rows, columns=_NAV_COLUMNS)
    positions = pd.DataFrame(position_rows, columns=_POSITION_COLUMNS)
    if not positions.empty:
        positions = positions.sort_values(["date", "symbol"], kind="mergesort").reset_index(drop=True)
    open_equity_marks = pd.DataFrame(open_rows, columns=_OPEN_COLUMNS)
    terminal_open = pd.DataFrame([terminal_row], columns=_TERMINAL_COLUMNS)

    # ------------------------------------------------------- monthly returns
    nav_by_date = {pd.Timestamp(r["date"]): r for r in nav_rows}
    monthly_rows: list[dict[str, Any]] = []
    for i, row in sched.iterrows():
        start_day = pd.Timestamp(row["entry_date"])
        end_day = pd.Timestamp(row["end_date"])
        if i == 0:
            w_start = float(ic)
        else:
            w_start = float(open_by_date.get(start_day, float("nan")))
        w_end = float(open_by_date.get(end_day, float("nan")))
        if not np.isfinite(w_start) or not np.isfinite(w_end) or w_start <= 0:
            raise InputError(
                f"missing open equity mark for monthly return {row['signal_date'].date()}"
            )
        period_rows = [
            r
            for r in nav_rows
            if start_day <= pd.Timestamp(r["date"]) < end_day
        ]
        fees_period = float(sum(float(r["fees"]) for r in period_rows))
        turnover_period = float(sum(float(r["turnover"]) for r in period_rows))
        n_trades_period = int(sum(int(r["n_trades"]) for r in period_rows))
        net = float(w_end / w_start - 1.0)
        gross = float((w_end + fees_period) / w_start - 1.0)
        monthly_rows.append(
            {
                "strategy_id": strategy_id,
                "signal_date": pd.Timestamp(row["signal_date"]),
                "start_date": start_day,
                "end_date": end_day,
                "return": net,
                "net_return": net,
                "gross_return": gross,
                "fees": fees_period,
                "turnover": turnover_period,
                "start_equity": w_start,
                "end_equity": w_end,
                "start_nav": float(w_start / ic),
                "end_nav": float(w_end / ic),
                "nav": float(w_end / ic),
                "n_trades": n_trades_period,
                "is_initial_build": bool(
                    any(bool(r["is_initial_build"]) for r in period_rows)
                ),
                "fee_drag": float(gross - net),
            }
        )
    monthly_returns = pd.DataFrame(monthly_rows, columns=_MONTHLY_COLUMNS)
    monthly_returns = monthly_returns.sort_values("signal_date", kind="mergesort").reset_index(drop=True)

    # -------------------------------------------------------------- orders
    if not all_planned:
        orders = _empty(_ORDER_OUTPUT_COLUMNS)
    else:
        planned = pd.concat(all_planned, ignore_index=True)
        if fills_all:
            fills_cat = pd.concat(fills_all, ignore_index=True).copy()
            agg = fills_cat.groupby("order_id", sort=False).agg(
                filled_qty=("fill_qty", "sum"),
                notional=("notional", "sum"),
                fee=("fee", "sum"),
                trade_ids=("trade_id", lambda s: ";".join(str(x) for x in s)),
            )
            agg = agg.reset_index()
            agg["avg_fill_price"] = agg["notional"] / agg["filled_qty"].replace(0, np.nan)
        else:
            agg = pd.DataFrame(
                columns=[
                    "order_id",
                    "filled_qty",
                    "notional",
                    "fee",
                    "trade_ids",
                    "avg_fill_price",
                ]
            )
        if rejects_all:
            rcat = pd.concat(rejects_all, ignore_index=True).copy()
            rej_agg = rcat.groupby("order_id", sort=False).agg(
                rejected_qty=("rejected_qty", "sum"),
                reason=("reason", lambda s: ";".join(dict.fromkeys(str(x) for x in s if str(x)))),
            )
            rej_agg = rej_agg.reset_index()
        else:
            rej_agg = pd.DataFrame(columns=["order_id", "rejected_qty", "reason"])
        merged = planned.merge(agg, on="order_id", how="left").merge(
            rej_agg, on="order_id", how="left"
        )
        merged["filled_qty"] = pd.to_numeric(merged["filled_qty"], errors="coerce").fillna(0.0)
        merged["notional"] = pd.to_numeric(merged["notional"], errors="coerce").fillna(0.0)
        merged["fee"] = pd.to_numeric(merged["fee"], errors="coerce").fillna(0.0)
        merged["trade_ids"] = merged["trade_ids"].fillna("")
        merged["rejected_qty"] = pd.to_numeric(
            merged["rejected_qty"], errors="coerce"
        ).fillna(merged["requested_qty"] - merged["filled_qty"])
        filled = merged["filled_qty"].astype(float)
        requested = merged["requested_qty"].astype(float)
        status = np.where(
            filled >= requested - 1e-9,
            "filled",
            np.where(filled > 1e-9, "partial", "rejected"),
        )
        merged["status"] = status
        reason = merged["reason"].fillna("").astype(str)
        missing_reason = (merged["status"] != "filled") & (reason.str.strip() == "")
        if missing_reason.any():
            reason = reason.mask(
                missing_reason,
                np.where(merged["status"] == "partial", "partial_fill", "not_executed"),
            )
            merged["reason"] = reason
        else:
            merged["reason"] = reason
        merged.loc[merged["status"] == "filled", "reason"] = ""
        orders = merged.loc[:, _ORDER_OUTPUT_COLUMNS].sort_values(
            ["execution_date", "order_id"], kind="mergesort"
        ).reset_index(drop=True)

    if fills_all:
        trades = pd.concat(fills_all, ignore_index=True)
        for col in _TRADE_COLUMNS:
            if col not in trades.columns:
                trades[col] = np.nan
        trades = trades.loc[:, _TRADE_COLUMNS].sort_values(
            ["date", "trade_id"], kind="mergesort"
        ).reset_index(drop=True)
    else:
        trades = _empty(_TRADE_COLUMNS)

    if rejects_all:
        rejects = pd.concat(rejects_all, ignore_index=True)
        for col in _REJECT_COLUMNS:
            if col not in rejects.columns:
                rejects[col] = np.nan
        rejects = rejects.loc[:, _REJECT_COLUMNS].sort_values(
            ["date", "order_id"], kind="mergesort"
        ).reset_index(drop=True)
    else:
        rejects = _empty(_REJECT_COLUMNS)

    cashflows = pd.DataFrame(cashflow_rows, columns=_CASHFLOW_COLUMNS)
    cashflows = cashflows.sort_values("date", kind="mergesort").reset_index(drop=True)

    # --------------------------------------------------------- final checks
    if nav_daily.empty:
        raise InputError("engine produced no nav_daily rows")
    if pd.Timestamp(nav_daily["date"].max()) >= terminal:
        raise AssertionError("nav_daily must end before terminal_open")
    cash_sum = float(cashflows["amount"].sum())
    if abs(cash_sum - float(state.cash)) > 1e-4 * max(1.0, abs(float(state.cash))):
        raise AssertionError(
            f"cashflow reconciliation failed: sum(amount)={cash_sum} vs cash={state.cash}"
        )
    terminal_nav_compounded = float(np.prod(1.0 + monthly_returns["return"].to_numpy(dtype=float)))
    terminal_nav = float(terminal_row["nav"])
    if abs(terminal_nav_compounded - terminal_nav) > 1e-8 * max(1.0, abs(terminal_nav)):
        raise AssertionError(
            "monthly returns do not compound to terminal NAV: "
            f"{terminal_nav_compounded} vs {terminal_nav}"
        )
    if not open_rows or not open_rows[-1]["is_terminal"]:
        raise AssertionError("open_equity_marks is missing the terminal row")
    if abs(float(open_rows[-1]["equity"]) - float(terminal_row["equity"])) > 1e-8:
        raise AssertionError("open_equity_marks terminal row differs from terminal_open")

    if not trades.empty:
        component_sum = (
            pd.to_numeric(trades["commission"], errors="coerce").fillna(0.0)
            + pd.to_numeric(trades["stamp_duty"], errors="coerce").fillna(0.0)
            + pd.to_numeric(trades["transfer_fee"], errors="coerce").fillna(0.0)
        )
        if float((component_sum - pd.to_numeric(trades["fee"], errors="coerce")).abs().max()) > 1e-6:
            raise AssertionError("trade fee components do not sum to total fee")

    def _trade_total(column: str) -> float:
        if trades.empty or column not in trades.columns:
            return 0.0
        return float(pd.to_numeric(trades[column], errors="coerce").fillna(0.0).sum())

    fee_totals = {
        "commission": _trade_total("commission"),
        "stamp_duty": _trade_total("stamp_duty"),
        "transfer_fee": _trade_total("transfer_fee"),
        "total": _trade_total("fee"),
    }

    info = {
        "strategy_id": strategy_id,
        "initial_cash": float(ic),
        "cost_bps_each_side": float(bps),
        "fee_model": "structured" if fee_schedule is not None else "fixed_bps",
        "fees_enabled": bool(fee_schedule is not None),
        "fee_schedule": fee_schedule.to_dict() if fee_schedule is not None else None,
        "fee_totals": fee_totals,
        "first_signal_date": first_signal,
        "first_entry_date": first_entry,
        "terminal_date": terminal,
        "n_days": int(len(nav_daily)),
        "n_signals": int(len(sched)),
        "n_months": int(len(monthly_returns)),
        "n_orders": int(len(orders)),
        "n_fills": int(len(trades)),
        "n_rejects": int(len(rejects)),
        "final_equity": float(terminal_row["equity"]),
        "final_nav": terminal_nav,
        "n_processed_events": int(len(state.processed_events)),
        "n_pending_entitlements": int(
            sum(1 for k in state.entitlements if k not in state.processed_events)
        ),
        "n_open_marks": int(len(open_equity_marks)),
    }

    return {
        "nav_daily": nav_daily,
        "orders": orders,
        "trades": trades,
        "positions": positions,
        "cashflows": cashflows,
        "monthly_returns": monthly_returns,
        "terminal_open": terminal_open,
        "open_equity_marks": open_equity_marks,
        "rejects": rejects,
        "info": info,
    }


def _plan_columns() -> list[str]:
    return [
        "symbol",
        "side",
        "requested_qty",
        "target_qty",
        "current_qty",
        "priority",
        "price_ref",
        "target_weight",
    ]
