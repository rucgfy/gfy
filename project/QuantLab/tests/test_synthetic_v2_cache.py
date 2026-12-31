from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantlab.artifacts import code_fingerprint, sha256_file
from quantlab.config import load_config
from quantlab.experiments.synthetic_v2 import (
    build_tasks,
    expected_identities_for_protocol,
    run_single_task,
    task_key,
)
from quantlab.experiments.task_identity import (
    V2_MODELS,
    V2_STRATEGIES,
    attach_content_digest,
    expected_eval_dates,
    expected_schedule_dates,
    inspect_cache_file,
    make_task_identity,
    quarantine_invalid_file,
    validate_aggregate,
    validate_v2_record,
)

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(str(ROOT / "configs" / "demo.toml"))
DATES = expected_eval_dates(CFG)


def _protocol(version: str = "test-v2") -> dict:
    return {
        "version": version,
        "status": "locked_before_formal_evaluation",
        "code_fingerprint": code_fingerprint(),
        "seeds": {"pilot": [3001], "formal": [3101, 3102], "reference": [4001]},
        "conditions": {
            "null": [{"scenario": "null", "strength": None, "tag": "null"}],
            "linear": [
                {"scenario": "linear", "strength": 0.003, "tag": "linear_s0.003"},
                {"scenario": "linear", "strength": 0.004, "tag": "linear_s0.004"},
            ],
            "nonlinear": [{"scenario": "nonlinear", "strength": 0.008, "tag": "nonlinear_s0.008"}],
        },
        "reference_condition": {"scenario": "null", "strength": None, "tag": "null"},
        "trading_unit": {"buy_min": 100, "buy_step": 100, "sell_step": 100},
    }


def _identity(protocol: dict | None = None, *, scenario: str = "linear", strength: float | None = 0.003, seed: int = 3101, psha: str = "a" * 64, cfg: dict | None = None) -> dict:
    protocol = protocol or _protocol()
    return make_task_identity(
        cfg or CFG,
        protocol,
        scenario=scenario,
        strength=strength,
        seed=seed,
        protocol_sha256=psha,
        trading_unit=protocol.get("trading_unit"),
    )


def _record(identity: dict, *, with_digest: bool = False) -> dict:
    """Build a semantically complete record matching the protocol calendar.

    Legacy-style (no content_digest) by default so existing in-memory aggregate
    tests keep exercising the legacy_absent path; run_single_task adds the
    production digest, sidecar and manifest.  Pass with_digest=True to build a
    new-format record directly.
    """

    sched = expected_schedule_dates(identity["effective_config"])
    dates = [row["signal_date"] for row in sched]
    ic_rows = []
    for i, d in enumerate(dates):
        for j, m in enumerate(V2_MODELS):
            ic_rows.append({"signal_date": d, "model_id": m, "rank_ic": 0.01 + 0.0001 * i + 0.001 * j, "n": 60, "ic_status": "ok"})
    ret_rows = []
    summaries = []
    for k, sid in enumerate(V2_STRATEGIES):
        eq = float(CFG["initial_cash"])
        rows = []
        for i, sched_row in enumerate(sched):
            net = 0.001 + 0.00001 * i + 0.0001 * k
            fees = 100.0 + 10.0 * k
            start = eq
            end = start * (1.0 + net)
            row = {
                "signal_date": sched_row["signal_date"],
                "start_date": sched_row["entry_date"],
                "end_date": sched_row["next_entry_date"],
                "strategy_id": sid,
                "return": net,
                "turnover": 0.2,
                "fees": fees,
                "is_initial_build": i == 0,
                "start_equity": start,
                "end_equity": end,
                "gross_return": net + fees / start,
                "fee_drag": fees / start,
                "n_trades": 1,
            }
            rows.append(row)
            ret_rows.append(row)
            eq = end
        returns = np.array([r["return"] for r in rows], dtype=float)
        n = len(rows)
        ann = (rows[-1]["end_equity"] / rows[0]["start_equity"]) ** (12.0 / n) - 1.0
        summaries.append({
            "sample": "dev",
            "strategy_id": sid,
            "n_months": n,
            "n_daily": 1260,
            "mean_monthly_return": float(returns.mean()),
            "median_monthly_return": float(np.median(returns)),
            "monthly_win_rate": float((returns > 0).mean()),
            "total_return": float(np.prod(1.0 + returns) - 1.0),
            "annualized_return": float(ann),
            "annualized_volatility": 0.10,
            "sharpe_ratio": 0.5,
            "max_drawdown": 0.10,
            "calmar_ratio": float(ann / 0.10) if ann else 0.0,
            "information_ratio": None,
            "annual_rf": 0.0,
            "trading_days": 252,
            "mean_turnover_one_way": float(np.mean([r["turnover"] for r in rows])),
            "n_turnover_obs": n,
            "total_fees": float(sum(r["fees"] for r in rows)),
            "avg_cash_weight": 0.01,
            "avg_invested_ratio": 0.99,
        })
    rec = {
        "schema_version": 2,
        "meta": {
            "schema_version": 2,
            "scenario": identity["market_mechanism"]["scenario"],
            "seed": identity["data_seed"],
            "strength": identity["signal_strength"],
            "status": "ok",
            "protocol_version": identity["protocol_version"],
            "protocol_sha256": identity["protocol_sha256"],
            "code_fingerprint": identity["code_fingerprint"],
            "minvar": False,
            "n_months": len(sched),
            "signal_start": dates[0],
            "signal_end": dates[-1],
            "identity": identity,
        },
        "monthly_ic": ic_rows,
        "monthly_returns": ret_rows,
        "summary": summaries,
        "model_trials": [],
        "fold_audit": [],
        "weight_audit": [],
    }
    if with_digest:
        attach_content_digest(rec)
    return rec


def _tasks(tmp_path: Path, conditions: list[dict], seeds: list[int]) -> tuple[list[dict], dict]:
    protocol = _protocol()
    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    psha = "b" * 64
    tasks = build_tasks(
        protocol,
        suite="formal",
        out_dir=tmp_path / "run",
        config_path=ROOT / "configs" / "demo.toml",
        protocol_path=ROOT / "configs" / "synthetic_v2_pilot.json",
        protocol_sha256=psha,
        seeds=seeds,
        conditions=conditions,
        resume=True,
    )
    expected = expected_identities_for_protocol(
        protocol, cfg, suite="formal", protocol_sha256=psha, seeds=seeds, conditions=conditions,
        code_fingerprint_override=protocol["code_fingerprint"],
    )
    return tasks, expected


def _fake_evaluator(task: dict) -> dict:
    return _record(task["identity"])


def _strip_volatile(rec: dict) -> dict:
    out = copy.deepcopy(rec)
    out["meta"].pop("took_s", None)
    out["meta"].pop("finished_utc", None)
    return out


def test_identity_covers_strength_fee_seed_and_protocol():
    base = _identity()
    assert base["identity_sha256"] == _identity()["identity_sha256"]
    changed_strength = _identity(strength=0.004)
    assert changed_strength["identity_sha256"] != base["identity_sha256"]
    assert changed_strength["signal_strength"] == 0.004
    changed_seed = _identity(seed=3102)
    assert changed_seed["identity_sha256"] != base["identity_sha256"]
    changed_protocol = _identity(psha="c" * 64)
    assert changed_protocol["identity_sha256"] != base["identity_sha256"]
    cfg_fee = copy.deepcopy(CFG)
    cfg_fee["fees"] = {"enabled": True, "commission_bps": 2.5, "min_commission": 5.0, "transfer_fee_bps": 0.1, "stamp_duty_schedule": [{"effective_from": "2008-09-19", "bps": 10.0}]}
    changed_fee = _identity(cfg=cfg_fee)
    assert changed_fee["identity_sha256"] != base["identity_sha256"]
    assert changed_fee["fees"]["structured_fees_enabled"] is True
    assert base["fees"]["structured_fees_enabled"] is False
    # identity includes full effective config, model/data seeds, strategies, K, fees and lot rules
    for key in ("effective_config", "effective_config_sha256", "protocol_version", "protocol_sha256", "code_fingerprint", "market_mechanism", "signal_strength", "data_seed", "model_seed", "strategies", "sample", "top_k", "fees", "trading_unit"):
        assert key in base
    assert base["model_seed"] == 42 and base["data_seed"] == 3101
    assert base["trading_unit"] == {"buy_min": 100, "buy_step": 100, "sell_step": 100}
    assert len(base["sample"]["signal_dates"]) == 58


def test_valid_record_structure_and_ledger_identities():
    ident = _identity()
    rec = _record(ident)
    res = validate_v2_record(rec, ident)
    assert res["ok"], res["errors"]
    assert res["checks"]["monthly_ic_counts"] == {m: 58 for m in V2_MODELS}
    assert res["checks"]["monthly_return_counts"] == {s: 58 for s in V2_STRATEGIES}
    # breaking the ledger identity is detected
    bad = copy.deepcopy(rec)
    bad["monthly_returns"][0]["return"] += 0.01
    bad_res = validate_v2_record(bad, ident)
    assert not bad_res["ok"]
    assert any("return_identity" in e for e in bad_res["errors"])


def test_restart_same_params_skips_and_does_not_rewrite(tmp_path):
    tasks, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3101])
    task = tasks[0]
    r1 = run_single_task(task, evaluator=_fake_evaluator)
    assert r1["status"] == "ok"
    path = Path(task["out_path"])
    h1 = sha256_file(path)
    r2 = run_single_task(task, evaluator=_fake_evaluator)
    assert r2["status"] == "skipped"
    assert sha256_file(path) == h1
    assert "quarantine" not in r2


def test_changed_strength_same_seed_quarantines_old_and_does_not_reuse(tmp_path):
    tasks, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}, {"scenario": "linear", "strength": 0.004}], [3101])
    task_a, task_b = tasks
    r_a = run_single_task(task_a, evaluator=_fake_evaluator)
    assert r_a["status"] == "ok"
    old_path = Path(task_a["out_path"])
    old_hash = sha256_file(old_path)
    old_sha = json.loads(old_path.read_text(encoding="utf-8"))["meta"]["identity"]["identity_sha256"]
    # Force the b task to the same path as a: identity mismatch must be rejected and preserved.
    task_b = dict(task_b)
    task_b["out_path"] = str(old_path)
    r_b = run_single_task(task_b, evaluator=_fake_evaluator)
    assert r_b["status"] == "ok"
    assert r_b["quarantine"]["original_status"] == "identity_mismatch"
    qpath = Path(r_b["quarantine"]["quarantine_path"])
    assert qpath.exists() and sha256_file(qpath) == old_hash
    new_rec = json.loads(old_path.read_text(encoding="utf-8"))
    assert new_rec["meta"]["identity"]["identity_sha256"] != old_sha
    assert new_rec["meta"]["strength"] == 0.004
    assert new_rec["meta"]["identity"]["signal_strength"] == 0.004
    assert new_rec["meta"]["seed"] == 3101


def test_changed_fees_cannot_reuse_cache(tmp_path):
    protocol = _protocol()
    psha = "b" * 64
    cfg_fee = copy.deepcopy(CFG)
    cfg_fee["fees"] = {"enabled": True, "commission_bps": 2.5, "min_commission": 5.0, "transfer_fee_bps": 0.1, "stamp_duty_schedule": [{"effective_from": "2008-09-19", "bps": 10.0}]}
    ident_old = _identity(protocol=protocol, psha=psha)
    ident_new = make_task_identity(cfg_fee, protocol, scenario="linear", strength=0.003, seed=3101, protocol_sha256=psha, trading_unit=protocol["trading_unit"])
    path = tmp_path / "raw" / "linear_s0.003_3101.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_record(ident_old)), encoding="utf-8")
    insp = inspect_cache_file(path, ident_new)
    assert insp["status"] == "identity_mismatch"
    assert any("fees" in d or "effective_config" in d for d in insp["diffs"])


def test_wrong_seed_and_protocol_mismatch_rejected(tmp_path):
    ident = _identity()
    rec = _record(ident)
    rec["meta"]["seed"] = 9999
    assert not validate_v2_record(rec, ident)["ok"]
    assert any("seed_mismatch" in e for e in validate_v2_record(rec, ident)["errors"])
    rec2 = _record(ident)
    rec2["meta"]["protocol_sha256"] = "d" * 64
    assert not validate_v2_record(rec2, ident)["ok"]
    assert any("protocol_sha256_mismatch" in e for e in validate_v2_record(rec2, ident)["errors"])
    rec3 = _record(ident)
    rec3["meta"]["identity"]["protocol_sha256"] = "d" * 64
    assert not validate_v2_record(rec3, ident)["ok"]


def test_truncated_json_is_corrupt_and_preserved(tmp_path):
    tasks, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3101])
    task = tasks[0]
    path = Path(task["out_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    original = '{"schema_version": 2, "meta": {"status": "ok"'
    path.write_text(original, encoding="utf-8")
    insp = inspect_cache_file(path, task["identity"])
    assert insp["status"] == "corrupt_json" and insp["usable"] is False
    res = run_single_task(task, evaluator=_fake_evaluator)
    assert res["status"] == "ok"
    assert res["quarantine"]["original_status"] == "corrupt_json"
    q = Path(res["quarantine"]["quarantine_path"])
    assert q.exists() and q.read_text(encoding="utf-8") == original
    assert json.loads(path.read_text(encoding="utf-8"))["meta"]["status"] == "ok"


def test_missing_month_and_missing_strategy_detected(tmp_path):
    ident = _identity()
    rec = _record(ident)
    bad = copy.deepcopy(rec)
    bad["monthly_returns"] = [r for r in bad["monthly_returns"] if not (r["strategy_id"] == "C_ridge" and r["signal_date"] == DATES[5])]
    res = validate_v2_record(bad, ident)
    assert not res["ok"]
    assert any("monthly_returns_dates_mismatch:C_ridge" in e for e in res["errors"])
    bad2 = copy.deepcopy(rec)
    bad2["monthly_ic"] = [r for r in bad2["monthly_ic"] if not (r["model_id"] == "ridge_c2" and r["signal_date"] == DATES[7])]
    res2 = validate_v2_record(bad2, ident)
    assert not res2["ok"]
    assert any("monthly_ic_dates_mismatch:ridge_c2" in e for e in res2["errors"])
    bad3 = copy.deepcopy(rec)
    bad3["monthly_returns"] = [r for r in bad3["monthly_returns"] if r["strategy_id"] != "C2_ridge_interaction"]
    res3 = validate_v2_record(bad3, ident)
    assert not res3["ok"]
    assert any("monthly_returns_missing_strategy:C2_ridge_interaction" in e for e in res3["errors"])


def test_legacy_v1_record_is_history_only(tmp_path):
    ident = _identity()
    rec = _record(ident)
    rec["meta"].pop("identity")
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(rec), encoding="utf-8")
    insp = inspect_cache_file(path, ident)
    assert insp["status"] == "legacy_v1_or_unidentified" and insp["usable"] is False
    assert not validate_v2_record(rec, ident)["ok"]


def test_aggregate_rejects_duplicate_unregistered_mixed_and_missing(tmp_path):
    conditions = [{"scenario": "linear", "strength": 0.003}, {"scenario": "linear", "strength": 0.004}]
    tasks, expected = _tasks(tmp_path, conditions, [3101, 3102])
    entries = []
    for t in tasks:
        rec = _record(t["identity"])
        entries.append({"path": t["out_path"], "record": rec})
    ok = validate_aggregate(entries, expected)
    assert ok["ok"], ok["errors"]
    assert ok["n_valid"] == 4
    # duplicate result for the same task key
    dup = validate_aggregate(entries + [{"path": "copy.json", "record": copy.deepcopy(entries[0]["record"])}], expected)
    assert not dup["ok"] and dup["duplicates"]
    # missing one result
    miss = validate_aggregate(entries[:-1], expected)
    assert not miss["ok"] and miss["missing"]
    partial = validate_aggregate(entries[:-1], expected, allow_partial=True)
    assert partial["ok"] and partial["partial"] and partial["n_valid"] == 3
    # unexpected pilot seed mixed into formal set
    pilot = _identity(seed=3001)
    pilot_rec = _record(pilot)
    pilot_rec["meta"]["scenario"] = "linear"
    pilot_rec["meta"]["strength"] = 0.003
    mix_pilot = validate_aggregate(entries + [{"path": "pilot.json", "record": pilot_rec}], expected)
    assert not mix_pilot["ok"] and mix_pilot["unregistered"]
    # protocol mismatch at the same task key
    other = _identity(psha="e" * 64)
    other_rec = _record(other)
    other_rec["meta"]["scenario"] = "linear"
    other_rec["meta"]["strength"] = 0.003
    other_rec["meta"]["seed"] = 3101
    mixed = validate_aggregate([{"path": "other.json", "record": other_rec}], expected)
    assert not mixed["ok"] and mixed["mixed"]
    # corrupted record with matching identity is invalid
    bad = copy.deepcopy(entries[0]["record"])
    bad["monthly_returns"] = bad["monthly_returns"][:-1]
    inval = validate_aggregate([{"path": "bad.json", "record": bad}], expected)
    assert not inval["ok"] and inval["invalid"]


def test_interrupted_resume_matches_one_shot(tmp_path):
    conditions = [{"scenario": "linear", "strength": 0.003}, {"scenario": "linear", "strength": 0.004}]
    tasks_a, _ = _tasks(tmp_path / "oneshot", conditions, [3101, 3102])
    tasks_b, _ = _tasks(tmp_path / "resumed", conditions, [3101, 3102])
    for t in tasks_a:
        assert run_single_task(t, evaluator=_fake_evaluator)["status"] == "ok"
    # interrupted after one task
    r0 = run_single_task(tasks_b[0], evaluator=_fake_evaluator)
    assert r0["status"] == "ok"
    assert not Path(tasks_b[1]["out_path"]).exists()
    r1 = run_single_task(tasks_b[0], evaluator=_fake_evaluator)
    assert r1["status"] == "skipped"
    for t in tasks_b[1:]:
        assert run_single_task(t, evaluator=_fake_evaluator)["status"] == "ok"
    for ta, tb in zip(tasks_a, tasks_b):
        ra = json.loads(Path(ta["out_path"]).read_text(encoding="utf-8"))
        rb = json.loads(Path(tb["out_path"]).read_text(encoding="utf-8"))
        assert _strip_volatile(ra) == _strip_volatile(rb)
    # restart everything: all skipped
    skipped = [run_single_task(t, evaluator=_fake_evaluator)["status"] for t in tasks_b]
    assert skipped == ["skipped"] * len(tasks_b)


def test_null_strength_is_none_and_two_strengths_same_seed_distinct_paths(tmp_path):
    conditions = [{"scenario": "null", "strength": None}, {"scenario": "linear", "strength": 0.003}, {"scenario": "linear", "strength": 0.004}]
    tasks, _ = _tasks(tmp_path, conditions, [3101])
    names = [Path(t["out_path"]).name for t in tasks]
    assert len(set(names)) == 3
    assert "null_snone_3101.json" in names
    assert "linear_s0.003_3101.json" in names
    assert "linear_s0.004_3101.json" in names
    assert tasks[0]["identity"]["signal_strength"] is None
    assert tasks[1]["identity"]["identity_sha256"] != tasks[2]["identity"]["identity_sha256"]
    keys = {task_key(t["scenario"], t["strength"], t["seed"]) for t in tasks}
    assert len(keys) == 3
