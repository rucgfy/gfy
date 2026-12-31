"""v2.1 cache-validation regression tests (task T2 / P0.3).

Covers: seven single-field corruptions (synthetic + real formal raw),
identity/effective-config hash recomputation, Rank IC and eligible-pool bounds,
calendar dates, summary rebuild, content_digest tamper, sidecar/content_manifest
tamper/missing, quarantine preserving bytes, aggregate bypass attempts, new-run
production binding, legacy frozen-anchor binding, and read-only old-run scans.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from quantlab.artifacts import code_fingerprint, hash_object, sha256_file
from quantlab.config import load_config
from quantlab.experiments import synthetic_v2 as sv2
from quantlab.experiments.synthetic_v2 import (
    build_tasks,
    detect_legacy_cache,
    expected_identities_for_protocol,
    load_protocol,
    run_single_task,
    run_suite,
    write_content_manifest,
    write_content_sidecar,
)
from quantlab.experiments.synthetic_v2_analysis import load_validated_run
from quantlab.experiments.synthetic_v2_analysis import analyze_run
from quantlab.experiments.task_identity import (
    CONTENT_MANIFEST_NAME,
    ELIGIBLE_POOL_MAX,
    V2_MODELS,
    V2_STRATEGIES,
    attach_content_digest,
    build_analysis_identity,
    compute_content_digest,
    content_sidecar_path,
    expected_schedule_dates,
    inspect_cache_file,
    load_frozen_legacy_anchors,
    make_task_identity,
    validate_aggregate,
    validate_v2_record,
)

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(str(ROOT / "configs" / "demo.toml"))
DEMO_CONFIG = ROOT / "configs" / "demo.toml"
REAL_FORMAL_RAW = ROOT / "runs" / "synthetic_v2" / "formal_3101_3200_v1" / "raw" / "null_snone_3101.json"
OLD_RUNS = {
    "formal": ROOT / "runs" / "synthetic_v2" / "formal_3101_3200_v1" / "raw",
    "reference": ROOT / "runs" / "synthetic_v2" / "reference_null_4001_4200_v1" / "raw",
    "pilot": ROOT / "runs" / "synthetic_v2" / "pilot_3001_3010_v1" / "raw",
}
OLD_PROTOCOLS = {
    "formal": ROOT / "configs" / "synthetic_v2.json",
    "reference": ROOT / "configs" / "synthetic_v2.json",
    "pilot": ROOT / "configs" / "synthetic_v2_pilot.json",
}
OLD_COUNTS = {"formal": 900, "reference": 200, "pilot": 170}
OLD_ANCHORS = [
    ROOT / "reports" / "synthetic_v2" / "tables" / "v2_formal_analysis_identity.json",
    ROOT / "reports" / "synthetic_v2" / "tables" / "v2_pilot_analysis_identity.json",
]


def _protocol(version: str = "test-v2.1") -> dict:
    return {
        "version": version,
        "status": "draft_for_test",
        "code_fingerprint": code_fingerprint(),
        "seeds": {"pilot": [3001], "formal": [3101], "reference": [4001]},
        "conditions": {
            "null": [{"scenario": "null", "strength": None, "tag": "null"}],
            "linear": [{"scenario": "linear", "strength": 0.003, "tag": "linear_s0.003"}],
            "nonlinear": [],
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
    sched = expected_schedule_dates(identity["effective_config"])
    dates = [row["signal_date"] for row in sched]
    ic_rows = []
    for i, row in enumerate(sched):
        for j, model in enumerate(V2_MODELS):
            ic_rows.append({
                "signal_date": row["signal_date"],
                "model_id": model,
                "rank_ic": 0.01 + 0.0001 * i + 0.001 * j,
                "n": 60,
                "ic_status": "ok",
            })
    ret_rows = []
    summaries = []
    for k, sid in enumerate(V2_STRATEGIES):
        eq = float(CFG["initial_cash"])
        rows = []
        for i, row in enumerate(sched):
            net = 0.001 + 0.00001 * i + 0.0001 * k
            fees = 100.0 + 10.0 * k
            start = eq
            end = start * (1.0 + net)
            item = {
                "signal_date": row["signal_date"],
                "start_date": row["entry_date"],
                "end_date": row["next_entry_date"],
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
            rows.append(item)
            ret_rows.append(item)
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


def _patch_field(obj: dict, keys: tuple, value):
    part = obj
    for key in keys[:-1]:
        part = part[key]
    part[keys[-1]] = value
    return obj


def _protocol_file(tmp_path: Path, protocol: dict | None = None) -> tuple[Path, dict, str]:
    protocol = protocol or _protocol()
    p = tmp_path / "protocol.json"
    p.write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")
    return p, protocol, sha256_file(p)


def _tasks(tmp_path: Path, conditions: list[dict], seeds: list[int], *, suite: str = "pilot", protocol: dict | None = None):
    proto_p, protocol, psha = _protocol_file(tmp_path, protocol)
    out_dir = tmp_path / "run"
    tasks = build_tasks(
        protocol,
        suite=suite,
        out_dir=out_dir,
        config_path=DEMO_CONFIG,
        protocol_path=proto_p,
        protocol_sha256=psha,
        seeds=seeds,
        conditions=conditions,
        resume=True,
    )
    expected = expected_identities_for_protocol(
        protocol, CFG, suite=suite, protocol_sha256=psha, seeds=seeds, conditions=conditions,
        code_fingerprint_override=protocol["code_fingerprint"],
    )
    return tasks, expected, proto_p


def _fake_evaluator(task: dict) -> dict:
    return _record(task["identity"])


SEVEN_CORRUPTIONS = [
    ("rank_ic_1.1", ("monthly_ic", 0, "rank_ic"), 1.1, "monthly_ic_out_of_range"),
    ("n_999", ("monthly_ic", 0, "n"), 999, "monthly_ic_bad_n"),
    ("annualized_return_5", ("summary", 0, "annualized_return"), 5.0, "summary_annualized_return_mismatch"),
    ("initial_cash_1", ("meta", "identity", "effective_config", "initial_cash"), 1, "effective_config"),
    ("model_seed_2028", ("meta", "identity", "model_seed"), 2028, "identity_sha256_recompute_mismatch"),
    ("end_date_2000", ("monthly_returns", 0, "end_date"), "2000-01-01", "end_date_mismatch"),
    ("end_equity_1", ("monthly_returns", 0, "end_equity"), 1, "return_identity"),
]


@pytest.mark.parametrize("label,keys,value,expected_token", SEVEN_CORRUPTIONS)
def test_seven_corruptions_on_synthetic_record_rejected(tmp_path, label, keys, value, expected_token):
    ident = _identity()
    rec = _record(ident)
    bad = _patch_field(copy.deepcopy(rec), keys, value)
    direct = validate_v2_record(bad, ident)
    assert not direct["ok"], label
    assert any(expected_token in e for e in direct["errors"]), direct["errors"]
    path = tmp_path / "raw" / f"{label}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    insp = inspect_cache_file(path, ident)
    assert insp["usable"] is False and insp["status"] == "invalid_record", insp
    assert any(expected_token in e for e in insp["errors"]), insp["errors"]


@pytest.mark.skipif(not REAL_FORMAL_RAW.exists(), reason="real legacy formal raw not present")
@pytest.mark.parametrize("label,keys,value,expected_token", SEVEN_CORRUPTIONS)
def test_seven_corruptions_on_real_formal_raw_rejected(tmp_path, label, keys, value, expected_token):
    original_bytes = REAL_FORMAL_RAW.read_bytes()
    rec = json.loads(original_bytes.decode("utf-8"))
    ident = copy.deepcopy(rec["meta"]["identity"])
    bad = copy.deepcopy(rec)
    _patch_field(bad, keys, value)
    path = tmp_path / "raw" / "null_snone_3101_patched.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
    insp = inspect_cache_file(path, ident)
    assert insp["usable"] is False and insp["status"] == "invalid_record", insp
    assert any(expected_token in e for e in insp["errors"]), insp["errors"]
    direct = validate_v2_record(bad, ident)
    assert not direct["ok"] and any(expected_token in e for e in direct["errors"])
    # original formal raw is read-only: bytes unchanged
    assert REAL_FORMAL_RAW.read_bytes() == original_bytes


@pytest.mark.skipif(not REAL_FORMAL_RAW.exists(), reason="real legacy formal raw not present")
def test_real_formal_raw_original_still_valid_and_plan_identity_matches():
    rec = json.loads(REAL_FORMAL_RAW.read_text(encoding="utf-8"))
    ident = copy.deepcopy(rec["meta"]["identity"])
    res = validate_v2_record(rec, ident)
    assert res["ok"], res["errors"]
    assert res["warnings"] and "legacy" in res["warnings"][0]
    insp = inspect_cache_file(REAL_FORMAL_RAW, ident)
    assert insp["status"] == "valid" and insp["usable"] is True
    assert insp["content_binding"] == "legacy_absent"
    # plan identity rebuilt from the locked protocol/config equals the stored identity
    proto, psha, _ = load_protocol(ROOT / "configs" / "synthetic_v2.json")
    expected = expected_identities_for_protocol(
        proto, CFG, suite="formal", protocol_sha256=psha, seeds=[3101],
        code_fingerprint_override=ident["code_fingerprint"],
    )
    key = (ident["market_mechanism"]["scenario"], ident["signal_strength"], ident["data_seed"])
    assert expected[key]["identity_sha256"] == ident["identity_sha256"]


def test_identity_and_effective_config_hashes_recomputed():
    ident = _identity()
    assert hash_object(ident["effective_config"]) == ident["effective_config_sha256"]
    assert hash_object({k: v for k, v in ident.items() if k != "identity_sha256"}) == ident["identity_sha256"]
    rec = _record(ident, with_digest=True)
    assert validate_v2_record(rec, ident)["ok"]
    # stored effective-config hash tampered
    bad = copy.deepcopy(rec)
    bad["meta"]["identity"]["effective_config_sha256"] = "0" * 64
    errs = validate_v2_record(bad, ident)["errors"]
    assert any("effective_config_sha256_recompute_mismatch" in e for e in errs)
    # stored full identity hash tampered
    bad2 = copy.deepcopy(rec)
    bad2["meta"]["identity"]["identity_sha256"] = "0" * 64
    errs2 = validate_v2_record(bad2, ident)["errors"]
    assert any("identity_sha256_recompute_mismatch" in e for e in errs2)
    # effective_config changed, old hashes kept (the real-world corruption d)
    bad3 = copy.deepcopy(rec)
    bad3["meta"]["identity"]["effective_config"]["initial_cash"] = 1
    errs3 = validate_v2_record(bad3, ident)["errors"]
    assert any("effective_config_sha256_recompute_mismatch" in e for e in errs3)
    assert any("effective_config" in e for e in errs3)
    # model_seed changed, old hashes kept (corruption e)
    bad4 = copy.deepcopy(rec)
    bad4["meta"]["identity"]["model_seed"] = 2028
    errs4 = validate_v2_record(bad4, ident)["errors"]
    assert any("identity_sha256_recompute_mismatch" in e for e in errs4)
    # all identity fields compared canonically, including top_k/feature_spec/etc.
    for key, value in (("top_k", 5), ("min_names", 5), ("feature_spec", {"factors": ["X"]}), ("strategies", ["A_equal_weight"]), ("sample", {"signal_dates": []})):
        bad5 = copy.deepcopy(rec)
        bad5["meta"]["identity"][key] = value
        err5 = validate_v2_record(bad5, ident)["errors"]
        assert any("identity" in e for e in err5), (key, err5)


def test_meta_protocol_fingerprint_scenario_seed_strength_checked():
    ident = _identity()
    rec = _record(ident, with_digest=True)
    cases = [
        (("protocol_sha256",), "d" * 64, "protocol_sha256_mismatch"),
        (("code_fingerprint",), "e" * 64, "code_fingerprint_mismatch"),
        (("protocol_version",), "other", "meta_protocol_version_mismatch"),
        (("scenario",), "nonlinear", "scenario_mismatch"),
        (("seed",), 9999, "seed_mismatch"),
        (("strength",), 0.004, "strength_mismatch"),
        (("minvar",), True, "meta_minvar_mismatch"),
        (("n_months",), 57, "meta_n_months_mismatch"),
        (("signal_start",), "2020-02-28", "meta_signal_start_mismatch"),
        (("signal_end",), "2024-09-30", "meta_signal_end_mismatch"),
    ]
    for keys, value, token in cases:
        bad = _patch_field(copy.deepcopy(rec), ("meta",) + keys, value)
        errs = validate_v2_record(bad, ident)["errors"]
        assert any(token in e for e in errs), (keys, errs)


@pytest.mark.parametrize("ic_value,should_pass", [(-1.0, True), (0.0, True), (1.0, True), (0.5, True), (1.1, False), (-1.1, False), (1.0001, False), (-1.0001, False), (None, False), (float("nan"), False)])
def test_rank_ic_boundaries(ic_value, should_pass):
    ident = _identity()
    rec = _record(ident)
    rec["monthly_ic"][0]["rank_ic"] = ic_value
    res = validate_v2_record(rec, ident)
    assert res["ok"] is should_pass, res["errors"]
    if not should_pass:
        assert any(("out_of_range" in e) or ("nonfinite" in e) for e in res["errors"]), res["errors"]


@pytest.mark.parametrize("n_value,should_pass", [(1, True), (59, True), (60, True), (0, False), (61, False), (999, False), (60.5, False), (True, False), ("60", False), (None, False)])
def test_sample_size_boundaries(n_value, should_pass):
    assert ELIGIBLE_POOL_MAX == 60
    ident = _identity()
    rec = _record(ident)
    rec["monthly_ic"][0]["n"] = n_value
    res = validate_v2_record(rec, ident)
    assert res["ok"] is should_pass, res["errors"]
    if not should_pass:
        assert any("monthly_ic_bad_n" in e for e in res["errors"]), res["errors"]


@pytest.mark.parametrize("field,value,token", [
    ("start_date", "2020-02-04", "start_date_mismatch"),
    ("end_date", "2000-01-01", "end_date_mismatch"),
    ("end_date", "2020-03-01", "end_date_mismatch"),
    ("end_date", "2020-02-03", "date_order"),
    ("start_date", "2020-02-01", "start_date_mismatch"),
    ("signal_date", "2020-02-01", "monthly_returns_dates_mismatch"),
])
def test_monthly_date_and_calendar_damage(field, value, token):
    ident = _identity()
    rec = _record(ident)
    rec["monthly_returns"][0][field] = value
    errs = validate_v2_record(rec, ident)["errors"]
    assert any(token in e for e in errs), errs


def test_monthly_dates_all_match_protocol_schedule_and_calendar():
    ident = _identity()
    sched = expected_schedule_dates(ident["effective_config"])
    assert len(sched) == 58
    rec = _record(ident)
    by_strategy = {sid: sorted([r for r in rec["monthly_returns"] if r["strategy_id"] == sid], key=lambda r: r["signal_date"]) for sid in V2_STRATEGIES}
    for sid, rows in by_strategy.items():
        assert len(rows) == 58
        for row, sch in zip(rows, sched):
            assert row["signal_date"] == sch["signal_date"]
            assert row["start_date"] == sch["entry_date"]
            assert row["end_date"] == sch["next_entry_date"]
            assert row["signal_date"] < row["start_date"] < row["end_date"]
    # missing end_date row and a non-calendar weekend start are rejected
    bad = copy.deepcopy(rec)
    bad["monthly_returns"] = [r for r in bad["monthly_returns"] if not (r["strategy_id"] == "C_ridge" and r["signal_date"] == sched[5]["signal_date"])]
    res = validate_v2_record(bad, ident)
    assert not res["ok"] and any("monthly_returns_dates_mismatch" in e for e in res["errors"])


@pytest.mark.parametrize("field,delta_or_value", [
    ("annualized_return", 0.5),
    ("mean_monthly_return", 0.5),
    ("monthly_win_rate", 0.5),
    ("total_return", 0.5),
    ("total_fees", 1000.0),
    ("mean_turnover_one_way", 0.5),
    ("median_monthly_return", 1.0),
    ("n_months", 57),
])
def test_summary_rebuild_tamper_rejected(field, delta_or_value):
    ident = _identity()
    rec = _record(ident)
    if field == "n_months":
        rec["summary"][0][field] = delta_or_value
    else:
        rec["summary"][0][field] = rec["summary"][0][field] + delta_or_value
    res = validate_v2_record(rec, ident)
    assert not res["ok"]
    assert any(("summary_" in e) for e in res["errors"]), res["errors"]


@pytest.mark.parametrize("field,value,token", [
    ("annualized_volatility", -0.1, "annualized_volatility_out_of_range"),
    ("annualized_volatility", 11.0, "annualized_volatility_out_of_range"),
    ("annualized_volatility", None, "annualized_volatility_nonfinite"),
    ("sharpe_ratio", 101.0, "sharpe_ratio_out_of_range"),
    ("sharpe_ratio", None, "sharpe_ratio_nonfinite"),
    ("max_drawdown", 1.5, "max_drawdown_out_of_range"),
    ("max_drawdown", -0.1, "max_drawdown_out_of_range"),
    ("max_drawdown", None, "max_drawdown_nonfinite"),
    ("monthly_win_rate", 1.2, "monthly_win_rate_out_of_range"),
    ("avg_cash_weight", 1.2, "avg_cash_weight_out_of_range"),
])
def test_summary_finite_range_checks(field, value, token):
    ident = _identity()
    rec = _record(ident)
    rec["summary"][0][field] = value
    errs = validate_v2_record(rec, ident)["errors"]
    assert any(token in e for e in errs), errs


def test_content_digest_detects_any_stable_tamper_and_ignores_volatile_fields():
    ident = _identity()
    rec = _record(ident, with_digest=True)
    assert rec["meta"]["content_digest"] == compute_content_digest(rec)
    res = validate_v2_record(rec, ident)
    assert res["ok"], res["errors"]
    assert res["checks"]["content_digest_present"] is True
    # non-semantic field covered only by content_digest
    bad = copy.deepcopy(rec)
    bad["meta"]["n_predictions"] = 123456
    errs = validate_v2_record(bad, ident)["errors"]
    assert any("content_digest_mismatch" in e for e in errs), errs
    bad2 = copy.deepcopy(rec)
    bad2["model_trials"] = [{"model_id": "x", "trial": 1}]
    assert any("content_digest_mismatch" in e for e in validate_v2_record(bad2, ident)["errors"])
    bad3 = copy.deepcopy(rec)
    bad3["meta"]["content_digest"] = "0" * 64
    assert any("content_digest_mismatch" in e for e in validate_v2_record(bad3, ident)["errors"])
    bad4 = copy.deepcopy(rec)
    bad4["meta"]["content_digest"] = None
    assert any("content_digest_invalid" in e for e in validate_v2_record(bad4, ident)["errors"])
    # volatile fields excluded from content_digest
    volatile = copy.deepcopy(rec)
    volatile["meta"]["took_s"] = 999.0
    volatile["meta"]["finished_utc"] = "2030-01-01T00:00:00+00:00"
    assert validate_v2_record(volatile, ident)["ok"]
    assert compute_content_digest(volatile) == rec["meta"]["content_digest"]
    # legacy record without digest is accepted with warning, but not for new production
    legacy = _record(ident)
    assert "content_digest" not in legacy["meta"]
    res_legacy = validate_v2_record(legacy, ident)
    assert res_legacy["ok"] and any("content_digest_absent_legacy_record" in w for w in res_legacy["warnings"])
    assert not validate_v2_record(legacy, ident, require_content_digest=True)["ok"]


def test_production_write_creates_digest_sidecar_and_is_reused(tmp_path):
    tasks, _, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3001])
    task = tasks[0]
    r1 = run_single_task(task, evaluator=_fake_evaluator)
    assert r1["status"] == "ok"
    path = Path(task["out_path"])
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["meta"]["content_digest"] == compute_content_digest(rec)
    assert rec["meta"]["content_digest"] == r1["content_digest"]
    sc_path = content_sidecar_path(path)
    assert sc_path.exists()
    sc = json.loads(sc_path.read_text(encoding="utf-8"))
    assert sc["sha256"] == sha256_file(path) and sc["bytes"] == path.stat().st_size
    assert sc["identity_sha256"] == task["identity"]["identity_sha256"]
    assert sc["content_digest"] == rec["meta"]["content_digest"]
    assert sc["written_utc"]
    insp = inspect_cache_file(path, task["identity"])
    assert insp["status"] == "valid" and insp["usable"] is True
    assert insp["content_binding"] == "production_sidecar"
    raw_hash, sc_hash = sha256_file(path), sha256_file(sc_path)
    r2 = run_single_task(task, evaluator=_fake_evaluator)
    assert r2["status"] == "skipped"
    assert sha256_file(path) == raw_hash and sha256_file(sc_path) == sc_hash


def test_sidecar_tamper_missing_and_legacy_sidecar_cases(tmp_path):
    tasks, _, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3001])
    task = tasks[0]
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "ok"
    path = Path(task["out_path"])
    sc_path = content_sidecar_path(path)
    orig_sc = sc_path.read_text(encoding="utf-8")
    sc = json.loads(orig_sc)
    for field, value in (("sha256", "0" * 64), ("content_digest", "0" * 64), ("identity_sha256", "0" * 64)):
        bad_sc = dict(sc)
        bad_sc[field] = value
        sc_path.write_text(json.dumps(bad_sc), encoding="utf-8")
        insp = inspect_cache_file(path, task["identity"])
        assert insp["usable"] is False and insp["status"] == "content_digest_mismatch", (field, insp)
    sc_path.write_text(orig_sc, encoding="utf-8")
    # deleting sidecar makes a bound record unusable
    sc_path.unlink()
    insp_missing = inspect_cache_file(path, task["identity"])
    assert insp_missing["usable"] is False and insp_missing["status"] == "content_binding_missing"
    # a legacy record with a stray sidecar is rejected, never silently upgraded
    legacy = _record(task["identity"])
    legacy_path = tmp_path / "legacy_with_sidecar.json"
    legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
    content_sidecar_path(legacy_path).write_text(orig_sc, encoding="utf-8")
    insp_legacy = inspect_cache_file(legacy_path, task["identity"])
    assert insp_legacy["usable"] is False and insp_legacy["status"] == "sidecar_without_content_digest"


def test_byte_level_tamper_detected_and_resume_quarantines_preserving_bytes(tmp_path):
    tasks, _, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3001])
    task = tasks[0]
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "ok"
    path = Path(task["out_path"])
    sc_path = content_sidecar_path(path)
    # whitespace-only change keeps JSON semantics and content_digest valid, but sidecar bytes mismatch
    tampered_bytes = path.read_bytes() + b"\n\n"
    path.write_bytes(tampered_bytes)
    insp = inspect_cache_file(path, task["identity"])
    assert insp["usable"] is False, insp
    assert insp["status"] in {"content_digest_mismatch", "invalid_record"}, insp
    r = run_single_task(task, evaluator=_fake_evaluator)
    assert r["status"] == "ok"
    q_raw = Path(r["quarantine"]["quarantine_path"])
    assert q_raw.exists() and q_raw.read_bytes() == tampered_bytes
    assert r["quarantine"]["original_status"] in {"content_digest_mismatch", "invalid_record"}
    assert Path(r["quarantine"]["sidecar_quarantine_path"]).exists()
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "skipped"
    assert inspect_cache_file(path, task["identity"])["usable"] is True


def test_sidecar_only_corruption_quarantines_both_and_recomputes(tmp_path):
    tasks, _, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3001])
    task = tasks[0]
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "ok"
    path = Path(task["out_path"])
    sc_path = content_sidecar_path(path)
    orig_raw_hash = sha256_file(path)
    bad_sc_bytes = b"{not valid json"

    sc_path.write_bytes(bad_sc_bytes)
    insp = inspect_cache_file(path, task["identity"])
    assert insp["usable"] is False and insp["status"] == "content_digest_mismatch"
    r = run_single_task(task, evaluator=_fake_evaluator)
    assert r["status"] == "ok"
    q_sc = Path(r["quarantine"]["sidecar_quarantine_path"])
    assert q_sc.exists() and q_sc.read_bytes() == bad_sc_bytes
    q_raw = Path(r["quarantine"]["quarantine_path"])
    assert q_raw.exists() and sha256_file(q_raw) == orig_raw_hash
    assert inspect_cache_file(path, task["identity"])["usable"] is True


def test_missing_sidecar_resume_quarantines_raw_and_recomputes(tmp_path):
    tasks, _, _ = _tasks(tmp_path, [{"scenario": "linear", "strength": 0.003}], [3001])
    task = tasks[0]
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "ok"
    path = Path(task["out_path"])
    old_bytes = path.read_bytes()
    content_sidecar_path(path).unlink()
    assert inspect_cache_file(path, task["identity"])["status"] == "content_binding_missing"
    r = run_single_task(task, evaluator=_fake_evaluator)
    assert r["status"] == "ok"
    assert Path(r["quarantine"]["quarantine_path"]).read_bytes() == old_bytes
    assert content_sidecar_path(path).exists()
    assert inspect_cache_file(path, task["identity"])["usable"] is True


def test_aggregate_recomputes_validation_and_rejects_forged_validation(tmp_path):
    conditions = [{"scenario": "linear", "strength": 0.003}]
    tasks, expected, _ = _tasks(tmp_path, conditions, [3001])
    task = tasks[0]
    assert run_single_task(task, evaluator=_fake_evaluator)["status"] == "ok"
    path = Path(task["out_path"])
    rec = json.loads(path.read_text(encoding="utf-8"))
    ok = validate_aggregate([{"path": str(path), "record": rec}], expected)
    assert ok["ok"], ok["errors"]
    assert ok["n_bound"] == 1 and ok["binding_modes"].get("production_sidecar") == 1
    # corrupt record and forge validation={"ok": True}: must still be rejected
    bad = copy.deepcopy(rec)
    bad["summary"][0]["annualized_return"] = 5.0
    forged = validate_aggregate([{"path": str(path), "record": bad, "validation": {"ok": True}}], expected)
    assert not forged["ok"] and forged["invalid"]
    assert forged["ignored_validation_claims"] == 1
    # in-memory record that differs from the file on disk is rejected
    different = copy.deepcopy(rec)
    different["meta"]["n_predictions"] = 7
    diff_res = validate_aggregate([{"path": str(path), "record": different}], expected)
    assert not diff_res["ok"] and diff_res["invalid"]
    # bound record whose path does not exist is not accepted
    ghost = validate_aggregate([{"path": str(tmp_path / "ghost.json"), "record": rec}], expected)
    assert not ghost["ok"] and ghost["invalid"]
    # path that exists but is not the supplied record
    other = tmp_path / "other.json"
    other.write_text(json.dumps(rec), encoding="utf-8")
    diff_path = validate_aggregate([{"path": str(other), "record": rec}], expected)
    assert not diff_path["ok"] and diff_path["invalid"]


def test_new_run_suite_writes_manifest_and_load_binds_production_digests(tmp_path, monkeypatch):
    proto_p, protocol, psha = _protocol_file(tmp_path)
    out = tmp_path / "run"
    monkeypatch.setattr(sv2, "_default_evaluate", _fake_evaluator)
    summary = run_suite(
        suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001],
    )
    assert summary["status"] == "complete" and summary["n_ok"] == 2 and summary["n_error"] == 0
    assert summary["n_manifest_files"] == 2 and summary["content_binding_ok"] is True
    assert summary["content_binding_errors"] == []
    manifest_path = out / CONTENT_MANIFEST_NAME
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["kind"] == "quantlab_run_content_manifest"
    assert manifest["binding_mode"] == "production_sidecar"
    assert manifest["n_files"] == 2 and manifest["n_expected"] == 2 and manifest["binding_complete"] is True
    assert manifest["files_manifest_sha256"] == hash_object(manifest["files"])
    raw_dir = out / "raw"
    raw_files = sorted(raw_dir.glob("*.json"))
    assert len(raw_files) == 4  # 2 raw + 2 sidecars; sidecars must not be counted as raw
    record_files = [p for p in raw_files if not p.name.endswith(".sha256.json")]
    assert len(record_files) == 2
    for entry in manifest["files"]:
        raw_path = raw_dir / entry["raw_file"]
        assert raw_path.exists() and raw_path.stat().st_size == entry["bytes"]
        assert sha256_file(raw_path) == entry["sha256"]
        sc = json.loads(content_sidecar_path(raw_path).read_text(encoding="utf-8"))
        assert sc["sha256"] == entry["sha256"] and sc["content_digest"] == entry["content_digest"]
        rec = json.loads(raw_path.read_text(encoding="utf-8"))
        assert rec["meta"]["content_digest"] == entry["content_digest"]
    # restore path: load + production manifest binding
    load = load_validated_run(out, proto_p, DEMO_CONFIG, suite="pilot", enforce_lock=False)
    assert load["aggregate"]["ok"] and load["aggregate"]["n_bound"] == 2
    assert load["aggregate"]["binding_modes"] == {"production_manifest": 2}
    assert load["content_binding"]["mode"] == "production_manifest"
    assert load["content_binding"]["production_bound"] is True and load["content_binding"]["legacy_absent"] is False
    assert len(load["input_bindings"]) == 2
    # analysis identity binds production-time digests, not current-file-only hashes
    kw = dict(
        protocol_sha256=load["protocol_sha256"], block_lengths=[1, 3, 6, 12], primary_block_length=6,
        n_boot=10, bootstrap_seed_offset=1, endpoints=["x"], primary_endpoints={}, seed_sets={}, method="test",
        input_base=ROOT, code_fingerprint=load["code_fingerprint"],
        input_bindings=load["input_bindings"], content_binding_summary=load["content_binding"],
    )
    ident = build_analysis_identity(load["protocol"], load["input_paths"], **kw)
    assert ident["analysis_schema_version"] == 2
    assert ident["content_binding"]["mode"] == "production_manifest"
    assert ident["content_binding"]["production_bound"] is True and ident["content_binding"]["legacy_absent"] is False
    assert ident["inputs"]["manifest_sha256"] == hash_object(ident["inputs"]["files"])
    manifest_by_file = {entry["raw_file"]: entry for entry in manifest["files"]}
    for item in ident["inputs"]["files"]:
        assert item["binding_source"] == "production_manifest"
        entry = manifest_by_file[Path(item["path"]).name]
        assert item["sha256"] == entry["sha256"] and item["bytes"] == entry["bytes"]
        assert item["content_digest"] == entry["content_digest"]
        assert item["manifest_file_sha256"] == sha256_file(manifest_path)
    # all-skipped resume does not rewrite raw or sidecars and keeps manifest complete
    raw_hashes = {p.name: sha256_file(p) for p in raw_files}
    summary2 = run_suite(
        suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001],
    )
    assert summary2["status"] == "complete" and summary2["n_skipped"] == 2 and summary2["n_ok"] == 0
    assert summary2["n_manifest_files"] == 2 and summary2["content_binding_ok"] is True
    assert {p.name: sha256_file(p) for p in raw_files} == raw_hashes
    # current file change after load makes build_analysis_identity fail (production digest mismatch)
    first_raw = Path(load["input_paths"][0])
    first_raw.write_bytes(first_raw.read_bytes() + b" ")
    with pytest.raises(ValueError):
        build_analysis_identity(load["protocol"], load["input_paths"], **kw)


def test_analyze_run_binds_production_manifest_to_output_identity(tmp_path, monkeypatch):
    proto_p, protocol, psha = _protocol_file(tmp_path)
    out = tmp_path / "run"
    reports = tmp_path / "reports"
    monkeypatch.setattr(sv2, "_default_evaluate", _fake_evaluator)
    summary = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary["content_binding_ok"] is True
    res = analyze_run(
        out, protocol_path=proto_p, config_path=DEMO_CONFIG, suite="pilot", reports_dir=reports,
        enforce_lock=False, n_boot=10, block_lengths=[1, 3],
    )
    assert res["n_records"] == 2 and res["n_expected"] == 2 and res["partial"] is False
    assert res["content_binding"]["mode"] == "production_manifest"
    assert res["content_binding"]["production_bound"] is True
    assert res["analysis_identity"]["analysis_schema_version"] == 2
    assert res["analysis_identity"]["content_binding_mode"] == "production_manifest"
    ident = json.loads((reports / "v2_pilot_analysis_identity.json").read_text(encoding="utf-8"))
    assert ident["content_binding"]["mode"] == "production_manifest"
    assert {f["binding_source"] for f in ident["inputs"]["files"]} == {"production_manifest"}
    assert all(f["content_production_bound"] is True for f in ident["inputs"]["files"])
    stored = json.loads((out / "analysis" / "analysis_identity.json").read_text(encoding="utf-8"))
    assert stored["analysis_identity_sha256"] == ident["analysis_identity_sha256"]


def test_manifest_tamper_missing_and_coverage_rejected(tmp_path, monkeypatch):
    proto_p, protocol, psha = _protocol_file(tmp_path)
    out = tmp_path / "run"
    monkeypatch.setattr(sv2, "_default_evaluate", _fake_evaluator)
    summary = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary["content_binding_ok"] is True
    manifest_path = out / CONTENT_MANIFEST_NAME
    original_manifest = manifest_path.read_text(encoding="utf-8")
    manifest = json.loads(original_manifest)
    first_raw = out / "raw" / manifest["files"][0]["raw_file"]
    ident = copy.deepcopy(json.loads(first_raw.read_text(encoding="utf-8"))["meta"]["identity"])
    # 1) tampered manifest sha256 entry -> inspect rejects, load rejects
    tampered = copy.deepcopy(manifest)
    tampered["files"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
    insp = inspect_cache_file(first_raw, ident)
    assert insp["usable"] is False and insp["status"] in {"content_manifest_mismatch", "content_digest_mismatch"}
    with pytest.raises(ValueError):
        load_validated_run(out, proto_p, DEMO_CONFIG, suite="pilot", enforce_lock=False)
    manifest_path.write_text(original_manifest, encoding="utf-8")
    # 2) self-consistent manifest with one file removed -> coverage failure
    reduced = copy.deepcopy(manifest)
    removed = reduced["files"].pop(0)
    reduced["n_files"] = len(reduced["files"])
    reduced["files_manifest_sha256"] = hash_object(reduced["files"])
    manifest_path.write_text(json.dumps(reduced), encoding="utf-8")
    removed_raw = out / "raw" / removed["raw_file"]
    insp_missing_entry = inspect_cache_file(removed_raw, ident)
    assert insp_missing_entry["usable"] is False and insp_missing_entry["status"] == "content_manifest_mismatch"
    with pytest.raises(ValueError):
        load_validated_run(out, proto_p, DEMO_CONFIG, suite="pilot", enforce_lock=False)
    manifest_path.write_text(original_manifest, encoding="utf-8")
    # 3) missing manifest on a bound run -> load rejects; inspect alone tolerates sidecar for resume
    manifest_path.unlink()
    assert inspect_cache_file(first_raw, ident)["usable"] is True
    with pytest.raises(ValueError):
        load_validated_run(out, proto_p, DEMO_CONFIG, suite="pilot", enforce_lock=False)
    assert detect_legacy_cache(out)["legacy"] is False


def test_run_suite_refuses_to_resume_legacy_directory(tmp_path):
    proto_p, protocol, psha = _protocol_file(tmp_path)
    out = tmp_path / "legacy_run"
    raw_dir = out / "raw"
    raw_dir.mkdir(parents=True)
    ident = _identity(protocol=protocol, psha=psha)
    raw_dir.mkdir(exist_ok=True)
    (raw_dir / "linear_s0.003_3101.json").write_text(json.dumps(_record(ident)), encoding="utf-8")
    probe = detect_legacy_cache(out)
    assert probe["legacy"] is True and probe["n_legacy"] == 1
    with pytest.raises(RuntimeError, match="legacy v2 cache"):
        run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    # refusal happened before writing protocol/config copies or a manifest
    assert not (out / "content_manifest.json").exists()
    assert not (out / "protocol_used.json").exists()
    assert (raw_dir / "linear_s0.003_3101.json").exists()


def _old_expected(suite: str) -> tuple[dict, dict[str, int]]:
    raw_dir = OLD_RUNS[suite]
    protocol, psha, _ = load_protocol(OLD_PROTOCOLS[suite])
    files = [p for p in sorted(raw_dir.glob("*.json")) if not p.name.endswith(".sha256.json")]
    cp = protocol.get("code_fingerprint")
    if not cp:
        fps = {json.loads(p.read_text(encoding="utf-8"))["meta"]["identity"]["code_fingerprint"] for p in files}
        assert len(fps) == 1
        cp = next(iter(fps))
    expected = expected_identities_for_protocol(protocol, CFG, suite=suite, protocol_sha256=psha, code_fingerprint_override=cp)
    return expected, {p.name: p.stat().st_size for p in files}


@pytest.mark.skipif(not all(OLD_RUNS[s].exists() for s in OLD_RUNS), reason="legacy v2 raw runs not present")
def test_real_legacy_900_200_170_scan_read_only():
    before = {suite: {p.name: sha256_file(p) for p in sorted(OLD_RUNS[suite].glob("*.json"))} for suite in OLD_RUNS}
    total = 0
    for suite, count in OLD_COUNTS.items():
        expected, _ = _old_expected(suite)
        files = [p for p in sorted(OLD_RUNS[suite].glob("*.json")) if not p.name.endswith(".sha256.json")]
        assert len(files) == count
        ok = 0
        for p in files:
            rec = json.loads(p.read_text(encoding="utf-8"))
            meta = rec["meta"]
            key = (str(meta["scenario"]), None if meta.get("strength") is None else float(meta["strength"]), int(meta["seed"]))
            res = validate_v2_record(rec, expected[key])
            assert res["ok"], (suite, p.name, res["errors"][:5])
            assert res["warnings"] and "content_digest_absent_legacy_record" in res["warnings"][0]
            ok += 1
        assert ok == count
        total += ok
    assert total == 1270
    for suite in OLD_RUNS:
        assert {p.name: sha256_file(p) for p in sorted(OLD_RUNS[suite].glob("*.json"))} == before[suite]


@pytest.mark.skipif(
    not (all(OLD_RUNS[s].exists() for s in OLD_RUNS) and all(a.exists() for a in OLD_ANCHORS)),
    reason="legacy v2 raw runs or frozen anchors not present",
)
def test_real_legacy_pilot_loads_with_frozen_external_anchor():
    pid = "pilot"
    load = load_validated_run(
        ROOT / "runs" / "synthetic_v2" / "pilot_3001_3010_v1",
        OLD_PROTOCOLS[pid], DEMO_CONFIG, suite="pilot", enforce_lock=False,
    )
    assert len(load["records"]) == 170
    assert load["aggregate"]["ok"] and load["aggregate"]["n_legacy_absent"] == 170
    cb = load["content_binding"]
    assert cb["mode"] == "legacy_anchor" and cb["legacy_absent"] is True and cb["production_bound"] is False
    assert cb["n_anchor_verified"] == 170
    assert any(a["path"].endswith("v2_pilot_analysis_identity.json") for a in cb["anchor_files"])
    item = load["input_bindings"][load["input_paths"][0]]
    assert item["source"] == "legacy_anchor" and item["legacy_absent"] is True
    assert item["anchor_file_sha256"] == sha256_file(ROOT / item["anchor_path"])
    # anchors are never rewritten: anchor file hashes are stable during the test
    anchors_before = {a.name: sha256_file(a) for a in OLD_ANCHORS}
    load_frozen_legacy_anchors(ROOT)
    assert {a.name: sha256_file(a) for a in OLD_ANCHORS} == anchors_before
