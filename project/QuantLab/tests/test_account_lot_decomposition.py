"""Tests for the P1.3 account lot and minimum-commission decomposition."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.backtest.fees import load_fee_schedule
from quantlab.experiments.account_lot_decomposition import (
    GROUP_KEYS,
    GROUPS,
    INITIAL_CASH,
    REFERENCE_TABLE,
    build_effects_table,
)
from quantlab.experiments.cost_accounts import FEE_TABLE
from quantlab.portfolio.orders import round_buy_qty

BASE_TARGETS = ROOT / "runs" / "demo-clean-01" / "audit" / "strategy_targets.parquet"
HIST_LEDGER = ROOT / "runs" / "s1_5" / "costs" / "size_100000" / "ledger"


@pytest.fixture(scope="module")
def run_result(tmp_path_factory):
    if not BASE_TARGETS.exists():
        pytest.skip("demo-clean-01 baseline targets are required for the P1.3 integration test")
    from quantlab.experiments.account_lot_decomposition import run_account_lot_decomposition
    tmp = tmp_path_factory.mktemp("p1_3_account_lot")
    return run_account_lot_decomposition(
        out_dir=tmp / "runs" / "p1_3_accounts",
        reports_dir=tmp / "reports",
        historical_ledger_dir=HIST_LEDGER,
        make_figure=True,
    )


def test_group_definitions_cover_the_four_cells():
    assert len(GROUPS) == 4 and len(GROUP_KEYS) == 4
    grid = {(g["lot"], g["min_commission"]) for g in GROUPS}
    assert grid == {(100, 5.0), (100, 0.0), (1, 5.0), (1, 0.0)}
    assert set(REFERENCE_TABLE) == set(GROUP_KEYS)


def test_override_lot_rules_only_changes_lot_fields():
    from quantlab.experiments.account_lot_decomposition import override_lot_rules
    rules = pd.DataFrame([
        {"date": "2020-01-01", "symbol": "A", "buy_min": 100, "buy_step": 100, "sell_step": 100, "can_buy_open": True, "has_limit": True, "limit_up": 11.0},
        {"date": "2021-01-01", "symbol": "B", "buy_min": 100, "buy_step": 100, "sell_step": 100, "can_buy_open": False, "has_limit": False, "limit_up": np.nan},
    ])
    one = override_lot_rules(rules, 1)
    assert one["buy_min"].tolist() == [1, 1]
    assert one["buy_step"].tolist() == [1, 1]
    assert one["sell_step"].tolist() == [1, 1]
    for col in ("date", "symbol", "can_buy_open", "has_limit", "limit_up"):
        assert one[col].equals(rules[col])
    hundred = override_lot_rules(rules, 100)
    pd.testing.assert_frame_equal(hundred, rules)


def test_target_rounding_examples():
    assert round_buy_qty(161.4987, 100, 100) == 100
    assert round_buy_qty(68.4322, 100, 100) == 0
    assert round_buy_qty(71.6076, 1, 1) == 71
    assert round_buy_qty(71.6076, 100, 100) == 0
    assert round_buy_qty(841.7508, 100, 100) == 800


def test_classify_target_period_categories():
    from quantlab.experiments.account_lot_decomposition import classify_target_period
    cls = classify_target_period
    assert cls(target_qty=0, qty_after=0.0, order_present=False, side=None, status=None) == "not_held_lot_rounding_zero_no_order"
    assert cls(target_qty=0, qty_after=0.0, order_present=True, side="sell", status="filled") == "not_held_lot_rounding_zero_exit_order"
    assert cls(target_qty=68, qty_after=0.0, order_present=True, side="buy", status="rejected") == "not_held_buy_order_rejected"
    assert cls(target_qty=71, qty_after=70.0, order_present=True, side="buy", status="partial") == "held_underfilled_partial_fill"
    assert cls(target_qty=304, qty_after=293.0, order_present=True, side="buy", status="rejected") == "held_underfilled_buy_rejected"
    assert cls(target_qty=100, qty_after=100.0, order_present=True, side="buy", status="filled") == "held_at_rounded_target"


def _toy_summary() -> pd.DataFrame:
    data = {
        "lot100_mincomm5": {"annualized_return": 0.10, "annualized_gross_return": 0.11, "avg_cash_weight": 0.30, "avg_cash_weight_at_rebalance": 0.31, "annualized_volatility": 0.15, "max_drawdown": 0.12, "sharpe_ratio": 0.8, "final_equity": 190000.0, "total_fees": 10000.0, "effective_fee_bps": 19.0, "rebalance_avg_positions": 25.0, "mean_abs_weight_dev_realized": 0.011, "n_targets_not_held": 300},
        "lot100_mincomm0": {"annualized_return": 0.12, "annualized_gross_return": 0.127, "avg_cash_weight": 0.29, "avg_cash_weight_at_rebalance": 0.30, "annualized_volatility": 0.151, "max_drawdown": 0.11, "sharpe_ratio": 0.85, "final_equity": 200000.0, "total_fees": 5000.0, "effective_fee_bps": 7.0, "rebalance_avg_positions": 26.0, "mean_abs_weight_dev_realized": 0.010, "n_targets_not_held": 280},
        "lot1_mincomm5": {"annualized_return": 0.20, "annualized_gross_return": 0.23, "avg_cash_weight": 0.002, "avg_cash_weight_at_rebalance": 0.001, "annualized_volatility": 0.16, "max_drawdown": 0.20, "sharpe_ratio": 1.1, "final_equity": 250000.0, "total_fees": 15000.0, "effective_fee_bps": 19.0, "rebalance_avg_positions": 30.0, "mean_abs_weight_dev_realized": 0.0005, "n_targets_not_held": 0},
        "lot1_mincomm0": {"annualized_return": 0.24, "annualized_gross_return": 0.25, "avg_cash_weight": 0.003, "avg_cash_weight_at_rebalance": 0.002, "annualized_volatility": 0.161, "max_drawdown": 0.19, "sharpe_ratio": 1.2, "final_equity": 270000.0, "total_fees": 6000.0, "effective_fee_bps": 6.5, "rebalance_avg_positions": 30.0, "mean_abs_weight_dev_realized": 0.0004, "n_targets_not_held": 0},
    }
    return pd.DataFrame([{"group": g, **data[g]} for g in GROUP_KEYS])


def test_effects_and_interaction_identities_are_algebraic():
    effects = build_effects_table(_toy_summary())
    ann = effects.loc[effects["metric"] == "annualized_return_pp"].set_index("effect_id")["value"]
    assert ann["lot_widen_at_mincomm5"] == pytest.approx(10.0)
    assert ann["lot_widen_at_mincomm0"] == pytest.approx(12.0)
    assert ann["remove_mincomm_at_lot100"] == pytest.approx(2.0)
    assert ann["remove_mincomm_at_lot1"] == pytest.approx(4.0)
    assert ann["interaction_did"] == pytest.approx(2.0)
    assert ann["interaction_did"] == pytest.approx(ann["lot_widen_at_mincomm0"] - ann["lot_widen_at_mincomm5"])
    assert ann["interaction_did"] == pytest.approx(ann["remove_mincomm_at_lot1"] - ann["remove_mincomm_at_lot100"])
    assert ann["total_gap_lot1_mincomm0_minus_lot100_mincomm5"] == pytest.approx(14.0)
    assert ann["total_gap_lot1_mincomm0_minus_lot100_mincomm5"] == pytest.approx(ann["lot_widen_at_mincomm5"] + ann["remove_mincomm_at_lot1"])
    assert ann["identity_lot_at_5_plus_remove_at_lot1_minus_total"] == pytest.approx(0.0, abs=1e-12)
    assert ann["identity_lot_at_0_plus_remove_at_lot100_minus_total"] == pytest.approx(0.0, abs=1e-12)
    assert ann["mechanical_sum_lot_at_5_plus_remove_at_lot100_minus_total"] == pytest.approx(-2.0)


def test_path_sensitivity_uses_first_order_cash_weights_and_flips_sign():
    from quantlab.experiments.account_lot_decomposition import build_path_sensitivity_table
    ps = build_path_sensitivity_table(_toy_summary())
    assert len(ps) == 7 * 10
    lot5 = ps.loc[ps["metric"] == "lot_effect_at_mincomm5_cash_first_order"].set_index("assumption_pct")["value_pp"]
    lot0 = ps.loc[ps["metric"] == "lot_effect_at_mincomm0_cash_first_order"].set_index("assumption_pct")["value_pp"]
    assert lot5.loc[20.0] > 0 and lot5.loc[-20.0] < 0 and abs(lot5.loc[0.0]) < 1e-12
    inter = ps.loc[ps["metric"] == "interaction_did_cash_first_order"].set_index("assumption_pct")["value_pp"]
    assert inter.loc[20.0] == pytest.approx(lot0.loc[20.0] - lot5.loc[20.0])


def test_reference_table_and_s1_5_reproduced(run_result):
    ref = run_result["reference"]
    assert ref["passed"].all()
    task = ref.loc[ref["reference_type"] == "taskbook_p1_3"]
    assert len(task) == 12
    assert task["passed"].all() and task["match_rounded_2dp"].all()
    s15 = ref.loc[ref["reference_type"] == "s1_5_historical_100k"]
    assert len(s15) >= 10 and s15["passed"].all()
    s = run_result["summary"].set_index("group")
    assert s.loc["lot100_mincomm5", "final_equity"] == pytest.approx(193626.59, abs=0.01)
    assert s.loc["lot100_mincomm5", "total_fees"] == pytest.approx(10061.41, abs=0.01)
    assert round(s.loc["lot100_mincomm5", "annualized_return"] * 100, 2) == 14.65
    assert round(s.loc["lot100_mincomm0", "annualized_return"] * 100, 2) == 16.49
    assert round(s.loc["lot1_mincomm5", "annualized_return"] * 100, 2) == 21.13
    assert round(s.loc["lot1_mincomm0", "annualized_return"] * 100, 2) == 23.28
    assert round(s.loc["lot1_mincomm5", "avg_cash_weight"] * 100, 2) == 0.22
    assert s.loc["lot1_mincomm5", "rebalance_avg_positions"] == pytest.approx(30.0)


def test_four_ledgers_and_required_files(run_result):
    out = run_result["paths"]["out_dir"]
    required = ["orders", "trades", "rejects", "cashflows", "nav_daily", "positions", "terminal_open", "open_equity_marks", "monthly_returns"]
    expected_orders = {"lot100_mincomm5": 1569, "lot100_mincomm0": 1584, "lot1_mincomm5": 2532, "lot1_mincomm0": 2535}
    expected_fills = {"lot100_mincomm5": 1569, "lot100_mincomm0": 1584, "lot1_mincomm5": 2526, "lot1_mincomm0": 2534}
    expected_rejects = {"lot100_mincomm5": 0, "lot100_mincomm0": 0, "lot1_mincomm5": 31, "lot1_mincomm0": 6}
    for g in GROUP_KEYS:
        d = out / g
        for name in required + ["target_audit"]:
            assert (d / (name + ".csv")).exists(), (g, name)
        assert (d / "config.json").exists()
        assert len(pd.read_csv(d / "nav_daily.csv")) == 1261
        assert len(pd.read_csv(d / "open_equity_marks.csv")) == 1261
        assert len(pd.read_csv(d / "monthly_returns.csv")) == 58
        assert len(pd.read_csv(d / "terminal_open.csv")) == 1
        assert len(pd.read_csv(d / "orders.csv")) == expected_orders[g]
        assert len(pd.read_csv(d / "trades.csv")) == expected_fills[g]
        assert len(pd.read_csv(d / "rejects.csv")) == expected_rejects[g]
        assert len(pd.read_csv(d / "target_audit.csv")) == 1740
        assert len(pd.read_csv(d / "positions.csv")) > 10000


def test_all_validation_checks_pass(run_result):
    checks = run_result["checks"]
    assert len(checks) == 168
    assert checks["passed"].all()
    assert len(checks.loc[~checks["passed"]]) == 0
    for name in ("nav_equity_identity", "open_equity_identity", "lot_quantities", "buy_cash_feasibility", "fee_conservation_total", "monthly_compounds_to_terminal", "target_qty_rounding_rule", "cash_constraint_next_lot_unaffordable"):
        assert name in set(checks["check"])
    summary = run_result["checks_summary"]
    assert summary["all_passed"].all() and summary["n_checks"].tolist() == [42, 42, 42, 42]


def test_unbought_target_reasons_and_order_outcomes(run_result):
    u = run_result["unbought"].set_index("group")
    assert u.loc["lot100_mincomm5", "n_targets_not_held"] == 317
    assert u.loc["lot100_mincomm5", "n_not_held_lot_rounding_zero_no_order"] == 312
    assert u.loc["lot100_mincomm5", "n_not_held_lot_rounding_zero_exit_order"] == 5
    assert u.loc["lot100_mincomm5", "n_reject_rows"] == 0
    assert u.loc["lot100_mincomm0", "n_targets_not_held"] == 300
    assert u.loc["lot100_mincomm0", "n_not_held_lot_rounding_zero_no_order"] == 292
    assert u.loc["lot100_mincomm0", "n_not_held_lot_rounding_zero_exit_order"] == 8
    assert u.loc["lot1_mincomm5", "n_targets_not_held"] == 0
    assert u.loc["lot1_mincomm5", "n_held_underfilled_partial_fill"] == 25
    assert u.loc["lot1_mincomm5", "n_held_underfilled_buy_rejected"] == 6
    assert u.loc["lot1_mincomm5", "n_reject_rows"] == 31
    assert u.loc["lot1_mincomm5", "rejected_shares_total"] == pytest.approx(284.0)
    assert u.loc["lot1_mincomm5", "rejected_shares_partial_remainder"] == pytest.approx(154.0)
    assert u.loc["lot1_mincomm5", "rejected_shares_full_rejection"] == pytest.approx(130.0)
    assert u.loc["lot1_mincomm0", "n_held_underfilled_partial_fill"] == 5
    assert u.loc["lot1_mincomm0", "n_held_underfilled_buy_rejected"] == 1
    assert u.loc["lot1_mincomm0", "n_reject_rows"] == 6
    assert u["target_counts_sum_ok"].all()
    oc = run_result["order_outcomes"]
    one5 = oc.loc[(oc["group"] == "lot1_mincomm5") & (oc["side"] == "all") & (oc["status"] == "all")].iloc[0]
    assert one5["n_orders"] == 2532 and one5["filled_qty"] == 664451.0 and one5["rejected_qty"] == 284.0
    assert run_result["reject_reasons"].loc[run_result["reject_reasons"]["group"] == "lot1_mincomm5", "reason"].tolist() == ["insufficient_cash"]


def test_fee_breakdown_and_minimum_commission_rules(run_result):
    s = run_result["summary"].set_index("group")
    assert s.loc["lot100_mincomm5", "total_commission"] == pytest.approx(7845.00)
    assert s.loc["lot100_mincomm5", "total_stamp_duty"] == pytest.approx(2164.57)
    assert s.loc["lot100_mincomm5", "total_transfer_fee"] == pytest.approx(51.84)
    assert s.loc["lot100_mincomm5", "total_fees"] == pytest.approx(10061.41)
    assert s.loc["lot100_mincomm5", "n_min_commission_trades"] == 1569
    assert s.loc["lot100_mincomm0", "total_commission"] == pytest.approx(1363.18)
    assert s.loc["lot100_mincomm0", "total_fees"] == pytest.approx(3674.44)
    assert s.loc["lot100_mincomm0", "n_min_commission_trades"] == 0
    assert s.loc["lot100_mincomm0", "n_trades_commission_lt_5"] == 1584
    assert s.loc["lot1_mincomm5", "total_commission"] == pytest.approx(12630.00)
    assert s.loc["lot1_mincomm5", "total_stamp_duty"] == pytest.approx(3269.66)
    assert s.loc["lot1_mincomm5", "total_transfer_fee"] == pytest.approx(81.35)
    assert s.loc["lot1_mincomm5", "n_min_commission_trades"] == 2526
    assert s.loc["lot1_mincomm0", "total_commission"] == pytest.approx(2183.39)
    assert s.loc["lot1_mincomm0", "total_fees"] == pytest.approx(5719.28)
    assert s.loc["lot1_mincomm0", "n_zero_commission_trades"] == 12
    assert s.loc["lot1_mincomm0", "n_trades_commission_lt_5"] == 2534
    assert s.loc["lot100_mincomm0", "effective_commission_bps"] == pytest.approx(2.5, abs=0.002)
    out = run_result["paths"]["out_dir"]
    sched0 = load_fee_schedule({**FEE_TABLE, "min_commission": 0.0})
    sched5 = load_fee_schedule({**FEE_TABLE, "min_commission": 5.0})
    for g, sched in (("lot100_mincomm0", sched0), ("lot1_mincomm0", sched0), ("lot100_mincomm5", sched5), ("lot1_mincomm5", sched5)):
        tr = pd.read_csv(out / g / "trades.csv")
        for rec in tr.to_dict("records"):
            exp = sched.fee_for_fill(rec["side"], rec["notional"], rec["date"])
            assert rec["commission"] == pytest.approx(exp["commission"], abs=0.011)
            assert rec["stamp_duty"] == pytest.approx(exp["stamp_duty"], abs=0.011)
            assert rec["transfer_fee"] == pytest.approx(exp["transfer_fee"], abs=0.011)
            assert rec["fee"] == pytest.approx(rec["commission"] + rec["stamp_duty"] + rec["transfer_fee"], abs=1e-9)
    tr5 = pd.read_csv(out / "lot100_mincomm5" / "trades.csv")
    assert (tr5["commission"] == 5.0).all()
    tr0 = pd.read_csv(out / "lot1_mincomm0" / "trades.csv")
    assert (tr0["commission"] >= 0.0).all() and (tr0["commission"] < 5.0).all()
    sells_before = tr5.loc[(tr5["side"] == "sell") & (tr5["date"] < "2023-08-28")]
    sells_after = tr5.loc[(tr5["side"] == "sell") & (tr5["date"] >= "2023-08-28")]
    assert len(sells_before) > 0 and len(sells_after) > 0
    assert np.allclose(sells_before["stamp_duty"], np.round(sells_before["notional"] * 0.001, 2), atol=0.011)
    assert np.allclose(sells_after["stamp_duty"], np.round(sells_after["notional"] * 0.0005, 2), atol=0.011)


def test_actual_effects_and_interaction_values(run_result):
    e = run_result["effects"].loc[run_result["effects"]["metric"] == "annualized_return_pp"].set_index("effect_id")["value"]
    assert e["lot_widen_at_mincomm5"] == pytest.approx(6.479029, abs=1e-5)
    assert e["lot_widen_at_mincomm0"] == pytest.approx(6.781957, abs=1e-5)
    assert e["remove_mincomm_at_lot100"] == pytest.approx(1.845225, abs=1e-5)
    assert e["remove_mincomm_at_lot1"] == pytest.approx(2.148153, abs=1e-5)
    assert e["interaction_did"] == pytest.approx(0.302928, abs=1e-5)
    assert e["total_gap_lot1_mincomm0_minus_lot100_mincomm5"] == pytest.approx(8.627182, abs=1e-5)
    assert e["interaction_did"] == pytest.approx(e["lot_widen_at_mincomm0"] - e["lot_widen_at_mincomm5"], abs=1e-9)
    assert e["interaction_did"] == pytest.approx(e["remove_mincomm_at_lot1"] - e["remove_mincomm_at_lot100"], abs=1e-9)
    assert e["total_gap_lot1_mincomm0_minus_lot100_mincomm5"] == pytest.approx(e["lot_widen_at_mincomm5"] + e["remove_mincomm_at_lot1"], abs=1e-9)
    assert e["identity_lot_at_5_plus_remove_at_lot1_minus_total"] == pytest.approx(0.0, abs=1e-9)
    assert e["mechanical_sum_lot_at_5_plus_remove_at_lot100_minus_total"] == pytest.approx(-0.302928, abs=1e-5)
    assert run_result["two_by_two"].loc[run_result["two_by_two"]["metric"] == "annualized_return_pct", "lot100_mincomm5"].iloc[0] == pytest.approx(14.649474, abs=1e-4)


def test_target_weight_deviation(run_result):
    w = run_result["weight_summary"].set_index("group")
    assert w.loc["lot100_mincomm5", "mean_abs_weight_dev_planned"] == pytest.approx(0.011209, abs=1e-5)
    assert w.loc["lot100_mincomm5", "mean_abs_weight_dev_realized"] == pytest.approx(0.011179, abs=1e-5)
    assert w.loc["lot1_mincomm5", "mean_abs_weight_dev_realized"] == pytest.approx(0.000459, abs=1e-5)
    assert w.loc["lot1_mincomm5", "mean_cash_weight_at_rebalance"] == pytest.approx(0.001390, abs=1e-5)
    assert w.loc["lot100_mincomm5", "mean_cash_weight_at_rebalance"] == pytest.approx(0.334789, abs=1e-5)
    assert w["max_weight_identity_error"].max() < 1e-12
    assert w["mean_nontarget_weight"].abs().max() < 1e-12
    assert len(run_result["weight_dev"]) == 4 * 58
    assert (run_result["weight_dev"]["n_targets"] == 30).all()


def test_hand_calculation_first_build(run_result):
    h = run_result["hand_first"]
    hs = run_result["hand_first_summary"].set_index("group")
    assert str(run_result["hand_dates"]["first_entry"].date()) == "2020-02-03"
    assert hs.loc["lot100_mincomm5", "buy_notional"] == pytest.approx(59856.00)
    assert hs.loc["lot100_mincomm5", "total_fee"] == pytest.approx(120.61)
    assert hs.loc["lot100_mincomm5", "cash_end_calc"] == pytest.approx(40023.39)
    assert hs.loc["lot100_mincomm5", "cash_diff"] == pytest.approx(0.0, abs=1e-6)
    assert hs.loc["lot100_mincomm5", "n_orders_at_date"] == 24
    assert hs.loc["lot100_mincomm5", "n_no_order_targets"] == 6
    assert hs.loc["lot100_mincomm5", "n_targets_held"] == 24
    assert hs.loc["lot1_mincomm5", "n_orders_at_date"] == 30
    assert hs.loc["lot1_mincomm5", "n_partial_orders"] == 1
    assert hs.loc["lot1_mincomm5", "buy_notional"] == pytest.approx(99803.64)
    assert hs.loc["lot1_mincomm5", "total_fee"] == pytest.approx(150.90)
    assert hs.loc["lot1_mincomm5", "cash_end_calc"] == pytest.approx(45.46)
    assert hs.loc["lot1_mincomm5", "n_targets_held"] == 30
    assert hs["cash_diff"].abs().max() < 1e-6
    assert hs["stock_value_diff"].abs().max() < 1e-6
    assert hs["equity_diff"].abs().max() < 1e-6
    h100 = h.loc[(h["group"] == "lot100_mincomm5") & (h["entry_date"] == "2020-02-03")]
    missing = set(h100.loc[~h100["order_present"], "symbol"])
    assert missing == {"SIM0002", "SIM0014", "SIM0029", "SIM0031", "SIM0043", "SIM0063"}
    miss = h100.loc[~h100["order_present"]]
    assert (miss["raw_target_qty"] < 100.0).all() and (miss["rounded_target_qty"] == 0).all()
    row = h.loc[(h["group"] == "lot1_mincomm5") & (h["entry_date"] == "2020-02-03") & (h["symbol"] == "SIM0014")].iloc[0]
    assert row["target_weight"] == pytest.approx(1.0 / 30.0)
    assert row["raw_target_qty"] == pytest.approx(71.60759, abs=1e-4)
    assert row["rounded_target_qty"] == 71
    assert row["requested_qty"] == 71 and row["filled_qty"] == 70 and row["rejected_qty"] == 1
    assert row["fill_price"] == pytest.approx(46.63)
    notional = 70 * 46.63
    commission = max(round(notional * 0.00025, 2), 5.0)
    transfer = round(notional * 0.00001, 2)
    assert row["notional"] == pytest.approx(notional, abs=0.01)
    assert row["commission"] == pytest.approx(5.0)
    assert row["transfer_fee"] == pytest.approx(transfer)
    assert row["fee"] == pytest.approx(5.0 + transfer)
    assert row["cash_before_calc"] == pytest.approx(3314.59)
    assert row["cash_after_calc"] == pytest.approx(3314.59 - notional - 5.03)
    cost_71 = 71 * 46.63 + 5.0 + round(71 * 46.63 * 0.00001, 2)
    assert cost_71 > row["cash_before_calc"]


def test_hand_calculation_rebalance_partial_and_reject(run_result):
    rb_date = str(run_result["hand_dates"]["rebalance"].date())
    assert rb_date == "2020-05-01"
    hs = run_result["hand_rebalance_summary"].set_index("group")
    assert hs["cash_diff"].abs().max() < 1e-6
    assert hs["equity_diff"].abs().max() < 1e-6
    assert hs["stock_value_diff"].abs().max() < 1e-6
    assert hs.loc["lot100_mincomm5", "sell_notional"] > 30000.0
    assert hs.loc["lot100_mincomm5", "sell_fee"] == pytest.approx(104.11, abs=0.01)
    assert hs.loc["lot1_mincomm5", "n_orders_at_date"] == 41
    assert hs.loc["lot1_mincomm5", "n_partial_orders"] == 1
    assert hs.loc["lot1_mincomm5", "n_rejected_orders"] == 1
    assert hs.loc["lot1_mincomm5", "cash_end_ledger"] == pytest.approx(8.58)
    h = run_result["hand_rebalance"]
    one = h.loc[(h["group"] == "lot1_mincomm5") & (h["entry_date"] == rb_date)]
    partial = one.loc[one["symbol"] == "SIM0004"].iloc[0]
    assert partial["rounded_target_qty"] == 199 and partial["requested_qty"] == 199 and partial["filled_qty"] == 195 and partial["rejected_qty"] == 4
    assert partial["order_status"] == "partial" and partial["reject_reason"] == "insufficient_cash"
    rejected = one.loc[one["symbol"] == "SIM0036"].iloc[0]
    assert rejected["rounded_target_qty"] == 304 and rejected["current_qty_at_signal"] == 293
    assert rejected["requested_qty"] == 11 and rejected["filled_qty"] == 0 and rejected["rejected_qty"] == 11
    assert rejected["order_status"] == "rejected" and rejected["reject_reason"] == "insufficient_cash"
    out = run_result["paths"]["out_dir"]
    tr = pd.read_csv(out / "lot1_mincomm5" / "trades.csv")
    day = tr.loc[(tr["date"] == rb_date) & (tr["symbol"] == "SIM0004")].iloc[0]
    assert day["fill_qty"] == 195 and day["fee"] == pytest.approx(5.03)
    cf = pd.read_csv(out / "lot1_mincomm5" / "cashflows.csv")
    assert cf["cash_after"].min() >= 0.0


def test_cashflow_and_monthly_direct_reconciliation(run_result):
    out = run_result["paths"]["out_dir"]
    for g in GROUP_KEYS:
        cf = pd.read_csv(out / g / "cashflows.csv")
        term = pd.read_csv(out / g / "terminal_open.csv").iloc[0]
        nav = pd.read_csv(out / g / "nav_daily.csv")
        mr = pd.read_csv(out / g / "monthly_returns.csv")
        assert cf["cash_after"].min() >= 0.0
        assert cf["amount"].sum() == pytest.approx(term["cash"], abs=1e-6)
        assert (nav["cash"] + nav["receivable"] + nav["stock_value"] - nav["equity"]).abs().max() < 1e-6
        assert nav["cash"].min() >= -1e-9
        assert np.prod(1.0 + mr["return"].to_numpy()) == pytest.approx(term["nav"], abs=1e-9)
        assert nav["fees"].sum() == pytest.approx(mr["fees"].sum(), abs=1e-6)
        assert (mr["gross_return"] - mr["return"] - mr["fee_drag"]).abs().max() < 1e-9


def test_historical_100k_ledger_crosscheck(run_result):
    hc = run_result["historical_crosscheck"]
    if hc["status"].eq("not_available").any():
        pytest.skip("historical 100k ledger is not available")
    assert len(hc) == 9
    assert hc["passed"].all()
    assert (hc["n_string_or_date_mismatches"] == 0).all()
    assert (hc["n_numeric_mismatches"] == 0).all()


def test_figure_tables_and_artifact_manifest(run_result):
    fig = run_result["paths"]["figure"]
    assert fig is not None and Path(fig).exists() and Path(fig).stat().st_size > 10000
    raw = Path(fig).read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    with Image.open(fig) as im:
        assert im.width >= 1200 and im.height >= 800
    tables = run_result["paths"]["tables_dir"]
    for name in ["p1_3_summary.csv", "p1_3_fee_breakdown.csv", "p1_3_effects.csv", "p1_3_reference_check.csv", "p1_3_target_weight_deviation.csv", "p1_3_unbought_reasons.csv", "p1_3_validation_checks.csv", "p1_3_hand_calc_first_build.csv", "p1_3_hand_calc_rebalance.csv", "p1_3_path_sensitivity.csv", "p1_3_artifact_manifest.csv"]:
        assert (tables / name).exists(), name
    am = run_result["artifact_manifest"]
    assert len(am) > 50
    fig_rows = am.loc[am["category"] == "figure"]
    assert len(fig_rows) == 1
    assert fig_rows.iloc[0]["sha256"] == hashlib.sha256(raw).hexdigest()
    ledger_rows = am.loc[am["category"] == "run_ledger"]
    assert len(ledger_rows) == 4 * 10
    assert set(["lot100_mincomm5", "lot100_mincomm0", "lot1_mincomm5", "lot1_mincomm0"]).issubset(set(am["group"]))
    manifest = json.loads((run_result["paths"]["out_dir"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["verification"]["checks_all_passed"] is True
    assert manifest["verification"]["reference_all_passed"] is True
    assert manifest["parameters"]["n_periods"] == 58 and manifest["parameters"]["n_targets"] == 1740
    assert manifest["rule_override"]["original_values"] == {"buy_min": [100], "buy_step": [100], "sell_step": [100]}
    assert manifest["reference_values"]["usage"].startswith("comparison only")


def test_path_sensitivity_actual_signs(run_result):
    ps = run_result["path_sensitivity"]
    lot5 = ps.loc[ps["metric"] == "lot_effect_at_mincomm5_cash_first_order"].set_index("assumption_pct")["value_pp"]
    assert lot5.loc[20.0] == pytest.approx(6.62099, abs=1e-4)
    assert lot5.loc[-20.0] == pytest.approx(-6.62099, abs=1e-4)
    assert abs(lot5.loc[0.0]) < 1e-12
    inter = ps.loc[ps["metric"] == "interaction_did_cash_first_order"].set_index("assumption_pct")["value_pp"]
    assert inter.loc[20.0] == pytest.approx(-0.258834, abs=1e-4)

