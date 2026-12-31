"""Tests for the sim300 universe fixture and the K / quarterly experiments.

These tests cover:
* sim300 generation (320 symbols, 300 active members, 20-name annual rotation,
  validate_tables compatibility, idempotency, and ingest via ensure_sim300);
* quarterly schedule construction (quarter-end signals, 3-month holding, dev
  cutoff exclusions) and quarterly labels / purge folds;
* K target weights and feasibility (equal weight, tie-break, K/N audit);
* metric definitions (quarterly vs monthly annualisation, monthly-equivalent
  return, drawdown/volatility, fees/turnover), IC aggregation and the paired
  block-bootstrap comparison wrapper;
* optional consistency checks on the delivered runs/s1_5/topk_quarterly
  artifacts when present.

All data are synthetic engineering fixtures, not real-market evidence.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.config import load_config
from quantlab.data.calendar import month_end_trading_days
from quantlab.data.ingest import load_snapshot
from quantlab.data.universe_fixture import (
    N_MEMBERS,
    N_REPLACEMENTS,
    N_SYMBOLS,
    ensure_sim300,
    generate_universe_fixture,
)
from quantlab.data.validate import TABLE_ORDER, validate_tables
from quantlab.errors import InputError
from quantlab.experiments.topk_quarterly import (
    DEV_YEARS,
    K_VALUES,
    QUARTERLY_BLOCK_LEN,
    VARIANT_K_FMT,
    VARIANT_QA,
    VARIANT_QB,
    VARIANT_R,
    _months_per_period,
    build_comparison_rows,
    build_quarterly_schedule,
    build_quarterly_schedule_audited,
    excluded_period_rows,
    experiment_config_hash,
    experiment_spec,
    ic_stats_by_model,
    make_all_weight_targets,
    make_targets,
    make_topk_targets,
    paired_compare,
    period_metrics,
    score_frame_for_eval,
)
from quantlab.models import make_folds
from quantlab.research.labels import build_labels


def _cfg(**overrides):
    cfg = dict(load_config("configs/demo.toml"))
    cfg.update(overrides)
    return cfg


def _weekday_calendar(start: str, end: str) -> pd.DataFrame:
    return pd.DataFrame({"date": pd.bdate_range(start, end)})


# ---------------------------------------------------------------------------
# sim300 generation / ingest
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def sim300_short(tmp_path_factory):
    root = tmp_path_factory.mktemp("sim300_short")
    cfg = _cfg(warmup_start="2019-12-01", data_end="2020-08-31")
    info = ensure_sim300(cfg, snapshot="sim300short", root=root)
    return {"root": root, "cfg": cfg, "info": info}


def test_sim300_constants_match_contract():
    assert (N_SYMBOLS, N_MEMBERS, N_REPLACEMENTS) == (320, 300, 20)
    assert abs((N_REPLACEMENTS / N_MEMBERS) - (4 / 60)) < 1e-12


def test_sim300_generation_counts_membership_and_validation(sim300_short):
    root, cfg, info = sim300_short["root"], sim300_short["cfg"], sim300_short["info"]
    assert info["ingested"] is True
    assert info["quality"]["ok"] is True
    assert info["quality"]["error_count"] == 0
    assert info["quality"]["warning_count"] == 0

    raw = root / "data" / "raw" / "synthetic" / "sim300short"
    for name in TABLE_ORDER:
        assert (raw / f"{name}.csv").exists()
    manifest = info["raw_manifest"]
    assert manifest["generator"] == "quantlab.data.universe_fixture"
    assert manifest["is_synthetic"] is True
    assert len(manifest["symbols"]) == 320
    assert manifest["symbols"][0] == "SIM0001" and manifest["symbols"][-1] == "SIM0320"
    assert manifest["membership"]["initial_members"] == 300
    assert manifest["membership"]["replacements_per_year"] == 20
    assert len(manifest["membership"]["rotations"]) == 1
    rot = manifest["membership"]["rotations"][0]
    assert rot["date"] == "2020-07-01"  # first July trading day of 2020 (Wednesday)
    assert len(rot["exits"]) == 20 and len(rot["entrants"]) == 20
    assert set(rot["exits"]).isdisjoint(set(rot["entrants"]))

    tables = load_snapshot("synthetic", "sim300short", root=root, config=cfg)
    n_days = len(tables["calendar"])
    assert len(tables["bars"]) == n_days * 320
    assert len(tables["security_rules"]) == n_days * 320
    assert len(tables["exposures"]) == n_days * 320
    assert tables["events"].empty
    assert len(tables["fundamentals"]) > 0
    assert int(tables["bars"]["is_st"].sum()) == 0
    assert set(tables["bars"]["status"].unique().tolist()) == {"normal"}
    assert (tables["bars"]["adj_open"] == tables["bars"]["open"]).all()
    assert (tables["bars"]["adj_close"] == tables["bars"]["close"]).all()
    assert np.allclose(tables["exposures"]["market_cap"], tables["exposures"]["market_cap"])
    assert len(tables["members"]) == 320  # 300 initial members + 20 exits in July 2020
    assert int(tables["members"]["out_date"].isna().sum()) == 300

    # exactly 300 active members on every trading day; rotation changes 20 names
    dates = pd.DatetimeIndex(tables["calendar"]["date"])
    mem = tables["members"]
    in_d = mem["in_date"].to_numpy(dtype="datetime64[ns]")
    out_d = mem["out_date"].to_numpy(dtype="datetime64[ns]")
    active_counts = []
    for d in dates:
        d64 = np.datetime64(pd.Timestamp(d).to_datetime64(), "ns")
        active = (in_d <= d64) & (pd.isna(out_d) | (d64 < out_d))
        active_counts.append(int(active.sum()))
    assert set(active_counts) == {300}
    names_before = set(
        mem.loc[(mem["in_date"] <= pd.Timestamp("2020-06-30")) & (mem["out_date"].isna() | (mem["out_date"] > pd.Timestamp("2020-06-30"))), "symbol"]
    )
    names_after = set(
        mem.loc[(mem["in_date"] <= pd.Timestamp("2020-07-01")) & (mem["out_date"].isna() | (mem["out_date"] > pd.Timestamp("2020-07-01"))), "symbol"]
    )
    assert len(names_before) == len(names_after) == 300
    assert len(names_before - names_after) == 20
    assert len(names_after - names_before) == 20
    assert len(set(mem["symbol"])) == 320

    # PIT fundamentals: available_at after report_end; no Look-ahead before 15 March
    fund = tables["fundamentals"]
    available = fund["available_at"].dt.tz_localize(None)
    assert (available > fund["report_end"]).all()
    assert (available.dt.month >= 3).all()
    assert bool((available <= pd.Timestamp(cfg["data_end"])).all())

    # security rules approximate +/-10% limits of previous close
    bars = tables["bars"].sort_values(["symbol", "date"]).reset_index(drop=True)
    prev_close = bars.groupby("symbol")["close"].shift(1)
    rules = tables["security_rules"].sort_values(["symbol", "date"]).reset_index(drop=True)
    valid = prev_close.notna()
    assert np.allclose(
        rules.loc[valid.to_numpy(), "limit_up"].to_numpy(),
        np.round(prev_close[valid].to_numpy() * 1.10, 2),
        atol=0.011,
    )

    # idempotency: a second generate call returns the same files untouched
    manifest_before = (raw / "_manifest.json").read_text(encoding="utf-8")
    again = generate_universe_fixture(cfg, snapshot="sim300short", root=root)
    assert Path(again) == raw
    assert (raw / "_manifest.json").read_text(encoding="utf-8") == manifest_before


def test_sim300_processed_matches_raw_and_duckdb_views(sim300_short):
    import duckdb
    import json

    root, info = sim300_short["root"], sim300_short["info"]
    proc = root / "data" / "processed" / "synthetic" / "sim300short"
    for name in TABLE_ORDER:
        assert (proc / f"{name}.parquet").exists()
    quality = json.loads((proc / "quality.json").read_text(encoding="utf-8"))
    assert bool(quality["ok"]) is True
    db = root / "data" / "database" / "research.duckdb"
    assert db.exists()
    con = duckdb.connect(str(db), read_only=True)
    try:
        views = {r[0] for r in con.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}
        assert set(TABLE_ORDER).issubset(views)
        n_bars = con.execute("SELECT COUNT(*) FROM bars").fetchone()[0]
        n_members = con.execute("SELECT COUNT(*) FROM members").fetchone()[0]
    finally:
        con.close()
    assert n_bars == info["counts"]["bars"]
    assert n_members == info["counts"]["members"]


def test_ensure_sim300_can_keep_shared_duckdb_untouched(tmp_path):
    cfg = _cfg(warmup_start="2020-06-01", data_end="2020-08-31")
    root = tmp_path / "root"
    local_db_dir = tmp_path / "localdb"
    info = ensure_sim300(
        cfg,
        snapshot="sim300local",
        root=root,
        local_db_dir=local_db_dir,
        n_symbols=32,
        n_members=30,
        n_replacements=2,
    )
    assert info["ingested"] is True
    assert info["quality"]["ok"] is True
    assert (local_db_dir / "research_sim300local.duckdb").exists()
    assert not (root / "data" / "database" / "research.duckdb").exists()
    assert str(local_db_dir) in str(info["duckdb"])
    assert info["raw_manifest"]["counts"]["bars"] == info["counts"]["bars"]
    tables = load_snapshot("synthetic", "sim300local", root=root, config=cfg)
    assert len(tables["members"]) == 32
    assert len(set(tables["members"]["symbol"])) == 32

    # second call is a no-op (processed usable and matching raw)
    again = ensure_sim300(
        cfg,
        snapshot="sim300local",
        root=root,
        local_db_dir=local_db_dir,
        n_symbols=32,
        n_members=30,
        n_replacements=2,
    )
    assert again["ingested"] is False
    assert again["counts"]["bars"] == info["counts"]["bars"]


def test_sim300_invalid_sizes_rejected(tmp_path):
    cfg = _cfg(warmup_start="2020-01-01", data_end="2020-03-31")
    with pytest.raises(InputError):
        generate_universe_fixture(cfg, snapshot="bad1", root=tmp_path, n_symbols=32, n_members=40, n_replacements=2)
    with pytest.raises(InputError):
        generate_universe_fixture(cfg, snapshot="bad2", root=tmp_path, n_symbols=32, n_members=30, n_replacements=5)
    with pytest.raises(InputError):
        generate_universe_fixture(cfg, snapshot="bad3", root=tmp_path, n_symbols=32, n_members=30, n_replacements=0)


# ---------------------------------------------------------------------------
# Quarterly schedule, labels, purge folds and exclusions
# ---------------------------------------------------------------------------


def test_quarterly_schedule_quarter_ends_and_dev_cutoff():
    cal = _weekday_calendar("2015-01-01", "2024-12-31")
    schedule, audit = build_quarterly_schedule_audited(cal, "2015-01-01", "2024-12-31", data_end="2024-12-31")
    assert list(schedule.columns) == ["signal_date", "entry_date", "next_signal_date", "next_entry_date"]
    dates = pd.DatetimeIndex(cal["date"])
    month_ends = set(month_end_trading_days(dates))
    assert len(schedule) == 38  # 2015Q1..2024Q2
    assert schedule["signal_date"].iloc[0] == pd.Timestamp("2015-03-31")
    assert schedule["signal_date"].iloc[-1] == pd.Timestamp("2024-06-28")
    assert set(schedule["signal_date"].dt.month.unique()) == {3, 6, 9, 12}
    for r in schedule.itertuples(index=False):
        assert pd.Timestamp(r.signal_date) in month_ends
        idx = dates.get_loc(pd.Timestamp(r.signal_date))
        assert pd.Timestamp(r.entry_date) == dates[idx + 1]
        nidx = dates.get_loc(pd.Timestamp(r.next_signal_date))
        assert pd.Timestamp(r.next_entry_date) == dates[nidx + 1]
        assert pd.Timestamp(r.next_signal_date).to_period("Q") == pd.Timestamp(r.signal_date).to_period("Q") + 1
        assert pd.Timestamp(r.next_entry_date) > pd.Timestamp(r.entry_date)
        assert pd.Timestamp(r.next_entry_date) <= pd.Timestamp("2024-12-31")

    skipped = audit.loc[audit["status"] == "skipped"].set_index("signal_date")
    assert pd.Timestamp("2024-09-30") in skipped.index
    assert skipped.loc[pd.Timestamp("2024-09-30"), "reason"] == "next_entry_after_data_end"
    assert pd.Timestamp("2024-12-31") in skipped.index
    assert skipped.loc[pd.Timestamp("2024-12-31"), "reason"] == "missing_entry"

    eval_sched = schedule.loc[schedule["signal_date"].dt.year.isin(list(DEV_YEARS))]
    assert len(eval_sched) == 18  # 2020Q1..2024Q2
    assert eval_sched["signal_date"].min() == pd.Timestamp("2020-03-31")
    assert eval_sched["signal_date"].max() == pd.Timestamp("2024-06-28")


def test_quarterly_labels_use_quarter_holding_period():
    cal = _weekday_calendar("2024-01-01", "2024-12-31")
    schedule, _ = build_quarterly_schedule_audited(cal, "2024-01-01", "2024-12-31", data_end="2024-12-31")
    assert len(schedule) == 2  # 2024Q1 and 2024Q2
    dates = pd.DatetimeIndex(cal["date"])
    rows = []
    for sym, base in (("AAA", 10.0), ("BBB", 20.0)):
        price = base + 0.01 * np.arange(len(dates))
        for d, px in zip(dates, price):
            rows.append(
                {
                    "date": d,
                    "symbol": sym,
                    "open": px,
                    "close": px,
                    "adj_open": px,
                    "adj_close": px,
                    "turnover": 0.01,
                    "status": "normal",
                    "volume": 100,
                    "is_st": False,
                }
            )
    bars = pd.DataFrame(rows)
    events = pd.DataFrame(
        columns=["event_id", "symbol", "type", "record_date", "effective_date", "pay_date", "cash_per_share", "share_multiplier", "settlement_price"]
    )
    labels = build_labels(schedule, bars, events)
    assert len(labels) == 2 * 2  # 2 quarters x 2 symbols
    assert set(labels["label_status"]) == {"ok"}
    base_by_symbol = {"AAA": 10.0, "BBB": 20.0}
    for r in labels.itertuples(index=False):
        row = schedule.loc[schedule["signal_date"] == r.signal_date].iloc[0]
        entry = row["entry_date"]
        exit_d = row["next_entry_date"]
        idx = dates.get_indexer([pd.Timestamp(entry), pd.Timestamp(exit_d)])
        base = base_by_symbol[r.symbol]
        p_entry = base + 0.01 * idx[0]
        p_exit = base + 0.01 * idx[1]
        expected = p_exit / p_entry - 1.0
        assert r.forward_return == pytest.approx(expected, abs=1e-12)
        exit_day = pd.Timestamp(exit_d).normalize()
        expected_end = pd.Timestamp(f"{exit_day.date()} 09:30:00", tz="Asia/Shanghai")
        assert r.label_end == expected_end
        assert r.label_end.tzinfo is not None


def test_quarterly_label_purge_folds_use_quarter_end_maturity():
    cal = _weekday_calendar("2015-01-01", "2024-12-31")
    schedule = build_quarterly_schedule(cal, "2015-01-01", "2024-12-31", data_end="2024-12-31")
    dates = pd.DatetimeIndex(cal["date"])
    rows = []
    for sym, base in (("AAA", 10.0), ("BBB", 20.0), ("CCC", 30.0)):
        price = base + 0.02 * np.arange(len(dates))
        for d, px in zip(dates, price):
            rows.append(
                {"date": d, "symbol": sym, "open": px, "close": px, "adj_open": px, "adj_close": px,
                 "turnover": 0.01, "status": "normal", "volume": 100, "is_st": False}
            )
    bars = pd.DataFrame(rows)
    events = pd.DataFrame(
        columns=["event_id", "symbol", "type", "record_date", "effective_date", "pay_date", "cash_per_share", "share_multiplier", "settlement_price"]
    )
    labels = build_labels(schedule, bars, events)
    cfg = _cfg()
    folds = make_folds(labels, cfg, years=[2020, 2024])
    by_year = {f["test_year"]: f for f in folds}
    for y in (2020, 2024):
        f = by_year[y]
        # 3-month holds exit at the next quarter entry open (09:30 on the first
        # trading day of Jan/Apr/Jul/Oct).  Q3 exits exactly on (Y-1)-01-01
        # 09:30 >= validation_start (00:00) and Q4/Y-2 exits in April, so for
        # every fold Q3+Q4 of Y-2 are purged from training (14 months left) and
        # Q3+Q4 of the validation year are not matured by fit_asof (2 months left).
        assert f["audit"]["train_months"] == 14
        assert f["audit"]["val_months"] == 2
        assert f["audit"]["train_candidate_months"] == 16
        assert f["audit"]["val_candidate_months"] == 4
        assert f["audit"]["train_excluded_overlap_validation_rows"] > 0
        for key in f["train_keys"]:
            end = labels.loc[(labels["signal_date"] == key[0]) & (labels["symbol"] == key[1]), "label_end"].iloc[0]
            assert end < f["validation_start"]
        for key in f["val_keys"]:
            end = labels.loc[(labels["signal_date"] == key[0]) & (labels["symbol"] == key[1]), "label_end"].iloc[0]
            assert end < f["fit_asof"]
    # 2024 fold: validation 2023 keeps Q1/Q2 only (Q3 exits 2024-01-01 09:30,
    # Q4 exits 2024-04-01); training 2019-2022 drops Q3/Q4 of 2022.
    val_quarters = {pd.Timestamp(k[0]).to_period("Q") for k in by_year[2024]["val_keys"]}
    assert val_quarters == {pd.Period("2023Q1"), pd.Period("2023Q2")}
    assert pd.Period("2023Q3") not in val_quarters and pd.Period("2023Q4") not in val_quarters
    train_quarters = {pd.Timestamp(k[0]).to_period("Q") for k in by_year[2024]["train_keys"]}
    assert pd.Period("2022Q3") not in train_quarters
    assert pd.Period("2022Q4") not in train_quarters
    assert pd.Period("2019Q4") in train_quarters  # Q4 2019 matures 2020-04, before validation_start 2023-01-01
    assert pd.Period("2021Q4") in train_quarters


def test_excluded_period_rows_quarterly_and_monthly():
    cal = _weekday_calendar("2014-01-01", "2026-02-28")
    cfg = _cfg()
    rows = excluded_period_rows(cal, cfg)
    df = pd.DataFrame(rows)
    assert set(df["scope"]) == {"quarterly_sim42", "monthly_sim300_K_sweep", "monthly_sim42_baseline"}
    q = df.loc[df["scope"] == "quarterly_sim42"]
    assert set(pd.to_datetime(q["signal_date"])) == {pd.Timestamp("2024-09-30"), pd.Timestamp("2024-12-31")}
    q3 = q.loc[pd.to_datetime(q["signal_date"]) == pd.Timestamp("2024-09-30")].iloc[0]
    assert q3["reason"] == "holding_period_not_matured_by_dev_end"
    assert pd.Timestamp(q3["exit_or_next_signal_date"]) == pd.Timestamp("2025-01-01")
    q4 = q.loc[pd.to_datetime(q["signal_date"]) == pd.Timestamp("2024-12-31")].iloc[0]
    assert q4["reason"] == "entry_after_dev_end"
    assert pd.Timestamp(q4["entry_date"]) == pd.Timestamp("2025-01-01")
    m = df.loc[df["scope"] == "monthly_sim42_baseline"]
    assert set(pd.to_datetime(m["signal_date"])) == {pd.Timestamp("2024-11-29"), pd.Timestamp("2024-12-31")}
    m_nov = m.loc[pd.to_datetime(m["signal_date"]) == pd.Timestamp("2024-11-29")].iloc[0]
    assert m_nov["reason"] == "label_not_matured_by_dev_end"
    m_dec = m.loc[pd.to_datetime(m["signal_date"]) == pd.Timestamp("2024-12-31")].iloc[0]
    assert m_dec["reason"] == "entry_after_dev_end"


# ---------------------------------------------------------------------------
# K target weights and feasibility
# ---------------------------------------------------------------------------


def _toy_scores(n=60, signal_date="2024-01-31", tie_at_30=True):
    syms = [f"S{i:03d}" for i in range(1, n + 1)]
    score = np.array([100.0 - i for i in range(1, n + 1)])
    if tie_at_30 and n >= 31:
        score[29] = 69.5
        score[30] = 69.5
    return pd.DataFrame({"signal_date": pd.Timestamp(signal_date), "symbol": syms, "score": score})


def test_topk_targets_weights_tiebreak_and_audit():
    scores = _toy_scores()
    targets, audit = make_topk_targets(scores, 30)
    assert len(targets) == 30
    assert targets["rank"].tolist() == list(range(1, 31))
    assert np.allclose(targets["target_weight"], 1.0 / 30)
    assert targets["target_weight"].sum() == pytest.approx(1.0)
    assert targets["symbol"].nunique() == 30
    # tie at the 30/31 boundary: symbol ascending wins (S030 before S031)
    assert "S030" in set(targets["symbol"])
    assert "S031" not in set(targets["symbol"])
    assert targets.loc[targets["rank"] == 30, "symbol"].iloc[0] == "S030"
    assert int(audit.iloc[0]["n_universe"]) == 60
    assert int(audit.iloc[0]["n_selected"]) == 30
    assert audit.iloc[0]["k_over_n"] == pytest.approx(0.5)
    assert bool(audit.iloc[0]["feasible"]) is True
    assert audit.iloc[0]["reason"] == "ok"

    # order-independent and deterministic
    shuffled = scores.sample(frac=1.0, random_state=7).reset_index(drop=True)
    targets2, _ = make_topk_targets(shuffled, 30)
    pd.testing.assert_frame_equal(targets.reset_index(drop=True), targets2.reset_index(drop=True))

    # K = N (300-like "all"): all 60 names, weight 1/60
    all_targets, all_audit = make_topk_targets(scores, 60)
    assert len(all_targets) == 60
    assert np.allclose(all_targets["target_weight"], 1.0 / 60)
    assert all_targets["target_weight"].sum() == pytest.approx(1.0)
    assert all_audit.iloc[0]["k_over_n"] == pytest.approx(1.0)


def test_topk_targets_infeasible_cases_are_explicit():
    scores = _toy_scores()
    t100, a100 = make_topk_targets(scores, 100, min_names=100)
    assert t100.empty
    assert int(a100.iloc[0]["n_selected"]) == 0
    assert bool(a100.iloc[0]["feasible"]) is False
    assert a100.iloc[0]["reason"] == "fewer_names_than_k"

    t30_bad, a30_bad = make_topk_targets(scores, 30, min_names=61)
    assert t30_bad.empty
    assert bool(a30_bad.iloc[0]["feasible"]) is False
    assert a30_bad.iloc[0]["reason"] == "insufficient_universe"

    # monthly-per-signal audit rows (two dates), independent checks
    two = pd.concat([scores.assign(signal_date=pd.Timestamp("2024-01-31")), scores.assign(signal_date=pd.Timestamp("2024-02-29"))], ignore_index=True)
    t, a = make_targets(two, selection="top_k", k=30, min_names=30)
    assert t["signal_date"].nunique() == 2
    assert len(a) == 2 and a["feasible"].all()


def test_all_weight_targets_feasibility():
    scores = _toy_scores()
    targets, audit = make_all_weight_targets(scores, min_names=30, max_weight=0.05)
    assert len(targets) == 60
    assert np.allclose(targets["target_weight"], 1.0 / 60)
    assert targets["target_weight"].sum() == pytest.approx(1.0)
    assert bool(audit.iloc[0]["feasible"]) is True
    assert math.isnan(float(audit.iloc[0]["k_requested"]))
    assert audit.iloc[0]["k_over_n"] == pytest.approx(1.0)

    # max_weight too small to reach full investment
    t_bad, a_bad = make_all_weight_targets(scores, min_names=30, max_weight=0.01)
    assert t_bad.empty
    assert a_bad.iloc[0]["reason"] == "max_weight_infeasible"

    # fewer than min_names
    small = scores.head(29)
    t_small, a_small = make_all_weight_targets(small, min_names=30, max_weight=0.05)
    assert t_small.empty
    assert a_small.iloc[0]["reason"] == "insufficient_universe"


# ---------------------------------------------------------------------------
# Metrics, IC and paired block bootstrap
# ---------------------------------------------------------------------------


def test_period_metrics_quarterly_scaling():
    q_returns = [0.10, 0.10, 0.10, 0.10]
    dates = pd.bdate_range("2020-04-01", periods=5)
    mr = pd.DataFrame(
        {
            "signal_date": pd.bdate_range("2020-03-31", periods=4, freq="QE"),
            "return": q_returns,
            "fees": [100.0, 100.0, 100.0, 100.0],
            "turnover": [0.5, 0.5, 0.5, 0.5],
            "fee_drag": [0.001, 0.001, 0.001, 0.001],
            "n_trades": [10, 10, 10, 10],
        }
    )
    nav_daily = pd.DataFrame({"date": dates, "nav": [1.0, 1.1, 0.99, 1.2, 1.25], "fees": [0.0, 100.0, 0.0, 0.0, 0.0]})
    m = period_metrics(mr, nav_daily, frequency="Q", annual_rf=0.0, trading_days=252)
    total = 1.1 ** 4 - 1.0
    assert m["n_periods"] == 4
    assert m["mean_period_return"] == pytest.approx(0.10)
    assert m["total_return"] == pytest.approx(total)
    assert m["annualized_return"] == pytest.approx(total)  # 4 periods/year, n=4
    assert m["monthly_equivalent_return"] == pytest.approx((1.0 + total) ** (1.0 / 12.0) - 1.0)
    assert m["monthly_equivalent_return"] < m["mean_period_return"]
    assert m["max_drawdown"] == pytest.approx(0.10)  # 1.1 -> 0.99
    daily_ret = pd.Series([1.1 / 1.0 - 1.0, 0.99 / 1.1 - 1.0, 1.2 / 0.99 - 1.0, 1.25 / 1.2 - 1.0])
    assert m["annualized_volatility"] == pytest.approx(float(daily_ret.std(ddof=1) * math.sqrt(252)))
    assert m["sharpe_ratio"] == pytest.approx(float(daily_ret.mean() / daily_ret.std(ddof=1) * math.sqrt(252)))
    assert m["total_fees"] == pytest.approx(400.0)
    assert m["mean_fees_per_period"] == pytest.approx(100.0)
    assert m["mean_turnover_one_way"] == pytest.approx(0.5)
    assert m["fee_drag_mean"] == pytest.approx(0.001)
    assert m["win_rate"] == pytest.approx(1.0)


def test_period_metrics_monthly_scaling_and_empty():
    r = 0.01
    mr = pd.DataFrame(
        {
            "signal_date": pd.bdate_range("2020-01-31", periods=12, freq="ME"),
            "return": [r] * 12,
            "fees": [1.0] * 12,
            "turnover": [0.2] * 12,
            "fee_drag": [0.0001] * 12,
            "n_trades": [2] * 12,
        }
    )
    nav = 1.0 + 0.01 * np.arange(13)
    nav_daily = pd.DataFrame({"date": pd.bdate_range("2020-02-03", periods=13), "nav": nav, "fees": 1.0})
    m = period_metrics(mr, nav_daily, frequency="M", annual_rf=0.0, trading_days=252)
    assert m["n_periods"] == 12
    assert m["total_return"] == pytest.approx((1.0 + r) ** 12 - 1.0)
    assert m["annualized_return"] == pytest.approx((1.0 + r) ** 12 - 1.0)
    assert m["monthly_equivalent_return"] == pytest.approx(r)
    assert m["mean_period_return"] == pytest.approx(r)
    assert m["max_drawdown"] == pytest.approx(0.0)

    empty = period_metrics(pd.DataFrame(columns=["return", "fees", "turnover", "fee_drag"]), pd.DataFrame(), frequency="Q")
    assert empty["n_periods"] == 0
    assert math.isnan(empty["annualized_return"])


def test_ic_stats_by_model():
    ic = pd.DataFrame(
        {
            "signal_date": pd.bdate_range("2024-01-31", periods=4, freq="ME").tolist() * 2,
            "model_id": ["ridge"] * 4 + ["lightgbm"] * 4,
            "rank_ic": [0.1, 0.2, 0.3, 0.4, 0.5, 0.5, -0.1, 0.1],
            "pearson_ic": [0.1, 0.15, 0.25, 0.35, 0.4, 0.45, -0.05, 0.05],
        }
    )
    stats = ic_stats_by_model(ic)
    assert set(stats) == {"ridge", "lightgbm"}
    assert stats["ridge"]["n_ic_periods"] == 4
    assert stats["ridge"]["mean_rank_ic"] == pytest.approx(0.25)
    assert stats["ridge"]["std_rank_ic"] == pytest.approx(pd.Series([0.1, 0.2, 0.3, 0.4]).std(ddof=1))
    assert stats["ridge"]["icir"] == pytest.approx(0.25 / pd.Series([0.1, 0.2, 0.3, 0.4]).std(ddof=1))
    assert stats["ridge"]["ic_hit_rate"] == pytest.approx(1.0)
    assert stats["lightgbm"]["mean_rank_ic"] == pytest.approx(0.25)
    assert stats["lightgbm"]["ic_hit_rate"] == pytest.approx(0.75)
    assert ic_stats_by_model(pd.DataFrame()) == {}
    assert ic_stats_by_model(None) == {}


def test_paired_compare_constant_difference_has_degenerate_ci():
    dates = pd.date_range("2020-01-31", periods=18, freq="ME")
    rows = []
    for d in dates:
        rows.append({"signal_date": d, "strategy_id": "D_lightgbm", "return": 0.02})
        rows.append({"signal_date": d, "strategy_id": "C_ridge", "return": 0.01})
    frame = pd.DataFrame(rows)
    out = paired_compare(frame, value_col="return", group_col="strategy_id", left="D_lightgbm", right="C_ridge", block_len=2)
    assert out["n_periods"] == 18
    assert out["mean_diff"] == pytest.approx(0.01)
    assert out["ci_low"] == pytest.approx(0.01)
    assert out["ci_high"] == pytest.approx(0.01)
    assert out["std_diff"] == pytest.approx(0.0)
    assert out["win_rate"] == pytest.approx(1.0)
    assert out["ci_excludes_zero"] is True
    assert out["block_len_periods"] == 2
    assert out["n_boot"] == 10000 and out["seed"] == 42

    # deterministic for a non-constant series: same seed -> identical CI
    rows2 = []
    rng = np.random.default_rng(1)
    for i, d in enumerate(dates):
        rows2.append({"signal_date": d, "strategy_id": "D_lightgbm", "return": 0.01 + 0.001 * i})
        rows2.append({"signal_date": d, "strategy_id": "C_ridge", "return": 0.005})
    frame2 = pd.DataFrame(rows2)
    a = paired_compare(frame2, value_col="return", group_col="strategy_id", left="D_lightgbm", right="C_ridge", block_len=2)
    b = paired_compare(frame2, value_col="return", group_col="strategy_id", left="D_lightgbm", right="C_ridge", block_len=2)
    assert a["ci_low"] == b["ci_low"] and a["ci_high"] == b["ci_high"]
    assert a["ci_low"] <= a["mean_diff"] <= a["ci_high"]


def test_build_comparison_rows_block_lengths_for_monthly_and_quarterly():
    dates = pd.date_range("2020-01-31", periods=18, freq="ME")
    ic = pd.DataFrame(
        [{"signal_date": d, "model_id": m, "rank_ic": (0.10 if m == "lightgbm" else 0.05)} for d in dates for m in ("equal_score", "ridge", "lightgbm")]
    )
    ret = pd.DataFrame(
        [{"signal_date": d, "strategy_id": s, "return": (0.02 if s == "D_lightgbm" else 0.01)} for d in dates for s in ("A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm")]
    )
    q_rows = build_comparison_rows(
        experiment="quarterly", variant=VARIANT_QA, snapshot="sim42", k_variant=30,
        ic_frame=ic, returns_frame=ret, frequency="Q", ic_horizon="1M",
        block_len=QUARTERLY_BLOCK_LEN, block_len_months=6,
    )
    assert len(q_rows) == 3 + 6  # 3 ranking + 6 economic comparisons
    assert {r["layer"] for r in q_rows} == {"ranking", "economic"}
    for r in q_rows:
        assert r["block_len_periods"] == 2 and r["block_len_months"] == 6
        assert r["n_periods"] == 18
    assert _months_per_period("Q") == 3 and _months_per_period("M") == 1
    d_minus_c = [r for r in q_rows if r["comparison"] == "D_lightgbm_minus_C_ridge"][0]
    assert d_minus_c["mean_diff"] == pytest.approx(0.01)
    assert d_minus_c["ci_excludes_zero"] is True
    main_ic = [r for r in q_rows if r["layer"] == "ranking" and r["comparison"] == "lightgbm_minus_ridge"][0]
    assert main_ic["mean_diff"] == pytest.approx(0.05)


def test_experiment_config_hash_is_stable_and_sensitive():
    cfg = _cfg()
    h1 = experiment_config_hash(cfg)
    h2 = experiment_config_hash(dict(cfg))
    assert h1 == h2 and len(h1) == 64
    cfg2 = dict(cfg)
    cfg2["seed"] = 43
    cfg2["config_sha256"] = cfg["config_sha256"]
    assert experiment_config_hash(cfg2) != h1
    spec = experiment_spec(cfg)
    assert spec["k_values"] == list(K_VALUES)
    assert spec["quarterly_k"] == 30
    assert spec["bootstrap"]["quarterly_block_len"] == 2
    assert spec["snapshots"]["k_sweep"] == "sim300"


def test_score_frame_for_eval_merges_equal_score_and_models():
    dates = [pd.Timestamp("2024-01-31"), pd.Timestamp("2024-02-29")]
    eq_rows = [{"signal_date": d, "symbol": s, "score": 0.5} for d in dates for s in ("A", "B")]
    scores = pd.DataFrame(eq_rows)
    preds = pd.DataFrame(
        [{"model_id": m, "signal_date": d, "symbol": s, "score": 0.6} for m in ("ridge", "lightgbm") for d in dates for s in ("A", "B")]
    )
    out = score_frame_for_eval(scores, preds, dates)
    assert set(out["model_id"]) == {"equal_score", "ridge", "lightgbm"}
    assert len(out) == 3 * 2 * 2
    assert out["signal_date"].max() == pd.Timestamp("2024-02-29")


# ---------------------------------------------------------------------------
# Optional checks on delivered artifacts (skipped when not generated yet)
# ---------------------------------------------------------------------------


RUN_DIR = Path("runs") / "s1_5" / "topk_quarterly"


@pytest.mark.skipif(not (RUN_DIR / "summary.csv").exists(), reason="topk_quarterly run artifacts not generated")
def test_delivered_run_artifacts_contract():
    required = [
        "experiment_log.csv", "summary.csv", "monthly_ic.csv", "monthly_returns.csv",
        "comparisons.csv", "report.md", "manifest.json",
        "audit/universe_audit_sim300.csv", "audit/excluded_periods.csv",
        "audit/quarterly_schedule.csv", "audit/fold_audit.csv",
    ]
    for rel in required:
        assert (RUN_DIR / rel).exists(), rel

    summary = pd.read_csv(RUN_DIR / "summary.csv")
    log = pd.read_csv(RUN_DIR / "experiment_log.csv")
    ic = pd.read_csv(RUN_DIR / "monthly_ic.csv")
    mr = pd.read_csv(RUN_DIR / "monthly_returns.csv")
    comp = pd.read_csv(RUN_DIR / "comparisons.csv")
    ua = pd.read_csv(RUN_DIR / "audit" / "universe_audit_sim300.csv")

    for col in ["variant", "changed_conditions", "snapshot", "seed", "config_hash", "status", "n_periods", "timing_sec"]:
        assert col in log.columns
    for v in ["sim300_fixture", "K030", "K050", "K100", "K300", VARIANT_R, VARIANT_QA, VARIANT_QB]:
        assert v in set(log["variant"]), v

    # K sweep: 4 K x 4 strategies; 58 monthly periods; N=300 and K/N ratios recorded
    ksum = summary.loc[summary["experiment"] == "K_sweep"]
    assert len(ksum) == 16
    assert set(ksum["variant"]) == {"K030", "K050", "K100", "K300"}
    assert set(ksum["strategy_id"]) == {"A_equal_weight", "B_equal_score", "C_ridge", "D_lightgbm"}
    assert (ksum["n_periods"] == 58).all()
    assert (ksum["n_universe_mean"] == 300).all()
    assert ksum["n_infeasible_periods"].sum() == 0
    for k in (30, 50, 100, 300):
        vk = ksum.loc[ksum["variant"] == f"K{k:03d}"]
        top = vk.loc[vk["strategy_id"] != "A_equal_weight"]
        assert np.allclose(top["k_over_n_mean"], k / 300.0)
    a_rows = ksum.loc[ksum["strategy_id"] == "A_equal_weight"]
    assert a_rows["mean_rank_ic"].isna().all()
    assert np.allclose(a_rows["k_over_n_mean"], 1.0)

    # universe audit: 58 months, 300 eligible every month, A and all K feasible
    assert len(ua) == 58
    assert (ua["n_universe"] == 300).all()
    assert (ua["n_eligible"] == 300).all()
    assert ua["a_feasible"].all() and ua["k30_feasible"].all() and ua["k300_feasible"].all()

    # quarterly: 18 periods; IC horizons correctly labelled; 2 variants x 4 strategies
    qsum = summary.loc[summary["experiment"] == "quarterly"]
    assert len(qsum) == 8 and (qsum["n_periods"] == 18).all()
    assert set(qsum["variant"]) == {VARIANT_QA, VARIANT_QB}
    qa = qsum.loc[qsum["variant"] == VARIANT_QA]
    qb = qsum.loc[qsum["variant"] == VARIANT_QB]
    assert (qa["ic_horizon"] == "1M").all() and (qb["ic_horizon"] == "3M").all()
    assert qa["n_ic_periods"].max() == 18 and qb["n_ic_periods"].max() == 18
    assert (qa["holding_months"] == 3).all() and (qb["holding_months"] == 3).all()
    # A/B identical across QA and QB by construction
    for sid in ("A_equal_weight", "B_equal_score"):
        a_map = qa.loc[qa["strategy_id"] == sid, "mean_period_return"].iloc[0]
        b_map = qb.loc[qb["strategy_id"] == sid, "mean_period_return"].iloc[0]
        assert a_map == pytest.approx(b_map, abs=1e-12)

    # row counts and IC coverage
    assert len(mr.loc[mr["experiment"] == "K_sweep"]) == 16 * 58
    assert len(mr.loc[mr["experiment"] == "quarterly"]) == 8 * 18
    assert len(ic.loc[ic["experiment"] == "K_sweep"]) == 4 * 3 * 58
    assert len(ic.loc[ic["experiment"] == "quarterly"]) == 2 * 3 * 18
    assert len(comp.loc[comp["experiment"] == "K_sweep"]) == 4 * (3 + 6)
    assert len(comp.loc[comp["experiment"] == "quarterly"]) == 2 * (3 + 6)

    # block lengths: monthly 6 / quarterly 2 quarters = 6 months
    kc = comp.loc[comp["experiment"] == "K_sweep"]
    qc = comp.loc[comp["experiment"] == "quarterly"]
    assert (kc["block_len_periods"] == 6).all() and (kc["block_len_months"] == 6).all()
    assert (qc["block_len_periods"] == 2).all() and (qc["block_len_months"] == 6).all()
    assert (kc["n_periods"] == 58).all() and (qc["n_periods"] == 18).all()

    # reference reproduction against runs/demo-01 (exact within float tolerance)
    demo = Path("runs") / "demo-01" / "metrics" / "comparisons.csv"
    if demo.exists():
        ref = pd.read_csv(RUN_DIR / "audit" / "reference_reproduction.csv")
        assert len(ref) == 8
        assert ref["abs_diff_mean"].max() <= 1e-9
        assert ref["abs_diff_ci_low"].max() <= 1e-9
        assert ref["abs_diff_ci_high"].max() <= 1e-9


@pytest.mark.skipif(
    not (Path("data") / "processed" / "synthetic" / "sim300" / "quality.json").exists(),
    reason="sim300 snapshot not generated",
)
def test_delivered_sim300_snapshot_contract():
    import json

    root = Path("data")
    quality = json.loads((root / "processed" / "synthetic" / "sim300" / "quality.json").read_text(encoding="utf-8"))
    assert bool(quality["ok"]) is True
    manifest = json.loads((root / "raw" / "synthetic" / "sim300" / "_manifest.json").read_text(encoding="utf-8"))
    assert manifest["generator"] == "quantlab.data.universe_fixture"
    assert len(manifest["symbols"]) == 320
    assert manifest["membership"]["initial_members"] == 300
    assert manifest["membership"]["replacements_per_year"] == 20
    assert manifest["counts"]["bars"] == 3173 * 320
    assert manifest["counts"]["members"] == 300 + 12 * 20
    assert len(manifest["membership"]["rotations"]) == 12
    # 2020-2024 quarter/month end membership is exactly 300
    members = pd.read_parquet(root / "processed" / "synthetic" / "sim300" / "members.parquet")
    from quantlab.data.calendar import universe_at

    dates = pd.bdate_range("2020-01-01", "2024-12-31")
    months = pd.Series(dates).groupby(dates.to_period("M")).max()
    counts = {len(universe_at(members, d)) for d in months}
    assert counts == {300}
