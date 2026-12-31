"""Contract tests for the portfolio and backtest layer (Module D).

All fixtures are built in-memory; the tests are deterministic and do not
depend on generated demo data.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.backtest import metrics
from quantlab.backtest.broker import fill_orders
from quantlab.backtest.engine import run_strategy
from quantlab.backtest.ledger import LedgerState, apply_event, mark
from quantlab.errors import InputError
from quantlab.portfolio import weights as weights_mod
from quantlab.portfolio.orders import plan_orders
from quantlab.portfolio.weights import make_weights

DAY1 = pd.Timestamp("2024-01-02")
DAY2 = pd.Timestamp("2024-02-01")


def _open(prices, **flags):
    out = {}
    for symbol, price in prices.items():
        info = {"open": float(price), "status": "normal"}
        info.update(flags.get(symbol, {}))
        out[symbol] = info
    return out


def _taskbook_buy_orders():
    return pd.DataFrame(
        [
            {"symbol": "A", "side": "buy", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "buy", "requested_qty": 2400, "priority": 20.0},
        ]
    )


def _taskbook_round_trip(bps: float):
    state = LedgerState(cash=100_000.0)
    fills1, rejects1, state = fill_orders(
        _taskbook_buy_orders(),
        _open({"A": 10.0, "B": 20.0}),
        state,
        {"cost_bps_each_side": bps},
        trade_date=DAY1,
    )
    state.begin_day(DAY2)
    sells = pd.DataFrame(
        [
            {"symbol": "A", "side": "sell", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "sell", "requested_qty": 2400, "priority": 20.0},
        ]
    )
    fills2, rejects2, state = fill_orders(
        sells,
        _open({"A": 11.0, "B": 19.0}),
        state,
        {"cost_bps_each_side": bps},
        trade_date=DAY2,
    )
    return pd.concat([fills1, fills2], ignore_index=True), (rejects1, rejects2), state


# ---------------------------------------------------------------------------
# Deterministic taskbook 6.3 ledger
# ---------------------------------------------------------------------------


def test_taskbook_6_3_deterministic_ledger_and_liquidation():
    state = LedgerState(cash=100_000.0)
    orders = pd.DataFrame(
        [
            {"symbol": "A", "side": "buy", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "buy", "requested_qty": 2400, "priority": 20.0},
        ]
    )
    fills, rejects, state = fill_orders(
        orders,
        _open({"A": 10.0, "B": 20.0}),
        state,
        {"cost_bps_each_side": 5.0},
        trade_date=DAY1,
    )
    assert rejects.empty
    assert set(fills["symbol"]) == {"A", "B"}
    by_symbol = fills.set_index("symbol")
    assert by_symbol.loc["A", "fill_qty"] == 4900
    assert by_symbol.loc["B", "fill_qty"] == 2400
    assert by_symbol.loc["A", "fill_price"] == pytest.approx(10.0)
    assert by_symbol.loc["B", "fill_price"] == pytest.approx(20.0)
    assert by_symbol.loc["A", "fee"] == pytest.approx(24.50, abs=1e-9)
    assert by_symbol.loc["B", "fee"] == pytest.approx(24.00, abs=1e-9)
    assert state.cash == pytest.approx(2_951.50, abs=1e-9)
    assert state.positions == {"A": pytest.approx(4900), "B": pytest.approx(2400)}

    post_trade = mark(state, {"A": 10.0, "B": 20.0}, date=DAY1)
    assert post_trade["equity"] == pytest.approx(99_951.50, abs=1e-9)
    assert post_trade["cash"] + post_trade["receivable"] + post_trade["stock_value"] == pytest.approx(
        post_trade["equity"], abs=1e-6
    )

    pre_next = mark(state, {"A": 11.0, "B": 19.0}, date=DAY2)
    assert pre_next["stock_value"] == pytest.approx(53_900.0 + 45_600.0, abs=1e-9)
    assert pre_next["equity"] == pytest.approx(102_451.50, abs=1e-9)
    assert pre_next["equity"] / 100_000.0 - 1.0 == pytest.approx(0.024515, abs=1e-12)

    state.begin_day(DAY2)
    sells = pd.DataFrame(
        [
            {"symbol": "A", "side": "sell", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "sell", "requested_qty": 2400, "priority": 20.0},
        ]
    )
    fills2, rejects2, state = fill_orders(
        sells,
        _open({"A": 11.0, "B": 19.0}),
        state,
        {"cost_bps_each_side": 5.0},
        trade_date=DAY2,
    )
    assert rejects2.empty
    assert fills2["fee"].sum() == pytest.approx(49.75, abs=1e-9)
    assert state.cash == pytest.approx(102_401.75, abs=1e-9)
    assert state.positions == {}
    assert fills2["notional"].sum() == pytest.approx(99_500.0)


def test_taskbook_suspended_a_cannot_fund_c_purchase():
    state = LedgerState(cash=100_000.0)
    _, _, state = fill_orders(
        _taskbook_buy_orders(),
        _open({"A": 10.0, "B": 20.0}),
        state,
        {"cost_bps_each_side": 5.0},
        trade_date=DAY1,
    )
    nav = mark(state, {"A": 11.0, "B": 19.0}, date=DAY2)["equity"]
    assert nav == pytest.approx(102_451.50)

    targets = pd.DataFrame(
        [{"symbol": "C", "target_weight": 1.0, "score": 9.0, "rank": 1}]
    )
    plan = plan_orders(
        targets,
        state.positions,
        {"A": 11.0, "B": 19.0, "C": 10.0},
        nav,
        None,
    )
    assert plan.set_index("symbol").loc["A", "side"] == "sell"
    assert plan.set_index("symbol").loc["B", "side"] == "sell"
    c_plan = plan.set_index("symbol").loc["C"]
    assert c_plan["side"] == "buy"
    assert c_plan["target_qty"] == 10_200  # 102,451.50 * 1.0 / 10, floored to 100s
    assert c_plan["requested_qty"] == 10_200

    state.begin_day(DAY2)
    market_open = _open(
        {"A": 11.0, "B": 19.0, "C": 10.0},
        A={"status": "suspended"},
    )
    fills, rejects, state = fill_orders(
        plan, market_open, state, {"cost_bps_each_side": 5.0}, trade_date=DAY2
    )
    # A could not be sold, so only B's cash was available to buy C.
    assert set(fills["symbol"]) == {"B", "C"}
    assert "A" not in set(fills.loc[fills["side"] == "sell", "symbol"])
    assert state.positions["A"] == pytest.approx(4900)
    assert state.positions["C"] == pytest.approx(4800)
    assert state.cash == pytest.approx(504.70, abs=1e-9)
    c_fill = fills.loc[fills["symbol"] == "C"].iloc[0]
    assert c_fill["fill_qty"] == 4800
    assert c_fill["notional"] == pytest.approx(48_000.0)
    # 53,900 of A market value at the open was never available to the C buy.
    assert c_fill["notional"] < 4900 * 11.0
    assert c_fill["notional"] <= 2_951.50 + 45_600.0 * (1.0 - 0.0005)
    rej = rejects.set_index("symbol")
    assert "suspended" in rej.loc["A", "reason"]
    assert "insufficient_cash" in rej.loc["C", "reason"]
    assert rej.loc["C", "rejected_qty"] == pytest.approx(5400)
    assert state.cash >= 0


def test_fees_zero_vs_five_bps_difference_equals_notional_times_bps():
    fills0, rejects0, state0 = _taskbook_round_trip(0.0)
    fills5, rejects5, state5 = _taskbook_round_trip(5.0)
    assert all(r.empty for r in rejects0) and all(r.empty for r in rejects5)
    assert fills0["fee"].sum() == pytest.approx(0.0)
    assert fills5["fee"].sum() == pytest.approx(98.25, abs=1e-9)
    assert fills5["notional"].sum() == pytest.approx(fills0["notional"].sum())
    total_notional = float(fills0["notional"].sum())
    assert fills5["fee"].sum() - fills0["fee"].sum() == pytest.approx(
        total_notional * 0.0005, abs=1e-9
    )
    assert state0.cash == pytest.approx(102_500.0, abs=1e-9)
    assert state5.cash == pytest.approx(102_401.75, abs=1e-9)
    assert state0.cash - state5.cash == pytest.approx(total_notional * 0.0005, abs=1e-9)


# ---------------------------------------------------------------------------
# Order planning, board lots, cash and T+1
# ---------------------------------------------------------------------------


def test_plan_orders_uses_signal_close_and_lot_rounding():
    targets = pd.DataFrame(
        {
            "symbol": ["A", "B"],
            "target_weight": [1.0 / 3.0, 1.0 / 3.0],
            "score": [5.0, 4.0],
            "rank": [1, 2],
        }
    )
    positions = {"A": 300, "OLD": 250}
    close_prices = {"A": 7.0, "B": 13.0, "OLD": 9.0}
    orders = plan_orders(targets, positions, close_prices, 10_000.0, None)
    expected_columns = {
        "symbol",
        "side",
        "requested_qty",
        "target_qty",
        "current_qty",
        "priority",
        "price_ref",
    }
    assert expected_columns.issubset(orders.columns)
    assert orders["side"].tolist() == ["sell", "buy", "buy"]
    by = orders.set_index("symbol")

    # Old name outside the target list is merged in with target weight zero.
    assert by.loc["OLD", "target_qty"] == 0
    assert by.loc["OLD", "target_weight"] == pytest.approx(0.0)
    assert by.loc["OLD", "requested_qty"] == 250  # full odd-lot exit
    assert by.loc["OLD", "price_ref"] == pytest.approx(9.0)

    # floor(10,000/3 / 7) = 476.19 -> 400; floor(3,333.33 / 13) = 256.41 -> 200
    assert by.loc["A", "target_qty"] == 400
    assert by.loc["A", "requested_qty"] == 100
    assert by.loc["A", "price_ref"] == pytest.approx(7.0)
    assert by.loc["B", "target_qty"] == 200
    assert by.loc["B", "requested_qty"] == 200
    assert by.loc["B", "price_ref"] == pytest.approx(13.0)
    # Buys sorted by priority descending, symbol ascending.
    assert orders.loc[orders["side"] == "buy", "symbol"].tolist() == ["A", "B"]


def test_broker_insufficient_cash_shrinks_to_board_lot_and_no_overdraft():
    state = LedgerState(cash=5_000.0)
    orders = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 500}])
    fills, rejects, state = fill_orders(
        orders,
        _open({"A": 10.0}),
        state,
        {"cost_bps_each_side": 5.0},
        trade_date=DAY1,
    )
    assert len(fills) == 1
    assert fills.iloc[0]["fill_qty"] == 400  # 500 shares cost 5,002.50 > 5,000
    assert fills.iloc[0]["notional"] == pytest.approx(4_000.0)
    assert fills.iloc[0]["fee"] == pytest.approx(2.0)
    assert state.cash == pytest.approx(998.0, abs=1e-9)
    assert state.positions["A"] == pytest.approx(400)
    assert state.cash >= 0
    assert len(rejects) == 1
    assert rejects.iloc[0]["rejected_qty"] == pytest.approx(100)
    assert "insufficient_cash" in rejects.iloc[0]["reason"]
    marked = mark(state, {"A": 10.0})
    assert marked["equity"] == pytest.approx(4_998.0)
    assert marked["cash"] >= 0


def test_broker_rounds_noncompliant_buy_and_blocks_short_sell():
    state = LedgerState(cash=100_000.0)
    fills, rejects, state = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 150}]),
        _open({"A": 10.0}),
        state,
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert fills["fill_qty"].sum() == 100
    assert rejects["rejected_qty"].sum() == 50
    assert "not_board_lot" in rejects.iloc[0]["reason"]
    assert state.cash == pytest.approx(99_000.0)
    assert state.positions["A"] == pytest.approx(100)

    # Selling more than held never creates a short position.
    state2 = LedgerState(cash=0.0, positions={"A": 300})
    fills2, rejects2, state2 = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 500}]),
        _open({"A": 10.0}),
        state2,
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert fills2["fill_qty"].sum() == 300
    assert rejects2["rejected_qty"].sum() == 200
    assert "insufficient_position" in rejects2.iloc[0]["reason"]
    assert state2.positions == {}
    assert state2.cash == pytest.approx(3_000.0)

    # A buy below the minimum lot is rejected rather than rounded up.
    state3 = LedgerState(cash=100_000.0)
    fills3, rejects3, state3 = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 50}]),
        _open({"A": 10.0}),
        state3,
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert fills3.empty
    assert "below_buy_min" in rejects3.iloc[0]["reason"]
    assert state3.positions == {}


def test_broker_t_plus_one_locks_same_day_buys():
    state = LedgerState(cash=100_000.0)
    buys = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 100}])
    fills, _, state = fill_orders(
        buys, _open({"A": 10.0}), state, {"cost_bps_each_side": 0.0}, trade_date=DAY1
    )
    assert fills["fill_qty"].sum() == 100
    assert state.locked["A"] == pytest.approx(100)

    sells = pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 100}])
    fills2, rejects2, state = fill_orders(
        sells, _open({"A": 10.0}), state, {"cost_bps_each_side": 0.0}, trade_date=DAY1
    )
    assert fills2.empty
    assert "t1_locked" in rejects2.iloc[0]["reason"]
    assert state.positions["A"] == pytest.approx(100)
    assert state.cash == pytest.approx(99_000.0)

    # The next trading day releases the lock automatically.
    fills3, rejects3, state = fill_orders(
        sells, _open({"A": 10.0}), state, {"cost_bps_each_side": 0.0}, trade_date=DAY2
    )
    assert rejects3.empty
    assert fills3["fill_qty"].sum() == 100
    assert state.positions == {}
    assert state.cash == pytest.approx(100_000.0)


def test_broker_respects_open_tradability_flags():
    # Explicit flags.
    state = LedgerState(cash=100_000.0)
    _, rejects, state = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 100}]),
        _open({"A": 10.0}, A={"can_buy_open": False}),
        state,
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert "cannot_buy_open" in rejects.iloc[0]["reason"]
    assert state.positions == {}

    state2 = LedgerState(positions={"A": 100})
    _, rejects2, state2 = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 100}]),
        _open({"A": 10.0}, A={"can_sell_open": False}),
        state2,
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert "cannot_sell_open" in rejects2.iloc[0]["reason"]
    assert state2.positions["A"] == pytest.approx(100)

    # Suspended status is always blocked, even if an open price is present.
    _, rejects3, _ = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 100}]),
        _open({"A": 10.0}, A={"status": "suspended"}),
        LedgerState(cash=100_000.0),
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert "suspended" in rejects3.iloc[0]["reason"]

    # Without flags, an open at the limit is inferred to be untradable.
    _, rejects4, _ = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 100}]),
        _open({"A": 11.0}, A={"has_limit": True, "limit_up": 11.0, "limit_down": 9.0}),
        LedgerState(cash=100_000.0),
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert "limit_up" in rejects4.iloc[0]["reason"]

    _, rejects5, _ = fill_orders(
        pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 100}]),
        _open({"A": 9.0}, A={"has_limit": True, "limit_up": 11.0, "limit_down": 9.0}),
        LedgerState(positions={"A": 100}),
        {"cost_bps_each_side": 0.0},
        trade_date=DAY1,
    )
    assert "limit_down" in rejects5.iloc[0]["reason"]


# ---------------------------------------------------------------------------
# Corporate actions
# ---------------------------------------------------------------------------


def _dividend_event():
    return {
        "event_id": "DIV-1",
        "symbol": "A",
        "type": "dividend",
        "record_date": "2024-02-02",
        "effective_date": "2024-02-05",
        "pay_date": "2024-02-06",
        "cash_per_share": 0.2,
        "share_multiplier": np.nan,
        "settlement_price": np.nan,
    }


def _split_event():
    return {
        "event_id": "SPLIT-1",
        "symbol": "A",
        "type": "stock_bonus/split",
        "record_date": "2024-02-20",
        "effective_date": "2024-02-21",
        "pay_date": pd.NaT,
        "cash_per_share": 0.0,
        "share_multiplier": 2.0,
        "settlement_price": np.nan,
    }


def test_corporate_action_dividend_then_split_is_idempotent():
    state = LedgerState(cash=0.0, positions={"A": 100}, last_prices={"A": 10.0})
    mark(state, {"A": 10.0})  # establish a stale-day baseline and reliable price

    apply_event(state, _dividend_event())
    assert state.cash == pytest.approx(20.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.positions["A"] == pytest.approx(100)
    assert "DIV-1" in state.processed_events

    # Re-applying the same event id pays nothing more.
    apply_event(state, _dividend_event())
    assert state.cash == pytest.approx(20.0)
    assert state.receivable == pytest.approx(0.0)

    equity_before_split = mark(state, {"A": 10.0})["equity"]
    apply_event(state, _split_event())
    assert state.positions["A"] == pytest.approx(200)
    assert state.last_prices["A"] == pytest.approx(5.0)
    assert state.receivable == pytest.approx(0.0)
    # The split only changes the unit; using the split-adjusted last price,
    # total equity is unchanged.
    equity_after_split = mark(state, {})["equity"]
    assert equity_after_split == pytest.approx(equity_before_split)
    assert equity_after_split == pytest.approx(1_020.0)

    apply_event(state, _split_event())
    assert state.positions["A"] == pytest.approx(200)
    assert state.cash == pytest.approx(20.0)
    assert mark(state, {})["equity"] == pytest.approx(equity_after_split)
    assert state.processed_events == {"DIV-1", "SPLIT-1"}
    assert state.cash == pytest.approx(20.0)  # paid exactly once


def test_corporate_action_phased_record_ex_pay():
    state = LedgerState(cash=0.0, positions={"A": 100}, last_prices={"A": 10.0})
    div = _dividend_event()
    rec = pd.Timestamp("2024-02-02")
    ex = pd.Timestamp("2024-02-05")
    pay = pd.Timestamp("2024-02-06")

    swap = apply_event(state, div, date=rec, phase="close")
    assert swap is state
    assert state.cash == pytest.approx(0.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.entitlements["DIV-1"]["eligible_qty"] == pytest.approx(100)
    assert "DIV-1" not in state.processed_events
    apply_event(state, div, date=rec, phase="close")
    assert state.entitlements["DIV-1"]["eligible_qty"] == pytest.approx(100)

    apply_event(state, div, date=ex, phase="open")
    assert state.receivable == pytest.approx(20.0)
    assert state.cash == pytest.approx(0.0)
    assert "DIV-1" not in state.processed_events
    apply_event(state, div, date=ex, phase="open")
    assert state.receivable == pytest.approx(20.0)

    apply_event(state, div, date=pay, phase="open")
    assert state.cash == pytest.approx(20.0)
    assert state.receivable == pytest.approx(0.0)
    assert "DIV-1" in state.processed_events
    apply_event(state, div, date=pay, phase="open")
    assert state.cash == pytest.approx(20.0)


def test_corporate_action_delisting_settlement_pays_once():
    state = LedgerState(cash=0.0, positions={"A": 100}, last_prices={"A": 10.0})
    delist = {
        "event_id": "DEL-1",
        "symbol": "A",
        "type": "delisting",
        "record_date": "2024-02-02",
        "effective_date": "2024-02-05",
        "pay_date": "2024-02-06",
        "cash_per_share": 0.0,
        "share_multiplier": np.nan,
        "settlement_price": 8.0,
    }
    rec = pd.Timestamp("2024-02-02")
    ex = pd.Timestamp("2024-02-05")
    pay = pd.Timestamp("2024-02-06")
    apply_event(state, delist, date=rec, phase="close")
    assert state.positions["A"] == pytest.approx(100)
    apply_event(state, delist, date=ex, phase="open")
    assert state.positions == {}
    assert state.receivable == pytest.approx(800.0)
    assert state.cash == pytest.approx(0.0)
    assert "DEL-1" not in state.processed_events
    # Repeating the ex-date call does not remove or receive twice.
    apply_event(state, delist, date=ex, phase="open")
    assert state.receivable == pytest.approx(800.0)
    apply_event(state, delist, date=pay, phase="open")
    assert state.cash == pytest.approx(800.0)
    assert state.receivable == pytest.approx(0.0)
    assert "DEL-1" in state.processed_events
    apply_event(state, delist, date=pay, phase="open")
    assert state.cash == pytest.approx(800.0)


def test_mark_uses_last_reliable_price_and_counts_stale_days():
    state = LedgerState(positions={"A": 100}, last_prices={"A": 10.0})
    first = mark(state, {"A": 12.0})
    assert first["stock_value"] == pytest.approx(1_200.0)
    assert first["stale_days"]["A"] == 0

    missing = mark(state, {})
    assert missing["stock_value"] == pytest.approx(1_200.0)  # never marked to zero
    assert missing["equity"] == pytest.approx(1_200.0)
    assert missing["stale_days"]["A"] == 1
    assert missing["stale"] is True
    assert missing["max_stale_days"] == 1

    nan_price = mark(state, {"A": float("nan")})
    assert nan_price["stock_value"] == pytest.approx(1_200.0)
    assert nan_price["stale_days"]["A"] == 2

    never_priced = LedgerState(positions={"A": 100})
    with pytest.raises(InputError):
        mark(never_priced, {})


def test_engine_corporate_actions_timing_and_cashflow_event_ids():
    dates = pd.bdate_range("2024-01-31", "2024-03-01")
    split_date = pd.Timestamp("2024-02-21")
    bars = pd.DataFrame(
        [
            {
                "date": d,
                "symbol": "A",
                "open": 10.0 if d < split_date else 5.0,
                "close": 10.0 if d < split_date else 5.0,
                "status": "normal",
            }
            for d in dates
        ]
    )
    rules = pd.DataFrame(
        [
            {
                "date": d,
                "symbol": "A",
                "buy_min": 100,
                "buy_step": 100,
                "sell_step": 100,
                "has_limit": False,
                "can_buy_open": True,
                "can_sell_open": True,
                "limit_up": 1e9,
                "limit_down": 0.0,
            }
            for d in dates
        ]
    )
    schedule = pd.DataFrame(
        [
            {
                "signal_date": "2024-01-31",
                "entry_date": "2024-02-01",
                "next_signal_date": "2024-02-29",
                "next_entry_date": "2024-03-01",
            }
        ]
    )
    targets = pd.DataFrame(
        [{"signal_date": "2024-01-31", "symbol": "A", "target_weight": 1.0, "score": 1.0}]
    )
    events = pd.DataFrame([_dividend_event(), _split_event()])
    market = {
        "bars": bars,
        "security_rules": rules,
        "events": events,
        "calendar": pd.DataFrame({"date": dates}),
    }
    out = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 1_100.0, "cost_bps_each_side": 5.0},
        strategy_id="CA",
    )
    assert out["orders"].shape[0] == 1
    assert out["orders"].iloc[0]["filled_qty"] == 100
    assert out["trades"]["fill_qty"].sum() == 100

    nav = out["nav_daily"].set_index("date")
    assert nav.loc[pd.Timestamp("2024-02-01"), "equity"] == pytest.approx(1_099.50)
    assert nav.loc[pd.Timestamp("2024-02-02"), "cash"] == pytest.approx(99.50)
    assert nav.loc[pd.Timestamp("2024-02-05"), "receivable"] == pytest.approx(20.0)
    assert nav.loc[pd.Timestamp("2024-02-05"), "cash"] == pytest.approx(99.50)
    assert nav.loc[pd.Timestamp("2024-02-06"), "cash"] == pytest.approx(119.50)
    assert nav.loc[pd.Timestamp("2024-02-06"), "receivable"] == pytest.approx(0.0)
    # Split: 100 -> 200 shares at a half price; the event alone changes no equity.
    assert nav.loc[pd.Timestamp("2024-02-20"), "equity"] == pytest.approx(1_119.50)
    assert nav.loc[pd.Timestamp("2024-02-21"), "equity"] == pytest.approx(1_119.50)
    pos = out["positions"].set_index(["date", "symbol"])
    assert pos.loc[(pd.Timestamp("2024-02-20"), "A"), "qty"] == 100
    assert pos.loc[(pd.Timestamp("2024-02-21"), "A"), "qty"] == 200
    assert pos.loc[(pd.Timestamp("2024-02-21"), "A"), "mark_price"] == pytest.approx(5.0)

    cf = out["cashflows"]
    div_pay = cf.loc[cf["cashflow_type"] == "dividend_payment"]
    assert len(div_pay) == 1
    assert div_pay.iloc[0]["event_id"] == "DIV-1"
    assert div_pay.iloc[0]["amount"] == pytest.approx(20.0)
    share_adj = cf.loc[cf["cashflow_type"] == "share_adjustment"]
    assert len(share_adj) == 1
    assert share_adj.iloc[0]["event_id"] == "SPLIT-1"
    assert share_adj.iloc[0]["shares_delta"] == pytest.approx(100.0)
    assert (cf["cashflow_type"] == "event_record").sum() == 2
    # Cash-flow amounts reconcile to cash (holdings are not a cash flow).
    assert cf["amount"].sum() == pytest.approx(119.50)
    assert cf["amount"].sum() == pytest.approx(out["terminal_open"].iloc[0]["cash"])
    assert out["info"]["n_processed_events"] == 2

    monthly = out["monthly_returns"]
    assert len(monthly) == 1
    assert monthly.iloc[0]["return"] == pytest.approx(1_119.50 / 1_100.0 - 1.0)
    assert monthly.iloc[0]["gross_return"] == pytest.approx((1_119.50 + 0.50) / 1_100.0 - 1.0)
    assert monthly.iloc[0]["fees"] == pytest.approx(0.50)
    assert out["terminal_open"].iloc[0]["equity"] == pytest.approx(1_119.50)
    # The terminal date is not counted as an extra close-to-close day.
    assert pd.Timestamp(nav.index.max()) < pd.Timestamp("2024-03-01")


# ---------------------------------------------------------------------------
# Weights: equal, inverse-vol, min-variance, caps and fallbacks
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def weight_panel():
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2023-08-01", periods=150)
    symbols = [f"S{i:02d}" for i in range(30)]
    returns = pd.DataFrame(
        rng.normal(0.0003, 0.02, size=(len(dates), len(symbols))),
        index=dates,
        columns=symbols,
    )
    # A deliberately tiny-vol name makes the 5% cap bind for inverse-vol.
    returns["S00"] = rng.normal(0.0, 0.002, size=len(dates))
    signal = dates[-1] + pd.offsets.BDay(1)
    scores = pd.DataFrame(
        {
            "symbol": symbols,
            "score": np.arange(30, 0, -1, dtype=float),
            "rank": np.arange(1, 31),
            "signal_date": signal,
        }
    )
    return {"returns": returns, "scores": scores, "signal": signal, "symbols": symbols}


def test_weights_equal_merges_old_names_at_zero(weight_panel):
    df, info = make_weights(
        weight_panel["scores"],
        {"S00": 0.05, "OLD": 0.10},
        weight_panel["returns"],
        "equal",
        {"max_weight": 0.05},
    )
    assert info["feasible"] is True
    assert info["fallback"] is False
    assert info["used_mode"] == "equal"
    assert info["n_names"] == 30
    assert set(df["symbol"]) == set(weight_panel["symbols"]) | {"OLD"}
    assert df.loc[df["symbol"] == "OLD", "target_weight"].iloc[0] == 0.0
    assert df.loc[df["symbol"] == "OLD", "eligible"].iloc[0] == False  # noqa: E712
    selected = df.loc[df["eligible"]]
    assert selected["target_weight"].sum() == pytest.approx(1.0)
    assert selected["target_weight"].max() <= 0.05 + 1e-12
    assert np.allclose(selected["target_weight"], 1.0 / 30.0)
    assert df["feasible"].all()
    assert df["fallback_reason"].fillna("").eq("").all()


def test_weights_inverse_vol_caps_and_redistributes(weight_panel):
    df, info = make_weights(
        weight_panel["scores"],
        {"S00": 0.05},
        weight_panel["returns"],
        "inverse_vol",
        {"max_weight": 0.05},
    )
    assert info["feasible"] is True
    assert info["fallback"] is False
    assert info["used_mode"] == "inverse_vol"
    selected = df.loc[df["eligible"]]
    weights = selected.set_index("symbol")["target_weight"]
    assert weights.sum() == pytest.approx(1.0, abs=1e-10)
    assert weights.max() <= 0.05 + 1e-9
    # The low-vol name is at the cap and the remaining budget was redistributed.
    assert weights["S00"] == pytest.approx(0.05, abs=1e-9)
    assert (weights <= 0.05 + 1e-9).all()
    assert weights.drop("S00").sum() == pytest.approx(0.95, abs=1e-9)
    assert "volatility" in info and len(info["volatility"]) == 30


def test_weights_min_variance_constraints(weight_panel):
    df, info = make_weights(
        weight_panel["scores"],
        {"S00": 0.05},
        weight_panel["returns"],
        "min_variance",
        {"max_weight": 0.05},
    )
    assert info["feasible"] is True
    assert info["fallback"] is False
    assert info["used_mode"] == "min_variance"
    selected = df.loc[df["eligible"]]
    w = selected.set_index("symbol")["target_weight"]
    assert w.sum() == pytest.approx(1.0, abs=1e-7)
    assert (w >= -1e-12).all()
    assert (w <= 0.05 + 1e-8).all()
    assert info["solver_success"] is True
    assert info["window"] == 120
    assert len(w) == 30


def test_weights_19_names_retains_old_book_and_records_reason(weight_panel):
    scores = weight_panel["scores"].head(19)
    pre = {"S00": 0.04, "OLD": 0.05}
    for mode in ("equal", "inverse_vol", "min_variance"):
        df, info = make_weights(
            scores, pre, weight_panel["returns"], mode, {"max_weight": 0.05}
        )
        assert info["feasible"] is False
        assert info["fallback"] is True
        assert "insufficient_names_for_cap" in info["fallback_reason"]
        assert info["used_mode"] == "retain"
        assert info["trade"] is False
        assert info["no_trade"] is True
        by = df.set_index("symbol")["target_weight"]
        # Old book retained; new list gets no buy targets.
        assert by["S00"] == pytest.approx(0.04)
        assert by["OLD"] == pytest.approx(0.05)
        assert by.drop(["S00", "OLD"]).abs().sum() == pytest.approx(0.0)
        assert by.sum() == pytest.approx(0.09)
        assert by.max() <= 0.05 + 1e-9
        assert not df.loc[df["symbol"] == "OLD", "eligible"].iloc[0]

    # With no old book, the infeasible list must not be turned into a trade.
    df_emptyold, info_emptyold = make_weights(
        scores, {}, weight_panel["returns"], "equal", {"max_weight": 0.05}
    )
    assert info_emptyold["feasible"] is False
    assert info_emptyold["trade"] is False
    assert info_emptyold["no_trade"] is True
    assert df_emptyold["target_weight"].sum() == pytest.approx(0.0)


def test_weights_solver_failure_falls_back_to_equal(monkeypatch, weight_panel):
    def boom(*args, **kwargs):
        raise RuntimeError("forced solver failure")

    monkeypatch.setattr(weights_mod.optimize, "minimize", boom)
    df, info = make_weights(
        weight_panel["scores"],
        {"S00": 0.05},
        weight_panel["returns"],
        "min_variance",
        {"max_weight": 0.05},
    )
    assert info["feasible"] is False
    assert info["fallback"] is True
    assert "min_variance_solver_failed" in info["fallback_reason"]
    assert info["used_mode"] == "equal"
    assert info["trade"] is True
    w = df.loc[df["eligible"], "target_weight"]
    assert w.sum() == pytest.approx(1.0)
    assert np.allclose(w, 1.0 / 30.0)
    assert w.max() <= 0.05 + 1e-9


def test_weights_short_history_and_zero_vol_fall_back_to_equal(weight_panel):
    returns = weight_panel["returns"]
    scores = weight_panel["scores"]

    short60 = returns.iloc[-59:]
    df, info = make_weights(
        scores, {"S00": 0.05}, short60, "inverse_vol", {"max_weight": 0.05}
    )
    assert info["feasible"] is False
    assert info["fallback"] is True
    assert "insufficient_history" in info["fallback_reason"]
    assert info["used_mode"] == "equal"
    assert np.allclose(df.loc[df["eligible"], "target_weight"], 1.0 / 30.0)

    short120 = returns.iloc[-119:]
    _, info2 = make_weights(
        scores, {"S00": 0.05}, short120, "min_variance", {"max_weight": 0.05}
    )
    assert info2["feasible"] is False
    assert "insufficient_history" in info2["fallback_reason"]
    assert info2["used_mode"] == "equal"

    zero_vol = returns.copy()
    zero_vol["S01"] = 0.0
    df3, info3 = make_weights(
        scores, {"S00": 0.05}, zero_vol, "inverse_vol", {"max_weight": 0.05}
    )
    assert info3["feasible"] is False
    assert info3["fallback"] is True
    assert "zero_or_undefined_volatility" in info3["fallback_reason"]
    assert info3["used_mode"] == "equal"
    assert np.allclose(df3.loc[df3["eligible"], "target_weight"], 1.0 / 30.0)
    assert df3.loc[df3["eligible"], "target_weight"].max() <= 0.05 + 1e-9


def test_weights_no_lookahead_ignores_signal_day_and_future_returns(weight_panel):
    returns = weight_panel["returns"]
    scores = weight_panel["scores"]
    signal = weight_panel["signal"]
    symbols = weight_panel["symbols"]
    rng = np.random.default_rng(7)
    signal_row = pd.DataFrame(np.full((1, len(symbols)), 99.0), index=[signal], columns=symbols)
    future = pd.DataFrame(
        rng.normal(0.0, 0.1, size=(20, len(symbols))),
        index=pd.bdate_range(signal + pd.offsets.BDay(1), periods=20),
        columns=symbols,
    )
    polluted = pd.concat([returns, signal_row, future])
    for mode in ("inverse_vol", "min_variance"):
        clean_df, clean_info = make_weights(
            scores, {"S00": 0.05}, returns, mode, {"max_weight": 0.05}
        )
        dirty_df, dirty_info = make_weights(
            scores, {"S00": 0.05}, polluted, mode, {"max_weight": 0.05}
        )
        assert clean_info["feasible"] is True
        assert dirty_info["feasible"] is True
        assert clean_info["as_of"] == signal
        pd.testing.assert_frame_equal(clean_df, dirty_df)
        assert dirty_info["weight_sum"] == pytest.approx(clean_info["weight_sum"])


def test_weights_near_singular_covariance_never_violates_constraints(weight_panel):
    rng = np.random.default_rng(11)
    dates = weight_panel["returns"].index[:130]
    base = rng.normal(0.0, 0.02, size=(130, 15))
    xs = np.concatenate([base, base], axis=1)  # duplicated columns -> singular
    singular = pd.DataFrame(xs, index=dates, columns=weight_panel["symbols"])
    df, info = make_weights(
        weight_panel["scores"], {"S00": 0.05}, singular, "min_variance", {"max_weight": 0.05}
    )
    w = df.loc[df["eligible"], "target_weight"]
    assert w.sum() <= 1.0 + 1e-7
    assert (w >= -1e-12).all()
    assert (w <= 0.05 + 1e-9).all()
    if not info["feasible"]:
        assert info["fallback"] is True
        assert info["fallback_reason"]
        assert info["used_mode"] == "equal"
        assert w.sum() == pytest.approx(1.0)


def test_weights_empty_selection_does_not_trade(weight_panel):
    empty_scores = pd.DataFrame(columns=["symbol", "target_weight", "signal_date"])
    df, info = make_weights(
        empty_scores,
        {"S00": 0.05},
        weight_panel["returns"],
        "equal",
        {"max_weight": 0.05},
    )
    assert df.empty
    assert info["fallback_reason"] == "empty_scores"
    assert info["no_trade"] is True
    assert info["trade"] is False
    assert info["feasible"] is False
    assert {"symbol", "target_weight", "eligible", "feasible", "fallback_reason"}.issubset(
        df.columns
    )


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_metrics_max_drawdown_and_zero_vol_sharpe_na():
    nav = [1.0, 1.2, 0.9, 1.1]
    assert metrics.max_drawdown(nav) == pytest.approx(0.25)
    assert metrics.max_drawdown([1.2, 0.9]) == pytest.approx(0.25)

    zero_vol = [0.01] * 10
    assert math.isnan(metrics.sharpe_ratio(zero_vol))
    assert math.isnan(metrics.sharpe_ratio([0.0] * 10))
    assert metrics.annualized_volatility(zero_vol) == pytest.approx(0.0)
    assert math.isnan(metrics.sharpe_ratio([0.01]))  # too short


def test_metrics_volatility_sample_std_and_risk_free_conversion():
    returns = np.array([0.01, -0.02, 0.015, 0.0, 0.007])
    expected_vol = np.std(returns, ddof=1) * math.sqrt(252.0)
    assert metrics.annualized_volatility(returns, periods_per_year=252) == pytest.approx(
        expected_vol
    )
    assert expected_vol != pytest.approx(np.std(returns, ddof=0) * math.sqrt(252.0))

    annual_rf = 0.02
    daily_rf = (1.0 + annual_rf) ** (1.0 / 252.0) - 1.0
    excess = returns - daily_rf
    expected_sharpe = excess.mean() / excess.std(ddof=1) * math.sqrt(252.0)
    assert metrics.sharpe_ratio(
        returns, annual_rf=annual_rf, periods_per_year=252
    ) == pytest.approx(expected_sharpe)
    assert metrics.sharpe_ratio(returns, annual_rf=0.0) == pytest.approx(
        returns.mean() / returns.std(ddof=1) * math.sqrt(252.0)
    )


def test_metrics_annualized_return_and_information_ratio():
    # Exactly 365 calendar days: a 10% total return is exactly 10% annualized.
    nav = pd.Series([1.0, 1.1], index=pd.to_datetime(["2023-01-01", "2024-01-01"]))
    assert metrics.annualized_return(nav) == pytest.approx(0.10)
    assert metrics.annualized_return([1.0, 1.1], dates=["2023-01-01", "2024-01-01"]) == pytest.approx(
        0.10
    )
    # Without dates, annualization uses return intervals and periods_per_year.
    nav2 = pd.Series([1.0, 1.1, 1.21])
    expected = (1.21 / 1.0) ** (252.0 / 2.0) - 1.0
    assert metrics.annualized_return(nav2) == pytest.approx(expected)
    assert math.isnan(metrics.annualized_return([1.0]))

    s = pd.Series(
        [0.01, -0.01, 0.02, 0.0, 0.005],
        index=pd.bdate_range("2024-01-02", periods=5),
    )
    b = pd.Series(
        [0.005, -0.005, 0.01, 0.0, 0.001],
        index=s.index,
    )
    active = s - b
    expected_ir = active.mean() / active.std(ddof=1) * math.sqrt(252.0)
    assert metrics.information_ratio(s, b) == pytest.approx(expected_ir)
    # Misaligned benchmark dates -> fewer than two common days -> NA.
    b_bad = b.copy()
    b_bad.index = pd.bdate_range("2024-02-01", periods=5)
    assert math.isnan(metrics.information_ratio(s, b_bad))
    # A monthly benchmark is not silently compared with daily active returns.
    b_monthly = pd.Series(
        [0.01, 0.02, -0.01],
        index=pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-29"]),
    )
    s_long = pd.Series(
        np.linspace(-0.001, 0.001, 60),
        index=pd.bdate_range("2024-01-02", periods=60),
    )
    assert math.isnan(metrics.information_ratio(s_long, b_monthly))


def test_metrics_turnover_and_compute_summary():
    assert metrics.turnover_one_way(1_000.0, 500.0, 10_000.0) == pytest.approx(0.075)
    assert metrics.turnover_one_way(
        [1_000.0, 2_000.0], [500.0, 0.0], [10_000.0, 20_000.0]
    ) == pytest.approx(np.array([0.075, 0.05]))
    trades = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-02", "2024-01-03"]),
            "side": ["buy", "sell", "buy"],
            "notional": [1_000.0, 500.0, 200.0],
        }
    )
    eq = pd.Series(
        [10_000.0, 10_000.0],
        index=pd.to_datetime(["2024-01-02", "2024-01-03"]),
    )
    assert metrics.turnover_one_way(trades, eq) == pytest.approx(0.085)
    assert math.isnan(metrics.turnover_one_way(100.0, 0.0, 0.0))

    summary = metrics.compute_summary(np.array([1.0, 1.2, 0.9, 1.1]))
    assert summary["max_drawdown"] == pytest.approx(0.25)
    assert summary["total_return"] == pytest.approx(0.10)
    assert summary["n_obs"] == 4
    assert summary["annualized_return"] > 0  # interval-based when no dates
    # A single calendar month is not annualized.
    one_month = pd.Series(
        np.linspace(1.0, 1.05, 20),
        index=pd.bdate_range("2024-01-02", periods=20),
    )
    s1 = metrics.compute_summary(one_month)
    assert math.isnan(s1["annualized_return"])
    assert math.isnan(s1["sharpe_ratio"])
    assert s1["max_drawdown"] == pytest.approx(0.0)
    # Benchmark and info ratio use the same dates.
    dates = pd.bdate_range("2024-01-02", periods=40)
    nav = pd.Series(np.linspace(1.0, 1.08, 40), index=dates)
    bench = pd.Series(np.linspace(0.0005, 0.001, 39), index=dates[1:])
    s2 = metrics.compute_summary(nav, bench)
    assert np.isfinite(s2["information_ratio"])
    assert s2["benchmark_total_return"] == pytest.approx(np.prod(1 + bench) - 1)


# ---------------------------------------------------------------------------
# Full engine: continuous account, rejects, monthly W convention
# ---------------------------------------------------------------------------


def _continuous_engine_inputs():
    dates = pd.bdate_range("2024-01-31", "2024-05-02")
    anchors = {
        "A": [
            ("2024-01-31", 10.0),
            ("2024-02-01", 10.3),
            ("2024-02-29", 11.0),
            ("2024-03-01", 11.2),
            ("2024-03-29", 12.0),
            ("2024-04-01", 12.1),
            ("2024-04-30", 12.5),
            ("2024-05-02", 12.5),
        ],
        "B": [
            ("2024-01-31", 20.0),
            ("2024-02-01", 20.4),
            ("2024-02-29", 18.0),
            ("2024-03-01", 17.5),
            ("2024-03-29", 17.0),
            ("2024-04-01", 17.3),
            ("2024-04-30", 18.0),
            ("2024-05-02", 18.0),
        ],
        "C": [
            ("2024-01-31", 7.0),
            ("2024-02-01", 7.2),
            ("2024-02-29", 8.0),
            ("2024-03-01", 8.0),
            ("2024-03-29", 9.0),
            ("2024-04-01", 9.2),
            ("2024-04-30", 9.5),
            ("2024-05-02", 9.5),
        ],
    }
    rows = []
    for symbol, points in anchors.items():
        anchor_dates = pd.to_datetime([p[0] for p in points])
        anchor_values = np.array([p[1] for p in points], dtype=float)
        values = np.interp(dates.asi8, anchor_dates.asi8, anchor_values)
        for d, p in zip(dates, values):
            rows.append(
                {"date": d, "symbol": symbol, "open": float(p), "close": float(p), "status": "normal"}
            )
    bars = pd.DataFrame(rows)
    rule_rows = []
    for d in dates:
        for symbol in ("A", "B", "C"):
            can_buy = not (d == pd.Timestamp("2024-03-01") and symbol == "C")
            rule_rows.append(
                {
                    "date": d,
                    "symbol": symbol,
                    "buy_min": 100,
                    "buy_step": 100,
                    "sell_step": 100,
                    "has_limit": False,
                    "limit_up": 999.0,
                    "limit_down": 0.0,
                    "can_buy_open": can_buy,
                    "can_sell_open": True,
                }
            )
    rules = pd.DataFrame(rule_rows)
    schedule = pd.DataFrame(
        [
            {
                "signal_date": "2024-01-31",
                "entry_date": "2024-02-01",
                "next_signal_date": "2024-02-29",
                "next_entry_date": "2024-03-01",
            },
            {
                "signal_date": "2024-02-29",
                "entry_date": "2024-03-01",
                "next_signal_date": "2024-03-29",
                "next_entry_date": "2024-04-01",
            },
            {
                "signal_date": "2024-03-29",
                "entry_date": "2024-04-01",
                "next_signal_date": "2024-04-30",
                "next_entry_date": "2024-05-02",
            },
        ]
    )
    targets = pd.DataFrame(
        [
            {"signal_date": "2024-01-31", "symbol": "A", "target_weight": 0.35, "score": 3.0, "rank": 1},
            {"signal_date": "2024-01-31", "symbol": "B", "target_weight": 0.35, "score": 2.0, "rank": 2},
            {"signal_date": "2024-02-29", "symbol": "A", "target_weight": 0.25, "score": 3.0, "rank": 1},
            {"signal_date": "2024-02-29", "symbol": "B", "target_weight": 0.25, "score": 2.0, "rank": 2},
            {"signal_date": "2024-02-29", "symbol": "C", "target_weight": 0.20, "score": 1.0, "rank": 3},
            {"signal_date": "2024-03-29", "symbol": "A", "target_weight": 0.30, "score": 3.0, "rank": 1},
            {"signal_date": "2024-03-29", "symbol": "B", "target_weight": 0.30, "score": 2.0, "rank": 2},
            {"signal_date": "2024-03-29", "symbol": "C", "target_weight": 0.30, "score": 1.0, "rank": 3},
        ]
    )
    market = {
        "bars": bars,
        "security_rules": rules,
        "events": pd.DataFrame(
            columns=[
                "event_id",
                "symbol",
                "type",
                "record_date",
                "effective_date",
                "pay_date",
                "cash_per_share",
                "share_multiplier",
                "settlement_price",
            ]
        ),
        "calendar": pd.DataFrame({"date": dates}),
    }
    return dates, bars, schedule, targets, market


def test_engine_continuous_account_conservation_and_monthly_open_returns():
    dates, bars, schedule, targets, market = _continuous_engine_inputs()
    out = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 200_000.0, "cost_bps_each_side": 5.0},
        strategy_id="ENG",
    )
    for key in (
        "nav_daily",
        "orders",
        "trades",
        "positions",
        "cashflows",
        "monthly_returns",
        "terminal_open",
        "open_equity_marks",
    ):
        assert key in out

    terminal_date = pd.Timestamp("2024-05-02")
    entries = [pd.Timestamp(x) for x in schedule["entry_date"]]
    signals = [pd.Timestamp(x) for x in schedule["signal_date"]]
    nav = out["nav_daily"]
    assert nav["phase"].eq("close").all()
    assert nav["date"].is_monotonic_increasing
    assert nav.iloc[0]["date"] == pd.Timestamp("2024-01-31")
    assert nav.iloc[0]["cash"] == pytest.approx(200_000.0)
    assert nav.iloc[0]["equity"] == pytest.approx(200_000.0)
    assert nav.iloc[0]["nav"] == pytest.approx(1.0)
    assert nav.iloc[0]["return"] == pytest.approx(0.0)
    assert nav.iloc[0]["drawdown"] == pytest.approx(0.0)
    assert pd.Timestamp(nav["date"].max()) < terminal_date
    assert not (nav["date"] == terminal_date).any()

    # Accounting identity and no negative cash/short every day.
    assert np.allclose(
        nav["cash"] + nav["receivable"] + nav["stock_value"], nav["equity"], atol=1e-6
    )
    assert (nav["cash"] >= -1e-9).all()
    assert (nav["stock_value"] >= 0).all()
    assert np.allclose(nav["nav"], nav["equity"] / 200_000.0)
    assert np.allclose(
        nav["return"].iloc[1:], nav["nav"].pct_change().iloc[1:], atol=1e-12
    )
    running_peak = np.maximum.accumulate(np.maximum(nav["nav"].to_numpy(), 1.0))
    assert np.allclose(nav["drawdown"], nav["nav"].to_numpy() / running_peak - 1.0)
    assert metrics.max_drawdown(nav) == pytest.approx(-nav["drawdown"].min())

    # Buys/sells fill at the execution open, never at the signal close.
    for trade in out["trades"].itertuples(index=False):
        bar = bars.loc[
            (bars["date"] == pd.Timestamp(trade.date)) & (bars["symbol"] == trade.symbol)
        ].iloc[0]
        assert trade.fill_price == pytest.approx(float(bar["open"]))
        assert trade.notional == pytest.approx(trade.fill_qty * trade.fill_price)
        assert trade.fee == pytest.approx(trade.notional * 0.0005)
        assert trade.slippage == pytest.approx(0.0)
        assert trade.strategy_id == "ENG"

    # Orders at the signal close were sized from signal-close prices only.
    jan_orders = out["orders"].loc[out["orders"]["signal_date"] == signals[0]]
    jan_by = jan_orders.set_index("symbol")
    assert jan_by.loc["A", "price_ref"] == pytest.approx(10.0)
    assert jan_by.loc["B", "price_ref"] == pytest.approx(20.0)
    assert jan_by.loc["A", "target_qty"] == 7_000
    assert jan_by.loc["B", "target_qty"] == 3_500
    assert jan_by.loc["A", "current_qty"] == 0

    # The limit-up style block for C at 2024-03-01 is recorded as a reject.
    c_reject = out["orders"].loc[
        (out["orders"]["signal_date"] == pd.Timestamp("2024-02-29"))
        & (out["orders"]["symbol"] == "C")
    ].iloc[0]
    assert c_reject["status"] == "rejected"
    assert c_reject["filled_qty"] == 0
    assert "cannot_buy_open" in c_reject["reason"]
    assert c_reject["requested_qty"] == 4900
    rejects = out["rejects"]
    assert len(rejects) == 1
    assert rejects.iloc[0]["symbol"] == "C"
    assert "cannot_buy_open" in rejects.iloc[0]["reason"]
    assert out["info"]["n_orders"] == 8
    assert out["info"]["n_fills"] == 7
    assert out["info"]["n_rejects"] == 1
    assert set(out["orders"]["status"]) == {"filled", "rejected"}

    # Positions: C is absent after the rejected buy and present after 04-01.
    pos = out["positions"]
    assert (pos["qty"] > 0).all()
    assert (pos["stale_days"] == 0).all()
    mar1 = pos.loc[pos["date"] == pd.Timestamp("2024-03-01")].set_index("symbol")
    assert set(mar1.index) == {"A", "B"}
    assert mar1.loc["A", "qty"] == 4_400
    assert mar1.loc["B", "qty"] == 2_700
    assert mar1.loc["A", "target_weight"] == pytest.approx(0.25)
    assert mar1.loc["B", "target_weight"] == pytest.approx(0.25)
    apr1 = pos.loc[pos["date"] == pd.Timestamp("2024-04-01")].set_index("symbol")
    assert apr1.loc["A", "qty"] == 4_900
    assert apr1.loc["B", "qty"] == 3_400
    assert apr1.loc["C", "qty"] == 6_600
    assert np.allclose(
        pos["market_value"], pos["qty"] * pos["mark_price"], atol=1e-8
    )
    # actual_weight is market value / same-day close equity.
    nav_eq = nav.set_index("date")["equity"]
    assert np.allclose(
        pos["actual_weight"].to_numpy(),
        pos["market_value"].to_numpy() / nav_eq.reindex(pos["date"]).to_numpy(),
        atol=1e-12,
    )

    # Daily fees and turnover follow the fills and pre-trade equity.
    fee_by_date = out["trades"].groupby("date")["fee"].sum()
    for row in nav.itertuples(index=False):
        assert row.fees == pytest.approx(float(fee_by_date.get(pd.Timestamp(row.date), 0.0)))
        if pd.notna(row.pre_trade_equity):
            expected_turnover = (row.buy_notional + row.sell_notional) / (
                2.0 * row.pre_trade_equity
            )
            assert row.turnover == pytest.approx(expected_turnover)
        else:
            assert row.turnover == pytest.approx(0.0)
    # Initial build is listed separately and is the first rebalance.
    assert nav.loc[nav["is_initial_build"], "date"].tolist() == [entries[0]]
    assert out["trades"].groupby("date")["notional"].sum().loc[pd.Timestamp("2024-02-01")] == pytest.approx(
        143_500.0
    )

    # Open-equity marks contain the exact W boundaries (pre-trade, before fees).
    om = out["open_equity_marks"]
    assert {"date", "equity", "phase", "is_entry", "is_terminal"}.issubset(om.columns)
    assert om.loc[om["is_entry"], "date"].tolist() == entries
    assert om["is_terminal"].sum() == 1
    entry_om = om.loc[om["is_entry"]].set_index("date")["equity"]
    terminal_om = om.loc[om["is_terminal"], "equity"].iloc[0]
    assert entry_om.loc[entries[0]] == pytest.approx(200_000.0)

    monthly = out["monthly_returns"]
    assert len(monthly) == len(schedule) == 3
    assert monthly["signal_date"].tolist() == signals
    assert monthly["start_date"].tolist() == entries
    assert monthly["end_date"].tolist() == entries[1:] + [terminal_date]
    assert monthly.iloc[0]["start_equity"] == pytest.approx(200_000.0)
    assert np.allclose(
        monthly["start_equity"].to_numpy()[1:],
        monthly["end_equity"].to_numpy()[:-1],
    )
    assert np.allclose(
        monthly["return"], monthly["end_equity"] / monthly["start_equity"] - 1.0
    )
    assert np.allclose(monthly["net_return"], monthly["return"])
    assert np.allclose(monthly["nav"], monthly["end_nav"])
    assert np.allclose(monthly["end_nav"], monthly["end_equity"] / 200_000.0)
    # W_start / W_end exactly match the open-equity marks at entry/terminal.
    for i, row in monthly.iterrows():
        if i == 0:
            assert row["start_equity"] == pytest.approx(200_000.0)
        else:
            assert row["start_equity"] == pytest.approx(entry_om.loc[pd.Timestamp(row["start_date"])])
        end_eq = terminal_om if i == len(monthly) - 1 else entry_om.loc[pd.Timestamp(row["end_date"])]
        assert row["end_equity"] == pytest.approx(end_eq)
        assert row["start_nav"] == pytest.approx(row["start_equity"] / 200_000.0)
        assert row["gross_return"] >= row["return"] - 1e-15
    assert monthly["turnover"].iloc[0] == pytest.approx(0.35875)
    assert monthly["turnover"].iloc[1] == pytest.approx(0.109956, abs=1e-6)
    assert monthly["fees"].iloc[0] == pytest.approx(71.75)

    terminal = out["terminal_open"]
    assert len(terminal) == 1
    assert terminal.iloc[0]["phase"] == "terminal_open"
    assert pd.Timestamp(terminal.iloc[0]["date"]) == terminal_date
    assert terminal.iloc[0]["equity"] == pytest.approx(monthly.iloc[-1]["end_equity"])
    assert terminal.iloc[0]["nav"] == pytest.approx(monthly.iloc[-1]["nav"])
    assert om.loc[om["is_terminal"], "date"].iloc[0] == terminal_date
    assert om.loc[om["is_terminal"], "equity"].iloc[0] == pytest.approx(
        terminal.iloc[0]["equity"]
    )
    # Monthly returns compound exactly to terminal NAV; no extra terminal day.
    assert np.prod(1.0 + monthly["return"].to_numpy()) == pytest.approx(
        terminal.iloc[0]["nav"], rel=1e-12, abs=1e-12
    )
    assert out["info"]["final_equity"] == pytest.approx(terminal.iloc[0]["equity"])

    # Cash flows reconcile: initial capital + every cash movement == final cash.
    cf = out["cashflows"]
    assert cf.iloc[0]["cashflow_type"] == "initial_capital"
    assert cf.iloc[0]["amount"] == pytest.approx(200_000.0)
    assert cf["amount"].sum() == pytest.approx(terminal.iloc[0]["cash"], abs=1e-5)
    assert set(cf["cashflow_type"]) == {"initial_capital", "trade_buy", "trade_sell"}
    buys = cf.loc[cf["cashflow_type"] == "trade_buy"]
    sells = cf.loc[cf["cashflow_type"] == "trade_sell"]
    assert (buys["amount"] < 0).all()
    assert (sells["amount"] > 0).all()
    assert np.allclose(buys["amount"], -(buys["notional"] + buys["fee"]))
    assert np.allclose(sells["amount"], sells["notional"] - sells["fee"])


def test_engine_orders_ignore_entry_open_and_missing_targets_hold():
    dates = pd.bdate_range("2024-01-31", "2024-03-01")
    schedule = pd.DataFrame(
        [
            {
                "signal_date": "2024-01-31",
                "entry_date": "2024-02-01",
                "next_signal_date": "2024-02-29",
                "next_entry_date": "2024-03-01",
            }
        ]
    )
    targets = pd.DataFrame(
        [
            {"signal_date": "2024-01-31", "symbol": "A", "target_weight": 0.5, "score": 2.0},
            {"signal_date": "2024-01-31", "symbol": "B", "target_weight": 0.5, "score": 1.0},
        ]
    )

    def make_market(entry_a: float, entry_b: float):
        rows = []
        for d in dates:
            if d == dates[0]:
                pa, pb = 10.0, 20.0
            else:
                pa, pb = entry_a, entry_b
            rows.extend(
                [
                    {"date": d, "symbol": "A", "open": pa, "close": pa, "status": "normal"},
                    {"date": d, "symbol": "B", "open": pb, "close": pb, "status": "normal"},
                ]
            )
        bars = pd.DataFrame(rows)
        return {"bars": bars, "calendar": pd.DataFrame({"date": dates})}

    base = run_strategy(
        schedule,
        targets,
        make_market(12.0, 24.0),
        {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0},
        strategy_id="LOOK",
    )
    variant = run_strategy(
        schedule,
        targets,
        make_market(8.0, 16.0),
        {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0},
        strategy_id="LOOK",
    )
    cols = ["symbol", "side", "requested_qty", "target_qty", "current_qty", "priority", "price_ref"]
    pd.testing.assert_frame_equal(
        base["orders"][cols].reset_index(drop=True),
        variant["orders"][cols].reset_index(drop=True),
    )
    assert base["orders"]["price_ref"].tolist() == [10.0, 20.0]
    assert base["orders"]["target_qty"].tolist() == [5_000, 2_500]
    # Fills, however, happen at each run's execution open.
    assert set(base["trades"]["fill_price"].round(6)) == {12.0, 24.0}
    assert set(variant["trades"]["fill_price"].round(6)) == {8.0, 16.0}
    # Target sizing is unaffected by changing entry opens.
    assert base["orders"]["requested_qty"].tolist() == [5_000, 2_500]

    # Missing targets for the second signal = hold, no orders and no forced sale.
    two_rows = pd.DataFrame(
        [
            {
                "signal_date": "2024-01-31",
                "entry_date": "2024-02-01",
                "next_signal_date": "2024-02-29",
                "next_entry_date": "2024-03-01",
            },
            {
                "signal_date": "2024-02-29",
                "entry_date": "2024-03-01",
                "next_signal_date": "2024-03-29",
                "next_entry_date": "2024-04-01",
            },
        ]
    )
    dates2 = pd.bdate_range("2024-01-31", "2024-04-01")
    rows2 = []
    for d in dates2:
        for sym, price in (("A", 10.0), ("B", 20.0)):
            rows2.append(
                {"date": d, "symbol": sym, "open": price, "close": price, "status": "normal"}
            )
    bars2 = pd.DataFrame(rows2)
    market2 = {"bars": bars2, "calendar": pd.DataFrame({"date": dates2})}
    held = run_strategy(
        two_rows,
        targets,
        market2,
        {"initial_cash": 100_000.0, "cost_bps_each_side": 0.0},
        strategy_id="HOLD",
    )
    assert held["orders"]["signal_date"].nunique() == 1
    assert len(held["orders"]) == 2
    assert held["monthly_returns"].iloc[1]["n_trades"] == 0
    assert held["monthly_returns"].iloc[1]["turnover"] == pytest.approx(0.0)
    pos_feb = held["positions"].loc[held["positions"]["date"] == pd.Timestamp("2024-02-29")]
    pos_mar = held["positions"].loc[held["positions"]["date"] == pd.Timestamp("2024-03-01")]
    assert pos_feb.set_index("symbol")["qty"].sort_index().tolist() == pos_mar.set_index("symbol")["qty"].sort_index().tolist()

    # A fallback frame marked used_mode="retain" also means hold, not rebalance.
    retained_targets = pd.concat(
        [
            targets,
            pd.DataFrame(
                [
                    {
                        "signal_date": "2024-02-29",
                        "symbol": "A",
                        "target_weight": 0.20,
                        "score": 1.0,
                        "used_mode": "retain",
                    },
                    {
                        "signal_date": "2024-02-29",
                        "symbol": "B",
                        "target_weight": 0.20,
                        "score": 1.0,
                        "used_mode": "retain",
                    },
                ]
            ),
        ],
        ignore_index=True,
    )
    retained = run_strategy(
        two_rows,
        retained_targets,
        market2,
        {"initial_cash": 100_000.0, "cost_bps_each_side": 0.0},
        strategy_id="HOLD",
    )
    assert retained["orders"]["signal_date"].nunique() == 1
    assert len(retained["orders"]) == 2
    assert len(retained["trades"]) == 2
    assert retained["monthly_returns"].iloc[1]["n_trades"] == 0
