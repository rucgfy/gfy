"""Contract tests for structured transaction fees and account constraints.

All fixtures are in-memory synthetic engineering scenarios used to verify
accounting and fee mechanics; they are not evidence of real-market returns or
of any live broker's actual fee schedule.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.backtest import engine as engine_mod
from quantlab.backtest.broker import fill_orders
from quantlab.backtest.engine import _make_rules_lookup, run_strategy
from quantlab.backtest.fees import (
    DEFAULT_STAMP_DUTY_SCHEDULE,
    FeeSchedule,
    fee_for_fill,
    fee_schedule_enabled,
    load_fee_schedule,
)
from quantlab.backtest.ledger import LedgerState
from quantlab.errors import InputError
from quantlab.portfolio.orders import normalise_rules

DAY1 = pd.Timestamp("2024-01-02")
DAY2 = pd.Timestamp("2024-01-03")

# Default structured table: 2.5bp commission, CNY 5 minimum, 0.1bp transfer.
FEE_CFG = {
    "enabled": True,
    "commission_bps": 2.5,
    "min_commission": 5.0,
    "transfer_fee_bps": 0.1,
}
FEE_STRUCTURED = {"fees": FEE_CFG, "cost_bps_each_side": 5.0}


def _open(prices, **flags):
    out = {}
    for symbol, price in prices.items():
        info = {"open": float(price), "status": "normal"}
        info.update(flags.get(symbol, {}))
        out[symbol] = info
    return out


def _assert_components_sum(fills: pd.DataFrame) -> None:
    if fills.empty:
        return
    component_sum = (
        fills["commission"].astype(float)
        + fills["stamp_duty"].astype(float)
        + fills["transfer_fee"].astype(float)
    )
    assert np.allclose(component_sum, fills["fee"].astype(float), atol=1e-9)
    assert (fills["commission"] >= 0).all()
    assert (fills["stamp_duty"] >= 0).all()
    assert (fills["transfer_fee"] >= 0).all()


def _assert_engine_accounting(out: dict, initial_cash: float) -> None:
    nav = out["nav_daily"]
    trades = out["trades"]
    cashflows = out["cashflows"]
    monthly = out["monthly_returns"]
    terminal = out["terminal_open"].iloc[0]
    assert np.allclose(nav["cash"] + nav["receivable"] + nav["stock_value"], nav["equity"], atol=1e-6)
    assert (nav["cash"] >= -1e-9).all()
    assert np.allclose(nav["nav"], nav["equity"] / initial_cash)
    assert (trades["fee"] >= 0).all()
    _assert_components_sum(trades)
    assert out["info"]["fee_totals"]["total"] == pytest.approx(float(trades["fee"].sum()), abs=1e-9)
    for column in ("commission", "stamp_duty", "transfer_fee"):
        assert out["info"]["fee_totals"][column] == pytest.approx(
            float(trades[column].sum()), abs=1e-9
        )
    # Daily and monthly fees are the sum of actual fills; no phantom fees.
    assert float(nav["fees"].sum()) == pytest.approx(float(trades["fee"].sum()), abs=1e-9)
    assert float(monthly["fees"].sum()) == pytest.approx(float(trades["fee"].sum()), abs=1e-9)
    # Cash flows reconcile to terminal cash and never go negative.
    assert float(cashflows["amount"].sum()) == pytest.approx(float(terminal["cash"]), abs=1e-6)
    assert (cashflows["cash_after"] >= -1e-9).all()
    buys = cashflows.loc[cashflows["cashflow_type"] == "trade_buy"]
    sells = cashflows.loc[cashflows["cashflow_type"] == "trade_sell"]
    assert np.allclose(buys["amount"], -(buys["notional"] + buys["fee"]), atol=1e-9)
    assert np.allclose(sells["amount"], sells["notional"] - sells["fee"], atol=1e-9)
    # Monthly boundaries chain and compound exactly to terminal NAV.
    if len(monthly) > 1:
        assert np.allclose(
            monthly["start_equity"].to_numpy()[1:],
            monthly["end_equity"].to_numpy()[:-1],
        )
    assert np.allclose(monthly["return"], monthly["end_equity"] / monthly["start_equity"] - 1.0)
    assert np.allclose(monthly["fee_drag"], monthly["gross_return"] - monthly["return"])
    assert np.prod(1.0 + monthly["return"].to_numpy()) == pytest.approx(
        float(terminal["nav"]), rel=1e-12, abs=1e-12
    )
    assert out["info"]["final_equity"] == pytest.approx(float(terminal["equity"]))


# ---------------------------------------------------------------------------
# fees.py: schedule, hand calculations and validation
# ---------------------------------------------------------------------------


def test_fee_for_fill_hand_calculated_components():
    # 10,000 buy: commission max(2.50, 5) = 5.00, transfer 0.10, no stamp duty.
    assert fee_for_fill("buy", 10_000.0, "2024-01-02") == {
        "commission": 5.00,
        "stamp_duty": 0.00,
        "transfer_fee": 0.10,
        "total": 5.10,
    }
    # 10,000 sell after 2023-08-28: 5bp stamp duty = 5.00 plus the same fees.
    assert fee_for_fill("sell", 10_000.0, "2024-01-02") == {
        "commission": 5.00,
        "stamp_duty": 5.00,
        "transfer_fee": 0.10,
        "total": 10.10,
    }
    # 100,000 buy: commission 2.5bp = 25, transfer 0.1bp = 1 -> 26 (2.6bp).
    assert fee_for_fill("buy", 100_000.0, "2024-01-02") == {
        "commission": 25.00,
        "stamp_duty": 0.00,
        "transfer_fee": 1.00,
        "total": 26.00,
    }
    # 100,000 sell: + 5bp stamp = 50 -> 76 (7.6bp).
    assert fee_for_fill("sell", 100_000.0, "2024-01-02") == {
        "commission": 25.00,
        "stamp_duty": 50.00,
        "transfer_fee": 1.00,
        "total": 76.00,
    }
    # 33,333: commission 8.33325 -> 8.33; transfer 0.33333 -> 0.33.
    assert fee_for_fill("buy", 33_333.0, "2024-01-02") == {
        "commission": 8.33,
        "stamp_duty": 0.00,
        "transfer_fee": 0.33,
        "total": 8.66,
    }
    # Sell adds stamp 16.6665 -> 16.67.
    assert fee_for_fill("sell", 33_333.0, "2024-01-02") == {
        "commission": 8.33,
        "stamp_duty": 16.67,
        "transfer_fee": 0.33,
        "total": 25.33,
    }
    # Case-insensitive side and Timestamp dates are accepted.
    assert fee_for_fill(" SELL ", 10_000.0, pd.Timestamp("2024-01-02 15:00:00")) == fee_for_fill(
        "sell", 10_000.0, "2024-01-02"
    )
    # Module-level default matches a default FeeSchedule instance.
    assert fee_for_fill("sell", 33_333.0, "2024-01-02") == FeeSchedule().fee_for_fill(
        "sell", 33_333.0, "2024-01-02"
    )
    # Components always sum to the total across a grid of notionals/sides.
    for side in ("buy", "sell"):
        for notional in (0.0, 100.0, 3_333.0, 19_999.0, 20_000.0, 20_020.0, 100_000.0, 1_234_567.89):
            parts = fee_for_fill(side, notional, "2024-01-02")
            assert parts["total"] == pytest.approx(
                parts["commission"] + parts["stamp_duty"] + parts["transfer_fee"], abs=1e-9
            )
    # Zero notional is a no-op, but the date is still validated.
    assert fee_for_fill("buy", 0.0, "2024-01-02") == {
        "commission": 0.0,
        "stamp_duty": 0.0,
        "transfer_fee": 0.0,
        "total": 0.0,
    }
    # Transfer fee is charged on both sides at 0.1bp of notional.
    assert fee_for_fill("buy", 1_000_000.0, "2024-01-02")["transfer_fee"] == 10.00
    assert fee_for_fill("sell", 1_000_000.0, "2024-01-02")["transfer_fee"] == 10.00


def test_minimum_commission_threshold_and_cent_rounding():
    # 3,333 * 2.5bp = 0.83325 < 5 -> the CNY 5 minimum binds (~15bp effective).
    small = fee_for_fill("buy", 3_333.0, "2024-01-02")
    assert small["commission"] == 5.00
    assert small["transfer_fee"] == 0.03
    assert small["total"] == 5.03
    assert small["commission"] / 3_333.0 * 10_000.0 == pytest.approx(15.00, abs=0.01)

    # 33,333 * 2.5bp = 8.33325 -> commission proportional, rounded to 8.33.
    large = fee_for_fill("buy", 33_333.0, "2024-01-02")
    assert large["commission"] == 8.33
    assert large["commission"] / 33_333.0 * 10_000.0 == pytest.approx(2.50, abs=0.005)
    assert large["commission"] < small["commission"] + 4.0

    # The minimum is applied before cent rounding: 19,999 -> 4.99975 -> 5.00.
    assert fee_for_fill("buy", 19_999.0, "2024-01-02")["commission"] == 5.00
    assert fee_for_fill("buy", 20_000.0, "2024-01-02")["commission"] == 5.00
    # 20,020 * 2.5bp = 5.005 -> half-up cent rounding gives 5.01.
    assert fee_for_fill("buy", 20_020.0, "2024-01-02")["commission"] == 5.01
    assert fee_for_fill("buy", 30_000.0, "2024-01-02")["commission"] == 7.50
    # The minimum also applies on sells, alongside stamp duty on top.
    small_sell = fee_for_fill("sell", 3_333.0, "2024-01-02")
    assert small_sell["commission"] == 5.00
    assert small_sell["stamp_duty"] == 1.67
    assert small_sell["transfer_fee"] == 0.03
    assert small_sell["total"] == 6.70


def test_stamp_duty_schedule_and_override():
    # Switch on 2023-08-28: 10bp before (effective 2008-09-19), 5bp from then.
    before = fee_for_fill("sell", 100_000.0, "2023-08-25")
    after = fee_for_fill("sell", 100_000.0, "2023-08-28")
    assert before["stamp_duty"] == 100.00
    assert after["stamp_duty"] == 50.00
    assert before["total"] - after["total"] == 50.00
    assert fee_for_fill("sell", 100_000.0, "2023-08-27")["stamp_duty"] == 100.00
    assert fee_for_fill("sell", 100_000.0, "2008-09-19")["stamp_duty"] == 100.00
    # Buy side never pays stamp duty, on either side of the switch.
    assert fee_for_fill("buy", 100_000.0, "2023-08-25")["stamp_duty"] == 0.0
    assert fee_for_fill("buy", 100_000.0, "2023-08-28")["stamp_duty"] == 0.0
    # A sell before the earliest effective date has no defined rate.
    with pytest.raises(InputError, match="no stamp duty rate covers"):
        fee_for_fill("sell", 100_000.0, "2008-09-18")
    # Buy-side stamps are zero even before the schedule starts: the tax does
    # not apply, and the trade date itself is still validated.
    early_buy = fee_for_fill("buy", 100_000.0, "2008-09-18")
    assert early_buy["stamp_duty"] == 0.0
    assert early_buy["commission"] == 25.00
    assert early_buy["transfer_fee"] == 1.00
    # A full override replaces the defaults (it does not merge with them).
    override = [
        {"effective_from": "2024-01-01", "bps": 0.0},
        {"effective_from": "2024-07-01", "bps": 8.0},
    ]
    schedule = FeeSchedule(stamp_duty_schedule=override)
    assert schedule.fee_for_fill("sell", 100_000.0, "2024-01-02")["stamp_duty"] == 0.0
    assert schedule.fee_for_fill("sell", 100_000.0, "2024-06-28")["stamp_duty"] == 0.0
    assert schedule.fee_for_fill("sell", 100_000.0, "2024-07-01")["stamp_duty"] == 80.00
    with pytest.raises(InputError, match="no stamp duty rate covers"):
        schedule.fee_for_fill("sell", 100_000.0, "2023-12-29")
    # The same override can be supplied through config/mapping form.
    configured = load_fee_schedule({"enabled": True, "stamp_duty_schedule": override})
    assert configured.stamp_duty_schedule == schedule.stamp_duty_schedule
    assert fee_for_fill("sell", 100_000.0, "2024-07-01", {"enabled": True, "stamp_duty_schedule": override})[
        "stamp_duty"
    ] == 80.00
    # An empty schedule means no stamp duty at any date.
    exempt = FeeSchedule(stamp_duty_schedule=[])
    assert exempt.fee_for_fill("sell", 100_000.0, "1990-01-01")["stamp_duty"] == 0.0


def test_invalid_fee_dates_sides_notional_and_config_raise_input_error():
    for bad_date in (None, "", "not-a-date", "2023-02-30", 20240102, 0.0, float("nan"), pd.NaT):
        with pytest.raises(InputError):
            fee_for_fill("buy", 10_000.0, bad_date)
        with pytest.raises(InputError):
            fee_for_fill("sell", 10_000.0, bad_date)
    with pytest.raises(InputError, match="side"):
        fee_for_fill("hold", 10_000.0, "2024-01-02")
    with pytest.raises(InputError, match="side"):
        fee_for_fill(None, 10_000.0, "2024-01-02")
    with pytest.raises(InputError, match="notional"):
        fee_for_fill("buy", -1.0, "2024-01-02")
    with pytest.raises(InputError, match="notional"):
        fee_for_fill("buy", float("nan"), "2024-01-02")
    with pytest.raises(InputError, match="notional"):
        fee_for_fill("buy", True, "2024-01-02")
    with pytest.raises(InputError, match="schedule"):
        fee_for_fill("buy", 10_000.0, "2024-01-02", schedule=5.0)

    bad_configs = [
        None,
        5.0,
        {"enabled": True, "commission_bps": -1},
        {"enabled": True, "commission_bps": float("inf")},
        {"enabled": True, "commission_bps": "abc"},
        {"enabled": True, "min_commission": -0.01},
        {"enabled": True, "transfer_fee_bps": float("nan")},
        {"enabled": "maybe"},
        {"enabled": True, "commission_bps": True},
        {"enabled": True, "stamp_duty_schedule": "not-a-list"},
        {"enabled": True, "stamp_duty_schedule": [{"effective_from": "2024-01-01"}]},
        {"enabled": True, "stamp_duty_schedule": [{"bps": 5.0}]},
        {"enabled": True, "stamp_duty_schedule": [{"effective_from": "bad", "bps": 5.0}]},
        {"enabled": True, "stamp_duty_schedule": [{"effective_from": "2024-01-01", "bps": -1}]},
        {
            "enabled": True,
            "stamp_duty_schedule": [
                {"effective_from": "2024-01-01", "bps": 5.0},
                {"effective_from": "2024-01-01", "bps": 6.0},
            ],
        },
    ]
    for bad in bad_configs:
        with pytest.raises(InputError):
            load_fee_schedule(bad)
    for bad in (
        {"enabled": True, "commission_bps": -1},
        {"enabled": True, "stamp_duty_schedule": "bad"},
        {"enabled": True, "min_commission": -1},
    ):
        with pytest.raises(InputError):
            FeeSchedule(**{k: v for k, v in bad.items() if k != "enabled"})


def test_fee_schedule_enabled_and_defaults():
    assert fee_schedule_enabled(None) is False
    assert fee_schedule_enabled({"cost_bps_each_side": 5.0}) is False
    assert fee_schedule_enabled({**FEE_CFG, "enabled": False}) is False
    assert fee_schedule_enabled(FEE_CFG) is True
    assert fee_schedule_enabled({"fees": FEE_CFG}) is True
    assert fee_schedule_enabled({"fees": {"enabled": False}}) is False
    assert fee_schedule_enabled(FeeSchedule()) is True
    assert fee_schedule_enabled(FeeSchedule(enabled=False)) is False
    with pytest.raises(InputError):
        fee_schedule_enabled({"enabled": "maybe"})
    # Missing rate keys fall back to the documented defaults.
    defaults = load_fee_schedule({"enabled": True})
    assert defaults.commission_bps == 2.5
    assert defaults.min_commission == 5.0
    assert defaults.transfer_fee_bps == 0.1
    assert [(d.strftime("%Y-%m-%d"), b) for d, b in defaults.stamp_duty_schedule] == [
        ("2008-09-19", 10.0),
        ("2023-08-28", 5.0),
    ]
    assert [dict(x) for x in DEFAULT_STAMP_DUTY_SCHEDULE] == [
        {"effective_from": "2008-09-19", "bps": 10.0},
        {"effective_from": "2023-08-28", "bps": 5.0},
    ]
    snapshot = defaults.to_dict()
    assert snapshot["commission_bps"] == 2.5
    assert snapshot["min_commission"] == 5.0
    assert snapshot["transfer_fee_bps"] == 0.1
    assert snapshot["stamp_duty_schedule"][-1] == {"effective_from": "2023-08-28", "bps": 5.0}
    assert snapshot["rounding"] == "cent_half_up"
    # Loading from a full config containing a nested fees table matches direct.
    nested = load_fee_schedule({"initial_cash": 100000.0, "fees": FEE_CFG})
    assert nested == load_fee_schedule(FEE_CFG)
    assert load_fee_schedule(FeeSchedule()) == FeeSchedule()


# ---------------------------------------------------------------------------
# broker.fill_orders: legacy regression, structured fees and affordability
# ---------------------------------------------------------------------------


def test_fixed_bps_legacy_exact_behaviour_and_components():
    orders = pd.DataFrame(
        [
            {"symbol": "A", "side": "buy", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "buy", "requested_qty": 2400, "priority": 20.0},
        ]
    )
    results = []
    for fees in (
        5.0,
        {"cost_bps_each_side": 5.0},
        {"fees": {**FEE_CFG, "enabled": False}, "cost_bps_each_side": 5.0},
    ):
        state = LedgerState(cash=100_000.0)
        fills, rejects, state = fill_orders(
            orders, _open({"A": 10.0, "B": 20.0}), state, fees, trade_date=DAY1
        )
        assert rejects.empty
        by_symbol = fills.set_index("symbol")
        assert by_symbol.loc["A", "fee"] == pytest.approx(24.50, abs=1e-12)
        assert by_symbol.loc["B", "fee"] == pytest.approx(24.00, abs=1e-12)
        assert by_symbol.loc["A", "commission"] == pytest.approx(24.50, abs=1e-12)
        assert by_symbol.loc["B", "commission"] == pytest.approx(24.00, abs=1e-12)
        assert (fills["stamp_duty"] == 0.0).all() and (fills["transfer_fee"] == 0.0).all()
        _assert_components_sum(fills)
        assert state.cash == pytest.approx(2_951.50, abs=1e-9)
        results.append((fills, state.cash))
    for fills, cash in results[1:]:
        pd.testing.assert_frame_equal(fills, results[0][0])
        assert cash == pytest.approx(results[0][1])

    # Round trip at the taskbook prices: 5bp on 99,500 sell notional = 49.75.
    state = LedgerState(cash=100_000.0)
    _, _, state = fill_orders(
        orders, _open({"A": 10.0, "B": 20.0}), state, {"cost_bps_each_side": 5.0}, trade_date=DAY1
    )
    state.begin_day(DAY2)
    sells = pd.DataFrame(
        [
            {"symbol": "A", "side": "sell", "requested_qty": 4900, "priority": 10.0},
            {"symbol": "B", "side": "sell", "requested_qty": 2400, "priority": 20.0},
        ]
    )
    fills2, rejects2, state = fill_orders(
        sells, _open({"A": 11.0, "B": 19.0}), state, 5.0, trade_date=DAY2
    )
    assert rejects2.empty
    assert fills2["fee"].sum() == pytest.approx(49.75, abs=1e-9)
    assert state.cash == pytest.approx(102_401.75, abs=1e-9)
    # A scalar bps and a mapping are interchangeable; zero stays exactly zero.
    zero_fills, _, _ = fill_orders(
        orders, _open({"A": 10.0, "B": 20.0}), LedgerState(cash=100_000.0), 0.0, trade_date=DAY1
    )
    assert (zero_fills["fee"] == 0.0).all()
    assert (zero_fills["commission"] == 0.0).all()


def test_broker_structured_buy_sell_hand_calculated():
    state = LedgerState(cash=100_000.0)
    buys = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 1000}])
    fills, rejects, state = fill_orders(
        buys, _open({"A": 10.0}), state, FEE_STRUCTURED, trade_date=DAY1
    )
    assert rejects.empty
    row = fills.iloc[0]
    assert row["notional"] == pytest.approx(10_000.0)
    assert row["commission"] == pytest.approx(5.00)
    assert row["stamp_duty"] == pytest.approx(0.00)
    assert row["transfer_fee"] == pytest.approx(0.10)
    assert row["fee"] == pytest.approx(5.10)
    _assert_components_sum(fills)
    assert state.cash == pytest.approx(89_994.90, abs=1e-9)
    assert state.positions == {"A": pytest.approx(1000)}

    state.begin_day(DAY2)
    sells = pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 1000}])
    fills2, rejects2, state = fill_orders(
        sells, _open({"A": 11.0}), state, FEE_STRUCTURED, trade_date=DAY2
    )
    assert rejects2.empty
    row2 = fills2.iloc[0]
    assert row2["notional"] == pytest.approx(11_000.0)
    assert row2["commission"] == pytest.approx(5.00)  # max(2.75, 5)
    assert row2["stamp_duty"] == pytest.approx(5.50)  # 5bp of 11,000
    assert row2["transfer_fee"] == pytest.approx(0.11)
    assert row2["fee"] == pytest.approx(10.61)
    _assert_components_sum(fills2)
    assert state.cash == pytest.approx(100_984.29, abs=1e-9)
    assert state.positions == {}


def test_broker_stamp_duty_effective_date_switch():
    sells = pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 1000}])
    cashes = {}
    for date_str in ("2023-08-25", "2023-08-28"):
        state = LedgerState(cash=0.0, positions={"A": 1000})
        fills, rejects, state = fill_orders(
            sells, _open({"A": 10.0}), state, FEE_STRUCTURED, trade_date=date_str
        )
        assert rejects.empty
        cashes[date_str] = (float(fills.iloc[0]["stamp_duty"]), float(fills.iloc[0]["fee"]), state.cash)
        _assert_components_sum(fills)
    assert cashes["2023-08-25"] == pytest.approx((10.00, 15.10, 9_984.90), abs=1e-9)
    assert cashes["2023-08-28"] == pytest.approx((5.00, 10.10, 9_989.90), abs=1e-9)
    # Selling the same 10,000 notional after the switch saves exactly 5.00.
    assert cashes["2023-08-28"][2] - cashes["2023-08-25"][2] == pytest.approx(5.00, abs=1e-9)
    # Buys carry no stamp duty on either date.
    buys = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 1000}])
    for date_str in ("2023-08-25", "2023-08-28"):
        fills, rejects, state = fill_orders(
            buys,
            _open({"A": 10.0}),
            LedgerState(cash=100_000.0),
            FEE_STRUCTURED,
            trade_date=date_str,
        )
        assert rejects.empty
        assert fills.iloc[0]["stamp_duty"] == 0.0
        assert fills.iloc[0]["fee"] == pytest.approx(5.10)


def test_broker_small_account_min_commission_and_board_lot_never_overdraw():
    # Case A: a 100k account can buy one 100-share lot at 999.75 under a pure
    # 2.5bp fee (needs 99,999.99375), but the CNY 5 minimum commission plus
    # transfer fee pushes the total to 100,000.99, so structured fills 0.
    order = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 100}])
    state_struct = LedgerState(cash=100_000.0)
    fills_struct, rejects_struct, state_struct = fill_orders(
        order, _open({"A": 999.75}), state_struct, FEE_STRUCTURED, trade_date=DAY1
    )
    assert fills_struct.empty
    assert rejects_struct.iloc[0]["rejected_qty"] == 100
    assert "insufficient_cash" in rejects_struct.iloc[0]["reason"]
    assert state_struct.cash == pytest.approx(100_000.0)
    assert state_struct.positions == {}

    state_bps = LedgerState(cash=100_000.0)
    fills_bps, rejects_bps, state_bps = fill_orders(
        order, _open({"A": 999.75}), state_bps, {"cost_bps_each_side": 2.5}, trade_date=DAY1
    )
    assert rejects_bps.empty
    assert fills_bps.iloc[0]["fill_qty"] == 100
    assert fills_bps.iloc[0]["fee"] == pytest.approx(24.99375)
    assert state_bps.cash == pytest.approx(0.00625, abs=1e-6)
    assert state_bps.cash >= 0.0

    # Case B: with 19,005.10 cash a 1,900-share buy fits under 2.5bp (fee
    # 4.75) but not under the 5.00 minimum + 0.19 transfer (total 19,005.19).
    order_b = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 1900}])
    state_s = LedgerState(cash=19_005.10)
    fills_s, rejects_s, state_s = fill_orders(
        order_b, _open({"A": 10.0}), state_s, FEE_STRUCTURED, trade_date=DAY1
    )
    assert list(fills_s["fill_qty"]) == [1800]
    assert fills_s.iloc[0]["notional"] == pytest.approx(18_000.0)
    assert fills_s.iloc[0]["commission"] == pytest.approx(5.00)
    assert fills_s.iloc[0]["transfer_fee"] == pytest.approx(0.18)
    assert fills_s.iloc[0]["fee"] == pytest.approx(5.18)
    _assert_components_sum(fills_s)
    assert rejects_s.iloc[0]["rejected_qty"] == 100
    assert "insufficient_cash" in rejects_s.iloc[0]["reason"]
    assert state_s.cash == pytest.approx(999.92, abs=1e-9)
    assert state_s.cash >= 0.0
    # 18,000 + 5.00 + 0.18 + 999.92 == 19,005.10: no cent is lost or created.
    assert 18_000.0 + float(fills_s.iloc[0]["fee"]) + state_s.cash == pytest.approx(19_005.10)

    state_l = LedgerState(cash=19_005.10)
    fills_l, rejects_l, state_l = fill_orders(
        order_b, _open({"A": 10.0}), state_l, {"cost_bps_each_side": 2.5}, trade_date=DAY1
    )
    assert rejects_l.empty
    assert fills_l.iloc[0]["fill_qty"] == 1900
    assert fills_l.iloc[0]["fee"] == pytest.approx(4.75)
    assert state_l.cash == pytest.approx(0.35, abs=1e-9)
    assert state_l.cash >= 0.0
    # The minimum commission reduces the affordable compliant quantity.
    assert int(fills_s.iloc[0]["fill_qty"]) < int(fills_l.iloc[0]["fill_qty"])


def test_broker_structured_fee_input_forms_and_validation():
    order = pd.DataFrame([{"symbol": "A", "side": "buy", "requested_qty": 1000}])
    variants = [
        FEE_STRUCTURED,
        FEE_CFG,
        {"enabled": True, **{k: v for k, v in FEE_CFG.items() if k != "enabled"}},
        FeeSchedule(),
        {"fees": FeeSchedule()},
    ]
    reference = None
    for fees in variants:
        state = LedgerState(cash=100_000.0)
        fills, rejects, state = fill_orders(
            order, _open({"A": 10.0}), state, fees, trade_date=DAY1
        )
        assert rejects.empty
        if reference is None:
            reference = fills.copy()
        else:
            pd.testing.assert_frame_equal(fills, reference)
        assert state.cash == pytest.approx(89_994.90, abs=1e-9)
    # Disabled nested table falls back to the legacy bps value.
    fills_off, _, state_off = fill_orders(
        order,
        _open({"A": 10.0}),
        LedgerState(cash=100_000.0),
        {"fees": {**FEE_CFG, "enabled": False}, "cost_bps_each_side": 5.0},
        trade_date=DAY1,
    )
    assert fills_off.iloc[0]["fee"] == pytest.approx(5.00)
    assert fills_off.iloc[0]["commission"] == pytest.approx(5.00)
    assert fills_off.iloc[0]["stamp_duty"] == 0.0
    assert state_off.cash == pytest.approx(89_995.00, abs=1e-9)
    # Structured keys without enabled=true are rejected instead of silently
    # falling back to a fixed bps value.
    with pytest.raises(InputError, match="enabled=true"):
        fill_orders(
            order,
            _open({"A": 10.0}),
            LedgerState(cash=100_000.0),
            {"commission_bps": 2.5, "min_commission": 5.0, "transfer_fee_bps": 0.1},
            trade_date=DAY1,
        )
    with pytest.raises(InputError, match="fees"):
        fill_orders(
            order, _open({"A": 10.0}), LedgerState(cash=100_000.0), {"fees": 5.0}, trade_date=DAY1
        )
    # A structured fill needs a resolvable date: explicit, or from the orders.
    with pytest.raises(InputError, match="trade_date"):
        fill_orders(order, _open({"A": 10.0}), LedgerState(cash=100_000.0), FEE_STRUCTURED)
    dated = order.assign(execution_date="2024-01-02")
    fills_dated, _, _ = fill_orders(
        dated, _open({"A": 10.0}), LedgerState(cash=100_000.0), FEE_STRUCTURED
    )
    assert fills_dated.iloc[0]["date"] == DAY1
    assert fills_dated.iloc[0]["fee"] == pytest.approx(5.10)
    with pytest.raises(InputError, match="trade_date"):
        fill_orders(
            order,
            _open({"A": 10.0}),
            LedgerState(cash=100_000.0),
            FEE_STRUCTURED,
            trade_date="not-a-date",
        )
    # A sell before the earliest stamp-duty date is an input error in broker too.
    with pytest.raises(InputError, match="no stamp duty rate covers"):
        fill_orders(
            pd.DataFrame([{"symbol": "A", "side": "sell", "requested_qty": 100}]),
            _open({"A": 10.0}),
            LedgerState(cash=0.0, positions={"A": 100}),
            FEE_STRUCTURED,
            trade_date="2008-09-18",
        )


# ---------------------------------------------------------------------------
# engine.run_strategy: routing, size effects, continuous-account conservation
# ---------------------------------------------------------------------------


def _run_30_symbol_book(initial_cash: float, fees_cfg: dict | None = None, bps: float = 2.5):
    price = 33.31
    dates = pd.bdate_range("2024-01-31", "2024-03-01")
    symbols = [f"S{i:02d}" for i in range(30)]
    rows = []
    for day in dates:
        for symbol in symbols:
            rows.append({"date": day, "symbol": symbol, "open": price, "close": price, "status": "normal"})
    bars = pd.DataFrame(rows)
    schedule = pd.DataFrame(
        [{"signal_date": "2024-01-31", "entry_date": "2024-02-01", "next_entry_date": "2024-03-01"}]
    )
    targets = pd.DataFrame(
        [
            {"signal_date": "2024-01-31", "symbol": s, "target_weight": 1.0 / 30, "score": float(30 - i)}
            for i, s in enumerate(symbols)
        ]
    )
    market = {"bars": bars, "calendar": pd.DataFrame({"date": dates})}
    cfg: dict = {"initial_cash": initial_cash, "cost_bps_each_side": bps}
    if fees_cfg is not None:
        cfg["fees"] = fees_cfg
    return run_strategy(schedule, targets, market, cfg, strategy_id="SIZE")


def test_engine_small_account_min_commission_reduces_fills_and_large_account_has_lower_rate():
    small = _run_30_symbol_book(100_000.0, FEE_CFG)
    small_legacy = _run_30_symbol_book(100_000.0)
    large = _run_30_symbol_book(10_000_000.0, FEE_CFG)

    # --- 100k account: 30 names x ~3,331 notional hits the CNY 5 minimum.
    small_trades = small["trades"]
    assert len(small_trades) == 29
    assert small["info"]["n_orders"] == 30
    assert small["info"]["n_rejects"] == 1
    reject = small["rejects"].iloc[0]
    assert reject["symbol"] == "S29"
    assert reject["rejected_qty"] == 100
    assert "insufficient_cash" in reject["reason"]
    assert int(small_trades["fill_qty"].sum()) == 2_900
    assert (small_trades["commission"] == 5.00).all()  # minimum binds on every buy
    assert (small_trades["transfer_fee"] == 0.03).all()
    assert (small_trades["fee"] == 5.03).all()
    assert (small_trades["stamp_duty"] == 0.0).all()
    _assert_components_sum(small_trades)
    small_fees = small["info"]["fee_totals"]
    assert small_fees["commission"] == pytest.approx(145.00)
    assert small_fees["stamp_duty"] == pytest.approx(0.0)
    assert small_fees["transfer_fee"] == pytest.approx(0.87)
    assert small_fees["total"] == pytest.approx(145.87)
    small_notional = float(small_trades["notional"].sum())
    assert small_notional == pytest.approx(29 * 3_331.0)
    small_effective_bp = small_fees["total"] / small_notional * 10_000.0
    assert small_effective_bp == pytest.approx(15.10, abs=0.01)
    assert small["info"]["final_equity"] == pytest.approx(99_854.13)
    assert small["terminal_open"].iloc[0]["cash"] == pytest.approx(3_255.13)
    _assert_engine_accounting(small, 100_000.0)
    nav_small = small["nav_daily"].set_index("date")["fees"]
    assert nav_small.loc[pd.Timestamp("2024-02-01")] == pytest.approx(145.87)
    assert (nav_small.drop(pd.Timestamp("2024-02-01")) == 0.0).all()

    # The same book under the old 2.5bp path buys all 30 lots for 24.9825:
    # the minimum commission pushes the last lot out (2,900 vs 3,000 shares).
    legacy_trades = small_legacy["trades"]
    assert len(legacy_trades) == 30
    assert small_legacy["info"]["n_rejects"] == 0
    assert int(legacy_trades["fill_qty"].sum()) == 3_000
    assert legacy_trades["fee"].sum() == pytest.approx(24.9825, abs=1e-9)
    assert small_legacy["info"]["fee_model"] == "fixed_bps"
    assert small_legacy["info"]["fee_schedule"] is None
    assert small_legacy["info"]["final_equity"] == pytest.approx(99_975.0175)
    assert small_legacy["terminal_open"].iloc[0]["cash"] == pytest.approx(45.0175)
    _assert_engine_accounting(small_legacy, 100_000.0)
    assert (legacy_trades["fee"] == legacy_trades["notional"] * 0.00025).all()
    assert (legacy_trades["commission"] == legacy_trades["fee"]).all()
    assert (legacy_trades["stamp_duty"] == 0.0).all() and (legacy_trades["transfer_fee"] == 0.0).all()

    # --- 10m account: 30 lots x ~333,100, so the minimum does not bind.
    large_trades = large["trades"]
    assert len(large_trades) == 30
    assert large["info"]["n_rejects"] == 0
    assert int(large_trades["fill_qty"].sum()) == 300_000
    assert (large_trades["commission"] == 83.28).all()  # 333,100 * 2.5bp = 83.275
    assert (large_trades["transfer_fee"] == 3.33).all()
    assert (large_trades["fee"] == 86.61).all()
    _assert_components_sum(large_trades)
    large_fees = large["info"]["fee_totals"]
    assert large_fees["commission"] == pytest.approx(2_498.40)
    assert large_fees["transfer_fee"] == pytest.approx(99.90)
    assert large_fees["total"] == pytest.approx(2_598.30)
    large_notional = float(large_trades["notional"].sum())
    assert large_notional == pytest.approx(30 * 333_100.0)
    large_effective_bp = large_fees["total"] / large_notional * 10_000.0
    assert large_effective_bp == pytest.approx(2.60, abs=0.01)
    assert large["info"]["final_equity"] == pytest.approx(9_997_401.70)
    assert large["terminal_open"].iloc[0]["cash"] == pytest.approx(4_401.70)
    _assert_engine_accounting(large, 10_000_000.0)
    # Size effect: the 10m account pays ~2.6bp versus ~15.1bp for 100k.
    assert large_effective_bp < 3.0
    assert small_effective_bp > 14.0
    assert large_effective_bp < small_effective_bp / 4.0
    for out in (small, large):
        assert out["info"]["fee_model"] == "structured"
        assert out["info"]["fees_enabled"] is True
        schedule_info = out["info"]["fee_schedule"]
        assert schedule_info["commission_bps"] == 2.5
        assert schedule_info["min_commission"] == 5.0
        assert schedule_info["transfer_fee_bps"] == 0.1
        assert schedule_info["stamp_duty_schedule"][-1] == {"effective_from": "2023-08-28", "bps": 5.0}
        assert schedule_info["rounding"] == "cent_half_up"


COMMON_ANCHORS = {
    "S0": [10.0, 10.1, 13.0, 13.2, 12.0, 12.3, 11.5, 11.6],
    "S1": [20.0, 20.2, 18.0, 17.8, 19.0, 19.2, 20.5, 20.6],
    "S2": [30.0, 30.3, 26.0, 25.7, 28.0, 28.4, 27.0, 27.2],
    "S3": [8.0, 8.05, 8.6, 8.7, 8.2, 8.3, 8.8, 8.9],
    "S4": [12.0, 12.1, 14.5, 14.7, 13.5, 13.8, 14.9, 15.0],
    "S5": [25.0, 25.2, 21.5, 21.2, 23.0, 23.3, 24.0, 24.2],
}
COMMON_ANCHOR_DATES = [
    "2024-01-31",
    "2024-02-01",
    "2024-02-29",
    "2024-03-01",
    "2024-03-29",
    "2024-04-01",
    "2024-04-30",
    "2024-05-02",
]


def _three_period_inputs():
    dates = pd.bdate_range("2024-01-31", "2024-05-02")
    rows = []
    anchor_dates = pd.to_datetime(COMMON_ANCHOR_DATES)
    for symbol, values in COMMON_ANCHORS.items():
        prices = np.interp(dates.asi8, anchor_dates.asi8, np.array(values, dtype=float))
        for day, price in zip(dates, prices):
            rows.append(
                {"date": day, "symbol": symbol, "open": float(price), "close": float(price), "status": "normal"}
            )
    bars = pd.DataFrame(rows)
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
    target_rows = []
    for signal in ("2024-01-31", "2024-02-29", "2024-03-29"):
        for i, symbol in enumerate(COMMON_ANCHORS):
            target_rows.append(
                {
                    "signal_date": signal,
                    "symbol": symbol,
                    "target_weight": 1.0 / 6.0,
                    "score": float(6 - i),
                }
            )
    targets = pd.DataFrame(target_rows)
    market = {"bars": bars, "calendar": pd.DataFrame({"date": dates})}
    return market, schedule, targets


def test_engine_continuous_account_fee_conservation_and_no_overdraft():
    market, schedule, targets = _three_period_inputs()
    out = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0, "fees": FEE_CFG},
        strategy_id="FEES",
    )
    trades = out["trades"]
    assert out["info"]["n_orders"] == 15
    assert out["info"]["n_fills"] == 15
    assert out["info"]["n_rejects"] == 0
    assert out["rejects"].empty
    # Every fill: 3 periods, 6 initial buys, 3 sells + 3 buys, 3 buys.
    per_day = trades.groupby([trades["date"], trades["side"]]).size().to_dict()
    assert per_day == {
        (pd.Timestamp("2024-02-01"), "buy"): 6,
        (pd.Timestamp("2024-03-01"), "sell"): 3,
        (pd.Timestamp("2024-03-01"), "buy"): 3,
        (pd.Timestamp("2024-04-01"), "buy"): 3,
    }
    # Each fill matches fee_for_fill for its side, notional and date exactly.
    for trade in trades.itertuples(index=False):
        expected = fee_for_fill(trade.side, float(trade.notional), pd.Timestamp(trade.date))
        assert trade.commission == pytest.approx(expected["commission"], abs=1e-9)
        assert trade.stamp_duty == pytest.approx(expected["stamp_duty"], abs=1e-9)
        assert trade.transfer_fee == pytest.approx(expected["transfer_fee"], abs=1e-9)
        assert trade.fee == pytest.approx(expected["total"], abs=1e-9)
        assert trade.fee == pytest.approx(trade.commission + trade.stamp_duty + trade.transfer_fee, abs=1e-9)
    _assert_components_sum(trades)
    assert (trades["commission"] == 5.00).all()  # minimum binds on every fill
    assert (trades.loc[trades["side"] == "buy", "stamp_duty"] == 0.0).all()
    sells = trades.loc[trades["side"] == "sell"].set_index("symbol")
    assert sells["stamp_duty"].to_dict() == pytest.approx({"S0": 1.98, "S3": 0.43, "S4": 1.47})
    assert sells["fee"].to_dict() == pytest.approx({"S0": 7.02, "S3": 5.44, "S4": 6.50})
    # Fee ledger: 15 fills x 5.00 minimum commission + 3.88 stamp + 1.12 transfer.
    fee_totals = out["info"]["fee_totals"]
    assert fee_totals == {
        "commission": pytest.approx(75.00),
        "stamp_duty": pytest.approx(3.88),
        "transfer_fee": pytest.approx(1.12),
        "total": pytest.approx(80.00),
    }
    monthly = out["monthly_returns"]
    assert monthly["fees"].tolist() == pytest.approx([30.94, 34.03, 15.03])
    assert float(monthly["fees"].sum()) == pytest.approx(80.00)
    assert out["terminal_open"].iloc[0]["cash"] == pytest.approx(3_360.00)
    assert out["terminal_open"].iloc[0]["equity"] == pytest.approx(107_200.00)
    assert out["terminal_open"].iloc[0]["nav"] == pytest.approx(1.072)
    _assert_engine_accounting(out, 100_000.0)
    # Cash-flow rows carry the same fee components as the fills they settle.
    cf = out["cashflows"]
    trade_cf = cf.loc[cf["cashflow_type"].isin(["trade_buy", "trade_sell"])].set_index("trade_id")
    assert len(trade_cf) == len(trades)
    indexed = trades.set_index("trade_id")
    for column in ("fee", "commission", "stamp_duty", "transfer_fee", "notional"):
        assert trade_cf[column].to_dict() == pytest.approx(indexed[column].to_dict())
    # No cash row ever goes negative: buys reserve fees before sizing.
    assert float(cf["cash_after"].min()) >= 0.0
    assert float(out["nav_daily"]["cash"].min()) == pytest.approx(3_360.00, abs=1e-6)
    # Gross return adds back the period fee; net = W_end / W_start - 1.
    assert np.allclose(monthly["net_return"], monthly["return"])
    assert np.allclose(
        monthly["gross_return"], (monthly["end_equity"] + monthly["fees"]) / monthly["start_equity"] - 1.0
    )
    assert (monthly["fee_drag"] > 0).all()
    assert out["info"]["fee_model"] == "structured"
    assert out["info"]["fees_enabled"] is True
    assert out["info"]["fee_schedule"]["min_commission"] == 5.0

    # Legacy 5bp on the same book: 56.05 total fees and untouched arithmetic.
    legacy = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0},
        strategy_id="FEES",
    )
    legacy_trades = legacy["trades"]
    assert legacy["info"]["fee_model"] == "fixed_bps"
    assert legacy["info"]["fee_schedule"] is None
    assert legacy["info"]["fee_totals"] == {
        "commission": pytest.approx(56.05),
        "stamp_duty": pytest.approx(0.0),
        "transfer_fee": pytest.approx(0.0),
        "total": pytest.approx(56.05),
    }
    assert legacy_trades["fee"].sum() == pytest.approx(56.05, abs=1e-9)
    assert np.allclose(legacy_trades["fee"], legacy_trades["notional"] * 0.0005)
    assert (legacy_trades["commission"] == legacy_trades["fee"]).all()
    assert (legacy_trades["stamp_duty"] == 0.0).all() and (legacy_trades["transfer_fee"] == 0.0).all()
    _assert_components_sum(legacy_trades)
    assert legacy["terminal_open"].iloc[0]["cash"] == pytest.approx(3_383.95)
    assert legacy["terminal_open"].iloc[0]["equity"] == pytest.approx(107_223.95)
    _assert_engine_accounting(legacy, 100_000.0)
    # Same trade quantities; structured fees cost 80.00 vs legacy 56.05 here.
    assert legacy["info"]["n_fills"] == 15
    assert float(out["trades"]["notional"].sum()) == pytest.approx(float(legacy_trades["notional"].sum()))


def test_engine_fee_routing_enabled_vs_disabled_and_cost_stress():
    market, schedule, targets = _three_period_inputs()
    base = {"initial_cash": 100_000.0, "cost_bps_each_side": 5.0}
    absent = run_strategy(schedule, targets, market, base, strategy_id="R")
    disabled = run_strategy(
        schedule,
        targets,
        market,
        {**base, "fees": {**FEE_CFG, "enabled": False}},
        strategy_id="R",
    )
    enabled = run_strategy(
        schedule, targets, market, {**base, "fees": FEE_CFG}, strategy_id="R"
    )
    enabled_zero_bps = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 100_000.0, "cost_bps_each_side": 0.0, "fees": FEE_CFG},
        strategy_id="R",
    )
    enabled_nested = run_strategy(
        schedule,
        targets,
        market,
        {**base, "fees": {"fees": FEE_CFG}},
        strategy_id="R",
    )
    # fees absent or disabled -> identical legacy 5bp run, byte for byte.
    pd.testing.assert_frame_equal(absent["trades"], disabled["trades"])
    assert absent["terminal_open"].iloc[0]["equity"] == pytest.approx(
        disabled["terminal_open"].iloc[0]["equity"]
    )
    assert absent["info"]["fee_model"] == "fixed_bps"
    assert disabled["info"]["fee_model"] == "fixed_bps"
    assert disabled["info"]["fees_enabled"] is False
    # fees enabled -> structured model; the old bps value is ignored.
    pd.testing.assert_frame_equal(enabled["trades"], enabled_zero_bps["trades"])
    pd.testing.assert_frame_equal(enabled["trades"], enabled_nested["trades"])
    assert enabled["terminal_open"].iloc[0]["equity"] == pytest.approx(107_200.00)
    assert enabled["info"]["fee_model"] == "structured"
    assert enabled["info"]["fees_enabled"] is True
    assert enabled["info"]["fee_schedule"]["commission_bps"] == 2.5
    assert enabled["trades"]["fee"].sum() == pytest.approx(80.00)
    # The legacy bps path is still exact under cost stress (0/5/20/40 bp).
    # Quantities may legitimately change once the higher cost binds, but each
    # fill's fee remains exactly notional * bps / 10,000 with zero tax split.
    for bps in (0.0, 5.0, 20.0, 40.0):
        stressed = run_strategy(
            schedule,
            targets,
            market,
            {"initial_cash": 100_000.0, "cost_bps_each_side": bps},
            strategy_id="R",
        )
        assert stressed["info"]["fee_model"] == "fixed_bps"
        stressed_trades = stressed["trades"]
        assert len(stressed_trades) > 0
        assert np.allclose(
            stressed_trades["fee"], stressed_trades["notional"] * bps / 10_000.0
        )
        assert (stressed_trades["stamp_duty"] == 0.0).all()
        assert (stressed_trades["transfer_fee"] == 0.0).all()
        assert (stressed_trades["commission"] == stressed_trades["fee"]).all()
        _assert_components_sum(stressed_trades)
        assert float(stressed["nav_daily"]["cash"].min()) >= 0.0
    # Invalid enabled config fails loudly before any trade is simulated.
    for bad_fees in (
        {**FEE_CFG, "commission_bps": -2.5},
        {**FEE_CFG, "stamp_duty_schedule": [{"effective_from": "bad", "bps": 5.0}]},
        {**FEE_CFG, "enabled": "maybe"},
    ):
        with pytest.raises(InputError):
            run_strategy(
                schedule, targets, market, {**base, "fees": bad_fees}, strategy_id="R"
            )


# ---------------------------------------------------------------------------
# Security-rules as-of semantics and the incremental lookup used by the engine
# ---------------------------------------------------------------------------


def test_rules_as_of_lookup_matches_reference_semantics(monkeypatch):
    rules = pd.DataFrame(
        [
            {"date": "2024-01-02", "symbol": "A", "buy_min": 100, "buy_step": 100, "can_buy_open": True, "limit_up": 11.0},
            {"date": "2024-01-05", "symbol": "B", "buy_min": 200, "buy_step": 200, "can_buy_open": False},
            {"date": "2024-01-05", "symbol": "A", "buy_min": 300, "buy_step": 300, "has_limit": True},
            {"date": "2024-01-08", "symbol": "A", "buy_min": 400, "buy_step": 100, "has_limit": False},
            {"date": "2024-01-05", "symbol": "A", "buy_min": 500, "buy_step": 500},
            {"date": "bad", "symbol": "C", "buy_min": 100},
            {"date": "2024-01-20", "symbol": "A", "buy_min": 900, "buy_step": 900},
            {"date": "2024-01-03", "symbol": "C", "buy_min": 0, "buy_step": 0},
            {"date": "2024-01-04", "symbol": "*", "buy_min": 100, "buy_step": 100, "can_buy_open": False},
        ]
    )
    days = pd.bdate_range("2024-01-01", "2024-01-25")
    reference = {pd.Timestamp(d): normalise_rules(rules, as_of=pd.Timestamp(d)) for d in days}
    # Duplicate same-day rows: the later input row wins, matching keep="last".
    day5 = reference[pd.Timestamp("2024-01-05")]
    assert day5["A"]["buy_min"] == 500
    assert day5["B"]["can_buy_open"] is False
    assert "*" in day5
    # Non-frame inputs behave like normalise_rules without any date filtering.
    mapping = {"A": {"buy_min": 100, "can_buy_open": True}, "B": {"buy_min": 200}}
    lookup_map = _make_rules_lookup(mapping)
    for d in (days[0], days[5], days[-1]):
        assert lookup_map(pd.Timestamp(d)) == normalise_rules(mapping, as_of=pd.Timestamp(d))
    static_frame = rules.drop(columns=["date"])
    lookup_static = _make_rules_lookup(static_frame)
    for d in (days[0], days[5], days[-1]):
        assert lookup_static(pd.Timestamp(d)) == normalise_rules(static_frame, as_of=pd.Timestamp(d))
    # Fast path: once built, the dated frame is never re-parsed per day, and
    # queries work in any order (weekends/older dates included) without the
    # per-day reference implementation.
    expected_jan7 = normalise_rules(rules, as_of=pd.Timestamp("2024-01-07"))
    lookup = _make_rules_lookup(rules)

    def _forbidden(*args, **kwargs):
        raise AssertionError("normalise_rules must not be called on the fast path")

    monkeypatch.setattr(engine_mod, "normalise_rules", _forbidden)
    for d in days:
        assert lookup(pd.Timestamp(d)) == reference[pd.Timestamp(d)]
    # Cached/older/out-of-order requests stay on the fast path too.
    assert lookup(pd.Timestamp(days[0])) == reference[pd.Timestamp(days[0])]
    lookup2 = _make_rules_lookup(rules)
    assert lookup2(pd.Timestamp("2024-01-25")) == reference[pd.Timestamp("2024-01-25")]
    assert lookup2(pd.Timestamp("2024-01-07")) == expected_jan7


def test_engine_rules_as_of_dates_control_execution():
    dates = pd.bdate_range("2024-01-31", "2024-04-01")
    rows = []
    for day in dates:
        for symbol in ("A", "B"):
            rows.append({"date": day, "symbol": symbol, "open": 10.0, "close": 10.0, "status": "normal"})
    bars = pd.DataFrame(rows)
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
        ]
    )
    targets = pd.DataFrame(
        [
            {"signal_date": "2024-01-31", "symbol": "A", "target_weight": 0.49, "score": 2.0},
            {"signal_date": "2024-01-31", "symbol": "B", "target_weight": 0.49, "score": 1.0},
            {"signal_date": "2024-02-29", "symbol": "A", "target_weight": 0.3, "score": 2.0},
            {"signal_date": "2024-02-29", "symbol": "B", "target_weight": 0.7, "score": 1.0},
        ]
    )
    # B becomes non-buyable on 2024-02-02: after the first entry (02-01) but
    # before the second (03-01).  A is always tradable.
    rules = pd.DataFrame(
        [
            {"date": "2024-01-15", "symbol": "A", "buy_min": 100, "buy_step": 100, "sell_step": 100, "has_limit": False, "can_buy_open": True, "can_sell_open": True},
            {"date": "2024-02-02", "symbol": "B", "buy_min": 100, "buy_step": 100, "sell_step": 100, "has_limit": False, "can_buy_open": False, "can_sell_open": True},
        ]
    )
    market = {"bars": bars, "security_rules": rules, "calendar": pd.DataFrame({"date": dates})}
    out = run_strategy(
        schedule,
        targets,
        market,
        {"initial_cash": 100_000.0, "fees": FEE_CFG},
        strategy_id="ASOF",
    )
    trades = out["trades"]
    # 02-01: B's future block does not apply yet, so both 4,900-share buys fill.
    first = trades.loc[trades["date"] == pd.Timestamp("2024-02-01")].set_index("symbol")
    assert set(first.index) == {"A", "B"}
    assert first.loc["A", "fill_qty"] == 4_900
    assert first.loc["B", "fill_qty"] == 4_900
    assert first.loc["A", "fill_price"] == pytest.approx(10.0)
    assert first.loc["A", "fee"] == pytest.approx(12.74)  # 12.25 + 0.49
    assert first.loc["B", "fee"] == pytest.approx(12.74)  # 12.25 + 0.49
    # 03-01: A sells 2,000 shares; B wants to buy 2,000 but the now-effective
    # rule can_buy_open=False rejects it.
    second = trades.loc[trades["date"] == pd.Timestamp("2024-03-01")]
    assert list(second["symbol"]) == ["A"]
    assert second.iloc[0]["side"] == "sell"
    assert second.iloc[0]["fill_qty"] == 2_000
    assert second.iloc[0]["stamp_duty"] == pytest.approx(10.00)
    assert second.iloc[0]["fee"] == pytest.approx(15.20)  # 5.00 + 10.00 + 0.20
    rejects = out["rejects"]
    assert len(rejects) == 1
    assert rejects.iloc[0]["symbol"] == "B"
    assert rejects.iloc[0]["date"] == pd.Timestamp("2024-03-01")
    assert rejects.iloc[0]["requested_qty"] == 2_000
    assert "cannot_buy_open" in rejects.iloc[0]["reason"]
    positions = out["positions"].loc[out["positions"]["date"] == pd.Timestamp("2024-03-01")].set_index("symbol")
    assert positions.loc["A", "qty"] == 2_900
    assert positions.loc["B", "qty"] == 4_900
    _assert_engine_accounting(out, 100_000.0)
