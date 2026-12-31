"""Hand-calculated tests for the synthetic events01 abnormal-event scenarios.

Every expected number in this file is derived by hand from the fixture prices,
fees (5 bps per side) and event dates; none of them is copied from engine
output.  The tests cover:

* snapshot self-consistency (membership, suspension, ex-rights limit prices,
  dividend/split/delisting rows) and isolated generation + ingest;
* A: suspended sell rejected, cash-constrained target buy, resumption sale,
  next period planned from the real book;
* B: limit-up open cannot buy, limit-down open cannot sell, later recovery;
* C: dividend record lock -> ex-date receivable -> pay-date cash, with no
  equity jump and no double counting;
* D: 2-for-1 stock bonus and delisting at settlement_price;
* E: five-period continuous account with period-by-period reconciliation;
* evidence artifacts written by run_event_scenarios() in an isolated root.

SYNTHETIC ENGINEERING VALIDATION ONLY -- no result here is evidence about real
securities or real trading performance.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.data.event_fixture import (
    ENTRY_DATES,
    SCENARIOS,
    SIGNAL_DATES,
    TIMELINE_END,
    build_events01_tables,
    generate_events01,
    events01_market,
    make_schedule,
    run_event_scenarios,
    run_scenarios,
)
from quantlab.data.ingest import ingest_snapshot, load_snapshot
from quantlab.data.validate import TABLE_ORDER, validate_tables

D = pd.Timestamp
BPS = 5.0
SCENARIO_KEYS = [spec["key"] for spec in SCENARIOS]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tables() -> dict[str, pd.DataFrame]:
    return build_events01_tables()


@pytest.fixture(scope="module")
def outputs(tables) -> dict[str, dict]:
    return run_scenarios(tables)


@pytest.fixture(scope="module")
def evidence(tmp_path_factory):
    root = tmp_path_factory.mktemp("events01_root")
    return run_event_scenarios(root=root)


def _nav(out: dict, date: str, field: str) -> float:
    frame = out["nav_daily"]
    sel = frame.loc[frame["date"] == D(date)]
    assert len(sel) == 1, f"expected exactly one nav_daily row on {date}"
    return float(sel.iloc[0][field])


def _pos(out: dict, date: str, symbol: str, field: str = "qty") -> float:
    frame = out["positions"]
    sel = frame.loc[(frame["date"] == D(date)) & (frame["symbol"] == symbol)]
    assert len(sel) == 1, f"expected one position row for {symbol} on {date}"
    return float(sel.iloc[0][field])


def _rows(out: dict, table: str, **eq) -> pd.DataFrame:
    frame = out[table]
    mask = pd.Series(True, index=frame.index)
    for key, value in eq.items():
        if key == "date":
            value = D(value)
        mask &= frame[key] == value
    return frame.loc[mask]


# ---------------------------------------------------------------------------
# Snapshot contract
# ---------------------------------------------------------------------------


def test_events01_tables_are_complete_and_self_consistent(tables):
    quality = validate_tables(tables)
    assert quality["ok"] is True
    assert quality["error_count"] == 0
    assert quality["warning_count"] == 0, quality["warnings"]
    assert list(tables) == list(TABLE_ORDER)
    assert [len(tables[name]) for name in TABLE_ORDER] == [109, 7, 740, 740, 3, 109, 7, 740]

    bars = tables["bars"]
    rules = tables["security_rules"]
    events = tables["events"]
    members = tables["members"]

    # --- suspension: A on 2/1, 2/2, 2/5, 2/6 only; resumes 2/7 -----------------
    a = bars.loc[bars["symbol"] == "A"]
    assert a.loc[a["status"] == "suspended", "date"].tolist() == [
        D("2024-02-01"), D("2024-02-02"), D("2024-02-05"), D("2024-02-06")
    ]
    assert a.loc[a["date"] == D("2024-02-07"), "status"].tolist() == ["normal"]
    suspended = a.loc[a["status"] == "suspended"]
    assert suspended["open"].tolist() == [10.0] * 4
    assert suspended["close"].tolist() == [10.0] * 4
    assert suspended["volume"].tolist() == [0] * 4
    assert suspended["turnover"].tolist() == [0.0] * 4
    a_susp_rules = rules.loc[(rules["symbol"] == "A") & (rules["date"].isin(suspended["date"]))]
    assert a_susp_rules["can_buy_open"].tolist() == [False] * 4
    assert a_susp_rules["can_sell_open"].tolist() == [False] * 4

    # --- membership: A out 2/1, B in 2/1, G out 5/1 ----------------------------
    mem = members.set_index("symbol")
    assert mem.loc["A", "out_date"] == D("2024-02-01")
    assert mem.loc["A", "in_date"] == D("2024-01-02")
    assert mem.loc["B", "in_date"] == D("2024-02-01")
    assert pd.isna(mem.loc["B", "out_date"])
    assert mem.loc["G", "out_date"] == D("2024-05-01")
    for symbol in ("C", "D", "E", "F"):
        assert mem.loc[symbol, "in_date"] == D("2024-01-02") and pd.isna(mem.loc[symbol, "out_date"])

    # --- C: limit-up open 11.00 on 2/1, normal on 2/2 --------------------------
    c_bar = bars.loc[(bars["symbol"] == "C") & (bars["date"] == D("2024-02-01"))].iloc[0]
    c_rule = rules.loc[(rules["symbol"] == "C") & (rules["date"] == D("2024-02-01"))].iloc[0]
    assert c_bar["open"] == c_bar["close"] == 11.00
    assert c_rule["limit_up"] == 11.00 and c_rule["limit_down"] == 9.00
    assert bool(c_rule["can_buy_open"]) is False
    assert bool(c_rule["can_sell_open"]) is True
    c_next = rules.loc[(rules["symbol"] == "C") & (rules["date"] == D("2024-02-02"))].iloc[0]
    assert c_next["limit_up"] == 12.10 and c_next["limit_down"] == 9.90
    assert bool(c_next["can_buy_open"]) is True
    assert bars.loc[(bars["symbol"] == "C") & (bars["date"] == D("2024-02-02")), "open"].iloc[0] == 11.00

    # --- D: limit-down open 9.00 on 3/1, normal from 3/4 -----------------------
    d_bar = bars.loc[(bars["symbol"] == "D") & (bars["date"] == D("2024-03-01"))].iloc[0]
    d_rule = rules.loc[(rules["symbol"] == "D") & (rules["date"] == D("2024-03-01"))].iloc[0]
    assert d_bar["open"] == d_bar["close"] == 9.00
    assert d_rule["limit_up"] == 11.00 and d_rule["limit_down"] == 9.00
    assert bool(d_rule["can_sell_open"]) is False
    assert bool(d_rule["can_buy_open"]) is True
    d_resume = rules.loc[(rules["symbol"] == "D") & (rules["date"] == D("2024-03-04"))].iloc[0]
    assert d_resume["limit_up"] == 9.90 and d_resume["limit_down"] == 8.10
    assert bool(d_resume["can_sell_open"]) is True

    # --- E: ex-dividend reference price 19.00 -> limits 20.90 / 17.10 --------
    e_prev = bars.loc[(bars["symbol"] == "E") & (bars["date"] == D("2024-03-29"))].iloc[0]
    e_ex = bars.loc[(bars["symbol"] == "E") & (bars["date"] == D("2024-04-01"))].iloc[0]
    e_rule = rules.loc[(rules["symbol"] == "E") & (rules["date"] == D("2024-04-01"))].iloc[0]
    assert e_prev["close"] == 20.00 and e_ex["open"] == e_ex["close"] == 19.00
    assert e_rule["limit_up"] == 20.90 and e_rule["limit_down"] == 17.10
    assert bool(e_rule["can_buy_open"]) is True and bool(e_rule["can_sell_open"]) is True

    # --- F: 2-for-1 ex-date reference price 15.00 -> limits 16.50 / 13.50 ----
    f_ex = bars.loc[(bars["symbol"] == "F") & (bars["date"] == D("2024-05-01"))].iloc[0]
    f_rule = rules.loc[(rules["symbol"] == "F") & (rules["date"] == D("2024-05-01"))].iloc[0]
    assert f_ex["open"] == f_ex["close"] == 15.00
    assert f_rule["limit_up"] == 16.50 and f_rule["limit_down"] == 13.50
    assert bool(f_rule["can_buy_open"]) is True and bool(f_rule["can_sell_open"]) is True

    # --- G: no bars / rules / exposures from 5/1 ------------------------------
    assert bars.loc[bars["symbol"] == "G", "date"].max() == D("2024-04-30")
    assert len(bars.loc[bars["symbol"] == "G"]) == 86
    assert len(rules.loc[rules["symbol"] == "G"]) == 86
    assert tables["exposures"].loc[tables["exposures"]["symbol"] == "G", "date"].max() == D("2024-04-30")

    # --- events table ----------------------------------------------------------
    ev = events.set_index("event_id")
    assert set(ev.index) == {
        "EVT-DIV-E-20240329", "EVT-SPLIT-F-20240430", "EVT-DELIST-G-20240430"
    }
    div = ev.loc["EVT-DIV-E-20240329"]
    assert div["symbol"] == "E" and div["type"] == "dividend"
    assert div["cash_per_share"] == 1.00
    assert pd.Timestamp(div["record_date"]) == D("2024-03-29")
    assert pd.Timestamp(div["effective_date"]) == D("2024-04-01")
    assert pd.Timestamp(div["pay_date"]) == D("2024-04-03")
    bonus = ev.loc["EVT-SPLIT-F-20240430"]
    assert bonus["symbol"] == "F" and bonus["type"] == "stock_bonus"
    assert bonus["share_multiplier"] == 2.0 and bonus["cash_per_share"] == 0.0
    assert pd.isna(bonus["settlement_price"])
    assert pd.Timestamp(bonus["record_date"]) == D("2024-04-30")
    assert pd.Timestamp(bonus["effective_date"]) == D("2024-05-01")
    assert pd.isna(bonus["pay_date"])
    delist = ev.loc["EVT-DELIST-G-20240430"]
    assert delist["type"] == "delisting" and delist["settlement_price"] == 6.50
    assert pd.Timestamp(delist["effective_date"]) == D("2024-05-01")
    assert pd.Timestamp(delist["pay_date"]) == D("2024-05-06")

    # --- every rule flag agrees with its bar and limit ------------------------
    merged = bars.merge(rules, on=["date", "symbol"], suffixes=("", "_rule"), validate="one_to_one")
    normal = merged["status"] == "normal"
    expected_buy = normal & (merged["open"] < merged["limit_up"] - 1e-9)
    expected_sell = normal & (merged["open"] > merged["limit_down"] + 1e-9)
    assert (merged["can_buy_open"].astype(bool) == expected_buy).all()
    assert (merged["can_sell_open"].astype(bool) == expected_sell).all()
    assert (merged["limit_down"] <= merged["limit_up"]).all()

    # --- schedule helper --------------------------------------------------------
    assert list(SIGNAL_DATES) == ["2024-01-02", "2024-01-31", "2024-02-29", "2024-03-29", "2024-04-30"]
    assert list(ENTRY_DATES) == ["2024-01-03", "2024-02-01", "2024-03-01", "2024-04-01", "2024-05-01"]
    sched5 = make_schedule(5)
    assert sched5["signal_date"].dt.strftime("%Y-%m-%d").tolist() == list(SIGNAL_DATES)
    assert sched5["entry_date"].dt.strftime("%Y-%m-%d").tolist() == list(ENTRY_DATES)
    assert sched5.iloc[-1]["next_entry_date"] == D(TIMELINE_END)
    sched3 = make_schedule(3)
    assert sched3.iloc[-1]["next_entry_date"] == D("2024-04-01")
    assert len(sched3) == 3
    with pytest.raises(ValueError):
        make_schedule(0)


def test_events01_generation_ingest_and_byte_reproducibility(tmp_path):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    raw_a = generate_events01(root_a)
    raw_b = generate_events01(root_b)
    assert raw_a == root_a / "data" / "raw" / "synthetic" / "events01"
    assert raw_b == root_b / "data" / "raw" / "synthetic" / "events01"

    # All tables and the data dictionary are byte-reproducible across roots.
    for name in TABLE_ORDER:
        assert (raw_a / f"{name}.csv").read_bytes() == (raw_b / f"{name}.csv").read_bytes(), name
    assert (raw_a / "_data_dictionary.md").read_bytes() == (raw_b / "_data_dictionary.md").read_bytes()

    manifest_a = json.loads((raw_a / "_manifest.json").read_text(encoding="utf-8"))
    manifest_b = json.loads((raw_b / "_manifest.json").read_text(encoding="utf-8"))
    assert manifest_a["is_synthetic"] is True
    assert manifest_a["source"] == "synthetic" and manifest_a["source_kind"] == "synthetic"
    assert manifest_a["snapshot"] == "events01"
    assert manifest_a["generator"] == "quantlab.data.event_fixture"
    assert manifest_a["counts"] == {
        "calendar": 109,
        "members": 7,
        "bars": 740,
        "security_rules": 740,
        "events": 3,
        "benchmark": 109,
        "fundamentals": 7,
        "exposures": 740,
    }
    assert manifest_a["validation"]["ok"] is True
    assert manifest_a["validation"]["error_count"] == 0
    assert manifest_a["validation"]["warning_count"] == 0
    assert [e["event_id"] for e in manifest_a["events"]] == [
        "EVT-DIV-E-20240329", "EVT-SPLIT-F-20240430", "EVT-DELIST-G-20240430"
    ]
    assert manifest_a["symbols"] == ["A", "B", "C", "D", "E", "F", "G"]
    # recorded SHA-256 must match the actual files
    for fname, info in manifest_a["files"].items():
        assert hashlib.sha256((raw_a / fname).read_bytes()).hexdigest() == info["sha256"], fname
    # everything except the wall-clock timestamp is reproducible
    del manifest_a["generated_at"]
    del manifest_b["generated_at"]
    assert manifest_a == manifest_b

    # ingest + load in the isolated root
    info = ingest_snapshot("synthetic", "events01", root=root_a)
    assert info["quality"]["ok"] is True
    assert info["quality"]["error_count"] == 0
    assert info["quality"]["warning_count"] == 0
    assert info["manifest"]["validation"]["ok"] is True
    assert info["manifest"]["row_counts"]["bars"] == 740
    assert info["manifest"]["row_counts"]["events"] == 3
    assert set(info["duckdb_views"]) == set(TABLE_ORDER)
    assert Path(info["duckdb"]).is_file()

    loaded = load_snapshot("synthetic", "events01", root=root_a)
    assert set(loaded) == set(TABLE_ORDER)
    assert len(loaded["bars"]) == 740
    assert loaded["bars"]["status"].value_counts().to_dict() == {"normal": 736, "suspended": 4}
    assert len(loaded["events"]) == 3
    assert loaded["members"].set_index("symbol").loc["A", "out_date"] == D("2024-02-01")
    assert loaded["security_rules"].loc[
        (loaded["security_rules"]["symbol"] == "C")
        & (loaded["security_rules"]["date"] == D("2024-02-01")),
        "can_buy_open",
    ].iloc[0] == False  # noqa: E712 - numpy bool

    # point-in-time cutoff: no future bars and no not-yet-effective events
    cut = load_snapshot("synthetic", "events01", date_cutoff="2024-03-29", root=root_a)
    assert cut["bars"]["date"].max() == D("2024-03-29")
    assert cut["events"].empty
    cut_ex = load_snapshot("synthetic", "events01", date_cutoff="2024-04-01", root=root_a)
    assert set(cut_ex["events"]["event_id"]) == {"EVT-DIV-E-20240329"}
    assert cut_ex["bars"]["date"].max() == D("2024-04-01")


# ---------------------------------------------------------------------------
# Scenario A
# ---------------------------------------------------------------------------


def test_scenario_a_suspended_sell_cash_cap_resume_and_next_period(outputs):
    out = outputs["A_suspended_sell"]
    trades = out["trades"]
    orders = out["orders"]
    rejects = out["rejects"]
    nav = out["nav_daily"]
    pos = out["positions"]
    m = out["monthly_returns"]
    cf = out["cashflows"]

    # 1/3: 95% of 100,000 at 10.00 -> 9,500 shares, fee 5 bps = 47.50
    t_jan3 = _rows(out, "trades", date="2024-01-03")
    assert len(t_jan3) == 1
    fill = t_jan3.iloc[0]
    assert (fill["symbol"], fill["side"], fill["fill_qty"], fill["fill_price"]) == ("A", "buy", 9500, 10.00)
    assert float(fill["notional"]) == pytest.approx(95_000.00)
    assert float(fill["fee"]) == pytest.approx(47.50)
    assert _nav(out, "2024-01-03", "cash") == pytest.approx(4_952.50)
    assert _nav(out, "2024-01-03", "equity") == pytest.approx(99_952.50)

    # 1/31 signal: target B=100%; NAV 99,952.50 / close 20.00 -> 4,900 shares requested.
    # 2/1 open: A suspended -> sell 9,500 rejected; cash is only 4,952.50.
    # Max affordable: floor(4,952.50 / (20.00 * 1.0005)) = 247 -> round lot 200 shares.
    assert int(math.floor(4_952.50 / (20.00 * (1.0 + BPS / 10_000.0)))) == 247
    assert 247 // 100 * 100 == 200
    t_feb1 = _rows(out, "trades", date="2024-02-01")
    assert len(t_feb1) == 1
    b_fill = t_feb1.iloc[0]
    assert (b_fill["symbol"], b_fill["side"], b_fill["fill_qty"], b_fill["fill_price"]) == ("B", "buy", 200, 20.00)
    assert float(b_fill["notional"]) == pytest.approx(4_000.00)
    assert float(b_fill["fee"]) == pytest.approx(2.00)
    # The unsold 95,000 of A was NOT treated as cash: only 200 of the 4,900 target shares filled.
    assert float(b_fill["notional"]) < 4_900 * 20.00
    assert _nav(out, "2024-02-01", "cash") == pytest.approx(950.50)
    assert _nav(out, "2024-02-01", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-02-01", "stock_value") == pytest.approx(99_000.00)  # 9,500*10 + 200*20
    assert _nav(out, "2024-02-01", "equity") == pytest.approx(99_950.50)

    # Rejects kept verbatim.
    assert len(rejects) == 2
    rej = rejects.set_index("symbol")
    assert rej.loc["A", "reason"] == "suspended"
    assert float(rej.loc["A", "requested_qty"]) == pytest.approx(9_500.0)
    assert float(rej.loc["A", "rejected_qty"]) == pytest.approx(9_500.0)
    assert rej.loc["B", "reason"] == "insufficient_cash"
    assert float(rej.loc["B", "requested_qty"]) == pytest.approx(4_900.0)
    assert float(rej.loc["B", "rejected_qty"]) == pytest.approx(4_700.0)
    ord_feb1 = orders.loc[orders["execution_date"] == D("2024-02-01")].set_index("symbol")
    assert ord_feb1.loc["A", "status"] == "rejected"
    assert ord_feb1.loc["B", "status"] == "partial"
    assert float(ord_feb1.loc["B", "filled_qty"]) == pytest.approx(200.0)

    # A stays held through suspension; stale days 1,2,3,4 then reset on 2/7.
    for day, expected in [("2024-02-01", 1), ("2024-02-02", 2), ("2024-02-05", 3), ("2024-02-06", 4), ("2024-02-07", 0)]:
        assert _pos(out, day, "A", "stale_days") == expected, day
        assert _pos(out, day, "A", "mark_price") == pytest.approx(10.00), day
    assert _pos(out, "2024-02-29", "A") == 9_500.0
    assert _pos(out, "2024-02-29", "B") == 200.0
    assert _nav(out, "2024-02-29", "equity") == pytest.approx(99_950.50)

    # 2/29 signal uses the real book (A 9,500, B 200), so B is topped up by 4,700, not 4,900.
    ord_mar1 = orders.loc[orders["execution_date"] == D("2024-03-01")].set_index("symbol")
    assert ord_mar1.loc["A", "side"] == "sell" and float(ord_mar1.loc["A", "requested_qty"]) == pytest.approx(9_500.0)
    assert ord_mar1.loc["B", "side"] == "buy" and float(ord_mar1.loc["B", "requested_qty"]) == pytest.approx(4_700.0)
    assert ord_mar1.loc["A", "status"] == "filled" and ord_mar1.loc["B", "status"] == "filled"
    a_sells = trades.loc[(trades["symbol"] == "A") & (trades["side"] == "sell")]
    assert len(a_sells) == 1
    assert a_sells.iloc[0]["date"] == D("2024-03-01")
    assert int(a_sells.iloc[0]["fill_qty"]) == 9_500
    assert float(a_sells.iloc[0]["fee"]) == pytest.approx(47.50)

    # 3/1 close: cash 950.50 + 95,000 - 47.50 - 94,000 - 47.00 = 1,856.00.
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(1_856.00)
    assert _nav(out, "2024-03-01", "equity") == pytest.approx(99_856.00)
    assert _pos(out, "2024-03-01", "B") == 4_900.0
    assert not ((pos["symbol"] == "A") & (pos["date"] == D("2024-03-01"))).any()

    # Terminal open 4/1 and monthly chain.
    term = out["terminal_open"].iloc[0]
    assert float(term["equity"]) == pytest.approx(99_856.00)
    assert m["start_equity"].tolist() == pytest.approx([100_000.00, 99_952.50, 99_950.50])
    assert m["end_equity"].tolist() == pytest.approx([99_952.50, 99_950.50, 99_856.00])
    assert m["fees"].tolist() == pytest.approx([47.50, 2.00, 94.50])
    assert m["return"].tolist() == pytest.approx(
        [-47.50 / 100_000.0, -2.00 / 99_952.50, -94.50 / 99_950.50]
    )
    assert m["gross_return"].tolist() == pytest.approx([0.0, 0.0, 0.0])
    assert math.prod(1.0 + m["return"]) == pytest.approx(99_856.00 / 100_000.0)

    # Fees and cashflow reconciliation.
    assert float(trades["fee"].sum()) == pytest.approx(144.00)
    assert float(cf["amount"].sum()) == pytest.approx(1_856.00)
    assert float(cf["amount"].sum()) == pytest.approx(float(term["cash"]))
    assert float(cf["fee"].sum()) == pytest.approx(144.00)
    buys = cf.loc[cf["cashflow_type"] == "trade_buy", "amount"].sum()
    sells = cf.loc[cf["cashflow_type"] == "trade_sell", "amount"].sum()
    assert float(buys) == pytest.approx(-(95_047.50 + 4_002.00 + 94_047.00))
    assert float(sells) == pytest.approx(94_952.50)
    feb1_buy_cf = cf.loc[(cf["date"] == D("2024-02-01")) & (cf["cashflow_type"] == "trade_buy")].iloc[0]
    assert float(feb1_buy_cf["cash_after"]) == pytest.approx(950.50)


# ---------------------------------------------------------------------------
# Scenario B
# ---------------------------------------------------------------------------


def test_scenario_b_limit_up_buy_block_and_limit_down_sell_block(outputs):
    out = outputs["B_limit_blocks"]
    trades = out["trades"]
    orders = out["orders"]
    rejects = out["rejects"]
    m = out["monthly_returns"]

    # 1/3: C 2,200 and D 2,200 at 10.00; fees 11.00 each; cash 5,978.00.
    t_jan3 = _rows(out, "trades", date="2024-01-03")
    assert t_jan3["symbol"].tolist() == ["C", "D"]
    assert t_jan3["fill_qty"].tolist() == [2_200, 2_200]
    assert t_jan3["fill_price"].tolist() == pytest.approx([10.00, 10.00])
    assert t_jan3["fee"].tolist() == pytest.approx([11.00, 11.00])
    assert _nav(out, "2024-01-03", "cash") == pytest.approx(5_978.00)
    assert _nav(out, "2024-01-03", "equity") == pytest.approx(49_978.00)

    # 2/1 open: C opens at limit-up 11.00 -> target buy 1,700 rejected; D sell 1,800 fills.
    assert _nav(out, "2024-02-01", "cash") == pytest.approx(23_969.00)
    assert _nav(out, "2024-02-01", "equity") == pytest.approx(52_169.00)
    assert _pos(out, "2024-02-01", "C") == 2_200.0
    assert _pos(out, "2024-02-01", "D") == 400.0
    ord_feb1 = orders.loc[orders["execution_date"] == D("2024-02-01")].set_index("symbol")
    assert ord_feb1.loc["C", "status"] == "rejected"
    assert ord_feb1.loc["C", "reason"] == "cannot_buy_open"
    assert float(ord_feb1.loc["C", "requested_qty"]) == pytest.approx(1_700.0)
    assert float(ord_feb1.loc["D", "filled_qty"]) == pytest.approx(1_800.0)
    assert len(_rows(out, "trades", date="2024-02-01")) == 1  # only the D sell filled
    d_sell = _rows(out, "trades", date="2024-02-01").iloc[0]
    assert (d_sell["symbol"], d_sell["side"], int(d_sell["fill_qty"])) == ("D", "sell", 1_800)
    assert float(d_sell["fee"]) == pytest.approx(9.00)

    # 3/1 open: D opens at limit-down 9.00 -> sell 400 rejected; C (normal 11.00) buy 1,500 fills.
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(7_460.75)
    assert _nav(out, "2024-03-01", "equity") == pytest.approx(51_760.75)
    assert _pos(out, "2024-03-01", "C") == 3_700.0
    assert _pos(out, "2024-03-01", "D") == 400.0
    assert _pos(out, "2024-03-01", "D", "mark_price") == pytest.approx(9.00)
    ord_mar1 = orders.loc[orders["execution_date"] == D("2024-03-01")].set_index("symbol")
    assert ord_mar1.loc["D", "status"] == "rejected"
    assert ord_mar1.loc["D", "reason"] == "cannot_sell_open"
    assert float(ord_mar1.loc["D", "rejected_qty"]) == pytest.approx(400.0)
    assert ord_mar1.loc["C", "status"] == "filled"
    assert float(ord_mar1.loc["C", "filled_qty"]) == pytest.approx(1_500.0)
    c_fill = _rows(out, "trades", date="2024-03-01").iloc[0]
    assert (c_fill["symbol"], c_fill["side"]) == ("C", "buy")
    assert float(c_fill["fill_price"]) == pytest.approx(11.00)
    assert float(c_fill["fee"]) == pytest.approx(8.25)

    # Reject detail: exactly one cannot_buy_open and one cannot_sell_open.
    assert len(rejects) == 2
    rej = rejects.set_index("symbol")
    assert rej.loc["C", "reason"] == "cannot_buy_open"
    assert rej.loc["C", "date"] == D("2024-02-01")
    assert float(rej.loc["C", "rejected_qty"]) == pytest.approx(1_700.0)
    assert rej.loc["D", "reason"] == "cannot_sell_open"
    assert rej.loc["D", "date"] == D("2024-03-01")
    assert float(rej.loc["D", "rejected_qty"]) == pytest.approx(400.0)

    # 4/1: D recovers and sells 400 at 9.00; C is held.
    t_apr1 = _rows(out, "trades", date="2024-04-01")
    assert len(t_apr1) == 1
    d_apr = t_apr1.iloc[0]
    assert (d_apr["symbol"], d_apr["side"], int(d_apr["fill_qty"]), float(d_apr["fill_price"])) == ("D", "sell", 400, 9.00)
    assert float(d_apr["fee"]) == pytest.approx(1.80)
    assert _nav(out, "2024-04-01", "cash") == pytest.approx(11_058.95)
    assert _nav(out, "2024-04-01", "equity") == pytest.approx(51_758.95)
    assert _pos(out, "2024-04-01", "C") == 3_700.0
    assert not ((out["positions"]["symbol"] == "D") & (out["positions"]["date"] == D("2024-04-01"))).any()

    # Terminal, fees, and period-boundary attribution.
    assert float(out["terminal_open"].iloc[0]["equity"]) == pytest.approx(51_758.95)
    assert float(trades["fee"].sum()) == pytest.approx(41.05)
    assert m["start_equity"].tolist() == pytest.approx([50_000.00, 52_178.00, 51_769.00, 51_760.75])
    assert m["end_equity"].tolist() == pytest.approx([52_178.00, 51_769.00, 51_760.75, 51_758.95])
    assert m["fees"].tolist() == pytest.approx([22.00, 9.00, 8.25, 1.80])
    # P0 W_end includes the 2/1 C limit-up mark-up (+2,200); P1 W_end includes the 3/1 D limit-down (-400).
    assert float(m.loc[0, "gross_return"]) == pytest.approx(2_200.00 / 50_000.00)
    assert float(m.loc[1, "end_equity"]) - float(m.loc[1, "start_equity"]) + float(m.loc[1, "fees"]) == pytest.approx(-400.00)
    assert float(m.loc[2, "gross_return"]) == pytest.approx(0.0)
    assert float(m.loc[3, "gross_return"]) == pytest.approx(0.0)
    assert math.prod(1.0 + m["return"]) == pytest.approx(51_758.95 / 50_000.0)
    # Equity bridge: fees + D loss - C gain.
    assert 50_000.00 - 41.05 - 400.00 + 2_200.00 == pytest.approx(51_758.95)
    assert float(out["cashflows"]["amount"].sum()) == pytest.approx(11_058.95)


# ---------------------------------------------------------------------------
# Scenario C: dividend lifecycle
# ---------------------------------------------------------------------------


def test_scenario_c_dividend_phases_and_no_double_counting(outputs):
    out = outputs["C_dividend"]
    trades = out["trades"]
    cf = out["cashflows"]
    nav = out["nav_daily"]
    m = out["monthly_returns"]

    # 1/3: E 4,500 shares at 20.00, fee 45.00.
    assert len(trades) == 1
    fill = trades.iloc[0]
    assert (fill["symbol"], fill["side"], int(fill["fill_qty"]), float(fill["fill_price"])) == ("E", "buy", 4_500, 20.00)
    assert float(fill["notional"]) == pytest.approx(90_000.00)
    assert float(fill["fee"]) == pytest.approx(45.00)
    assert _nav(out, "2024-01-03", "cash") == pytest.approx(9_955.00)
    assert _nav(out, "2024-01-03", "equity") == pytest.approx(99_955.00)

    # Record date close 3/29: shares locked, no receivable yet.
    assert _nav(out, "2024-03-29", "cash") == pytest.approx(9_955.00)
    assert _nav(out, "2024-03-29", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-03-29", "stock_value") == pytest.approx(90_000.00)
    assert _nav(out, "2024-03-29", "equity") == pytest.approx(99_955.00)
    record = cf.loc[
        (cf["cashflow_type"] == "event_record") & (cf["event_id"] == "EVT-DIV-E-20240329")
    ]
    assert len(record) == 1
    assert record.iloc[0]["event_id"] == "EVT-DIV-E-20240329"
    assert record.iloc[0]["date"] == D("2024-03-29")
    assert "eligible_qty=4500" in str(record.iloc[0]["note"])

    # Ex-date 4/1: price 20.00 -> 19.00, receivable +4,500; equity unchanged.
    assert _nav(out, "2024-04-01", "cash") == pytest.approx(9_955.00)
    assert _nav(out, "2024-04-01", "receivable") == pytest.approx(4_500.00)
    assert _nav(out, "2024-04-01", "stock_value") == pytest.approx(85_500.00)
    assert _nav(out, "2024-04-01", "equity") == pytest.approx(99_955.00)
    assert _pos(out, "2024-04-01", "E") == 4_500.0
    assert _pos(out, "2024-04-01", "E", "mark_price") == pytest.approx(19.00)
    assert _nav(out, "2024-04-02", "cash") == pytest.approx(9_955.00)
    assert _nav(out, "2024-04-02", "receivable") == pytest.approx(4_500.00)

    # Pay date 4/3: receivable -> cash; no equity jump.
    assert _nav(out, "2024-04-03", "cash") == pytest.approx(14_455.00)
    assert _nav(out, "2024-04-03", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-04-03", "stock_value") == pytest.approx(85_500.00)
    assert _nav(out, "2024-04-03", "equity") == pytest.approx(99_955.00)
    assert _nav(out, "2024-04-03", "equity") == pytest.approx(_nav(out, "2024-04-02", "equity"))

    # The dividend is recognised exactly once: one receivable row, one payment row.
    div_recv = cf.loc[cf["cashflow_type"] == "dividend_receivable"]
    div_pay = cf.loc[cf["cashflow_type"] == "dividend_payment"]
    assert len(div_recv) == 1 and len(div_pay) == 1
    assert div_recv.iloc[0]["date"] == D("2024-04-01")
    assert float(div_recv.iloc[0]["amount"]) == pytest.approx(0.0)
    assert float(div_recv.iloc[0]["receivable_delta"]) == pytest.approx(4_500.00)
    assert float(div_recv.iloc[0]["cash_after"]) == pytest.approx(9_955.00)
    assert float(div_recv.iloc[0]["receivable_after"]) == pytest.approx(4_500.00)
    assert div_pay.iloc[0]["date"] == D("2024-04-03")
    assert float(div_pay.iloc[0]["amount"]) == pytest.approx(4_500.00)
    assert float(div_pay.iloc[0]["receivable_delta"]) == pytest.approx(-4_500.00)
    assert float(div_pay.iloc[0]["cash_after"]) == pytest.approx(14_455.00)
    assert float(div_pay.iloc[0]["receivable_after"]) == pytest.approx(0.0)
    assert int((cf["cashflow_type"] == "dividend_payment").sum()) == 1
    assert float(cf["amount"].sum()) == pytest.approx(14_455.00)
    assert float(out["terminal_open"].iloc[0]["cash"]) == pytest.approx(14_455.00)

    # Identity holds on every close and every open mark; no jump on ex or pay date.
    for frame in (nav, out["open_equity_marks"]):
        err = (
            frame["cash"].astype(float)
            + frame["receivable"].astype(float)
            + frame["stock_value"].astype(float)
            - frame["equity"].astype(float)
        ).abs()
        assert float(err.max()) <= 1e-9
    assert _nav(out, "2024-04-01", "equity") == pytest.approx(_nav(out, "2024-03-29", "equity"))

    # Terminal and monthly returns: only the entry fee reduces equity.
    assert float(out["terminal_open"].iloc[0]["equity"]) == pytest.approx(99_955.00)
    assert m["return"].tolist() == pytest.approx([-45.00 / 100_000.0, 0.0, 0.0, 0.0, 0.0])
    assert m["fees"].tolist() == pytest.approx([45.00, 0.0, 0.0, 0.0, 0.0])
    assert float(trades["fee"].sum()) == pytest.approx(45.00)


# ---------------------------------------------------------------------------
# Scenario D: stock bonus and delisting
# ---------------------------------------------------------------------------


def test_scenario_d_stock_bonus_and_delisting_settlement(outputs):
    # ---- 2-for-1 stock bonus (F) ---------------------------------------------
    split = outputs["D_split"]
    strades = split["trades"]
    scf = split["cashflows"]
    snav = split["nav_daily"]
    m = split["monthly_returns"]

    assert len(strades) == 1
    fill = strades.iloc[0]
    assert (fill["symbol"], fill["side"], int(fill["fill_qty"]), float(fill["fill_price"])) == ("F", "buy", 3_000, 30.00)
    assert float(fill["notional"]) == pytest.approx(90_000.00)
    assert float(fill["fee"]) == pytest.approx(45.00)
    assert float(split["terminal_open"].iloc[0]["equity"]) == pytest.approx(99_955.00)

    # Before ex-date: 3,000 shares at 30.00; after: 6,000 shares at 15.00; equity unchanged.
    assert _pos(split, "2024-04-30", "F") == 3_000.0
    assert _pos(split, "2024-04-30", "F", "mark_price") == pytest.approx(30.00)
    assert _pos(split, "2024-05-01", "F") == 6_000.0
    assert _pos(split, "2024-05-01", "F", "mark_price") == pytest.approx(15.00)
    assert _pos(split, "2024-05-01", "F", "market_value") == pytest.approx(90_000.00)
    assert _nav(split, "2024-05-01", "equity") == pytest.approx(99_955.00)
    assert _nav(split, "2024-05-01", "equity") == pytest.approx(_nav(split, "2024-04-30", "equity"))
    assert _nav(split, "2024-05-01", "cash") == pytest.approx(9_955.00)
    assert _pos(split, "2024-05-30", "F") == 6_000.0
    assert _pos(split, "2024-05-30", "F", "mark_price") == pytest.approx(15.00)

    share_adj = scf.loc[scf["cashflow_type"] == "share_adjustment"]
    assert len(share_adj) == 1
    assert share_adj.iloc[0]["event_id"] == "EVT-SPLIT-F-20240430"
    assert share_adj.iloc[0]["date"] == D("2024-05-01")
    assert float(share_adj.iloc[0]["shares_delta"]) == pytest.approx(3_000.00)
    assert float(share_adj.iloc[0]["amount"]) == pytest.approx(0.0)
    assert float(scf["amount"].sum()) == pytest.approx(9_955.00)
    assert not scf["cashflow_type"].isin(["dividend_payment", "delisting_settlement"]).any()
    # Record-date lock for F (400? no: standalone F strategy holds 3,000 shares).
    f_record = scf.loc[(scf["cashflow_type"] == "event_record") & (scf["event_id"] == "EVT-SPLIT-F-20240430")]
    assert len(f_record) == 1 and f_record.iloc[0]["date"] == D("2024-04-30")
    assert "eligible_qty=3000" in str(f_record.iloc[0]["note"])
    assert m["return"].tolist() == pytest.approx([-45.00 / 100_000.0, 0.0, 0.0, 0.0, 0.0])
    assert m["end_equity"].tolist() == pytest.approx([99_955.00] * 5)

    # ---- delisting at settlement_price 6.50 (G) --------------------------------
    dl = outputs["D_delisting"]
    dtrades = dl["trades"]
    dcf = dl["cashflows"]
    dnav = dl["nav_daily"]
    dpos = dl["positions"]
    dm = dl["monthly_returns"]

    assert len(dtrades) == 1
    dfill = dtrades.iloc[0]
    assert (dfill["symbol"], dfill["side"], int(dfill["fill_qty"]), float(dfill["fill_price"])) == ("G", "buy", 11_200, 8.00)
    assert float(dfill["notional"]) == pytest.approx(89_600.00)
    assert float(dfill["fee"]) == pytest.approx(44.80)
    assert _nav(dl, "2024-01-03", "cash") == pytest.approx(10_355.20)
    assert _nav(dl, "2024-01-03", "equity") == pytest.approx(99_955.20)

    assert _pos(dl, "2024-04-30", "G") == 11_200.0
    assert _nav(dl, "2024-04-30", "equity") == pytest.approx(99_955.20)
    assert _nav(dl, "2024-04-30", "stock_value") == pytest.approx(89_600.00)

    # Effective date 5/1: shares removed, receivable 11,200 * 6.50 = 72,800; loss 16,800.
    assert not ((dpos["symbol"] == "G") & (dpos["date"] >= D("2024-05-01"))).any()
    assert _nav(dl, "2024-05-01", "cash") == pytest.approx(10_355.20)
    assert _nav(dl, "2024-05-01", "receivable") == pytest.approx(72_800.00)
    assert _nav(dl, "2024-05-01", "stock_value") == pytest.approx(0.0)
    assert _nav(dl, "2024-05-01", "equity") == pytest.approx(83_155.20)
    assert _nav(dl, "2024-04-30", "equity") - _nav(dl, "2024-05-01", "equity") == pytest.approx(16_800.00)
    assert _nav(dl, "2024-05-02", "receivable") == pytest.approx(72_800.00)
    assert _nav(dl, "2024-05-02", "cash") == pytest.approx(10_355.20)

    # Pay date 5/6: receivable -> cash, equity unchanged.
    assert _nav(dl, "2024-05-06", "cash") == pytest.approx(83_155.20)
    assert _nav(dl, "2024-05-06", "receivable") == pytest.approx(0.0)
    assert _nav(dl, "2024-05-06", "equity") == pytest.approx(83_155.20)
    assert _nav(dl, "2024-05-06", "equity") == pytest.approx(_nav(dl, "2024-05-02", "equity"))
    assert float(dl["terminal_open"].iloc[0]["equity"]) == pytest.approx(83_155.20)
    assert float(dl["terminal_open"].iloc[0]["cash"]) == pytest.approx(83_155.20)

    assert float(dcf.loc[dcf["cashflow_type"] == "delisting_removal", "shares_delta"].sum()) == pytest.approx(-11_200.00)
    assert float(dcf.loc[dcf["cashflow_type"] == "delisting_receivable", "receivable_delta"].sum()) == pytest.approx(72_800.00)
    assert float(dcf.loc[dcf["cashflow_type"] == "delisting_settlement", "amount"].sum()) == pytest.approx(72_800.00)
    assert int((dcf["cashflow_type"] == "delisting_settlement").sum()) == 1
    assert float(dcf["amount"].sum()) == pytest.approx(83_155.20)

    # The delisting loss falls into P3's W_end (4/1 -> 5/1 open); P4 is flat.
    assert dm["start_equity"].tolist() == pytest.approx([100_000.00, 99_955.20, 99_955.20, 99_955.20, 83_155.20])
    assert dm["end_equity"].tolist() == pytest.approx([99_955.20, 99_955.20, 99_955.20, 83_155.20, 83_155.20])
    assert float(dm.loc[3, "return"]) == pytest.approx(83_155.20 / 99_955.20 - 1.0)
    assert float(dm.loc[4, "return"]) == pytest.approx(0.0)
    assert dm["fees"].tolist() == pytest.approx([44.80, 0.0, 0.0, 0.0, 0.0])
    assert math.prod(1.0 + dm["return"]) == pytest.approx(83_155.20 / 100_000.0)
    for frame in (dnav, dl["open_equity_marks"]):
        err = (
            frame["cash"].astype(float)
            + frame["receivable"].astype(float)
            + frame["stock_value"].astype(float)
            - frame["equity"].astype(float)
        ).abs()
        assert float(err.max()) <= 1e-9


# ---------------------------------------------------------------------------
# Scenario E: continuous multi-period account
# ---------------------------------------------------------------------------


def test_scenario_e_continuous_account_reconciles(outputs):
    out = outputs["E_continuous"]
    orders = out["orders"]
    trades = out["trades"]
    rejects = out["rejects"]
    cf = out["cashflows"]
    nav = out["nav_daily"]
    pos = out["positions"]
    m = out["monthly_returns"]

    assert len(orders) == 18
    assert len(trades) == 15
    assert len(rejects) == 4
    assert orders["status"].value_counts().to_dict() == {"filled": 14, "rejected": 3, "partial": 1}

    # Reject rows in chronological / order-id order.
    reject_tuples = [
        (
            pd.Timestamp(r.date).strftime("%Y-%m-%d"),
            str(r.symbol),
            str(r.side),
            float(r.rejected_qty),
            str(r.reason),
        )
        for r in rejects.itertuples(index=False)
    ]
    assert reject_tuples == [
        ("2024-02-01", "A", "sell", 3_000.0, "suspended"),
        ("2024-02-01", "B", "buy", 200.0, "insufficient_cash"),
        ("2024-02-01", "C", "buy", 1_400.0, "cannot_buy_open"),
        ("2024-03-01", "D", "sell", 900.0, "cannot_sell_open"),
    ]

    # ---- P0: initial build on 1/3 ---------------------------------------------
    t0 = _rows(out, "trades", date="2024-01-03")
    assert t0["symbol"].tolist() == ["A", "D", "E", "F", "G"]
    assert t0["fill_qty"].tolist() == [3_000, 2_000, 1_000, 500, 1_200]
    assert t0["notional"].tolist() == pytest.approx([30_000.0, 20_000.0, 20_000.0, 15_000.0, 9_600.0])
    assert t0["fee"].tolist() == pytest.approx([15.00, 10.00, 10.00, 7.50, 4.80])
    assert _nav(out, "2024-01-03", "cash") == pytest.approx(5_352.70)
    assert _nav(out, "2024-01-03", "equity") == pytest.approx(99_952.70)

    # ---- 2/1: A suspended sell rejected, C limit-up buy rejected, B capped ----
    assert _nav(out, "2024-02-01", "cash") == pytest.approx(1_334.70)
    assert _nav(out, "2024-02-01", "equity") == pytest.approx(99_934.70)
    ord_feb1 = orders.loc[orders["execution_date"] == D("2024-02-01")].set_index("symbol")
    assert ord_feb1.loc["A", "status"] == "rejected" and ord_feb1.loc["A", "reason"] == "suspended"
    assert ord_feb1.loc["B", "status"] == "partial"
    assert float(ord_feb1.loc["B", "filled_qty"]) == pytest.approx(1_000.0)
    assert float(ord_feb1.loc["B", "rejected_qty"]) == pytest.approx(200.0)
    assert ord_feb1.loc["C", "status"] == "rejected" and ord_feb1.loc["C", "reason"] == "cannot_buy_open"
    for symbol in ("D", "E", "F"):
        assert ord_feb1.loc[symbol, "status"] == "filled"
    assert _pos(out, "2024-02-01", "A") == 3_000.0
    assert _pos(out, "2024-02-01", "B") == 1_000.0
    assert not ((pos["symbol"] == "C") & (pos["date"] == D("2024-02-01"))).any()
    assert _pos(out, "2024-02-01", "D") == 900.0
    assert _pos(out, "2024-02-01", "E") == 900.0
    assert _pos(out, "2024-02-01", "F") == 400.0
    assert _pos(out, "2024-02-01", "G") == 1_200.0

    # ---- P1 ends at 3/1 open with D's limit-down mark-down; P2 starts from real book
    feb29_positions = pos.loc[pos["date"] == D("2024-02-29")].set_index("symbol")["qty"].to_dict()
    assert feb29_positions == {"A": 3_000.0, "B": 1_000.0, "D": 900.0, "E": 900.0, "F": 400.0, "G": 1_200.0}
    ord_mar1 = orders.loc[orders["execution_date"] == D("2024-03-01")].set_index("symbol")
    assert ord_mar1.loc["A", "side"] == "sell" and float(ord_mar1.loc["A", "requested_qty"]) == pytest.approx(3_000.0)
    assert ord_mar1.loc["A", "status"] == "filled"
    assert ord_mar1.loc["D", "side"] == "sell" and float(ord_mar1.loc["D", "requested_qty"]) == pytest.approx(900.0)
    assert ord_mar1.loc["D", "status"] == "rejected" and ord_mar1.loc["D", "reason"] == "cannot_sell_open"
    assert ord_mar1.loc["B", "side"] == "buy" and float(ord_mar1.loc["B", "requested_qty"]) == pytest.approx(200.0)
    assert ord_mar1.loc["C", "side"] == "buy" and float(ord_mar1.loc["C", "requested_qty"]) == pytest.approx(1_300.0)
    assert _nav(out, "2024-03-01", "cash") == pytest.approx(13_010.55)
    assert _nav(out, "2024-03-01", "equity") == pytest.approx(99_010.55)
    assert _pos(out, "2024-03-01", "D") == 900.0
    assert _pos(out, "2024-03-01", "D", "mark_price") == pytest.approx(9.00)
    assert not ((pos["symbol"] == "A") & (pos["date"] == D("2024-03-01"))).any()

    # ---- 4/1: D and E sold (E on ex-date after record lock); B topped up ----
    assert _nav(out, "2024-04-01", "receivable") == pytest.approx(900.00)
    assert _nav(out, "2024-04-01", "cash") == pytest.approx(34_195.95)
    assert _nav(out, "2024-04-01", "equity") == pytest.approx(98_995.95)
    assert _nav(out, "2024-04-03", "cash") == pytest.approx(35_095.95)
    assert _nav(out, "2024-04-03", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-04-03", "equity") == pytest.approx(98_995.95)
    e_record = cf.loc[(cf["cashflow_type"] == "event_record") & (cf["event_id"] == "EVT-DIV-E-20240329")]
    assert len(e_record) == 1 and "eligible_qty=900" in str(e_record.iloc[0]["note"])
    # E was trimmed by 100 shares on 2/1 (at 20.00) and sold 900 on the 4/1 ex-date (at 19.00).
    e_sell = trades.loc[(trades["symbol"] == "E") & (trades["side"] == "sell")]
    assert len(e_sell) == 2
    e_feb = e_sell.loc[e_sell["date"] == D("2024-02-01")].iloc[0]
    assert int(e_feb["fill_qty"]) == 100 and float(e_feb["fill_price"]) == pytest.approx(20.00)
    e_apr1 = e_sell.loc[e_sell["date"] == D("2024-04-01")].iloc[0]
    assert int(e_apr1["fill_qty"]) == 900
    assert float(e_apr1["fill_price"]) == pytest.approx(19.00)
    div_pay = cf.loc[cf["cashflow_type"] == "dividend_payment"]
    assert len(div_pay) == 1
    assert float(div_pay.iloc[0]["amount"]) == pytest.approx(900.00)
    assert div_pay.iloc[0]["date"] == D("2024-04-03")

    # ---- 4/30 signal generates no orders; 5/1 split + delisting; 5/6 settlement ----
    assert len(orders.loc[orders["execution_date"] == D("2024-05-01")]) == 0
    assert _nav(out, "2024-04-30", "equity") == pytest.approx(98_995.95)
    assert _pos(out, "2024-05-01", "F") == 800.0
    assert _pos(out, "2024-05-01", "F", "mark_price") == pytest.approx(15.00)
    assert not ((pos["symbol"] == "G") & (pos["date"] >= D("2024-05-01"))).any()
    assert _nav(out, "2024-05-01", "cash") == pytest.approx(35_095.95)
    assert _nav(out, "2024-05-01", "receivable") == pytest.approx(7_800.00)
    assert _nav(out, "2024-05-01", "equity") == pytest.approx(97_195.95)
    assert _nav(out, "2024-05-06", "cash") == pytest.approx(42_895.95)
    assert _nav(out, "2024-05-06", "receivable") == pytest.approx(0.0)
    assert _nav(out, "2024-05-06", "equity") == pytest.approx(97_195.95)

    # ---- terminal, monthly chain, fees and cashflows ---------------------------
    term = out["terminal_open"].iloc[0]
    assert float(term["equity"]) == pytest.approx(97_195.95)
    assert float(term["cash"]) == pytest.approx(42_895.95)
    assert float(term["receivable"]) == pytest.approx(0.0)
    assert m["start_equity"].tolist() == pytest.approx(
        [100_000.00, 99_952.70, 99_034.70, 99_010.55, 97_195.95]
    )
    assert m["end_equity"].tolist() == pytest.approx(
        [99_952.70, 99_034.70, 99_010.55, 97_195.95, 97_195.95]
    )
    assert m["fees"].tolist() == pytest.approx([47.30, 18.00, 24.15, 14.60, 0.00])
    assert m["return"].tolist() == pytest.approx(
        [
            -47.30 / 100_000.00,
            -918.00 / 99_952.70,
            -24.15 / 99_034.70,
            -1_814.60 / 99_010.55,
            0.0,
        ]
    )
    assert m["gross_return"].tolist() == pytest.approx(
        [0.0, -900.00 / 99_952.70, 0.0, -1_800.00 / 99_010.55, 0.0]
    )
    assert math.prod(1.0 + m["return"]) == pytest.approx(97_195.95 / 100_000.00)

    assert float(trades["fee"].sum()) == pytest.approx(104.05)
    assert float(cf["fee"].sum()) == pytest.approx(104.05)
    assert float(nav["fees"].sum()) == pytest.approx(104.05)
    assert float(cf["amount"].sum()) == pytest.approx(42_895.95)
    assert float(cf["amount"].sum()) == pytest.approx(float(term["cash"]))
    # Equity bridge: fees, D loss (10 -> 9 on 900 shares), G loss (8 -> 6.50 on 1,200 shares);
    # E's 900 dividend offsets its 900 ex-date price drop.
    assert 100_000.00 - 104.05 - 900.00 - 1_800.00 == pytest.approx(97_195.95)
    # Every daily close and open mark satisfies the accounting identity.
    for frame in (nav, out["open_equity_marks"]):
        err = (
            frame["cash"].astype(float)
            + frame["receivable"].astype(float)
            + frame["stock_value"].astype(float)
            - frame["equity"].astype(float)
        ).abs()
        assert float(err.max()) <= 1e-9
    # The cashflow ledger carries the full event trail.
    cf_types = set(cf["cashflow_type"])
    assert {
        "initial_capital", "trade_buy", "trade_sell", "event_record",
        "dividend_receivable", "dividend_payment", "share_adjustment",
        "delisting_removal", "delisting_receivable", "delisting_settlement",
    }.issubset(cf_types)


# ---------------------------------------------------------------------------
# Evidence artifacts
# ---------------------------------------------------------------------------


def test_run_event_scenarios_writes_reconciled_evidence(evidence):
    res = evidence
    out_dir = Path(res["out_dir"])
    root = Path(res["root"])
    # The fixture must be isolated from the shared repository snapshot/database.
    assert root != ROOT
    assert str(root).lower() in str(out_dir).lower() or root.name in out_dir.parts

    expected_files = [
        "scenario_summary.csv",
        "reconciliation.csv",
        "account_reconciliation.csv",
        "hand_checks.csv",
        "README.md",
        "run_manifest.json",
        "events01_data_dictionary.md",
        "events01_raw_manifest.json",
        "events01_processed_manifest.json",
        "events01_quality.json",
        "ledger/orders.csv",
        "ledger/trades.csv",
        "ledger/rejects.csv",
        "ledger/cashflows.csv",
        "ledger/nav_daily.csv",
        "ledger/positions.csv",
        "ledger/monthly_returns.csv",
        "ledger/open_equity_marks.csv",
        "ledger/terminal_open.csv",
    ]
    for rel in expected_files:
        assert (out_dir / rel).is_file(), rel

    summary = pd.read_csv(out_dir / "scenario_summary.csv")
    assert summary["scenario"].tolist() == SCENARIO_KEYS
    assert summary["all_checks_pass"].all()
    s = summary.set_index("scenario")
    assert float(s.loc["A_suspended_sell", "terminal_equity"]) == pytest.approx(99_856.00)
    assert float(s.loc["B_limit_blocks", "terminal_equity"]) == pytest.approx(51_758.95)
    assert float(s.loc["C_dividend", "terminal_equity"]) == pytest.approx(99_955.00)
    assert float(s.loc["D_split", "terminal_equity"]) == pytest.approx(99_955.00)
    assert float(s.loc["D_delisting", "terminal_equity"]) == pytest.approx(83_155.20)
    assert float(s.loc["E_continuous", "terminal_equity"]) == pytest.approx(97_195.95)
    assert float(s.loc["E_continuous", "total_fees"]) == pytest.approx(104.05)
    assert s.loc["E_continuous", "reject_reasons"] == "suspended;insufficient_cash;cannot_buy_open;cannot_sell_open"

    account = pd.read_csv(out_dir / "account_reconciliation.csv")
    assert len(account) == 6
    assert account["all_checks_pass"].all()
    assert np.allclose(account["cashflow_amount_sum"], account["terminal_cash"], atol=1e-6)
    assert np.allclose(account["trades_fee_sum"], account["nav_fee_sum"], atol=1e-6)
    assert np.allclose(account["cashflow_fee_sum"], account["trades_fee_sum"], atol=1e-6)
    assert float(account["max_nav_identity_error"].max()) <= 1e-6
    assert float(account["max_open_identity_error"].max()) <= 1e-6

    hand = pd.read_csv(out_dir / "hand_checks.csv")
    assert len(hand) >= 70
    assert hand["passed"].all()
    assert set(hand["scenario"]) == set(SCENARIO_KEYS)

    recon = pd.read_csv(out_dir / "reconciliation.csv")
    assert len(recon) == 3 + 4 + 5 + 5 + 5 + 5
    assert recon["chain_ok"].all()
    for spec in SCENARIOS:
        sub = recon.loc[recon["scenario"] == spec["key"]].sort_values("period")
        assert float(sub.iloc[0]["start_equity"]) == pytest.approx(float(spec["initial_cash"]))
        assert float(sub.iloc[-1]["end_equity"]) == pytest.approx(float(s.loc[spec["key"], "terminal_equity"]))
        assert float(sub.iloc[0]["start_nav"]) == pytest.approx(1.0)
        assert float(sub.iloc[-1]["end_nav"]) == pytest.approx(
            float(s.loc[spec["key"], "terminal_equity"]) / float(spec["initial_cash"])
        )

    trades = pd.read_csv(out_dir / "ledger/trades.csv")
    rejects = pd.read_csv(out_dir / "ledger/rejects.csv")
    orders = pd.read_csv(out_dir / "ledger/orders.csv")
    cashflows = pd.read_csv(out_dir / "ledger/cashflows.csv")
    nav = pd.read_csv(out_dir / "ledger/nav_daily.csv")
    monthly = pd.read_csv(out_dir / "ledger/monthly_returns.csv")
    assert len(trades) == 4 + 5 + 1 + 1 + 1 + 15
    assert len(rejects) == 2 + 2 + 0 + 0 + 0 + 4
    assert len(orders) == 5 + 7 + 1 + 1 + 1 + 18
    assert len(monthly) == 3 + 4 + 5 + 5 + 5 + 5
    assert set(nav["scenario"]) == set(SCENARIO_KEYS)
    assert set(cashflows["scenario"]) == set(SCENARIO_KEYS)
    e_rejects = rejects.loc[rejects["scenario"] == "E_continuous", "reason"].tolist()
    assert e_rejects == ["suspended", "insufficient_cash", "cannot_buy_open", "cannot_sell_open"]

    # run_manifest hashes + synthetic declaration + snapshot validation.
    rm = json.loads((out_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert rm["synthetic"] is True
    assert "SYNTHETIC" in rm["disclaimer"]
    assert rm["snapshot"] == "events01"
    assert rm["ingested"] is True
    assert rm["hand_checks"]["all_passed"] is True
    assert rm["hand_checks"]["n_passed"] == rm["hand_checks"]["n_checks"]
    assert rm["all_account_reconciliations_pass"] is True
    assert rm["snapshot_validation"] == {"ok": True, "error_count": 0, "warning_count": 0}
    for rel, info in rm["artifacts"].items():
        path = out_dir / rel
        assert path.is_file(), rel
        assert hashlib.sha256(path.read_bytes()).hexdigest() == info["sha256"], rel

    # Snapshot copies and isolated raw/processed locations.
    raw_manifest = json.loads((out_dir / "events01_raw_manifest.json").read_text(encoding="utf-8"))
    assert raw_manifest["is_synthetic"] is True and raw_manifest["snapshot"] == "events01"
    processed = json.loads((out_dir / "events01_processed_manifest.json").read_text(encoding="utf-8"))
    assert processed["validation"]["ok"] is True
    assert processed["validation"]["warning_count"] == 0
    assert processed["row_counts"]["bars"] == 740 and processed["row_counts"]["events"] == 3
    quality = json.loads((out_dir / "events01_quality.json").read_text(encoding="utf-8"))
    assert quality["ingest_ok"] is True and quality["is_synthetic"] is True
    assert (root / "data" / "raw" / "synthetic" / "events01" / "bars.csv").is_file()
    assert (root / "data" / "processed" / "synthetic" / "events01" / "bars.parquet").is_file()
    readme = (out_dir / "README.md").read_text(encoding="utf-8")
    assert "合成工程验证" in readme
    assert "SYNTHETIC ENGINEERING VALIDATION ONLY" in readme
    assert "97,195.95" in readme and "52,178.00" in readme
