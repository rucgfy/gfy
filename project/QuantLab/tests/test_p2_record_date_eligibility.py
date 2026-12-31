"""Hand-calculated tests for the P2.2 record-date eligibility fixture.

Every expected number in this file is derived by hand from the fixture:
initial cash 20,000.00, 5 bps per side, 100-share board lots, a 2024-02-29
record date, a 2024-03-06 ex-date and a 2024-03-08 pay date, with trades on
2024-03-01, 2024-03-04 and (boundary cases) on the record date itself.
The fixture is synthetic and exists only for method and engineering validation.

Regression context: before the authorised ledger.py fix, share multipliers were
applied to the current position instead of the record-date eligible quantity
(P2.2-BUG-01).  These tests now assert the corrected record-date rule for
sellers, partial sellers and buyers after the record date.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import p2_event_record_eligibility as p2  # noqa: E402
from quantlab.backtest.ledger import LedgerState, apply_event  # noqa: E402

D = pd.Timestamp
R = D("2024-02-29")
E = D("2024-03-06")
P = D("2024-03-08")
BON_EID = "P22-BON-20240229"
DIV_EID = "P22-DIV-20240229"
COMBO_EID = "P22-COMBO-20240229"


@pytest.fixture(scope="module")
def outputs() -> dict:
    return p2.run_p2_scenarios()


@pytest.fixture(scope="module")
def fixture() -> dict:
    return p2.build_fixture()


@pytest.fixture(scope="module")
def checks() -> pd.DataFrame:
    return p2.compute_hand_checks()


def _nav(out: dict, date: str, field: str) -> float:
    frame = out["nav_daily"]
    sel = frame.loc[frame["date"] == D(date)]
    assert len(sel) == 1, f"expected one nav_daily row on {date}"
    return float(sel.iloc[0][field])


def _pos(out: dict, date: str, symbol: str, field: str = "qty") -> float:
    frame = out["positions"]
    sel = frame.loc[(frame["date"] == D(date)) & (frame["symbol"] == symbol)]
    if sel.empty:
        return 0.0
    return float(sel.iloc[0][field])


def _rows(out: dict, table: str, **eq) -> pd.DataFrame:
    frame = out[table]
    mask = pd.Series(True, index=frame.index)
    for key, value in eq.items():
        if key == "date":
            value = D(value)
        mask &= frame[key] == value
    return frame.loc[mask]


def _event_rows(out: dict, event_id: str, ctype: str | None = None) -> pd.DataFrame:
    cf = out["cashflows"]
    sub = cf.loc[cf["event_id"] == event_id]
    if ctype is not None:
        sub = sub.loc[sub["cashflow_type"] == ctype]
    return sub


def _eligible(out: dict, event_id: str) -> float:
    rec = _event_rows(out, event_id, "event_record")
    assert len(rec) == 1, f"expected one event_record row for {event_id}"
    note = str(rec.iloc[0]["note"])
    assert "eligible_qty=" in note
    return float(note.split("eligible_qty=")[1].split()[0])


def _assert_identity(out: dict) -> None:
    for frame in (out["nav_daily"], out["open_equity_marks"]):
        err = (
            frame["cash"].astype(float)
            + frame["receivable"].astype(float)
            + frame["stock_value"].astype(float)
            - frame["equity"].astype(float)
        ).abs()
        assert float(err.max()) <= 1e-9


# ---------------------------------------------------------------------------
# Fixture contract: record 2/29 < ex 3/6 < pay 3/8, with trades in between
# ---------------------------------------------------------------------------


def test_fixture_has_trades_between_record_and_effective(outputs, fixture):
    assert R < E < P
    assert list(fixture["calendar"]["date"])[0] == D("2024-01-02")
    assert list(fixture["calendar"]["date"])[-1] == D("2024-03-13")
    # Pre-ex prices are cum-price 10.00; ex-date prices embed the action:
    # DIV 10 - 1 = 9.00; BON 10 / 2 = 5.00; COMBO (10 - 1) / 1.5 = 6.00.
    bars = fixture["bars"]
    expected_ex = {"DIV": 9.0, "BON": 5.0, "COMBO": 6.0}
    for symbol, ex_price in expected_ex.items():
        pre = bars.loc[(bars["symbol"] == symbol) & (bars["date"] == D("2024-03-05"))].iloc[0]
        ex = bars.loc[(bars["symbol"] == symbol) & (bars["date"] == E)].iloc[0]
        assert float(pre["close"]) == 10.00
        assert float(ex["open"]) == float(ex["close"]) == ex_price
    events = fixture["events"].set_index("event_id")
    assert pd.Timestamp(events.loc[DIV_EID, "record_date"]) == R
    assert pd.Timestamp(events.loc[DIV_EID, "effective_date"]) == E
    assert pd.Timestamp(events.loc[DIV_EID, "pay_date"]) == P
    assert events.loc[BON_EID, "share_multiplier"] == 2.0
    assert events.loc[COMBO_EID, "share_multiplier"] == 1.5
    assert events.loc[COMBO_EID, "cash_per_share"] == 1.0
    assert pd.isna(events.loc[BON_EID, "pay_date"])

    # The fixture deliberately trades between the record date and the ex-date:
    # sellers sell on 3/1; the buyer buys on 3/4.
    assert _rows(outputs["sell_all_cash"], "trades", date="2024-03-01")["fill_qty"].tolist() == [1000]
    assert _rows(outputs["sell_part_cash"], "trades", date="2024-03-01")["fill_qty"].tolist() == [500]
    assert _rows(outputs["sell_all_bonus"], "trades", date="2024-03-01")["fill_qty"].tolist() == [1000]
    assert _rows(outputs["sell_part_bonus"], "trades", date="2024-03-01")["fill_qty"].tolist() == [500]
    assert _rows(outputs["sell_part_combo"], "trades", date="2024-03-01")["fill_qty"].tolist() == [500]
    assert _rows(outputs["sell_all_combo"], "trades", date="2024-03-01")["fill_qty"].tolist() == [1000]
    assert _rows(outputs["buy_after_record"], "trades", date="2024-03-04")["fill_qty"].tolist() == [1000]
    # Boundary cases trade on the record date itself (2/29):
    assert _rows(outputs["record_date_buy"], "trades", date="2024-02-29")["side"].tolist() == ["buy"]
    assert _rows(outputs["record_date_sell"], "trades", date="2024-02-29")["side"].tolist() == ["sell"]


# ---------------------------------------------------------------------------
# 1. Hold through: combined 10-for-5 bonus + 1.00 cash dividend
# ---------------------------------------------------------------------------


def test_hold_through_combined_event_timing_and_identity(outputs):
    out = outputs["hold_combo"]
    # 1/3: 50% of 20,000 at 10.00 -> 1,000 shares, fee 5.00, cash 9,995.00.
    t = _rows(out, "trades", date="2024-01-03")
    assert t["fill_qty"].tolist() == [1000]
    assert float(t.iloc[0]["notional"]) == pytest.approx(10_000.00)
    assert float(t.iloc[0]["fee"]) == pytest.approx(5.00)
    assert _nav(out, "2024-02-29", "cash") == pytest.approx(9_995.00)
    assert _nav(out, "2024-02-29", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-02-29", "stock_value") == pytest.approx(10_000.00)
    assert _nav(out, "2024-02-29", "equity") == pytest.approx(19_995.00)
    assert _eligible(out, COMBO_EID) == pytest.approx(1_000.0)

    # 3/6 ex-date: 1,000 -> 1,500 shares (bonus 500), receivable 1,000;
    # mark 6.00 -> stock 9,000; equity 9,995 + 1,000 + 9,000 = 19,995.
    assert _pos(out, "2024-03-05", "COMBO") == 1_000.0
    assert _pos(out, "2024-03-06", "COMBO") == 1_500.0
    assert _pos(out, "2024-03-06", "COMBO", "mark_price") == pytest.approx(6.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(9_995.00)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-06", "stock_value") == pytest.approx(9_000.00)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(19_995.00)
    assert _pos(out, "2024-03-06", "COMBO", "market_value") == pytest.approx(9_000.00)

    # 3/7: receivable is still outstanding; no cash yet.
    assert _nav(out, "2024-03-07", "cash") == pytest.approx(9_995.00)
    assert _nav(out, "2024-03-07", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-07", "equity") == pytest.approx(19_995.00)

    # 3/8 pay-date: cash 9,995 + 1,000 = 10,995; receivable 0; equity unchanged.
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(10_995.00)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(19_995.00)
    assert _pos(out, "2024-03-08", "COMBO") == 1_500.0
    assert _pos(out, "2024-03-12", "COMBO") == 1_500.0

    # Event trail: exactly one record, one share adjustment, one receivable,
    # one payment; no repeated recognition on later daily calls.
    rec = _event_rows(out, COMBO_EID, "event_record")
    shr = _event_rows(out, COMBO_EID, "share_adjustment")
    rcv = _event_rows(out, COMBO_EID, "dividend_receivable")
    pay = _event_rows(out, COMBO_EID, "dividend_payment")
    assert len(_event_rows(out, COMBO_EID)) == 4
    assert len(rec) == 1 and rec.iloc[0]["date"] == R
    assert len(shr) == 1 and shr.iloc[0]["date"] == E
    assert float(shr.iloc[0]["shares_delta"]) == pytest.approx(500.00)
    assert len(rcv) == 1 and rcv.iloc[0]["date"] == E
    assert float(rcv.iloc[0]["receivable_delta"]) == pytest.approx(1_000.00)
    assert len(pay) == 1 and pay.iloc[0]["date"] == P
    assert float(pay.iloc[0]["amount"]) == pytest.approx(1_000.00)
    assert float(pay.iloc[0]["receivable_delta"]) == pytest.approx(-1_000.00)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(5.00)
    assert float(out["cashflows"]["amount"].sum()) == pytest.approx(10_995.00)
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(10_995.00)
    assert float(term["stock_value"]) == pytest.approx(9_000.00)
    assert float(term["equity"]) == pytest.approx(19_995.00)
    _assert_identity(out)


# ---------------------------------------------------------------------------
# 2. Direct ledger phased timing and idempotency
# ---------------------------------------------------------------------------


def test_direct_ledger_phased_apply_is_timed_and_idempotent(fixture):
    events = {str(r["symbol"]): r for r in fixture["events"].to_dict("records")}
    event = events["COMBO"]
    state = LedgerState(cash=0.0, positions={"COMBO": 1000.0})
    eid = COMBO_EID

    # Record-date open does nothing; record-date close locks the eligible qty.
    apply_event(state, event, date=R, phase="open")
    assert eid not in state.entitlements
    apply_event(state, event, date=R, phase="close")
    assert state.entitlements[eid]["eligible_qty"] == pytest.approx(1_000.0)
    assert state.entitlements[eid]["recorded"] is True
    assert state.receivable == pytest.approx(0.0)
    assert eid not in state.processed_events

    # Nothing happens before the ex-date.
    apply_event(state, event, date="2024-03-05", phase="open")
    assert state.positions["COMBO"] == pytest.approx(1_000.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.entitlements[eid]["applied"] is False

    # Ex-date: bonus and receivable once; cash is not paid early.
    apply_event(state, event, date=E, phase="open")
    assert state.positions["COMBO"] == pytest.approx(1_500.0)
    assert state.receivable == pytest.approx(1_000.0)
    assert state.cash == pytest.approx(0.0)
    assert state.entitlements[eid]["shares_added"] == pytest.approx(500.0)
    assert state.entitlements[eid]["applied"] is True
    assert state.entitlements[eid]["paid"] is False
    assert eid not in state.processed_events
    apply_event(state, event, date=E, phase="open")
    assert state.positions["COMBO"] == pytest.approx(1_500.0)
    assert state.receivable == pytest.approx(1_000.0)
    assert state.cash == pytest.approx(0.0)
    apply_event(state, event, date="2024-03-07", phase="open")
    assert state.cash == pytest.approx(0.0)
    assert state.receivable == pytest.approx(1_000.0)

    # Pay-date: receivable -> cash once and the event becomes processed.
    apply_event(state, event, date=P, phase="open")
    assert state.cash == pytest.approx(1_000.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.entitlements[eid]["paid"] is True
    assert state.entitlements[eid]["cash_paid"] == pytest.approx(1_000.0)
    assert eid in state.processed_events
    apply_event(state, event, date=P, phase="open")
    apply_event(state, event, date="2024-03-11", phase="open")
    apply_event(state, event)  # immediate after processed: must be a no-op
    assert state.cash == pytest.approx(1_000.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.positions["COMBO"] == pytest.approx(1_500.0)

    # Pure share bonus: shares are credited and processed at the ex-date;
    # repeated calls never double the share count.
    bonus = events["BON"]
    bstate = LedgerState(cash=0.0, positions={"BON": 1000.0})
    apply_event(bstate, bonus, date=R, phase="close")
    apply_event(bstate, bonus, date=E, phase="open")
    assert bstate.positions["BON"] == pytest.approx(2_000.0)
    assert bstate.entitlements[BON_EID]["paid"] is True
    assert BON_EID in bstate.processed_events
    apply_event(bstate, bonus, date=E, phase="open")
    apply_event(bstate, bonus, date="2024-03-11", phase="open")
    assert bstate.positions["BON"] == pytest.approx(2_000.0)
    assert bstate.receivable == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 3. Cash dividend: full and partial sales after the record date
# ---------------------------------------------------------------------------


def test_sell_all_cash_entitlement_survives_full_sale(outputs):
    out = outputs["sell_all_cash"]
    # 3/1: sell all 1,000 at 10.00; fee 5.00; cash 19,990.00, no shares.
    sell = _rows(out, "trades", date="2024-03-01")
    assert sell["symbol"].tolist() == ["DIV"] and sell["side"].tolist() == ["sell"]
    assert int(sell.iloc[0]["fill_qty"]) == 1_000
    assert float(sell.iloc[0]["fee"]) == pytest.approx(5.00)
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(19_990.00)
    assert _nav(out, "2024-03-01", "stock_value") == pytest.approx(0.0)
    assert _eligible(out, DIV_EID) == pytest.approx(1_000.0)
    assert _pos(out, "2024-03-05", "DIV") == 0.0
    # 3/6 ex-date: receivable 1,000 on the old record-date holding; no stock.
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(19_990.00)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-06", "stock_value") == pytest.approx(0.0)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(20_990.00)
    assert _nav(out, "2024-03-07", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-07", "cash") == pytest.approx(19_990.00)
    # 3/8 pay-date: cash 20,990, receivable 0; no jump.
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(20_990.00)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(20_990.00)
    # Exactly one receivable and one payment; no share adjustment.
    assert len(_event_rows(out, DIV_EID)) == 3
    assert len(_event_rows(out, DIV_EID, "share_adjustment")) == 0
    assert len(_event_rows(out, DIV_EID, "dividend_receivable")) == 1
    assert len(_event_rows(out, DIV_EID, "dividend_payment")) == 1
    assert float(_event_rows(out, DIV_EID, "dividend_payment").iloc[0]["amount"]) == pytest.approx(1_000.00)
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(20_990.00)
    assert float(term["equity"]) == pytest.approx(20_990.00)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(10.00)
    _assert_identity(out)


def test_sell_part_cash_uses_record_date_not_remaining_quantity(outputs):
    out = outputs["sell_part_cash"]
    # 2/29 signal: 30% x 19,995 / 10.00 = 599.85 -> 500 shares (board lot).
    # Current 1,000 -> sell 500; fee 2.50; cash 9,995 + 5,000 - 2.50 = 14,992.50.
    order = out["orders"].loc[out["orders"]["execution_date"] == D("2024-03-01")].iloc[0]
    assert order["side"] == "sell"
    assert float(order["requested_qty"]) == pytest.approx(500.0)
    assert float(order["target_qty"]) == pytest.approx(500.0)
    assert float(order["filled_qty"]) == pytest.approx(500.0)
    sell = _rows(out, "trades", date="2024-03-01")
    assert int(sell.iloc[0]["fill_qty"]) == 500
    assert float(sell.iloc[0]["fee"]) == pytest.approx(2.50)
    assert _pos(out, "2024-03-01", "DIV") == 500.0
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(14_992.50)
    assert _nav(out, "2024-03-01", "equity") == pytest.approx(19_992.50)
    assert _eligible(out, DIV_EID) == pytest.approx(1_000.0)
    # 3/6 ex-date: still 500 shares at 9.00 = 4,500; receivable is on 1,000
    # eligible shares (1,000), not on the 500 remaining shares.
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(14_992.50)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-06", "stock_value") == pytest.approx(4_500.00)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(20_492.50)
    assert _pos(out, "2024-03-06", "DIV") == 500.0
    # 3/8 pay-date: cash 14,992.50 + 1,000 = 15,992.50; receivable 0.
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(15_992.50)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(20_492.50)
    assert _pos(out, "2024-03-08", "DIV") == 500.0
    rcv = _event_rows(out, DIV_EID, "dividend_receivable")
    pay = _event_rows(out, DIV_EID, "dividend_payment")
    assert len(rcv) == 1 and len(pay) == 1
    assert float(rcv.iloc[0]["receivable_delta"]) == pytest.approx(1_000.00)
    assert float(pay.iloc[0]["amount"]) == pytest.approx(1_000.00)
    assert len(_event_rows(out, DIV_EID)) == 3
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(15_992.50)
    assert float(term["stock_value"]) == pytest.approx(4_500.00)
    assert float(term["equity"]) == pytest.approx(20_492.50)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(7.50)
    _assert_identity(out)


# ---------------------------------------------------------------------------
# 4. Share bonus: full and partial sales after the record date (bug regression)
# ---------------------------------------------------------------------------


def test_sell_all_bonus_entitlement_survives_full_sale(outputs):
    out = outputs["sell_all_bonus"]
    # 3/1: sell all 1,000 at 10.00; fee 5.00; cash 19,990, position 0.
    sell = _rows(out, "trades", date="2024-03-01")
    assert sell["side"].tolist() == ["sell"] and int(sell.iloc[0]["fill_qty"]) == 1_000
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(19_990.00)
    assert _nav(out, "2024-03-01", "equity") == pytest.approx(19_990.00)
    assert _eligible(out, BON_EID) == pytest.approx(1_000.0)
    assert _pos(out, "2024-03-05", "BON") == 0.0
    # 3/6: the 1,000 record-date shares earn 1,000 bonus shares even though
    # the original 1,000 shares were sold on 3/1.  Price 5.00 -> stock 5,000.
    assert _pos(out, "2024-03-06", "BON") == 1_000.0
    assert _pos(out, "2024-03-06", "BON", "mark_price") == pytest.approx(5.00)
    assert _pos(out, "2024-03-06", "BON", "market_value") == pytest.approx(5_000.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(19_990.00)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(24_990.00)
    # Share adjustment happens once at the ex-date.
    shr = _event_rows(out, BON_EID, "share_adjustment")
    assert len(shr) == 1
    assert shr.iloc[0]["date"] == E
    assert float(shr.iloc[0]["shares_delta"]) == pytest.approx(1_000.00)
    assert "multiplier=2.0" in str(shr.iloc[0]["note"])
    assert len(_event_rows(out, BON_EID)) == 2  # record + share only
    assert _event_rows(out, BON_EID, "dividend_receivable").empty
    assert _event_rows(out, BON_EID, "dividend_payment").empty
    # No later change; terminal cash 19,990, stock 5,000, equity 24,990.
    assert _pos(out, "2024-03-08", "BON") == 1_000.0
    assert _pos(out, "2024-03-12", "BON") == 1_000.0
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(19_990.00)
    assert float(term["stock_value"]) == pytest.approx(5_000.00)
    assert float(term["equity"]) == pytest.approx(24_990.00)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(10.00)
    _assert_identity(out)


def test_sell_part_bonus_uses_record_date_quantity(outputs):
    out = outputs["sell_part_bonus"]
    # 3/1: sell 500 of 1,000 at 10.00; fee 2.50; cash 14,992.50; 500 remain.
    sell = _rows(out, "trades", date="2024-03-01")
    assert int(sell.iloc[0]["fill_qty"]) == 500
    assert float(sell.iloc[0]["fee"]) == pytest.approx(2.50)
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(14_992.50)
    assert _pos(out, "2024-03-01", "BON") == 500.0
    assert _eligible(out, BON_EID) == pytest.approx(1_000.0)
    # 3/6: 500 remaining + 1,000 bonus = 1,500 shares at 5.00 = 7,500.
    assert _pos(out, "2024-03-06", "BON") == 1_500.0
    assert _pos(out, "2024-03-06", "BON", "mark_price") == pytest.approx(5.00)
    assert _pos(out, "2024-03-06", "BON", "market_value") == pytest.approx(7_500.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(14_992.50)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(22_492.50)
    shr = _event_rows(out, BON_EID, "share_adjustment")
    assert len(shr) == 1 and shr.iloc[0]["date"] == E
    assert float(shr.iloc[0]["shares_delta"]) == pytest.approx(1_000.00)
    assert _pos(out, "2024-03-08", "BON") == 1_500.0
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(14_992.50)
    assert float(term["stock_value"]) == pytest.approx(7_500.00)
    assert float(term["equity"]) == pytest.approx(22_492.50)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(7.50)
    _assert_identity(out)


# ---------------------------------------------------------------------------
# 5. Combined bonus + cash: partial and full sales after the record date
# ---------------------------------------------------------------------------


def test_sell_part_combo_cash_and_bonus_legs(outputs):
    out = outputs["sell_part_combo"]
    # 3/1: sell 500 at 10.00; fee 2.50; cash 14,992.50; 500 remain.
    assert _pos(out, "2024-03-01", "COMBO") == 500.0
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(14_992.50)
    assert _eligible(out, COMBO_EID) == pytest.approx(1_000.0)
    # 3/6: 500 + 500 bonus = 1,000 shares at 6.00 = 6,000; receivable 1,000.
    assert _pos(out, "2024-03-06", "COMBO") == 1_000.0
    assert _pos(out, "2024-03-06", "COMBO", "market_value") == pytest.approx(6_000.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(14_992.50)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(21_992.50)
    # 3/8: cash 14,992.50 + 1,000 = 15,992.50; receivable 0; equity unchanged.
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(15_992.50)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(21_992.50)
    assert _pos(out, "2024-03-08", "COMBO") == 1_000.0
    shr = _event_rows(out, COMBO_EID, "share_adjustment")
    rcv = _event_rows(out, COMBO_EID, "dividend_receivable")
    pay = _event_rows(out, COMBO_EID, "dividend_payment")
    assert len(shr) == 1 and shr.iloc[0]["date"] == E
    assert float(shr.iloc[0]["shares_delta"]) == pytest.approx(500.00)
    assert len(rcv) == 1 and rcv.iloc[0]["date"] == E
    assert float(rcv.iloc[0]["receivable_delta"]) == pytest.approx(1_000.00)
    assert len(pay) == 1 and pay.iloc[0]["date"] == P
    assert float(pay.iloc[0]["amount"]) == pytest.approx(1_000.00)
    assert len(_event_rows(out, COMBO_EID)) == 4
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(15_992.50)
    assert float(term["stock_value"]) == pytest.approx(6_000.00)
    assert float(term["equity"]) == pytest.approx(21_992.50)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(7.50)
    _assert_identity(out)


def test_sell_all_combo_cash_and_bonus_legs(outputs):
    out = outputs["sell_all_combo"]
    # 3/1: sell all 1,000 at 10.00; fee 5.00; cash 19,990; position 0.
    sell = _rows(out, "trades", date="2024-03-01")
    assert int(sell.iloc[0]["fill_qty"]) == 1_000
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(19_990.00)
    assert _eligible(out, COMBO_EID) == pytest.approx(1_000.0)
    # 3/6: 500 bonus shares at 6.00 = 3,000; receivable 1,000; cash 19,990.
    assert _pos(out, "2024-03-06", "COMBO") == 500.0
    assert _pos(out, "2024-03-06", "COMBO", "market_value") == pytest.approx(3_000.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(19_990.00)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(23_990.00)
    # 3/8: cash 20,990; receivable 0; 500 shares at 6.00; equity 23,990.
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(20_990.00)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(23_990.00)
    assert _pos(out, "2024-03-08", "COMBO") == 500.0
    assert len(_event_rows(out, COMBO_EID)) == 4
    assert len(_event_rows(out, COMBO_EID, "share_adjustment")) == 1
    assert len(_event_rows(out, COMBO_EID, "dividend_receivable")) == 1
    assert len(_event_rows(out, COMBO_EID, "dividend_payment")) == 1
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(20_990.00)
    assert float(term["stock_value"]) == pytest.approx(3_000.00)
    assert float(term["equity"]) == pytest.approx(23_990.00)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(10.00)
    _assert_identity(out)


# ---------------------------------------------------------------------------
# 6. Buyer after the record date gets neither cash nor bonus shares
# ---------------------------------------------------------------------------


def test_buy_after_record_gets_no_cash_and_no_bonus(outputs):
    out = outputs["buy_after_record"]
    # No position at the 2/29 close: eligible quantity is zero.
    assert _nav(out, "2024-02-29", "cash") == pytest.approx(20_000.00)
    assert _pos(out, "2024-02-29", "COMBO") == 0.0
    assert _eligible(out, COMBO_EID) == pytest.approx(0.0)
    # 3/4: buy 1,000 shares at 10.00; fee 5.00; cash 9,995.
    buy = _rows(out, "trades", date="2024-03-04")
    assert buy["side"].tolist() == ["buy"] and int(buy.iloc[0]["fill_qty"]) == 1_000
    assert float(buy.iloc[0]["fee"]) == pytest.approx(5.00)
    assert _nav(out, "2024-03-04", "cash") == pytest.approx(9_995.00)
    assert _pos(out, "2024-03-05", "COMBO") == 1_000.0
    # 3/6 ex-date: the buyer keeps 1,000 shares (no bonus), price 6.00;
    # no receivable and no cash dividend; equity 9,995 + 6,000 = 15,995.
    assert _pos(out, "2024-03-06", "COMBO") == 1_000.0
    assert _pos(out, "2024-03-06", "COMBO", "mark_price") == pytest.approx(6.00)
    assert _pos(out, "2024-03-06", "COMBO", "market_value") == pytest.approx(6_000.00)
    assert _nav(out, "2024-03-06", "cash") == pytest.approx(9_995.00)
    assert _nav(out, "2024-03-06", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-06", "equity") == pytest.approx(15_995.00)
    assert _nav(out, "2024-03-08", "cash") == pytest.approx(9_995.00)
    assert _nav(out, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-08", "equity") == pytest.approx(15_995.00)
    # Only the record row exists: no share, receivable or payment rows.
    assert len(_event_rows(out, COMBO_EID)) == 1
    assert _event_rows(out, COMBO_EID, "event_record").iloc[0]["date"] == R
    assert _event_rows(out, COMBO_EID, "share_adjustment").empty
    assert _event_rows(out, COMBO_EID, "dividend_receivable").empty
    assert _event_rows(out, COMBO_EID, "dividend_payment").empty
    term = out["terminal_open"].iloc[0]
    assert float(term["cash"]) == pytest.approx(9_995.00)
    assert float(term["stock_value"]) == pytest.approx(6_000.00)
    assert float(term["equity"]) == pytest.approx(15_995.00)
    assert float(_rows(out, "trades")["fee"].sum()) == pytest.approx(5.00)
    _assert_identity(out)


# ---------------------------------------------------------------------------
# 7. Boundary: record-date close is the eligibility test
# ---------------------------------------------------------------------------


def test_record_date_buy_qualifies_and_record_date_sell_does_not(outputs):
    # Buy on the record date at the open -> held at the record close -> eligible.
    bought = outputs["record_date_buy"]
    assert _rows(bought, "trades", date="2024-02-29")["side"].tolist() == ["buy"]
    assert _nav(bought, "2024-02-29", "cash") == pytest.approx(9_995.00)
    assert _pos(bought, "2024-02-29", "COMBO") == 1_000.0
    assert _eligible(bought, COMBO_EID) == pytest.approx(1_000.0)
    assert _pos(bought, "2024-03-06", "COMBO") == 1_500.0
    assert _nav(bought, "2024-03-06", "receivable") == pytest.approx(1_000.00)
    assert _nav(bought, "2024-03-06", "equity") == pytest.approx(19_995.00)
    assert _nav(bought, "2024-03-08", "cash") == pytest.approx(10_995.00)
    assert _nav(bought, "2024-03-08", "receivable") == pytest.approx(0.0)
    assert _pos(bought, "2024-03-08", "COMBO") == 1_500.0
    assert float(bought["terminal_open"].iloc[0]["equity"]) == pytest.approx(19_995.00)
    assert len(_event_rows(bought, COMBO_EID)) == 4
    _assert_identity(bought)

    # Sell on the record date at the open -> not held at the record close ->
    # no entitlement, even though the shares were held at the record-date open.
    sold = outputs["record_date_sell"]
    assert _rows(sold, "trades", date="2024-02-29")["side"].tolist() == ["sell"]
    assert _nav(sold, "2024-02-29", "cash") == pytest.approx(19_990.00)
    assert _pos(sold, "2024-02-29", "COMBO") == 0.0
    assert _eligible(sold, COMBO_EID) == pytest.approx(0.0)
    assert _pos(sold, "2024-03-06", "COMBO") == 0.0
    assert _nav(sold, "2024-03-06", "receivable") == pytest.approx(0.0)
    assert _nav(sold, "2024-03-06", "equity") == pytest.approx(19_990.00)
    assert _nav(sold, "2024-03-08", "cash") == pytest.approx(19_990.00)
    assert _nav(sold, "2024-03-08", "equity") == pytest.approx(19_990.00)
    assert len(_event_rows(sold, COMBO_EID)) == 1
    assert _event_rows(sold, COMBO_EID, "share_adjustment").empty
    assert _event_rows(sold, COMBO_EID, "dividend_receivable").empty
    assert _event_rows(sold, COMBO_EID, "dividend_payment").empty
    assert float(sold["terminal_open"].iloc[0]["equity"]) == pytest.approx(19_990.00)
    _assert_identity(sold)


# ---------------------------------------------------------------------------
# 8. Aggregate reconciliation, bug record and events01 baseline
# ---------------------------------------------------------------------------


def test_all_hand_checks_and_account_identities_pass(checks, outputs):
    assert len(checks) == 500
    assert bool(checks["passed"].all()), checks.loc[~checks["passed"]].to_string()
    summary = p2.scenario_summary(checks, outputs)
    assert len(summary) == 10
    assert bool(summary["all_checks_pass"].all())
    assert summary["status"].tolist() == ["通过"] * 10
    assert summary["n_failed"].sum() == 0
    identity = p2.identity_table(outputs)
    assert bool(identity["equity_identity_ok"].all())
    assert bool(identity["cashflow_ok"].all())
    assert bool(identity["fees_ok"].all())
    assert float(identity["max_nav_identity_error"].max()) <= 1e-9
    assert float(identity["max_open_identity_error"].max()) <= 1e-9
    probe_checks = p2.evaluate_ledger_probe()
    assert len(probe_checks) == 51
    assert bool(probe_checks["passed"].all())


def test_minimal_ledger_reproduction_and_before_after_table():
    minimal = p2.minimal_ledger_repro()
    seller = minimal["seller_all"]
    assert seller["eligible_qty"] == pytest.approx(1_000.0)
    assert seller["position"] == pytest.approx(1_000.0)  # pre-fix was 0
    assert seller["shares_added"] == pytest.approx(1_000.0)  # pre-fix was 0
    buyer = minimal["buyer_after_record"]
    assert buyer["eligible_qty"] == pytest.approx(0.0)
    assert buyer["position"] == pytest.approx(1_000.0)  # pre-fix was 2,000
    assert buyer["shares_added"] == pytest.approx(0.0)  # pre-fix was 1,000
    cash = minimal["cash_seller_all"]
    assert cash["eligible_qty"] == pytest.approx(1_000.0)
    assert cash["receivable"] == pytest.approx(1_000.0)

    table = p2.bug_repro_table()
    assert len(table) == 5
    assert table["bug_id"].tolist() == [p2.BUG_ID] * 5
    assert bool(table["status_after"].str.contains("通过").all())
    indexed = table.set_index("scenario")
    # Before/after values recorded in this session: the share leg was wrong
    # before the ledger.py fix and now matches the record-date entitlement.
    assert float(indexed.loc["sell_all_bonus", "qty_after_ex_pre_fix"]) == 0.0
    assert float(indexed.loc["sell_all_bonus", "qty_after_ex_post_fix"]) == 1_000.0
    assert float(indexed.loc["sell_all_bonus", "terminal_equity_pre_fix"]) == 19_990.0
    assert float(indexed.loc["sell_all_bonus", "terminal_equity_post_fix"]) == 24_990.0
    assert float(indexed.loc["sell_part_bonus", "qty_after_ex_pre_fix"]) == 1_000.0
    assert float(indexed.loc["sell_part_bonus", "qty_after_ex_post_fix"]) == 1_500.0
    assert float(indexed.loc["sell_part_combo", "qty_after_ex_pre_fix"]) == 750.0
    assert float(indexed.loc["sell_part_combo", "qty_after_ex_post_fix"]) == 1_000.0
    assert float(indexed.loc["buy_after_record", "qty_after_ex_pre_fix"]) == 1_500.0
    assert float(indexed.loc["buy_after_record", "qty_after_ex_post_fix"]) == 1_000.0
    assert float(indexed.loc["sell_all_combo", "qty_after_ex_pre_fix"]) == 0.0
    assert float(indexed.loc["sell_all_combo", "qty_after_ex_post_fix"]) == 500.0


def test_events01_73_hand_checks_are_preserved():
    baseline = p2.events01_baseline()
    assert baseline["n_checks"] == 73
    assert baseline["n_passed"] == 73
    assert baseline["all_passed"] is True
    stored = baseline["stored_evidence"]
    assert stored["exists"] is True
    assert stored["rows"] == 73
    assert stored["passed"] == 73
    assert stored["all_passed"] is True
    assert baseline["by_scenario"] == {
        "A_suspended_sell": 12,
        "B_limit_blocks": 10,
        "C_dividend": 12,
        "D_split": 8,
        "D_delisting": 9,
        "E_continuous": 22,
    }
