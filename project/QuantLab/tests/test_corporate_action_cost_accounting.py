"""Corporate-action cost accounting tests for the raw-price ledger.

SYNTHETIC ENGINEERING VALIDATION ONLY.  Every fixture in this file is built
in memory from hand-written numbers; no generated runs, reports or market data
are read.  The tests pin the cost-allocation policy of the P2.2 v2.1 rework
(T4): bonus shares carry zero incremental cost, total book cost
``qty * avg_cost`` is conserved across share events, an unentitled buyer after
the record date is not diluted, a full sale before the ex-date leaves no cost
basis for the newly credited bonus shares, the last reliable price is divided
by the multiplier for missing-quote marks, and T+1 locks only follow the
record-date entitlement.

Before the fix (saved in reports/synthetic_v2_1/before_failures/
ledger_bonus_probes_before.json) the old code divided ``avg_cost`` and
``last_prices`` by the multiplier whenever ``current > 0``: a 1-for-1 bonus
with avg_cost 10 gave avg_cost 5 both for a buyer with eligible=0/current=100
and for a seller with eligible=100/current=50 (avg_cost should be 10 and
500/150, total cost 1000 and 500 respectively), and a full sale followed by
bonus shares kept avg_cost 10 and last_price 10 (expected: no cost basis and
last_price 5).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.backtest.broker import fill_orders  # noqa: E402
from quantlab.backtest.ledger import LedgerState, apply_event, mark  # noqa: E402
from quantlab.errors import InputError  # noqa: E402

# Shared P2.2 dates (synthetic; no real calendar is implied).
R = pd.Timestamp("2024-02-29")  # record date
E = pd.Timestamp("2024-03-06")  # ex-date / effective date
P = pd.Timestamp("2024-03-08")  # pay date
BUY_DAY = pd.Timestamp("2024-02-28")
S1 = pd.Timestamp("2024-03-01")
S2 = pd.Timestamp("2024-03-04")
S3 = pd.Timestamp("2024-03-05")


# ---------------------------------------------------------------------------
# Fixtures and helpers (all hand-authored, deterministic)
# ---------------------------------------------------------------------------


def _event(
    *,
    event_id: str = "CA-BON",
    symbol: str = "X",
    event_type: str = "stock_bonus",
    mult: float = 2.0,
    cash: float = 0.0,
    record_date: object = R,
    effective_date: object = E,
    pay_date: object = None,
    settlement: object = None,
) -> dict:
    return {
        "event_id": event_id,
        "symbol": symbol,
        "type": event_type,
        "record_date": record_date,
        "effective_date": effective_date,
        "pay_date": pay_date,
        "cash_per_share": cash,
        "share_multiplier": mult,
        "settlement_price": settlement,
    }


def _phased_state(
    event: dict,
    *,
    eligible: float,
    current: float,
    avg_cost: float | None = 10.0,
    last_price: float | None = 10.0,
    keep_stale_avg: bool = False,
) -> LedgerState:
    """Seed the record-date close then move to the pre-ex position.

    ``eligible`` shares are held at the record-date close and the entitlement
    is recorded through the real ``apply_event(..., phase="close")`` path.
    The position is then changed to ``current`` (a partial/full sale, or a
    purchase after the record date) with the given cost basis and last price,
    and the ex-date stage is applied.  ``keep_stale_avg`` reproduces the
    before-fix probe state where a stale avg_cost was still present on a flat
    position after a full sale.
    """
    symbol = event["symbol"]
    state = LedgerState(
        cash=0.0,
        positions={symbol: float(eligible)} if eligible else {},
        avg_cost={symbol: float(avg_cost)} if eligible and avg_cost is not None else {},
        last_prices={symbol: float(last_price)} if last_price is not None else {},
    )
    apply_event(state, event, date=event["record_date"], phase="close")
    rec = state.entitlements[event["event_id"]]
    assert float(rec["eligible_qty"]) == pytest.approx(float(eligible))
    assert rec["recorded"] is True
    if current > 0:
        state.positions[symbol] = float(current)
        if avg_cost is not None:
            state.avg_cost[symbol] = float(avg_cost)
        else:
            state.avg_cost.pop(symbol, None)
    else:
        state.positions.pop(symbol, None)
        if not keep_stale_avg:
            state.avg_cost.pop(symbol, None)
    apply_event(state, event, date=event["effective_date"], phase="open")
    return state


def _total_cost(state: LedgerState, symbol: str = "X") -> float:
    qty = float(state.positions.get(symbol, 0.0))
    avg = state.avg_cost.get(symbol)
    return qty * float(avg) if (qty > 0 and avg is not None) else 0.0


def _assert_conserved(
    before_qty: float, before_avg: float | None, state: LedgerState, symbol: str = "X"
) -> None:
    before_total = float(before_qty) * float(before_avg) if before_qty > 0 and before_avg is not None else 0.0
    after_qty = float(state.positions.get(symbol, 0.0))
    after_avg = state.avg_cost.get(symbol)
    after_total = after_qty * float(after_avg) if after_qty > 0 and after_avg is not None else 0.0
    assert after_total == pytest.approx(before_total, rel=1e-12, abs=1e-9)


def _open_price(price: float, symbol: str = "X") -> dict:
    return {symbol: {"open": float(price), "status": "normal"}}


def _fill(
    state: LedgerState,
    side: str,
    qty: int,
    price: float,
    *day: object,
    bps: float = 0.0,
    symbol: str = "X",
) -> LedgerState:
    orders = pd.DataFrame([{"symbol": symbol, "side": side, "requested_qty": int(qty)}])
    fills, rejects, state = fill_orders(
        orders,
        _open_price(price, symbol),
        state,
        {"cost_bps_each_side": float(bps)},
        trade_date=day[0],
    )
    assert rejects.empty, rejects.to_string()
    assert int(fills["fill_qty"].sum()) == int(qty)
    return state


def _snapshot(state: LedgerState, event_id: str) -> dict:
    rec = state.entitlements.get(event_id) or {}
    return {
        "positions": {k: float(v) for k, v in state.positions.items()},
        "avg_cost": {k: float(v) for k, v in state.avg_cost.items()},
        "last_prices": {k: float(v) for k, v in state.last_prices.items()},
        "locked": {k: float(v) for k, v in state.locked.items()},
        "cash": float(state.cash),
        "receivable": float(state.receivable),
        "shares_added": float(rec.get("shares_added", 0.0)),
        "cash_due": float(rec.get("cash_due", 0.0)),
        "cash_paid": float(rec.get("cash_paid", 0.0)),
        "applied": bool(rec.get("applied", False)),
        "paid": bool(rec.get("paid", False)),
        "processed": event_id in state.processed_events,
    }


def _assert_snapshot_unchanged(before: dict, after: dict) -> None:
    assert after == before


# ---------------------------------------------------------------------------
# (a) Zero shares at the record date, buy 100 before the ex-date
# ---------------------------------------------------------------------------


def test_unentitled_buyer_after_record_is_not_diluted():
    event = _event()
    state = _phased_state(event, eligible=0, current=100, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements[event["event_id"]]
    # Before the fix: avg_cost 5 and total cost 500.  The buyer was never on
    # the register, so quantity and average cost must stay unchanged.
    assert float(rec["eligible_qty"]) == pytest.approx(0.0)
    assert float(rec["shares_added"]) == pytest.approx(0.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert _total_cost(state) == pytest.approx(1000.0)
    _assert_conserved(100, 10.0, state)
    # The share unit still changes: a positive last price is split-adjusted.
    assert state.last_prices["X"] == pytest.approx(5.0)
    marked = mark(state, {})
    assert marked["positions"]["X"]["mark_price"] == pytest.approx(5.0)
    assert marked["stock_value"] == pytest.approx(500.0)
    assert marked["stale_days"]["X"] == 1


# ---------------------------------------------------------------------------
# (b) Record-date 100 shares, only 50 remain before the ex-date
# ---------------------------------------------------------------------------


def test_partial_sell_before_ex_spreads_only_remaining_book_cost():
    event = _event()
    state = _phased_state(event, eligible=100, current=50, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements[event["event_id"]]
    # Before the fix: 150 shares with avg_cost 5 and total cost 750.  The
    # remaining 50 shares carry 500 of book cost; 100 bonus shares add zero
    # cost, so avg_cost is 500 / 150.
    assert float(rec["eligible_qty"]) == pytest.approx(100.0)
    assert float(rec["shares_added"]) == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(150.0)
    assert state.avg_cost["X"] == pytest.approx(500.0 / 150.0, rel=1e-12, abs=1e-12)
    assert _total_cost(state) == pytest.approx(500.0)
    _assert_conserved(50, 10.0, state)
    assert state.last_prices["X"] == pytest.approx(5.0)
    # No quote on the ex-date: 150 shares x ex-rights last price 5 = 750.
    marked = mark(state, {})
    assert marked["stock_value"] == pytest.approx(750.0)
    assert marked["stale_days"]["X"] == 1


# ---------------------------------------------------------------------------
# (c) Full entitlement holder: 100 -> 200 shares, avg_cost 5, total 1000
# ---------------------------------------------------------------------------


def test_full_entitlement_holder_cost_is_conserved():
    event = _event()
    state = _phased_state(event, eligible=100, current=100, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements[event["event_id"]]
    assert float(rec["shares_added"]) == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(200.0)
    assert state.avg_cost["X"] == pytest.approx(5.0)
    assert state.last_prices["X"] == pytest.approx(5.0)
    assert _total_cost(state) == pytest.approx(1000.0)
    _assert_conserved(100, 10.0, state)
    # Missing quote: the split-adjusted last price marks the position at 1000.
    missing = mark(state, {})
    assert missing["stock_value"] == pytest.approx(1000.0)
    assert missing["stale_days"]["X"] == 1
    # With a quote the quote wins and stale days reset.
    quoted = mark(state, {"X": 5.5})
    assert quoted["positions"]["X"]["mark_price"] == pytest.approx(5.5)
    assert quoted["stock_value"] == pytest.approx(1100.0)
    assert quoted["stale_days"]["X"] == 0


# ---------------------------------------------------------------------------
# (d) Full sale before the ex-date, then bonus shares arrive
# ---------------------------------------------------------------------------


def test_full_sale_then_bonus_drops_stale_cost_and_uses_ex_price():
    event = _event()
    # Broker-consistent state: a full sale already removed avg_cost.
    state = _phased_state(event, eligible=100, current=0, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements[event["event_id"]]
    assert float(rec["shares_added"]) == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert "X" not in state.avg_cost
    assert state.last_prices["X"] == pytest.approx(5.0)
    assert _total_cost(state) == 0.0
    first = mark(state, {})
    assert first["positions"]["X"]["mark_price"] == pytest.approx(5.0)
    assert first["stock_value"] == pytest.approx(500.0)  # not 1000
    assert first["equity"] == pytest.approx(500.0)
    assert first["stale_days"]["X"] == 1
    second = mark(state, {})
    assert second["stock_value"] == pytest.approx(500.0)
    assert second["stale_days"]["X"] == 2
    quoted = mark(state, {"X": 5.5})
    assert quoted["stock_value"] == pytest.approx(550.0)
    assert quoted["stale_days"]["X"] == 0
    # Before-fix probe state: a stale avg_cost 10 was still present on a flat
    # position.  It must be removed, never inherited by the bonus shares.
    stale = _phased_state(
        event, eligible=100, current=0, avg_cost=10.0, last_price=10.0, keep_stale_avg=True
    )
    assert stale.positions["X"] == pytest.approx(100.0)
    assert "X" not in stale.avg_cost
    assert stale.last_prices["X"] == pytest.approx(5.0)
    assert mark(stale, {})["stock_value"] == pytest.approx(500.0)


def test_broker_full_sale_then_bonus_mark_falls_back_to_ex_price():
    event = _event()
    state = LedgerState(cash=10_000.0)
    state = _fill(state, "buy", 100, 10.0, BUY_DAY, bps=0.0)
    state.begin_day(R)
    apply_event(state, event, date=R, phase="close")
    assert state.entitlements[event["event_id"]]["eligible_qty"] == pytest.approx(100.0)
    state.begin_day(S1)
    state = _fill(state, "sell", 100, 10.0, S1, bps=0.0)
    assert state.positions == {}
    assert "X" not in state.avg_cost
    assert state.last_prices["X"] == pytest.approx(10.0)
    state.begin_day(E)
    apply_event(state, event, date=E, phase="open")
    assert state.positions["X"] == pytest.approx(100.0)
    assert "X" not in state.avg_cost
    assert state.last_prices["X"] == pytest.approx(5.0)
    marked = mark(state, {})
    assert marked["stock_value"] == pytest.approx(500.0)
    assert marked["stale_days"]["X"] == 1
    # A real ex-date quote is used when present.
    quoted = mark(state, {"X": 5.5})
    assert quoted["stock_value"] == pytest.approx(550.0)
    assert quoted["stale_days"]["X"] == 0


# ---------------------------------------------------------------------------
# (e) Bought after the record date (via the broker) is not diluted
# ---------------------------------------------------------------------------


def test_broker_buy_after_record_keeps_book_cost():
    event = _event()
    state = LedgerState(cash=10_000.0)
    apply_event(state, event, date=R, phase="close")
    assert state.entitlements[event["event_id"]]["eligible_qty"] == pytest.approx(0.0)
    state.begin_day(S2)
    state = _fill(state, "buy", 100, 10.0, S2, bps=5.0)
    # 100 x 10.00 + 0.50 fee = 1000.50 -> avg_cost 10.005, T+1 locked.
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(10.005)
    assert state.locked["X"] == pytest.approx(100.0)
    state.begin_day(E)
    assert state.locked == {}
    assert state.sellable_qty("X") == pytest.approx(100.0)
    apply_event(state, event, date=E, phase="open")
    rec = state.entitlements[event["event_id"]]
    assert float(rec["shares_added"]) == pytest.approx(0.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(10.005)
    assert _total_cost(state) == pytest.approx(1000.5)
    _assert_conserved(100, 10.005, state)
    assert state.last_prices["X"] == pytest.approx(5.0)


# ---------------------------------------------------------------------------
# (f) Partial sell then re-buy; multiple events in sequence
# ---------------------------------------------------------------------------


def test_partial_sell_and_rebuy_before_ex_conserve_cost():
    event = _event()
    state = LedgerState(cash=20_000.0)
    state = _fill(state, "buy", 200, 10.0, BUY_DAY, bps=0.0)
    state.begin_day(R)
    apply_event(state, event, date=R, phase="close")
    assert state.entitlements[event["event_id"]]["eligible_qty"] == pytest.approx(200.0)
    # 3/1: sell 100 at 10.00; the remaining 100 keep avg_cost 10 (cost 1000).
    state.begin_day(S1)
    state = _fill(state, "sell", 100, 10.0, S1, bps=0.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert _total_cost(state) == pytest.approx(1000.0)
    # 3/4: buy 100 at 12.00 -> 200 shares, cost 1000 + 1200 = 2200, avg 11.
    state.begin_day(S2)
    state = _fill(state, "buy", 100, 12.0, S2, bps=0.0)
    assert state.positions["X"] == pytest.approx(200.0)
    assert state.avg_cost["X"] == pytest.approx(11.0)
    assert _total_cost(state) == pytest.approx(2200.0)
    assert state.locked["X"] == pytest.approx(100.0)
    state.begin_day(S3)
    state.begin_day(E)
    assert state.locked == {}
    apply_event(state, event, date=E, phase="open")
    rec = state.entitlements[event["event_id"]]
    # 200 eligible shares earn 200 bonus shares -> 400 shares at total cost 2200.
    assert float(rec["shares_added"]) == pytest.approx(200.0)
    assert state.positions["X"] == pytest.approx(400.0)
    assert state.avg_cost["X"] == pytest.approx(5.5)
    assert _total_cost(state) == pytest.approx(2200.0)
    _assert_conserved(200, 11.0, state)
    assert state.last_prices["X"] == pytest.approx(6.0)  # 12.00 / 2


def test_multiple_share_and_cash_events_conserve_cost():
    e1 = _event(event_id="CA-BON-1", record_date=R, effective_date=E)
    r2 = pd.Timestamp("2024-03-15")
    e2_ex = pd.Timestamp("2024-03-22")
    p2 = pd.Timestamp("2024-03-26")
    e2 = _event(
        event_id="CA-COMBO-2",
        event_type="stock_bonus_cash_dividend",
        mult=1.5,
        cash=1.0,
        record_date=r2,
        effective_date=e2_ex,
        pay_date=p2,
    )
    state = LedgerState(
        cash=0.0, positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(state, e1, date=R, phase="close")
    apply_event(state, e1, date=E, phase="open")
    assert state.positions["X"] == pytest.approx(200.0)
    assert state.avg_cost["X"] == pytest.approx(5.0)
    assert state.last_prices["X"] == pytest.approx(5.0)
    assert _total_cost(state) == pytest.approx(1000.0)
    # Second event: 10-for-5 bonus plus 1.00 cash, 200 eligible shares.
    state.begin_day(r2)
    apply_event(state, e2, date=r2, phase="close")
    assert state.entitlements["CA-COMBO-2"]["eligible_qty"] == pytest.approx(200.0)
    state.begin_day(e2_ex)
    apply_event(state, e2, date=e2_ex, phase="open")
    assert state.positions["X"] == pytest.approx(300.0)
    assert state.avg_cost["X"] == pytest.approx(1000.0 / 300.0, rel=1e-12, abs=1e-12)
    assert _total_cost(state) == pytest.approx(1000.0)
    assert state.last_prices["X"] == pytest.approx(5.0 / 1.5)
    assert state.receivable == pytest.approx(200.0)
    assert float(state.entitlements["CA-COMBO-2"]["shares_added"]) == pytest.approx(100.0)
    state.begin_day(p2)
    apply_event(state, e2, date=p2, phase="open")
    assert state.cash == pytest.approx(200.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.positions["X"] == pytest.approx(300.0)
    assert state.avg_cost["X"] == pytest.approx(1000.0 / 300.0, rel=1e-12, abs=1e-12)
    assert _total_cost(state) == pytest.approx(1000.0)


# ---------------------------------------------------------------------------
# (g) Repeated applications of one event_id are idempotent
# ---------------------------------------------------------------------------


def test_repeated_apply_event_never_reapplies_shares_cash_cost_or_price():
    combo = _event(
        event_id="CA-COMBO-IDEM",
        event_type="stock_bonus_cash_dividend",
        mult=1.5,
        cash=1.0,
        pay_date=P,
    )
    state = LedgerState(
        cash=0.0, positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(state, combo, date=R, phase="close")
    apply_event(state, combo, date=E, phase="open")
    after_ex = _snapshot(state, "CA-COMBO-IDEM")
    assert after_ex["positions"] == {"X": 150.0}
    assert after_ex["avg_cost"]["X"] == pytest.approx(1000.0 / 150.0, rel=1e-12, abs=1e-12)
    assert after_ex["last_prices"]["X"] == pytest.approx(10.0 / 1.5)
    assert after_ex["receivable"] == pytest.approx(100.0)
    assert after_ex["cash"] == pytest.approx(0.0)
    assert after_ex["applied"] is True and after_ex["paid"] is False
    assert after_ex["processed"] is False
    # Same phase, record-close phase, later open dates: nothing changes.
    apply_event(state, combo, date=E, phase="open")
    _assert_snapshot_unchanged(after_ex, _snapshot(state, "CA-COMBO-IDEM"))
    apply_event(state, combo, date=R, phase="close")
    _assert_snapshot_unchanged(after_ex, _snapshot(state, "CA-COMBO-IDEM"))
    apply_event(state, combo, date=pd.Timestamp("2024-03-07"), phase="open")
    _assert_snapshot_unchanged(after_ex, _snapshot(state, "CA-COMBO-IDEM"))
    # Immediate mode applies the whole event; it may settle the receivable
    # early, but it must not split, pay or re-price a second time.
    apply_event(state, combo)
    settled = _snapshot(state, "CA-COMBO-IDEM")
    assert settled["positions"] == {"X": 150.0}
    assert settled["avg_cost"]["X"] == pytest.approx(1000.0 / 150.0, rel=1e-12, abs=1e-12)
    assert settled["last_prices"]["X"] == pytest.approx(10.0 / 1.5)
    assert settled["shares_added"] == pytest.approx(50.0)
    assert settled["cash_due"] == pytest.approx(100.0)
    assert settled["cash"] == pytest.approx(100.0)
    assert settled["receivable"] == pytest.approx(0.0)
    assert settled["cash_paid"] == pytest.approx(100.0)
    assert settled["paid"] is True and settled["processed"] is True
    for call in (
        lambda: apply_event(state, combo),
        lambda: apply_event(state, combo, date=P, phase="open"),
        lambda: apply_event(state, combo, date=pd.Timestamp("2024-03-11"), phase="open"),
        lambda: apply_event(state, combo, date=R, phase="close"),
    ):
        call()
        _assert_snapshot_unchanged(settled, _snapshot(state, "CA-COMBO-IDEM"))
    # Same checks for a pure share event and a pure cash event.
    bonus = _event(event_id="CA-BON-IDEM")
    bstate = LedgerState(
        positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(bstate, bonus, date=R, phase="close")
    apply_event(bstate, bonus, date=E, phase="open")
    bonus_done = _snapshot(bstate, "CA-BON-IDEM")
    assert bonus_done["positions"] == {"X": 200.0}
    assert bonus_done["avg_cost"]["X"] == pytest.approx(5.0)
    assert bonus_done["last_prices"]["X"] == pytest.approx(5.0)
    assert bonus_done["processed"] is True
    apply_event(bstate, bonus, date=E, phase="open")
    apply_event(bstate, bonus)
    apply_event(bstate, bonus, date=pd.Timestamp("2024-03-11"), phase="open")
    apply_event(bstate, bonus, date=R, phase="close")
    _assert_snapshot_unchanged(bonus_done, _snapshot(bstate, "CA-BON-IDEM"))
    cash = _event(
        event_id="CA-CASH-IDEM", event_type="cash_dividend", mult=float("nan"), cash=1.0, pay_date=P
    )
    cstate = LedgerState(
        positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(cstate, cash, date=R, phase="close")
    apply_event(cstate, cash, date=E, phase="open")
    cash_ex = _snapshot(cstate, "CA-CASH-IDEM")
    assert cash_ex["receivable"] == pytest.approx(100.0)
    assert cash_ex["positions"] == {"X": 100.0}
    assert cash_ex["avg_cost"]["X"] == pytest.approx(10.0)
    assert cash_ex["last_prices"]["X"] == pytest.approx(10.0)
    apply_event(cstate, cash, date=E, phase="open")
    apply_event(cstate, cash, date=R, phase="close")
    _assert_snapshot_unchanged(cash_ex, _snapshot(cstate, "CA-CASH-IDEM"))
    apply_event(cstate, cash, date=P, phase="open")
    cash_paid = _snapshot(cstate, "CA-CASH-IDEM")
    assert cash_paid["cash"] == pytest.approx(100.0)
    assert cash_paid["receivable"] == pytest.approx(0.0)
    assert cash_paid["processed"] is True
    apply_event(cstate, cash, date=P, phase="open")
    apply_event(cstate, cash)
    _assert_snapshot_unchanged(cash_paid, _snapshot(cstate, "CA-CASH-IDEM"))
    # Immediate application twice from a fresh state is also idempotent.
    istate = LedgerState(
        positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(istate, combo)
    immediate = _snapshot(istate, "CA-COMBO-IDEM")
    assert immediate["positions"] == {"X": 150.0}
    assert immediate["avg_cost"]["X"] == pytest.approx(1000.0 / 150.0, rel=1e-12, abs=1e-12)
    assert immediate["last_prices"]["X"] == pytest.approx(10.0 / 1.5)
    assert immediate["cash"] == pytest.approx(100.0)
    assert immediate["receivable"] == pytest.approx(0.0)
    apply_event(istate, combo)
    apply_event(istate, combo, date=R, phase="close")
    apply_event(istate, combo, date=E, phase="open")
    apply_event(istate, combo, date=P, phase="open")
    _assert_snapshot_unchanged(immediate, _snapshot(istate, "CA-COMBO-IDEM"))


# ---------------------------------------------------------------------------
# (h) T+1 locked shares follow the record-date entitlement
# ---------------------------------------------------------------------------


def test_same_day_record_ex_locked_buyers_are_enlarged():
    event = _event(event_id="CA-SAMEDAY", record_date=R, effective_date=R)
    state = LedgerState(
        cash=0.0,
        positions={"X": 100.0},
        avg_cost={"X": 10.0},
        last_prices={"X": 10.0},
        locked={"X": 100.0},
        lock_date=R,
    )
    # Bought on the record date and still T+1 locked: the 100 shares are on
    # the register, so both the original and the 100 bonus shares stay locked.
    apply_event(state, event)
    rec = state.entitlements["CA-SAMEDAY"]
    assert float(rec["eligible_qty"]) == pytest.approx(100.0)
    assert float(rec["shares_added"]) == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(200.0)
    assert state.locked["X"] == pytest.approx(200.0)
    assert state.sellable_qty("X") == pytest.approx(0.0)
    assert state.locked["X"] <= state.positions["X"]
    assert state.avg_cost["X"] == pytest.approx(5.0)
    assert state.last_prices["X"] == pytest.approx(5.0)
    _assert_conserved(100, 10.0, state)
    # Next trading day: T+1 unlock semantics are unchanged.
    state.begin_day(S1)
    assert state.locked == {}
    assert state.sellable_qty("X") == pytest.approx(200.0)


def test_locked_shares_bought_after_record_are_not_enlarged():
    event = _event(event_id="CA-LOCK-AFTER")
    state = LedgerState(
        cash=20_000.0, positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(state, event, date=R, phase="close")
    assert state.entitlements["CA-LOCK-AFTER"]["eligible_qty"] == pytest.approx(100.0)
    # 3/1: buy 100 more after the record date; the new shares are locked.
    state.begin_day(S1)
    state = _fill(state, "buy", 100, 10.0, S1, bps=0.0)
    assert state.positions["X"] == pytest.approx(200.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert state.locked["X"] == pytest.approx(100.0)
    assert state.lock_date == S1
    # Ex-date applied directly (without begin_day clearing the lock): only the
    # record-date 100 shares qualify, so the 100 locked shares stay 100.
    apply_event(state, event, date=E, phase="open")
    rec = state.entitlements["CA-LOCK-AFTER"]
    assert float(rec["shares_added"]) == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(300.0)
    assert state.locked["X"] == pytest.approx(100.0)
    assert state.locked["X"] <= state.positions["X"]
    assert state.sellable_qty("X") == pytest.approx(200.0)
    assert state.avg_cost["X"] == pytest.approx(2000.0 / 300.0, rel=1e-12, abs=1e-12)
    assert _total_cost(state) == pytest.approx(2000.0)
    assert state.last_prices["X"] == pytest.approx(5.0)
    # Next begin_day clears the T+1 lock; the bonus shares are sellable.
    state.begin_day(E)
    assert state.locked == {}
    assert state.sellable_qty("X") == pytest.approx(300.0)


def test_lock_entitlement_without_record_date_and_bounds():
    # No record date: the effective date is the registration date.
    ev = _event(event_id="CA-NOREC", record_date=None, effective_date=E)
    same_day = LedgerState(
        positions={"X": 100.0},
        avg_cost={"X": 10.0},
        last_prices={"X": 10.0},
        locked={"X": 100.0},
        lock_date=E,
    )
    apply_event(same_day, ev)
    assert same_day.positions["X"] == pytest.approx(200.0)
    assert same_day.locked["X"] == pytest.approx(200.0)
    assert same_day.avg_cost["X"] == pytest.approx(5.0)
    earlier = LedgerState(
        positions={"X": 100.0},
        avg_cost={"X": 10.0},
        last_prices={"X": 10.0},
        locked={"X": 100.0},
        lock_date=pd.Timestamp("2024-03-05"),
    )
    apply_event(earlier, ev)
    assert earlier.positions["X"] == pytest.approx(200.0)
    assert earlier.locked["X"] == pytest.approx(100.0)
    assert earlier.locked["X"] <= earlier.positions["X"]
    # Inconsistent inputs never produce locked > positions or negative shares.
    cap_event = _event(event_id="CA-CAP", mult=3.0)
    capped = LedgerState(
        positions={"X": 100.0},
        avg_cost={"X": 10.0},
        last_prices={"X": 10.0},
        locked={"X": 150.0},
        lock_date=R,
    )
    apply_event(capped, cap_event, date=R, phase="close")
    capped.entitlements["CA-CAP"]["eligible_qty"] = 20.0
    apply_event(capped, cap_event, date=E, phase="open")
    assert capped.positions["X"] == pytest.approx(140.0)  # 100 + 20 x 2
    assert capped.locked["X"] == pytest.approx(140.0)  # capped at the position
    assert 0.0 <= capped.locked["X"] <= capped.positions["X"]


# ---------------------------------------------------------------------------
# (i) Reverse split: 100 -> 50 shares, avg_cost 10 -> 20, last_price 10 -> 20
# ---------------------------------------------------------------------------


def test_reverse_split_conserves_cost_and_scales_price_and_locks():
    event = _event(event_id="CA-REV", event_type="reverse_split", mult=0.5)
    state = _phased_state(event, eligible=100, current=100, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements["CA-REV"]
    assert float(rec["shares_added"]) == pytest.approx(-50.0)
    assert state.positions["X"] == pytest.approx(50.0)
    assert state.avg_cost["X"] == pytest.approx(20.0)
    assert state.last_prices["X"] == pytest.approx(20.0)
    assert _total_cost(state) == pytest.approx(1000.0)
    _assert_conserved(100, 10.0, state)
    assert mark(state, {})["stock_value"] == pytest.approx(1000.0)
    assert mark(state, {"X": 20.0})["stock_value"] == pytest.approx(1000.0)
    # The reverse split consolidates every share still held, not the
    # record-date quantity: a seller keeps avg_cost 20 on the reduced stake.
    sold = _phased_state(event, eligible=100, current=50, avg_cost=10.0, last_price=10.0)
    assert sold.positions["X"] == pytest.approx(25.0)
    assert sold.avg_cost["X"] == pytest.approx(20.0)
    assert _total_cost(sold) == pytest.approx(500.0)
    outsider = _phased_state(event, eligible=0, current=100, avg_cost=10.0, last_price=10.0)
    assert outsider.positions["X"] == pytest.approx(50.0)
    assert outsider.avg_cost["X"] == pytest.approx(20.0)
    assert outsider.last_prices["X"] == pytest.approx(20.0)
    assert _total_cost(outsider) == pytest.approx(1000.0)
    # All in-register locked shares consolidate by the multiplier.
    locked = LedgerState(
        positions={"X": 200.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(locked, event, date=R, phase="close")
    locked.locked["X"] = 100.0
    locked.lock_date = S1
    apply_event(locked, event, date=E, phase="open")
    assert locked.positions["X"] == pytest.approx(100.0)
    assert locked.locked["X"] == pytest.approx(50.0)
    assert locked.avg_cost["X"] == pytest.approx(20.0)
    assert 0.0 <= locked.locked["X"] <= locked.positions["X"]
    fully = LedgerState(
        positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(fully, event, date=R, phase="close")
    fully.locked["X"] = 100.0
    fully.lock_date = S1
    apply_event(fully, event, date=E, phase="open")
    assert fully.positions["X"] == pytest.approx(50.0)
    assert fully.locked["X"] == pytest.approx(50.0)
    assert fully.sellable_qty("X") == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# (j) Cash-dividend and delisting legs are unaffected
# ---------------------------------------------------------------------------


def test_cash_dividend_leg_leaves_cost_and_price_unchanged():
    event = _event(
        event_id="CA-CASH", event_type="cash_dividend", mult=float("nan"), cash=1.0, pay_date=P
    )
    state = _phased_state(event, eligible=100, current=50, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements["CA-CASH"]
    assert state.receivable == pytest.approx(100.0)  # 100 eligible x 1.00
    assert state.positions["X"] == pytest.approx(50.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert state.last_prices["X"] == pytest.approx(10.0)
    assert float(rec["shares_added"]) == pytest.approx(0.0)
    assert rec["applied"] is True and rec["paid"] is False
    _assert_conserved(50, 10.0, state)
    apply_event(state, event, date=E, phase="open")
    assert state.receivable == pytest.approx(100.0)
    apply_event(state, event, date=P, phase="open")
    assert state.cash == pytest.approx(100.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.positions["X"] == pytest.approx(50.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert state.last_prices["X"] == pytest.approx(10.0)
    assert "CA-CASH" in state.processed_events
    apply_event(state, event, date=P, phase="open")
    apply_event(state, event)
    assert state.cash == pytest.approx(100.0)
    assert state.positions["X"] == pytest.approx(50.0)
    assert state.avg_cost["X"] == pytest.approx(10.0)
    assert state.last_prices["X"] == pytest.approx(10.0)
    # A holder who sold everything after the record date still receives cash
    # on the record-date entitlement; no cost basis or price is touched.
    sold = _phased_state(event, eligible=100, current=0, avg_cost=10.0, last_price=10.0)
    assert sold.positions == {}
    assert sold.avg_cost == {}
    assert sold.last_prices["X"] == pytest.approx(10.0)
    assert sold.receivable == pytest.approx(100.0)
    apply_event(sold, event, date=P, phase="open")
    assert sold.cash == pytest.approx(100.0)
    assert sold.receivable == pytest.approx(0.0)


def test_combo_event_share_and_cash_legs_use_record_entitlement():
    event = _event(
        event_id="CA-COMBO",
        event_type="stock_bonus_cash_dividend",
        mult=1.5,
        cash=1.0,
        pay_date=P,
    )
    state = _phased_state(event, eligible=100, current=50, avg_cost=10.0, last_price=10.0)
    rec = state.entitlements["CA-COMBO"]
    # 50 remaining + 50 bonus shares (100 x 0.5); cost 500 spread over 100.
    assert float(rec["shares_added"]) == pytest.approx(50.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(5.0)
    assert state.last_prices["X"] == pytest.approx(10.0 / 1.5)
    assert state.receivable == pytest.approx(100.0)  # 100 eligible x 1.00
    assert _total_cost(state) == pytest.approx(500.0)
    _assert_conserved(50, 10.0, state)
    apply_event(state, event, date=P, phase="open")
    assert state.cash == pytest.approx(100.0)
    assert state.receivable == pytest.approx(0.0)
    assert state.positions["X"] == pytest.approx(100.0)
    assert state.avg_cost["X"] == pytest.approx(5.0)
    assert state.last_prices["X"] == pytest.approx(10.0 / 1.5)


def test_delisting_leg_is_unchanged_and_pays_once():
    event = _event(
        event_id="CA-DEL",
        event_type="delisting",
        mult=float("nan"),
        cash=0.0,
        settlement=8.0,
        pay_date=P,
    )
    state = LedgerState(
        cash=0.0,
        positions={"X": 100.0},
        avg_cost={"X": 10.0},
        last_prices={"X": 10.0},
        stale_days={"X": 2},
    )
    apply_event(state, event, date=R, phase="close")
    assert state.positions["X"] == pytest.approx(100.0)
    apply_event(state, event, date=E, phase="open")
    assert state.positions == {}
    assert state.locked == {}
    assert state.avg_cost == {}
    assert state.stale_days == {}
    assert state.receivable == pytest.approx(800.0)
    assert state.entitlements["CA-DEL"]["delisted_qty"] == pytest.approx(100.0)
    assert state.last_prices["X"] == pytest.approx(10.0)
    apply_event(state, event, date=E, phase="open")
    assert state.receivable == pytest.approx(800.0)
    apply_event(state, event, date=P, phase="open")
    assert state.cash == pytest.approx(800.0)
    assert state.receivable == pytest.approx(0.0)
    assert "CA-DEL" in state.processed_events
    apply_event(state, event, date=P, phase="open")
    apply_event(state, event)
    assert state.cash == pytest.approx(800.0)
    assert state.receivable == pytest.approx(0.0)
    # Partial holding after the record date: settlement follows held shares.
    part = LedgerState(
        cash=0.0, positions={"X": 100.0}, avg_cost={"X": 10.0}, last_prices={"X": 10.0}
    )
    apply_event(part, event, date=R, phase="close")
    part.positions["X"] = 50.0
    apply_event(part, event, date=E, phase="open")
    assert part.receivable == pytest.approx(400.0)
    assert part.positions == {}
    assert "X" not in part.avg_cost


# ---------------------------------------------------------------------------
# (k) Total book cost conservation over a hand-checked parameter matrix
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("last_price", [10.0, None])
@pytest.mark.parametrize("avg_cost", [7.5, 10.0])
@pytest.mark.parametrize("current", [0.0, 25.0, 50.0, 100.0, 150.0])
@pytest.mark.parametrize("eligible", [0.0, 50.0, 100.0, 150.0])
@pytest.mark.parametrize("mult", [0.5, 1.5, 2.0, 3.0])
def test_total_book_cost_conservation_matrix(mult, eligible, current, avg_cost, last_price):
    event = _event(event_id="CA-MATRIX", mult=mult)
    state = _phased_state(
        event, eligible=eligible, current=current, avg_cost=avg_cost, last_price=last_price
    )
    raw_qty = current + eligible * (mult - 1.0) if mult > 1.0 else current * mult
    expected_qty = round(raw_qty) if abs(raw_qty - round(raw_qty)) < 1e-8 else raw_qty
    actual_qty = float(state.positions.get("X", 0.0))
    assert actual_qty == pytest.approx(float(expected_qty), abs=1e-9)
    assert actual_qty >= 0.0
    assert state.locked == {}
    if current > 0.0 and expected_qty > 0.0:
        assert state.avg_cost["X"] == pytest.approx(
            current * avg_cost / expected_qty, rel=1e-12, abs=1e-12
        )
        assert _total_cost(state) == pytest.approx(current * avg_cost, rel=1e-9, abs=1e-9)
    elif current <= 0.0:
        # No old cost basis: bonus shares start without avg_cost.
        assert "X" not in state.avg_cost
        assert _total_cost(state) == 0.0
    if last_price is not None:
        assert state.last_prices["X"] == pytest.approx(last_price / mult)
    else:
        assert "X" not in state.last_prices
    rec = state.entitlements["CA-MATRIX"]
    assert float(rec["shares_added"]) == pytest.approx(actual_qty - current, abs=1e-9)


# ---------------------------------------------------------------------------
# Mark fallback behaviour when avg_cost or last_prices is missing
# ---------------------------------------------------------------------------


def test_avg_cost_fallback_is_preserved_when_last_price_missing():
    # avg_cost-only position still marks at avg cost and counts stale days.
    state = LedgerState(positions={"X": 100.0}, avg_cost={"X": 10.0})
    marked = mark(state, {})
    assert marked["positions"]["X"]["mark_price"] == pytest.approx(10.0)
    assert marked["stock_value"] == pytest.approx(1000.0)
    assert marked["stale_days"]["X"] == 1
    # With neither a last price nor an avg_cost, mark still refuses to zero.
    broken = LedgerState(positions={"X": 100.0})
    with pytest.raises(InputError, match="no reliable price"):
        mark(broken, {})
    # Unentitled split with no last price: avg_cost stays 10 and is the fallback.
    event = _event()
    no_price = _phased_state(
        event, eligible=0, current=100, avg_cost=10.0, last_price=None
    )
    assert no_price.positions["X"] == pytest.approx(100.0)
    assert no_price.avg_cost["X"] == pytest.approx(10.0)
    assert "X" not in no_price.last_prices
    fallback = mark(no_price, {})
    assert fallback["stock_value"] == pytest.approx(1000.0)
    assert fallback["stale_days"]["X"] == 1
    # Missing avg_cost does not block the split-adjusted last-price fallback.
    no_avg = _phased_state(
        event, eligible=100, current=100, avg_cost=None, last_price=10.0
    )
    assert no_avg.avg_cost == {}
    assert no_avg.positions["X"] == pytest.approx(200.0)
    assert no_avg.last_prices["X"] == pytest.approx(5.0)
    marked_no_avg = mark(no_avg, {})
    assert marked_no_avg["stock_value"] == pytest.approx(1000.0)
    assert marked_no_avg["stale_days"]["X"] == 1

