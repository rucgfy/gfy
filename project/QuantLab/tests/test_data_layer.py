"""Tests for the QuantLab data layer (Module A).

Covered:
* schema / contract rejection (duplicate keys, overlaps, bad prices, timezone,
  missing columns, ...);
* left-closed/right-open membership intervals and ``universe_at``;
* calendar month-end selection, holidays, partial cutoff and tail audit;
* deterministic synthetic fixture properties (64 symbols, 60 members, July
  rotation, retained pre-inclusion bars, positive prices, PIT fundamentals);
* ingest/load, manifest hashes, DuckDB views and date cutoffs;
* point-in-time fundamentals/events filtering with a small hand-built snapshot;
* leading-zero security codes preserved through CSV -> Parquet -> load;
* demo-config boundary expectations (2015-01 .. 2024-10 on a 2024-12-31
  cutoff calendar; full calendar through 2025-12 with next_entry 2026-02-02).

All data used here is created in pytest temp directories; only
``configs/demo.toml`` is read from the project.  The tests never touch the
project's generated ``data/`` snapshot.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from quantlab.config import load_config
from quantlab.data import (
    apply_cutoff,
    availability,
    build_schedule,
    build_schedule_audited,
    fetch_snapshot,
    generate_fixture,
    ingest_snapshot,
    load_snapshot,
    universe_at,
    validate_tables,
)
from quantlab.data.validate import SCHEMAS, TABLE_ORDER, empty_table
from quantlab.errors import DataValidationError, InputError

MINI_CONFIG = {"seed": 42, "warmup_start": "2018-01-01", "data_end": "2022-06-30"}
ONE_YEAR_CONFIG = {"seed": 42, "warmup_start": "2020-01-01", "data_end": "2020-12-31"}
TINY_SYMBOLS = ["000001", "000002"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_tables(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {k: v.copy(deep=True) for k, v in tables.items()}


def _write_raw_frame(raw_dir: Path, name: str, df: pd.DataFrame) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    out.to_csv(raw_dir / f"{name}.csv", index=False, encoding="utf-8", lineterminator="\n")


def _tiny_frames() -> dict[str, pd.DataFrame]:
    """A small but complete snapshot with leading-zero codes, PIT reports and events."""

    dates = pd.bdate_range("2024-01-02", "2024-09-30")
    rows: list[dict] = []
    for i, d in enumerate(dates):
        for j, sym in enumerate(TINY_SYMBOLS):
            close = round(10.0 + 0.01 * i + 5.0 * j + 0.005 * i * j, 2)
            rows.append(
                {
                    "date": d,
                    "symbol": sym,
                    "open": close,
                    "close": close,
                    "adj_open": close,
                    "adj_close": close,
                    "turnover": round(0.01 + 0.001 * (i % 5), 6),
                    "status": "normal",
                    "volume": 1_000_000 + 1000 * i,
                    "is_st": False,
                }
            )
    bars = pd.DataFrame(rows)
    prev_close = bars.groupby("symbol")["close"].shift(1).fillna(bars["close"])
    limit_up = (prev_close * 1.10).round(2)
    limit_down = (prev_close * 0.90).round(2)
    rules = pd.DataFrame(
        {
            "date": bars["date"],
            "symbol": bars["symbol"],
            "buy_min": 100,
            "buy_step": 100,
            "sell_step": 100,
            "limit_up": limit_up,
            "limit_down": limit_down,
            "has_limit": True,
            "can_buy_open": bars["open"] < limit_up,
            "can_sell_open": bars["open"] > limit_down,
        }
    )
    exposures = pd.DataFrame(
        {
            "date": bars["date"],
            "symbol": bars["symbol"],
            "industry": "TestIndustry",
            "market_cap": (bars["close"] * 100_000_000).round(2),
        }
    )
    benchmark = pd.DataFrame(
        {
            "date": dates,
            "close": (1000.0 + np.arange(len(dates)) * 0.5).round(4),
            "index_code": "TESTIDX",
            "return_type": "price",
        }
    )
    calendar = pd.DataFrame({"date": dates})
    members = pd.DataFrame(
        [
            {"symbol": "000001", "in_date": "2024-01-02", "out_date": None},
            {"symbol": "000002", "in_date": "2024-01-02", "out_date": "2024-07-01"},
            {"symbol": "000002", "in_date": "2024-08-01", "out_date": None},
        ]
    )
    fundamentals = pd.DataFrame(
        [
            {
                "symbol": "000001", "report_end": "2022-12-31",
                "available_at": "2023-04-20T15:00:00+08:00", "version": 1,
                "net_profit_ytd": 100.0, "equity": 500.0, "revenue_ytd": 1000.0,
                "assets": 800.0, "liabilities": 300.0, "ocf_ytd": 120.0,
            },
            {
                "symbol": "000001", "report_end": "2023-12-31",
                "available_at": "2024-03-20T15:00:00+08:00", "version": 1,
                "net_profit_ytd": 110.0, "equity": 550.0, "revenue_ytd": 1100.0,
                "assets": 900.0, "liabilities": 350.0, "ocf_ytd": 130.0,
            },
            {
                "symbol": "000001", "report_end": "2023-12-31",
                "available_at": "2024-08-15T18:00:00+08:00", "version": 2,
                "net_profit_ytd": 120.0, "equity": 560.0, "revenue_ytd": 1120.0,
                "assets": 910.0, "liabilities": 350.0, "ocf_ytd": 140.0,
            },
            {
                "symbol": "000002", "report_end": "2023-12-31",
                "available_at": "2024-04-25T16:00:00+08:00", "version": 1,
                "net_profit_ytd": 50.0, "equity": 300.0, "revenue_ytd": 600.0,
                "assets": 500.0, "liabilities": 200.0, "ocf_ytd": 60.0,
            },
        ]
    )
    events = pd.DataFrame(
        [
            {
                "event_id": "E1", "symbol": "000001", "type": "dividend",
                "record_date": "2024-06-10", "effective_date": "2024-06-11",
                "pay_date": "2024-06-20", "cash_per_share": 0.2,
                "share_multiplier": None, "settlement_price": None,
            },
            {
                "event_id": "E2", "symbol": "000002", "type": "dividend",
                "record_date": "2024-06-27", "effective_date": "2024-07-01",
                "pay_date": "2024-07-05", "cash_per_share": 0.1,
                "share_multiplier": None, "settlement_price": None,
            },
            {
                "event_id": "E3", "symbol": "000001", "type": "stock_split",
                "record_date": "2024-08-15", "effective_date": "2024-08-16",
                "pay_date": None, "cash_per_share": None,
                "share_multiplier": 2.0, "settlement_price": None,
            },
            {
                "event_id": "E4", "symbol": "000002", "type": "delisting",
                "record_date": "2024-09-10", "effective_date": "2024-09-11",
                "pay_date": None, "cash_per_share": None,
                "share_multiplier": None, "settlement_price": 3.5,
            },
        ]
    )
    return {
        "calendar": calendar,
        "members": members,
        "bars": bars,
        "security_rules": rules,
        "events": events,
        "benchmark": benchmark,
        "fundamentals": fundamentals,
        "exposures": exposures,
    }


def _write_tiny_snapshot(root: Path, snapshot: str = "tiny") -> Path:
    raw = root / "data" / "raw" / "local" / snapshot
    for name, frame in _tiny_frames().items():
        _write_raw_frame(raw, name, frame)
    return raw


# ---------------------------------------------------------------------------
# Session fixtures (small synthetic fixture + hand-built PIT snapshot)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def mini_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("ql_mini")
    generate_fixture(MINI_CONFIG, "mini", root=root)
    load_snapshot("synthetic", "mini", root=root)  # auto-ingests
    return root


@pytest.fixture(scope="session")
def mini(mini_root) -> dict[str, pd.DataFrame]:
    return load_snapshot("synthetic", "mini", root=mini_root)


@pytest.fixture(scope="session")
def tiny_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("ql_tiny")
    _write_tiny_snapshot(root)
    return root


@pytest.fixture(scope="session")
def tiny(tiny_root) -> dict[str, pd.DataFrame]:
    return load_snapshot("local", "tiny", root=tiny_root)  # auto-ingests raw/local/tiny


# ---------------------------------------------------------------------------
# Fixture properties
# ---------------------------------------------------------------------------


def test_fixture_calendar_membership_and_rotation(mini):
    cal = mini["calendar"]["date"]
    bars = mini["bars"]
    members = mini["members"]
    expected = pd.bdate_range("2018-01-01", "2022-06-30")
    assert list(cal) == list(expected)
    assert bool((cal.dt.dayofweek < 5).all())
    assert cal.is_monotonic_increasing and not cal.duplicated().any()

    assert sorted(bars["symbol"].unique()) == [f"SIM{i:04d}" for i in range(1, 65)]
    assert len(members) == 60 + 4 * 4  # initial 60 + 4 rotations x 4 entrants

    # Exactly 60 members at every close: membership intervals never overlap and
    # always tile the full calendar with 60 names.
    pos = {d: i for i, d in enumerate(cal)}
    active = np.zeros(len(cal), dtype=int)
    for r in members.itertuples(index=False):
        start = pos[r.in_date]
        stop = pos[r.out_date] if pd.notna(r.out_date) else len(cal)
        assert stop > start
        active[start:stop] += 1
    assert int(active.min()) == 60 and int(active.max()) == 60

    # Four replacements on the first July trading day of each year.
    for year in (2018, 2019, 2020, 2021):
        rot = cal[(cal.dt.year == year) & (cal.dt.month == 7)].iloc[0]
        assert int((members["in_date"] == rot).sum()) == 4
        assert int((members["out_date"] == rot).sum()) == 4

    assert sorted(members["symbol"].unique()) == sorted(bars["symbol"].unique())
    # Exited names can re-enter later (at least one full year on the bench).
    assert int(members.groupby("symbol").size().max()) == 2
    # Pre-inclusion bars are retained for every symbol (all 64 start on day 1).
    assert bars.groupby("symbol")["date"].min().eq(cal.iloc[0]).all()
    first_in = members.groupby("symbol")["in_date"].min()
    late = first_in[first_in > cal.iloc[0]]
    assert len(late) == 4  # SIM0061..SIM0064 enter at the first July rotation
    for sym, in_date in late.items():
        assert (bars.loc[bars["symbol"] == sym, "date"] < in_date).any()


def test_fixture_prices_and_supporting_tables(mini):
    bars = mini["bars"]
    cal = mini["calendar"]["date"]
    for c in ("open", "close", "adj_open", "adj_close"):
        assert bars[c].notna().all() and (bars[c] > 0).all()
    assert (bars["turnover"] >= 0).all() and bars["turnover"].notna().all()
    assert (bars["volume"] >= 0).all()
    assert (bars["adj_open"] == bars["open"]).all()
    assert (bars["adj_close"] == bars["close"]).all()
    assert set(bars["status"]) == {"normal"}
    assert bars["is_st"].dtype == bool and not bool(bars["is_st"].any())
    assert len(bars) == 64 * len(cal)
    assert not bars.duplicated(["date", "symbol"]).any()

    for t in TABLE_ORDER:
        assert list(mini[t].columns) == SCHEMAS[t], t

    # events is an explicit, fully typed empty table (no corporate actions).
    ev = mini["events"]
    assert ev.empty and list(ev.columns) == SCHEMAS["events"]
    assert str(ev["effective_date"].dtype) == "datetime64[ns]"

    rules = mini["security_rules"]
    assert len(rules) == len(bars)
    assert rules["has_limit"].all() and rules["can_buy_open"].dtype == bool
    assert (rules["buy_min"] == 100).all() and (rules["buy_step"] == 100).all()
    assert (rules["limit_up"] > 0).all() and (rules["limit_down"] > 0).all()
    assert (rules["limit_down"] <= rules["limit_up"]).all()
    assert set(rules["can_buy_open"].unique()) <= {True, False}
    assert set(rules["can_sell_open"].unique()) <= {True, False}

    bench = mini["benchmark"]
    assert len(bench) == len(cal) and (bench["close"] > 0).all()
    assert bench["index_code"].nunique() == 1 and bench["return_type"].iloc[0] in {"price", "total_return"}
    assert list(bench["date"]) == list(cal)

    exp = mini["exposures"]
    assert len(exp) == len(bars) and (exp["market_cap"] > 0).all()
    assert exp["industry"].notna().all() and exp["industry"].str.len().gt(0).all()

    f = mini["fundamentals"]
    assert len(f) > 0
    assert str(f["available_at"].dtype) == "datetime64[ns, Asia/Shanghai]"
    assert set(f["version"].unique()) == {1, 2}  # original reports + restatements
    # available_at is strictly after the report period end (local date).
    local_avail = f["available_at"].dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    assert bool((local_avail.dt.normalize() > f["report_end"]).all())
    # Accounting identity holds for every simulated report/restatement.
    assert np.allclose(f["assets"], f["equity"] + f["liabilities"], atol=0.011)


def test_raw_and_processed_manifests_and_dictionary(mini_root, mini):
    raw = mini_root / "data" / "raw" / "synthetic" / "mini"
    proc = mini_root / "data" / "processed" / "synthetic" / "mini"
    rawm = json.loads((raw / "_manifest.json").read_text(encoding="utf-8"))
    assert rawm["source_kind"] == "synthetic" and rawm["is_synthetic"] is True
    assert rawm["seed"] == 42
    assert rawm["calendar"]["first_trading_day"] == "2018-01-01"
    assert rawm["calendar"]["last_trading_day"] == "2022-06-30"
    for t in TABLE_ORDER:
        info = rawm["files"][f"{t}.csv"]
        assert info["rows"] == len(mini[t])
        assert info["sha256"] == _sha256(raw / f"{t}.csv")
    assert "_manifest.json" not in rawm["files"]  # never self-hashes
    dictionary = (raw / "_data_dictionary.md").read_text(encoding="utf-8")
    assert "SYNTHETIC" in dictionary and "left-closed" in dictionary and "available_at" in dictionary
    assert rawm["files"]["_data_dictionary.md"]["sha256"] == _sha256(raw / "_data_dictionary.md")

    pm = json.loads((proc / "manifest.json").read_text(encoding="utf-8"))
    q = json.loads((proc / "quality.json").read_text(encoding="utf-8"))
    assert pm["source_kind"] == "synthetic" and pm["is_synthetic"] is True
    assert pm["validation"]["ok"] is True and pm["validation"]["warning_count"] == 0
    assert q["ok"] is True and q["error_count"] == 0 and q["warning_count"] == 0
    assert q["rejects_path"] is None
    assert q["row_counts"] == {t: len(mini[t]) for t in TABLE_ORDER}
    json.dumps(q)  # JSON-serialisable
    for t in TABLE_ORDER:
        assert pm["tables"][t]["rows"] == len(mini[t])
        assert pm["tables"][t]["sha256"] == _sha256(proc / f"{t}.parquet")
        assert pm["outputs"][f"{t}.parquet"]["sha256"] == _sha256(proc / f"{t}.parquet")
    for fname, info in pm["data_inputs"].items():
        assert info["sha256"] == _sha256(raw / fname)
    for fname, info in pm["inputs"].items():
        assert info["sha256"] == _sha256(raw / fname)
    assert pm["outputs"]["quality.json"]["sha256"] == _sha256(proc / "quality.json")
    assert pm["duckdb"]["path"] == "data/database/research.duckdb"
    assert set(pm["duckdb"]["views"]) == set(TABLE_ORDER)
    assert pm["normalization_warnings"] == [] and pm["missing_optional_files"] == []


def test_duckdb_same_named_views_match_processed_tables(mini_root, mini):
    db = mini_root / "data" / "database" / "research.duckdb"
    con = duckdb.connect(str(db), read_only=True)
    try:
        views = {
            r[0]
            for r in con.execute(
                "SELECT view_name FROM duckdb_views() WHERE NOT internal"
            ).fetchall()
        }
        assert views == set(TABLE_ORDER)
        for t in TABLE_ORDER:
            n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            assert n == len(mini[t]), t
        max_date = con.execute("SELECT MAX(date) FROM bars").fetchone()[0]
        assert pd.Timestamp(max_date) == mini["bars"]["date"].max()
        tz_type = con.execute("SELECT typeof(available_at) FROM fundamentals LIMIT 1").fetchone()[0]
        assert "TIMESTAMP WITH TIME ZONE" in tz_type.upper()
    finally:
        con.close()


# ---------------------------------------------------------------------------
# Validation: clean quality, warnings, blocking errors
# ---------------------------------------------------------------------------


def test_tiny_snapshot_is_clean_and_preserves_leading_zero_symbols(tiny_root, tiny):
    q = validate_tables(tiny)
    assert q["ok"] is True and q["error_count"] == 0 and q["warning_count"] == 0
    json.dumps(q)
    assert q["row_counts"]["bars"] == len(tiny["bars"])
    assert q["rejects_path"] is None
    # Leading zeros survived raw CSV -> normalized Parquet -> load.
    assert sorted(tiny["members"]["symbol"].unique()) == TINY_SYMBOLS
    assert sorted(tiny["bars"]["symbol"].unique()) == TINY_SYMBOLS
    raw_text = (tiny_root / "data" / "raw" / "local" / "tiny" / "bars.csv").read_text(encoding="utf-8")
    assert "000001" in raw_text
    assert tiny["bars"]["symbol"].dtype == object
    # Empty frames for optional tables would be typed; the tiny snapshot has all tables.
    assert len(tiny["events"]) == 4 and len(tiny["fundamentals"]) == 4


def test_validate_missing_core_raises_and_missing_optional_warns(tiny):
    core = {"calendar": tiny["calendar"], "members": tiny["members"], "bars": tiny["bars"]}
    with pytest.raises(DataValidationError) as ei:
        validate_tables({"calendar": tiny["calendar"], "bars": tiny["bars"]})  # members missing
    assert "members" in str(ei.value)
    assert ei.value.quality["ok"] is False

    q = validate_tables(core)
    assert q["ok"] is True
    assert q["warning_count"] >= 5  # five optional tables absent
    missing_tables = {w["table"] for w in q["warnings"] if w["check"] == "table_present"}
    assert {"security_rules", "events", "benchmark", "fundamentals", "exposures"} <= missing_tables


def test_empty_typed_events_table_is_accepted(tiny):
    tables = _copy_tables(tiny)
    tables["events"] = empty_table("events")
    q = validate_tables(tables)
    assert q["ok"] is True and q["warning_count"] == 0
    assert list(tables["events"].columns) == SCHEMAS["events"]


def _mut_duplicate_bars(t):
    t["bars"] = pd.concat([t["bars"], t["bars"].iloc[[0]]], ignore_index=True)


def _mut_duplicate_calendar(t):
    t["calendar"] = pd.concat([t["calendar"], t["calendar"].iloc[[0]]], ignore_index=True)


def _mut_unsorted_calendar(t):
    t["calendar"] = t["calendar"].iloc[::-1].reset_index(drop=True)


def _mut_missing_column(t):
    t["bars"] = t["bars"].drop(columns=["adj_close"])


def _mut_negative_price(t):
    t["bars"].loc[3, "open"] = -1.0


def _mut_zero_adj_close(t):
    t["bars"].loc[3, "adj_close"] = 0.0


def _mut_negative_turnover(t):
    t["bars"].loc[3, "turnover"] = -0.01


def _mut_numeric_symbol(t):
    t["bars"]["symbol"] = 1


def _mut_bad_status(t):
    t["bars"].loc[0, "status"] = "halted"


def _mut_bad_is_st(t):
    b = t["bars"]
    b["is_st"] = b["is_st"].astype(object)
    b.loc[0, "is_st"] = "maybe"


def _mut_bar_outside_calendar(t):
    t["bars"].loc[0, "date"] = pd.Timestamp("2024-01-01")  # Monday, but not in this calendar


def _mut_overlap_members(t):
    extra = pd.DataFrame(
        [
            {
                "symbol": "000001",
                "in_date": pd.Timestamp("2024-05-01"),
                "out_date": pd.Timestamp("2024-06-03"),
            }
        ]
    )
    t["members"] = pd.concat([t["members"], extra], ignore_index=True)


def _mut_member_bad_order(t):
    t["members"].loc[0, "out_date"] = t["members"].loc[0, "in_date"]


def _mut_naive_available_at(t):
    t["fundamentals"]["available_at"] = t["fundamentals"]["available_at"].dt.tz_localize(None)


def _mut_available_before_report(t):
    f = t["fundamentals"]
    i = f.index[(f["report_end"] == pd.Timestamp("2023-12-31")) & (f["version"] == 1)][0]
    f.loc[i, "available_at"] = pd.Timestamp("2023-12-31 12:00", tz="Asia/Shanghai")


def _mut_limit_inverted(t):
    r = t["security_rules"]
    r.loc[0, "limit_down"] = r.loc[0, "limit_up"] * 2.0


def _mut_event_date_order(t):
    t["events"].loc[0, "effective_date"] = pd.Timestamp("2024-06-01")


def _mut_duplicate_event_id(t):
    t["events"].loc[1, "event_id"] = t["events"].loc[0, "event_id"]


@pytest.mark.parametrize(
    "mutator,expected",
    [
        (_mut_duplicate_bars, "primary_key_unique"),
        (_mut_duplicate_calendar, "primary_key_unique"),
        (_mut_unsorted_calendar, "sorted_ascending"),
        (_mut_missing_column, "adj_close"),
        (_mut_negative_price, "positive:open"),
        (_mut_zero_adj_close, "positive:adj_close"),
        (_mut_negative_turnover, "nonnegative:turnover"),
        (_mut_numeric_symbol, "string_dtype:symbol"),
        (_mut_bad_status, "status_values"),
        (_mut_bad_is_st, "bool_type:is_st"),
        (_mut_bar_outside_calendar, "date_in_calendar"),
        (_mut_overlap_members, "membership_overlap"),
        (_mut_member_bad_order, "interval_order"),
        (_mut_naive_available_at, "timezone_required:available_at"),
        (_mut_available_before_report, "available_after_report_end"),
        (_mut_limit_inverted, "limit_order"),
        (_mut_event_date_order, "event_date_order"),
        (_mut_duplicate_event_id, "primary_key_unique"),
    ],
)
def test_validate_tables_rejects_blocking_issues(tiny, mutator, expected):
    tables = _copy_tables(tiny)
    mutator(tables)
    with pytest.raises(DataValidationError) as ei:
        validate_tables(tables)
    exc = ei.value
    text = str(exc) + "\n" + (exc.detail or "")
    assert expected in text
    assert exc.quality["ok"] is False
    assert exc.quality["error_count"] >= 1
    assert exc.quality["errors"], "quality must list the blocking checks"
    # Never silently repaired, never partially mutated.
    assert all(isinstance(err, dict) and err["table"] for err in exc.quality["errors"])


def test_validate_does_not_repair_input_frames(tiny):
    before = _copy_tables(tiny)
    bad = _copy_tables(tiny)
    bad["bars"].loc[3, "open"] = -1.0
    with pytest.raises(DataValidationError):
        validate_tables(bad)
    # caller's good copy still validates and bad copy was not auto-repaired
    assert validate_tables(tiny)["ok"] is True
    assert float(bad["bars"].loc[3, "open"]) == -1.0
    pd.testing.assert_frame_equal(before["bars"], tiny["bars"])


def test_ingest_failure_writes_quality_and_rejects_but_no_manifest(tiny_root, tmp_path):
    raw_bad = tiny_root / "data" / "raw" / "local" / "tiny_bad"
    shutil.copytree(tiny_root / "data" / "raw" / "local" / "tiny", raw_bad)
    bars = pd.read_csv(raw_bad / "bars.csv", dtype=str)
    bars = pd.concat([bars, bars.iloc[[0]]], ignore_index=True)  # duplicate (date, symbol)
    bars.to_csv(raw_bad / "bars.csv", index=False, encoding="utf-8")

    with pytest.raises(DataValidationError) as ei:
        load_snapshot("local", "tiny_bad", root=tiny_root)
    text = str(ei.value) + "\n" + (ei.value.detail or "")
    assert "primary_key_unique" in text and "bars" in text

    proc = tiny_root / "data" / "processed" / "local" / "tiny_bad"
    assert (proc / "quality.json").exists()
    assert (proc / "rejects.csv").exists()
    assert not (proc / "manifest.json").exists()
    q = json.loads((proc / "quality.json").read_text(encoding="utf-8"))
    assert q["ok"] is False and q["ingest_ok"] is False
    rejects = pd.read_csv(proc / "rejects.csv")
    assert "primary_key_unique" in set(rejects["check"])
    assert set(rejects["table"]) == {"bars"}


def test_clean_snapshot_has_no_rejects_file(tiny_root):
    proc = tiny_root / "data" / "processed" / "local" / "tiny"
    assert (proc / "quality.json").exists()
    assert not (proc / "rejects.csv").exists()


# ---------------------------------------------------------------------------
# Membership intervals / universe_at
# ---------------------------------------------------------------------------


def test_universe_at_boundaries_and_reentry(mini):
    at = lambda d: universe_at(mini["members"], d)
    # mini covers 2018-01-01..2022-06-30; the first rotation is 2018-07-02.
    before = at("2018-06-29")
    assert len(before) == 60
    assert "SIM0001" in before and "SIM0061" not in before

    on_rot = at("2018-07-02")  # out_date is exclusive, in_date inclusive
    assert len(on_rot) == 60
    assert "SIM0001" not in on_rot and "SIM0004" not in on_rot
    assert {"SIM0061", "SIM0062", "SIM0063", "SIM0064"} <= set(on_rot)

    # History keeps exited names out; pre-inclusion symbols were not members.
    assert "SIM0001" not in at("2019-06-28")
    # SIM0001..SIM0004 re-enter on 2019-07-01 while SIM0005..SIM0008 leave.
    back = at("2019-07-01")
    assert len(back) == 60
    assert {"SIM0001", "SIM0002", "SIM0003", "SIM0004"} <= set(back)
    assert "SIM0005" not in back and "SIM0008" not in back

    # All 64 symbols appear at some point; active count is always 60.
    seen = set()
    for d in mini["calendar"]["date"]:
        u = at(d)
        assert len(u) == 60
        seen.update(u)
    assert len(seen) == 64


def test_universe_at_left_closed_right_open_examples():
    members = pd.DataFrame(
        [
            {"symbol": "A", "in_date": "2024-01-02", "out_date": "2024-07-01"},
            {"symbol": "A", "in_date": "2024-08-01", "out_date": None},
            {"symbol": "B", "in_date": "2024-01-02", "out_date": "2024-02-01"},
            {"symbol": "C", "in_date": "2024-07-01", "out_date": None},
        ]
    )
    assert universe_at(members, "2024-01-02") == ["A", "B"]
    assert universe_at(members, "2024-02-01") == ["A"]  # B out_date exclusive
    assert universe_at(members, "2024-06-28") == ["A"]
    assert universe_at(members, "2024-07-01") == ["C"]  # A out, C in
    assert universe_at(members, "2024-07-31") == ["C"]
    assert universe_at(members, "2024-08-01") == ["A", "C"]
    assert universe_at(members, date(2024, 7, 1)) == ["C"]
    assert universe_at(members, pd.Timestamp("2024-07-01")) == ["C"]
    assert universe_at(members, "2023-12-29") == []


def test_universe_at_detects_overlap(tiny):
    members = _copy_tables(tiny)["members"]
    extra = pd.DataFrame(
        [{"symbol": "000001", "in_date": pd.Timestamp("2024-05-01"), "out_date": pd.Timestamp("2024-06-03")}]
    )
    overlap = pd.concat([members, extra], ignore_index=True)
    with pytest.raises(DataValidationError) as ei:
        universe_at(overlap, "2024-06-03")
    assert "overlap" in str(ei.value).lower()


# ---------------------------------------------------------------------------
# Calendar / schedule
# ---------------------------------------------------------------------------


def _holiday_calendar() -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", "2024-06-28")
    holidays = pd.to_datetime(["2024-01-01", "2024-02-14", "2024-03-29", "2024-05-01", "2024-06-10"])
    return pd.DataFrame({"date": dates.difference(holidays)})


def test_build_schedule_uses_month_end_trading_day_and_skips_holidays():
    cal = _holiday_calendar()
    # Without holiday adjustment Feb 2024 ends on Feb 29 (leap year); Mar 29 is
    # a holiday so March's last trading day is Mar 28.
    s = build_schedule(cal, "2024-01-01", "2024-06-30")
    assert list(s.columns) == ["signal_date", "entry_date", "next_signal_date", "next_entry_date"]
    assert list(s["signal_date"].dt.strftime("%Y-%m-%d")) == [
        "2024-01-31",
        "2024-02-29",
        "2024-03-28",
        "2024-04-30",
    ]
    # Jan: entry Feb 1 (Feb 1 not a holiday), next_signal Feb 29, next_entry Mar 1.
    row = s.iloc[0]
    assert row["entry_date"] == pd.Timestamp("2024-02-01")
    assert row["next_signal_date"] == pd.Timestamp("2024-02-29")
    assert row["next_entry_date"] == pd.Timestamp("2024-03-01")
    # Feb row: entry Mar 1, next signal Mar 28 (Mar 29 holiday), next entry Apr 1.
    row = s.iloc[1]
    assert row["entry_date"] == pd.Timestamp("2024-03-01")
    assert row["next_signal_date"] == pd.Timestamp("2024-03-28")
    assert row["next_entry_date"] == pd.Timestamp("2024-04-01")
    # Apr row: entry May 2 (May 1 holiday), next signal May 31, next entry Jun 3.
    row = s.iloc[3]
    assert row["entry_date"] == pd.Timestamp("2024-05-02")
    assert row["next_signal_date"] == pd.Timestamp("2024-05-31")
    assert row["next_entry_date"] == pd.Timestamp("2024-06-03")
    assert all(str(s[c].dtype) == "datetime64[ns]" for c in s.columns)
    assert s["signal_date"].is_monotonic_increasing

    # A signal_end that falls mid-month excludes that month's month-end signal.
    mid = build_schedule(cal, "2024-01-01", "2024-03-15")
    assert list(mid["signal_date"].dt.strftime("%Y-%m-%d")) == ["2024-01-31", "2024-02-29"]
    assert mid.attrs["audit"]["skipped_months_count"] == 1
    assert mid.attrs["audit"]["skipped_months"][0]["reason"] == "signal_after_signal_end"

    # Accepts a Series/date objects as well as a DataFrame.
    s2 = build_schedule(cal["date"], date(2024, 1, 1), date(2024, 6, 30))
    pd.testing.assert_frame_equal(s, s2)

    with pytest.raises(InputError):
        build_schedule(cal, "2024-06-01", "2024-01-01")


def test_build_schedule_data_end_and_partial_calendar_audit():
    cal = _holiday_calendar()

    # data_end truncates the calendar: March's next_entry (May 2) is missing.
    cut = cal[cal["date"] <= "2024-04-30"]
    s = build_schedule(cut, "2024-01-01", "2024-06-30", data_end="2024-04-30")
    assert list(s["signal_date"].dt.strftime("%Y-%m-%d")) == ["2024-01-31", "2024-02-29"]
    reasons = {m["month"]: m["reason"] for m in s.attrs["audit"]["skipped_months"]}
    assert reasons["2024-03"] == "missing_next_entry"
    assert reasons["2024-04"] == "missing_entry"
    assert s.iloc[-1]["next_entry_date"] == pd.Timestamp("2024-04-01")

    # A calendar that stops mid-month has no confirmed month end for that month.
    partial = cal[cal["date"] <= "2024-04-15"]
    sp = build_schedule(partial, "2024-01-01", "2024-06-30")
    assert list(sp["signal_date"].dt.strftime("%Y-%m-%d")) == ["2024-01-31", "2024-02-29"]
    reasons = {m["month"]: m["reason"] for m in sp.attrs["audit"]["skipped_months"]}
    assert reasons["2024-03"] == "missing_next_signal"
    assert reasons["2024-04"] == "no_month_end_trading_day"
    assert sp.attrs["audit"]["complete_months"] == 2

    empty, audit = build_schedule_audited(pd.DataFrame({"date": pd.Series([], dtype="datetime64[ns]")}), "2024-01-01", "2024-03-31")
    assert empty.empty and list(empty.columns) == ["signal_date", "entry_date", "next_signal_date", "next_entry_date"]
    assert audit["complete_months"] == 0 and audit["skipped_months_count"] == 3


def test_demo_config_schedule_boundaries():
    cfg = load_config("configs/demo.toml")
    assert cfg["warmup_start"] == "2014-01-01"
    assert cfg["signal_start"] == "2015-01-01"
    assert cfg["dev_end"] == "2024-12-31"
    assert cfg["holdout_end"] == "2025-12-31"
    assert cfg["data_end"] == "2026-02-28"

    cal = pd.DataFrame({"date": pd.bdate_range(cfg["warmup_start"], cfg["data_end"])})
    assert len(cal) == 3173
    # 2026-02-28 is a Saturday, so the last weekday trading day is 2026-02-27.
    assert cal["date"].iloc[-1] == pd.Timestamp("2026-02-27")
    assert pd.Timestamp("2024-01-31") in set(cal["date"])
    assert bool((cal["date"].dt.dayofweek < 5).all())

    full = build_schedule(cal, cfg["signal_start"], cfg["holdout_end"])
    assert len(full) == 132  # 11 signal years x 12 months
    last = full.iloc[-1]
    assert last["signal_date"] == pd.Timestamp("2025-12-31")
    assert last["entry_date"] == pd.Timestamp("2026-01-01")
    assert last["next_signal_date"] == pd.Timestamp("2026-01-30")
    assert last["next_entry_date"] == pd.Timestamp("2026-02-02")
    assert full.attrs["audit"]["complete_months"] == 132
    assert full.attrs["audit"]["skipped_months_count"] == 0
    assert full["signal_date"].min() == pd.Timestamp("2015-01-30")
    assert full["next_entry_date"].max() == pd.Timestamp("2026-02-02")

    # Cutoff calendar (ends 2024-12-31): the last signal whose next_entry is
    # <= 2024-12-31 is 2024-10-31; Nov/Dec are skipped with auditable reasons.
    cutoff_cal = cal[cal["date"] <= "2024-12-31"]
    cut = build_schedule(cutoff_cal, cfg["signal_start"], cfg["holdout_end"], data_end="2024-12-31")
    assert len(cut) == 118
    last = cut.iloc[-1]
    assert last["signal_date"] == pd.Timestamp("2024-10-31")
    assert last["entry_date"] == pd.Timestamp("2024-11-01")
    assert last["next_signal_date"] == pd.Timestamp("2024-11-29")
    assert last["next_entry_date"] == pd.Timestamp("2024-12-02")
    assert cut["next_entry_date"].max() <= pd.Timestamp("2024-12-31")
    reasons = {m["month"]: m["reason"] for m in cut.attrs["audit"]["skipped_months"]}
    assert reasons["2024-11"] == "missing_next_entry"
    assert reasons["2024-12"] == "missing_entry"
    assert cut.attrs["audit"]["complete_months"] == 118

    # The 2024-01-31 smoke signal must be present with 2024-02-01 entry.
    smoke = cut[cut["signal_date"] == pd.Timestamp("2024-01-31")].iloc[0]
    assert smoke["entry_date"] == pd.Timestamp("2024-02-01")
    assert smoke["next_signal_date"] == pd.Timestamp("2024-02-29")
    assert smoke["next_entry_date"] == pd.Timestamp("2024-03-01")


# ---------------------------------------------------------------------------
# Ingest / load / cutoff / PIT
# ---------------------------------------------------------------------------


def test_load_snapshot_auto_generates_ingests_and_reuses(monkeypatch, tmp_path):
    monkeypatch.delenv("QUANTLAB_FIXTURE_CONFIG", raising=False)
    root = tmp_path
    first = load_snapshot("synthetic", "auto1", root=root, config=ONE_YEAR_CONFIG)
    proc = root / "data" / "processed" / "synthetic" / "auto1"
    raw = root / "data" / "raw" / "synthetic" / "auto1"
    assert (proc / "manifest.json").exists() and (proc / "quality.json").exists()
    assert (raw / "_manifest.json").exists() and (raw / "_data_dictionary.md").exists()
    assert list(first) == list(TABLE_ORDER)
    assert len(first["calendar"]) == len(pd.bdate_range("2020-01-01", "2020-12-31"))
    assert len(first["members"]) == 60 + 4  # one July rotation
    assert first["calendar"]["date"].max() == pd.Timestamp("2020-12-31")

    # A second load must reuse validated processed output (no re-ingest / rewrite).
    mtime = (proc / "manifest.json").stat().st_mtime_ns
    second = load_snapshot("synthetic", "auto1", root=root)
    assert (proc / "manifest.json").stat().st_mtime_ns == mtime
    assert len(second["bars"]) == len(first["bars"])

    # A cutoff load trims calendar/bars/rules/exposures/benchmark and fundamentals.
    cut = load_snapshot("synthetic", "auto1", date_cutoff="2020-06-30", root=root)
    assert cut["calendar"]["date"].max() == pd.Timestamp("2020-06-30")
    assert cut["bars"]["date"].max() == pd.Timestamp("2020-06-30")
    assert cut["security_rules"]["date"].max() <= pd.Timestamp("2020-06-30")
    assert cut["exposures"]["date"].max() <= pd.Timestamp("2020-06-30")
    assert cut["benchmark"]["date"].max() <= pd.Timestamp("2020-06-30")
    assert cut["fundamentals"]["available_at"].max() < pd.Timestamp("2020-07-01", tz="Asia/Shanghai")
    assert cut["members"]["in_date"].max() <= pd.Timestamp("2020-06-30")
    assert (cut["bars"]["date"] <= pd.Timestamp("2020-06-30")).all()
    assert len(universe_at(cut["members"], "2020-06-30")) == 60
    # original full data is untouched by the cutoff load
    assert first["bars"]["date"].max() == pd.Timestamp("2020-12-31")

    # Re-ingesting the same snapshot is allowed and idempotent in row counts.
    out = ingest_snapshot("synthetic", "auto1", root=root)
    assert out["table_counts"]["bars"] == len(first["bars"])
    assert set(out) >= {"tables", "quality", "snapshot_dir", "manifest", "table_counts", "duckdb"}
    assert out["quality"]["ok"] is True
    assert (proc / "manifest.json").exists()


def test_load_auto_generates_synthetic_from_config_file_in_tmp_root(tmp_path):
    """Without an explicit config, load_snapshot reads configs/demo.toml from root.

    Only the calendar boundary is asserted here (full 2014..2026 generation is
    verified separately by the project-level `sim42` artifact, not in unit tests).
    """

    # No configs directory -> clear InputError (not a silent fallback).
    with pytest.raises(InputError):
        load_snapshot("synthetic", "no_config_snap", root=tmp_path)

    # Minimal config file for a fast one-year fixture.
    cfg_dir = tmp_path / "configs"
    cfg_dir.mkdir()
    (cfg_dir / "demo.toml").write_text(
        "\n".join(
            [
                "seed = 7",
                'timezone = "Asia/Shanghai"',
                'universe = "SIMULATED"',
                'warmup_start = "2019-01-01"',
                'signal_start = "2020-01-01"',
                'dev_end = "2020-06-30"',
                'holdout_start = "2020-07-01"',
                'holdout_end = "2020-12-31"',
                'data_end = "2021-01-31"',
                "initial_cash = 1000000.0",
                "top_k = 30",
                "min_names = 30",
                'rebalance = "monthly"',
                'execution = "next_open"',
                "cost_bps_each_side = 5.0",
                "stress_bps = [0.0, 5.0]",
                "max_weight = 0.05",
                "trading_days = 252",
                "annual_rf = 0.0",
                'factors = ["MOM20"]',
                "signs = [1]",
                'models = ["equal_score"]',
                'primary_metric = "monthly_rank_ic"',
                "[evaluation]",
                'model_selection_metric = "mean_monthly_rank_ic"',
                'ranking_primary_metric = "mean_monthly_rank_ic"',
                'economic_primary_metric = "mean_monthly_net_return_diff"',
                'economic_reference = "ridge"',
                'primary_comparison = "lightgbm_minus_ridge"',
                "secondary_comparisons = []",
                'market_benchmark = "same_pool_equal_weight"',
                'risk_metrics = ["max_drawdown"]',
                'top_k_metrics = ["precision_at_30"]',
                "allow_holdout_tuning = false",
                "[model_params]",
                "ridge_alphas = [1.0]",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    tables = load_snapshot("synthetic", "from_config", root=tmp_path)
    assert len(tables["calendar"]) == len(pd.bdate_range("2019-01-01", "2021-01-31"))
    assert (tmp_path / "data" / "raw" / "synthetic" / "from_config" / "_manifest.json").exists()
    assert (tmp_path / "data" / "processed" / "synthetic" / "from_config" / "manifest.json").exists()


def _day_bounds(tables):
    return {
        t: (tables[t]["date"].min(), tables[t]["date"].max())
        for t in ("calendar", "bars", "security_rules", "exposures", "benchmark")
    }


def test_load_cutoff_trims_every_future_information_table(tiny_root, tiny):
    cut = load_snapshot("local", "tiny", date_cutoff="2024-06-30", root=tiny_root)
    cutoff = pd.Timestamp("2024-06-30")
    # 2024-06-30 is a Sunday; the last trading day on/before it is Friday 06-28.
    assert cut["calendar"]["date"].max() == pd.Timestamp("2024-06-28")
    for t in ("bars", "security_rules", "exposures", "benchmark"):
        assert cut[t]["date"].max() <= cutoff, t
        assert len(cut[t]) == len(tiny[t][tiny[t]["date"] <= cutoff]), t
    assert len(cut["calendar"]) == int((tiny["calendar"]["date"] <= cutoff).sum())
    # members: in_date <= cutoff, whole intervals retained (even if out_date is later)
    assert (cut["members"]["in_date"] <= cutoff).all()
    assert len(cut["members"]) == 2  # 000002's 2024-08-01 re-entry starts after the cutoff
    row_2 = cut["members"][cut["members"]["symbol"] == "000002"].iloc[0]
    assert row_2["out_date"] == pd.Timestamp("2024-07-01")  # interval kept whole
    assert universe_at(cut["members"], "2024-06-28") == ["000001", "000002"]
    assert universe_at(cut["members"], "2024-06-30") == ["000001", "000002"]
    # fundamentals: only available_at <= end of cutoff day (Asia/Shanghai)
    assert len(cut["fundamentals"]) == 3  # both 2023 v1 rows + 000001 2022 annual
    assert cut["fundamentals"]["available_at"].max() == pd.Timestamp("2024-04-25 16:00", tz="Asia/Shanghai")
    assert not (cut["fundamentals"]["version"] == 2).any()
    # events: E1 effective 2024-06-11 is in; E2 (effective 2024-07-01, though
    # already recorded on 06-27) is not yet effective and is excluded.
    assert list(cut["events"]["event_id"]) == ["E1"]

    # no source frame was mutated by cutoff filtering
    assert len(tiny["bars"]) > len(cut["bars"])
    assert len(tiny["fundamentals"]) == 4


def test_pit_fundamentals_availability_boundaries(tiny_root, tiny):
    def fund(c):
        return load_snapshot("local", "tiny", date_cutoff=c, root=tiny_root)["fundamentals"]

    # Before the 2023 annual report is published: only the 2022 report is visible.
    f = fund("2024-01-31")
    assert list(f["report_end"].dt.strftime("%Y-%m-%d")) == ["2022-12-31"]

    # The day before publication: still not visible.
    f = fund("2024-03-19")
    assert list(f["report_end"].dt.strftime("%Y-%m-%d")) == ["2022-12-31"]

    # On the publication day (15:00 Asia/Shanghai) the original 2023 report is visible.
    f = fund("2024-03-20")
    assert sorted(f["report_end"].dt.strftime("%Y-%m-%d")) == ["2022-12-31", "2023-12-31"]
    assert list(f["version"]) == [1, 1]
    assert f["available_at"].max() == pd.Timestamp("2024-03-20 15:00", tz="Asia/Shanghai")

    # The 000002 report (2024-04-25) joins later; restatement v2 (2024-08-15) later still.
    f = fund("2024-04-30")
    assert len(f) == 3 and not (f["version"] == 2).any()
    f = fund("2024-06-30")
    assert len(f) == 3 and not (f["version"] == 2).any()
    f = fund("2024-08-14")
    assert len(f) == 3 and not (f["version"] == 2).any()
    f = fund("2024-08-15")
    assert len(f) == 4 and int((f["version"] == 2).sum()) == 1
    v2 = f[f["version"] == 2].iloc[0]
    assert v2["symbol"] == "000001" and v2["net_profit_ytd"] == 120.0
    # The original v1 row is still present (restatement is an additive, later row).
    assert int(((f["symbol"] == "000001") & (f["report_end"] == pd.Timestamp("2023-12-31"))).sum()) == 2

    # v2 disappears again if the cutoff is before its available_at.
    assert not (fund("2024-08-14")["version"] == 2).any()


def test_pit_event_filtering_uses_effective_and_record_dates(tiny_root, tiny):
    def ev(c):
        return load_snapshot("local", "tiny", date_cutoff=c, root=tiny_root)["events"]

    assert ev("2024-06-10")["event_id"].tolist() == []  # E1 recorded 06-10, effective 06-11
    assert ev("2024-06-11")["event_id"].tolist() == ["E1"]  # effective day included
    # E2 was recorded 06-27 but only becomes effective 07-01 -> not in 06-28/06-30.
    assert ev("2024-06-30")["event_id"].tolist() == ["E1"]
    assert ev("2024-07-01")["event_id"].tolist() == ["E1", "E2"]
    assert ev("2024-08-16")["event_id"].tolist() == ["E1", "E2", "E3"]
    assert ev("2024-09-11")["event_id"].tolist() == ["E1", "E2", "E3", "E4"]
    # Payments after the cutoff do not hide an already-effective event: E2 is
    # effective 07-01 with pay_date 07-05 -> visible on 07-01.
    row = ev("2024-07-01").set_index("event_id").loc["E2"]
    assert row["pay_date"] == pd.Timestamp("2024-07-05")
    # Event columns remain fully typed, timezone-naive dates.
    e = ev("2024-09-30")
    for c in ("record_date", "effective_date", "pay_date"):
        assert str(e[c].dtype) == "datetime64[ns]"


def test_apply_cutoff_is_a_pure_function(tiny):
    original = _copy_tables(tiny)
    out = apply_cutoff(tiny, "2024-03-19")
    assert len(out["calendar"]) < len(tiny["calendar"])
    assert len(tiny["calendar"]) == len(original["calendar"])
    pd.testing.assert_frame_equal(tiny["bars"], original["bars"])
    assert len(out["fundamentals"]) == 1
    assert len(apply_cutoff(tiny, "2024-09-30")["events"]) == 4
    with pytest.raises(InputError):
        apply_cutoff(tiny, "not-a-date")


# ---------------------------------------------------------------------------
# Auto-ingest / staleness / reproducibility
# ---------------------------------------------------------------------------


def test_missing_processed_is_rebuilt_from_raw_and_stale_raw_is_reingested(tmp_path):
    root = tmp_path
    generate_fixture(ONE_YEAR_CONFIG, "rebuild", root=root)
    proc = root / "data" / "processed" / "synthetic" / "rebuild"
    assert not proc.exists()
    tables = load_snapshot("synthetic", "rebuild", root=root)
    assert (proc / "manifest.json").exists() and len(tables["bars"]) == 64 * 262

    # Simulate stale processed output: change the first close in the raw CSV.
    raw_bars = root / "data" / "raw" / "synthetic" / "rebuild" / "bars.csv"
    df = pd.read_csv(raw_bars, dtype=str)
    old = df.loc[0, "close"]
    df.loc[0, "close"] = "999.99"
    df.to_csv(raw_bars, index=False, encoding="utf-8")
    refreshed = load_snapshot("synthetic", "rebuild", root=root)
    assert float(refreshed["bars"].loc[0, "close"]) == 999.99
    # The changed price invalidates adj-vs-raw consistency only for that row ->
    # validation still passes (warning), ingest rebuilds processed output.
    assert float(tables["bars"].loc[0, "close"]) != 999.99


def test_generate_fixture_is_deterministic_and_seed_sensitive(tmp_path):
    c1 = {"seed": 42, "warmup_start": "2020-01-01", "data_end": "2020-06-30"}
    c2 = {"seed": 42, "warmup_start": "2020-01-01", "data_end": "2020-06-30"}
    c3 = {"seed": 43, "warmup_start": "2020-01-01", "data_end": "2020-06-30"}
    r1 = generate_fixture(c1, "same", root=tmp_path / "a")
    r2 = generate_fixture(c2, "same", root=tmp_path / "b")
    r3 = generate_fixture(c3, "same", root=tmp_path / "c")
    m1 = json.loads((r1 / "_manifest.json").read_text(encoding="utf-8"))
    m2 = json.loads((r2 / "_manifest.json").read_text(encoding="utf-8"))
    m3 = json.loads((r3 / "_manifest.json").read_text(encoding="utf-8"))
    for name in ("bars.csv", "members.csv", "fundamentals.csv", "benchmark.csv", "security_rules.csv"):
        assert m1["files"][name]["sha256"] == m2["files"][name]["sha256"], name
    assert m1["files"]["bars.csv"]["sha256"] != m3["files"]["bars.csv"]["sha256"]
    assert m1["files"]["_data_dictionary.md"]["sha256"] == m2["files"]["_data_dictionary.md"]["sha256"]
    # Raw manifest timestamps are allowed to differ and never affect data hashes.
    assert "_manifest.json" not in m1["files"]
    # Re-running into the same directory overwrites cleanly.
    r1b = generate_fixture(c1, "same", root=tmp_path / "a")
    m1b = json.loads((r1b / "_manifest.json").read_text(encoding="utf-8"))
    assert m1b["files"]["bars.csv"]["sha256"] == m1["files"]["bars.csv"]["sha256"]


# ---------------------------------------------------------------------------
# Providers (offline probes, no synthetic fallback for real)
# ---------------------------------------------------------------------------


def test_providers_offline_gap_report_and_synthetic_fetch(tmp_path, monkeypatch):
    monkeypatch.delenv("QUANTLAB_FIXTURE_CONFIG", raising=False)
    av = availability(root=tmp_path)
    json.dumps(av)
    assert av["synthetic"]["available"] is True
    assert av["fallback_to_synthetic_allowed"] is False
    assert av["real_data_ready"] is False

    missing = fetch_snapshot("auto", "pilot01", root=tmp_path)
    json.dumps(missing)
    assert missing["status"] == "unavailable"
    assert missing["fallback_to_synthetic_used"] is False
    assert missing["missing_core_files"] == ["calendar.csv", "members.csv", "bars.csv"]
    assert not (tmp_path / "data" / "raw" / "synthetic" / "pilot01").exists()

    with pytest.raises(InputError):
        fetch_snapshot("not-a-provider", "x", root=tmp_path)

    generated = fetch_snapshot("synthetic", "online_ok", root=tmp_path, config=ONE_YEAR_CONFIG)
    json.dumps(generated)
    assert generated["status"] == "ready" and generated["generated"] is True
    assert (tmp_path / "data" / "raw" / "synthetic" / "online_ok" / "bars.csv").exists()
    # synthetic fetch only prepares raw; no processed table is claimed.
    assert not (tmp_path / "data" / "processed" / "synthetic" / "online_ok").exists()
    again = fetch_snapshot("synthetic", "online_ok", root=tmp_path)
    assert again["generated"] is False and again["status"] == "ready"

    # A local snapshot is detected by auto, never replaced by synthetic data.
    _write_tiny_snapshot(tmp_path, snapshot="local_pilot")
    auto = fetch_snapshot("auto", "local_pilot", root=tmp_path)
    assert auto["status"] == "ready" and auto["resolved_source"] == "local"
    assert auto["is_synthetic"] is False and auto["fallback_to_synthetic_used"] is False
