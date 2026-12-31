"""Tests for the freeze record builder and validation guard.

All runs constructed here are minimal, synthetic engineering-verification
runs.  They exercise the real ``verify_run`` (no mocked verifier): the fixture
writes a small but genuinely verifiable dev run into ``tmp_path``, so freeze
records are checked against real artifact hashes and accounting checks.
``code_fingerprint`` is pinned to a constant because other workstreams may
edit package source while the suite runs, and the fingerprint hashes the whole
package; a dedicated test covers real fingerprint delegation and mismatch.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from types import SimpleNamespace
from typing import Any, Mapping

import pandas as pd
import pytest

from quantlab import freeze_guard
from quantlab.artifacts import PROJECT_ROOT, hash_object, sha256_file, utc_now_iso, write_json
from quantlab.config import config_for_manifest, load_config
from quantlab.errors import InputError, RunConflictError, VerificationError

RUN_ID = "dev-01"
FREEZE_ID = "lock-01"
CODE_FP = "test-code-fingerprint-v1"
CONFIG_SHA = hashlib.sha256(b"quantlab-freeze-guard-test-config-v1").hexdigest()
SOURCE = "synthetic"
SNAPSHOT = "sim42"

BASE_CONFIG: dict[str, Any] = {
    "seed": 42,
    "timezone": "Asia/Shanghai",
    "universe": "SIMULATED",
    "warmup_start": "2014-01-01",
    "signal_start": "2015-01-01",
    "dev_end": "2024-12-31",
    "holdout_start": "2025-01-01",
    "holdout_end": "2025-12-31",
    "data_end": "2026-02-28",
    "initial_cash": 10000000.0,
    "top_k": 30,
    "min_names": 30,
    "rebalance": "monthly",
    "execution": "next_open",
    "cost_bps_each_side": 5.0,
    "stress_bps": [0.0, 5.0, 10.0, 20.0, 30.0, 50.0],
    "max_weight": 0.05,
    "trading_days": 252,
    "annual_rf": 0.0,
    "factors": ["MOM20"],
    "signs": [1],
    "models": ["equal_score", "ridge", "lightgbm"],
    "primary_metric": "monthly_rank_ic",
}


def write_dev_run(
    runs_root,
    run_id: str = RUN_ID,
    *,
    stage: str = "dev",
    config: Mapping[str, Any] | None = None,
    config_sha256: str = CONFIG_SHA,
    code_fp: str = CODE_FP,
    source_kind: str = SOURCE,
    snapshot: str = SNAPSHOT,
    tamper_summary: bool = False,
):
    """Write a minimal run that satisfies the real ``verify_run`` dev checks.

    The single-account NAV is flat (equity == initial_cash, nav == 1.0), the
    six strategies are present in summary/monthly_ic, and all parquet research/
    ledger tables are empty.  ``verify_run`` passes 23 checks on this fixture.
    """

    cfg = dict(config) if config is not None else dict(BASE_CONFIG)
    effective = config_for_manifest(cfg)
    run_dir = runs_root / run_id
    for sub in ("audit", "research", "ledger", "metrics", "figures"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)

    (run_dir / "report.md").write_text(
        "# 合成数据工程验证\n\n本报告只用于工程验证；合成数据不是真实市场表现。\n",
        encoding="utf-8",
    )
    (run_dir / "config.json").write_text(
        json.dumps(effective, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    for name in ("nav", "drawdown", "ic", "quintiles", "costs"):
        (run_dir / "figures" / f"{name}.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

    nav = pd.DataFrame(
        [
            {
                "date": "2024-01-02",
                "sample": "dev",
                "strategy_id": "A_equal_weight",
                "cash": 10000000.0,
                "receivable": 0.0,
                "stock_value": 0.0,
                "equity": 10000000.0,
                "nav": 1.0,
                "drawdown": 0.0,
            },
            {
                "date": "2024-01-03",
                "sample": "dev",
                "strategy_id": "A_equal_weight",
                "cash": 10000000.0,
                "receivable": 0.0,
                "stock_value": 0.0,
                "equity": 10000000.0,
                "nav": 1.0,
                "drawdown": 0.0,
            },
        ]
    )
    nav.to_csv(run_dir / "ledger" / "nav_daily.csv", index=False)
    for name in ("orders", "trades", "positions", "cashflows", "open_equity_marks", "terminal_open", "rejects"):
        pd.DataFrame().to_parquet(run_dir / "ledger" / f"{name}.parquet", index=False)
    for name in ("scores", "targets", "labels", "predictions", "model_predictions", "features"):
        pd.DataFrame().to_parquet(run_dir / "research" / f"{name}.parquet", index=False)
    pd.DataFrame(
        [
            {"strategy_id": sid, "sample": "dev", "mean_monthly_return": 0.0}
            for sid in (
                "A_equal_weight",
                "B_equal_score",
                "C_ridge",
                "D_lightgbm",
                "E1_inverse_vol",
                "E2_min_variance",
            )
        ]
    ).to_csv(run_dir / "metrics" / "summary.csv", index=False)
    for name in ("monthly_returns", "annual_returns", "top30_metrics", "comparisons", "stress", "excluded_periods"):
        (run_dir / "metrics" / f"{name}.csv").write_text("sample,strategy_id\n", encoding="utf-8")
    pd.DataFrame(
        [
            {"model_id": model_id, "sample": "dev", "signal_date": "2024-01-31", "rank_ic": 0.0}
            for model_id in ("equal_score", "ridge", "lightgbm")
        ]
    ).to_csv(run_dir / "research" / "monthly_ic.csv", index=False)
    (run_dir / "research" / "quintile_returns.csv").write_text("sample,quintile\n", encoding="utf-8")
    for name in ("schedule", "coverage", "experiment_log"):
        (run_dir / "audit" / f"{name}.csv").write_text("sample\n", encoding="utf-8")
    pd.DataFrame(
        [
            {
                "train_max_label_end": "2020-01-01",
                "validation_start": "2020-02-01",
                "val_max_label_end": "2020-03-01",
                "fit_asof": "2020-04-01",
                "test_score_rows": 1,
                "test_score_months": 1,
            }
        ]
    ).to_csv(run_dir / "audit" / "fold_audit.csv", index=False)
    (run_dir / "audit" / "model_trials.csv").write_text("model_id\n", encoding="utf-8")
    (run_dir / "audit" / "weight_audit.csv").write_text("signal_date\n", encoding="utf-8")
    pd.DataFrame().to_parquet(run_dir / "audit" / "strategy_targets.parquet", index=False)

    outputs: dict[str, str] = {}
    skip = {"manifest.json", "run.log", "verification.json"}
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.name not in skip:
            outputs[p.relative_to(run_dir).as_posix()] = sha256_file(p)
    now = utc_now_iso()
    manifest = {
        "run_id": run_id,
        "stage": stage,
        "source_kind": source_kind,
        "snapshot": snapshot,
        "input_snapshot": {"source": source_kind, "snapshot": snapshot, "files": {}},
        "config": effective,
        "config_sha256": config_sha256,
        "code_version": {"fingerprint": code_fp, "git": {"commit": "unavailable", "dirty": False, "dirty_files": []}},
        "environment": {"python": "test"},
        "dependencies": {},
        "created_utc": now,
        "finished_utc": now,
        "seed": effective.get("seed", 42),
        "timezone": effective.get("timezone", "Asia/Shanghai"),
        "run_level": "dev",
        "synthetic": source_kind == "synthetic",
        "notes": "Synthetic freeze-guard test fixture; engineering verification only.",
        "outputs": outputs,
    }
    write_json(run_dir / "manifest.json", manifest)
    if tamper_summary:
        summary = run_dir / "metrics" / "summary.csv"
        summary.write_text(summary.read_text(encoding="utf-8") + "TAMPERED,dev,1.0\n", encoding="utf-8")
    return run_dir


@pytest.fixture
def pinned_code(monkeypatch):
    """Pin the package fingerprint so concurrent source edits cannot flake tests."""

    monkeypatch.setattr(freeze_guard, "code_fingerprint", lambda: CODE_FP)
    return CODE_FP


@pytest.fixture
def layout(tmp_path, pinned_code):
    runs_root = tmp_path / "runs"
    freezes_root = tmp_path / "freezes"
    run_dir = write_dev_run(runs_root)
    return SimpleNamespace(
        tmp_path=tmp_path,
        runs_root=runs_root,
        freezes_root=freezes_root,
        run_dir=run_dir,
        freeze_file=freezes_root / f"{FREEZE_ID}.json",
    )


def build(layout, run_id: str = RUN_ID, freeze_id: str = FREEZE_ID):
    return freeze_guard.build_freeze_record(
        run_id, freeze_id, runs_root=layout.runs_root, freezes_root=layout.freezes_root
    )


def validate(layout, freeze_id: str = FREEZE_ID, **kwargs):
    return freeze_guard.validate_freeze(
        freeze_id, runs_root=layout.runs_root, freezes_root=layout.freezes_root, **kwargs
    )


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_record(path, record):
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def expect_code(exc_info, code: str):
    exc = exc_info.value
    assert getattr(exc, "code", None) == code
    assert code in str(exc)
    return exc


# ---------------------------------------------------------------------------
# Happy path and idempotency
# ---------------------------------------------------------------------------


def test_build_and_validate_roundtrip(layout):
    result = build(layout)
    assert layout.freeze_file.is_file()
    assert result["path"] == str(layout.freeze_file)
    assert result["status"] == "frozen"

    stored = read_json(layout.freeze_file)
    assert set(freeze_guard.REQUIRED_FIELDS).issubset(stored)
    for field in (
        "freeze_id",
        "run_id",
        "created_utc",
        "config_sha256",
        "config_canonical_sha256",
        "code_fingerprint",
        "snapshot",
        "source_kind",
        "input_snapshot",
        "manifest_outputs",
        "outputs_digest",
        "schema_version",
        "record_digest",
    ):
        assert field in stored, field
    assert stored["schema_version"] == 1
    assert stored["freeze_id"] == FREEZE_ID
    assert stored["run_id"] == RUN_ID
    assert stored["config_sha256"] == CONFIG_SHA
    assert stored["code_fingerprint"] == CODE_FP
    assert stored["snapshot"] == SNAPSHOT
    assert stored["source_kind"] == SOURCE
    assert stored["input_snapshot"] == {"source": SOURCE, "snapshot": SNAPSHOT, "files": {}}
    manifest = read_json(layout.run_dir / "manifest.json")
    assert stored["manifest_outputs"] == manifest["outputs"]
    assert stored["outputs_digest"] == hash_object(manifest["outputs"])
    expected_canonical = hash_object(config_for_manifest(BASE_CONFIG))
    assert stored["config_canonical_sha256"] == expected_canonical
    expected_digest = hash_object(
        {k: v for k, v in stored.items() if k != "record_digest"}
    )
    assert stored["record_digest"] == expected_digest
    for key in stored:
        if key not in {"path", "status"}:
            assert result[key] == stored[key]

    # Validate with every optional assertion supplied.
    validated = validate(
        layout,
        run_id=RUN_ID,
        config={**BASE_CONFIG, "config_sha256": CONFIG_SHA},
        source=SOURCE,
        snapshot=SNAPSHOT,
        history=SNAPSHOT,
        require_history=True,
    )
    assert validated["freeze_id"] == FREEZE_ID
    assert validated["run_id"] == RUN_ID
    assert validated["record_digest"] == stored["record_digest"]
    assert validated["path"] == str(layout.freeze_file)
    assert validated["run_dir"] == str(layout.run_dir)
    checks = validated["checks"]
    assert checks and all(c["passed"] is True for c in checks)
    names = {c["name"] for c in checks}
    for expected_name in (
        "freeze.exists",
        "freeze.schema",
        "freeze.record_digest",
        "freeze.verify_run_passed",
        "freeze.manifest_outputs",
        "freeze.config_manifest",
        "freeze.config_caller",
        "freeze.source_caller",
        "freeze.snapshot_caller",
        "freeze.history",
        "freeze.code_fingerprint_current",
    ):
        assert expected_name in names, expected_name

    # Validation without optional assertions also works.
    bare = validate(layout)
    assert bare["record_digest"] == stored["record_digest"]
    assert all(c["passed"] for c in bare["checks"])


def test_build_is_idempotent_for_identical_content(layout):
    first = build(layout)
    first_bytes = layout.freeze_file.read_bytes()
    first_record = read_json(layout.freeze_file)

    second = build(layout)
    assert second == first
    assert layout.freeze_file.read_bytes() == first_bytes
    assert read_json(layout.freeze_file) == first_record


def test_build_raises_conflict_for_different_content(layout):
    build(layout)
    before = layout.freeze_file.read_bytes()
    # Same freeze id, different run -> different run_id/content.
    write_dev_run(layout.runs_root, "dev-02")
    with pytest.raises(RunConflictError) as excinfo:
        build(layout, run_id="dev-02")
    exc = expect_code(excinfo, freeze_guard.E_CONFLICT)
    assert "run_id" in str(exc)
    assert layout.freeze_file.read_bytes() == before


def test_build_refuses_to_overwrite_tampered_existing_record(layout):
    build(layout)
    record = read_json(layout.freeze_file)
    record["config_sha256"] = "0" * 64
    write_record(layout.freeze_file, record)
    before = layout.freeze_file.read_bytes()
    with pytest.raises(RunConflictError) as excinfo:
        build(layout)
    expect_code(excinfo, freeze_guard.E_CONFLICT)
    assert layout.freeze_file.read_bytes() == before


# ---------------------------------------------------------------------------
# Missing / malformed freeze files
# ---------------------------------------------------------------------------


def test_validate_missing_freeze_file(layout):
    build(layout)
    layout.freeze_file.unlink()
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_NOT_FOUND)


def test_validate_unreadable_and_non_object_freeze_file(layout):
    build(layout)
    layout.freeze_file.write_text("{not json", encoding="utf-8")
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_UNREADABLE)

    layout.freeze_file.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_SCHEMA)


def test_validate_schema_missing_field_and_unsupported_version(layout):
    build(layout)
    good = read_json(layout.freeze_file)

    missing = dict(good)
    del missing["config_sha256"]
    write_record(layout.freeze_file, missing)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_SCHEMA)

    future = {**good, "schema_version": 99}
    write_record(layout.freeze_file, future)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_SCHEMA_UNSUPPORTED)


def test_validate_freeze_id_mismatch(layout):
    build(layout)
    copy_path = layout.freezes_root / "lock-02.json"
    copy_path.write_bytes(layout.freeze_file.read_bytes())
    with pytest.raises(VerificationError) as excinfo:
        validate(layout, freeze_id="lock-02")
    expect_code(excinfo, freeze_guard.E_FREEZE_ID_MISMATCH)


# ---------------------------------------------------------------------------
# Freeze-record tampering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "tampered"),
    [
        ("config_sha256", "0" * 64),
        ("run_id", "dev-02"),
        ("code_fingerprint", "another-fingerprint"),
        ("manifest_outputs", {"metrics/summary.csv": "0" * 64}),
        ("config_canonical_sha256", "1" * 64),
        ("outputs_digest", "2" * 64),
        ("created_utc", "1999-01-01T00:00:00+00:00"),
        ("record_digest", "3" * 64),
    ],
)
def test_validate_detects_tampered_freeze_field(layout, field, tampered):
    build(layout)
    record = read_json(layout.freeze_file)
    record[field] = tampered
    write_record(layout.freeze_file, record)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_DIGEST)


def test_validate_digest_detects_injected_extra_field(layout):
    build(layout)
    record = read_json(layout.freeze_file)
    record["injected"] = "evil"
    write_record(layout.freeze_file, record)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_FREEZE_DIGEST)


# ---------------------------------------------------------------------------
# Run / manifest / artifact tampering
# ---------------------------------------------------------------------------


def test_build_rejects_tampered_dev_artifacts(layout):
    summary = layout.run_dir / "metrics" / "summary.csv"
    summary.write_text(summary.read_text(encoding="utf-8") + "TAMPERED,dev,1.0\n", encoding="utf-8")
    with pytest.raises(VerificationError) as excinfo:
        build(layout)
    exc = expect_code(excinfo, freeze_guard.E_VERIFY_FAILED)
    assert exc.verification["passed"] is False
    assert any("hashes_match_manifest" in e for e in exc.verification["errors"])
    assert not layout.freeze_file.exists()


def test_validate_detects_tampered_dev_artifacts_after_freeze(layout):
    build(layout)
    summary = layout.run_dir / "metrics" / "summary.csv"
    summary.write_text(summary.read_text(encoding="utf-8") + "TAMPERED,dev,1.0\n", encoding="utf-8")
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    exc = expect_code(excinfo, freeze_guard.E_VERIFY_FAILED)
    assert exc.verification["passed"] is False
    assert any("hashes_match_manifest" in e for e in exc.verification["errors"])
    assert any(not c["passed"] for c in exc.checks)


def test_validate_detects_deleted_dev_artifact(layout):
    build(layout)
    (layout.run_dir / "figures" / "nav.png").unlink()
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_VERIFY_FAILED)


def test_validate_detects_missing_run_directory(layout):
    # Reference a runs root that never existed instead of deleting the fixture
    # run directory.  The file-protection policy forbids recursive cleanup in
    # tests; the guard must still report FREEZE_RUN_NOT_FOUND for a frozen run
    # whose directory is absent.
    build(layout)
    never_existed = layout.tmp_path / "runs_that_never_existed"
    assert not never_existed.exists()
    with pytest.raises(VerificationError) as excinfo:
        freeze_guard.validate_freeze(
            FREEZE_ID,
            runs_root=never_existed,
            freezes_root=layout.freezes_root,
        )
    expect_code(excinfo, freeze_guard.E_RUN_NOT_FOUND)
    assert not never_existed.exists()


def test_build_rejects_non_dev_stage(layout):
    # A separate run whose manifest declares demo; build must refuse before verify.
    write_dev_run(layout.runs_root, "demo-01", stage="demo")
    with pytest.raises(InputError) as excinfo:
        build(layout, run_id="demo-01")
    expect_code(excinfo, freeze_guard.E_STAGE_NOT_DEV)
    assert not layout.freeze_file.exists()

    write_dev_run(layout.runs_root, "smoke-01", stage="smoke")
    with pytest.raises(InputError) as excinfo:
        build(layout, run_id="smoke-01")
    expect_code(excinfo, freeze_guard.E_STAGE_NOT_DEV)


def test_validate_detects_stage_changed_after_freeze(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    manifest["stage"] = "demo"
    write_json(manifest_path, manifest)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_STAGE_NOT_DEV)


def test_validate_detects_manifest_run_id_mismatch(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    manifest["run_id"] = "dev-99"
    write_json(manifest_path, manifest)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_RUN_ID_MISMATCH)


def test_validate_detects_manifest_outputs_added_after_freeze(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    extra = layout.run_dir / "audit" / "extra.txt"
    extra.write_text("extra artifact added after freeze\n", encoding="utf-8")
    manifest["outputs"]["audit/extra.txt"] = sha256_file(extra)
    write_json(manifest_path, manifest)
    # verify_run still passes (all listed hashes match, required files exist);
    # the guard must catch that the frozen output set changed.
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_OUTPUTS_MISMATCH)
    assert "audit/extra.txt" in str(excinfo.value)


def test_validate_detects_manifest_input_snapshot_mismatch(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    manifest["input_snapshot"]["note"] = "changed after freeze"
    write_json(manifest_path, manifest)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_INPUT_SNAPSHOT)


def test_validate_detects_manifest_config_changed_after_freeze(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    manifest["config"]["top_k"] = 31
    write_json(manifest_path, manifest)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_CONFIG)


def test_validate_detects_manifest_source_and_snapshot_changed(layout):
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    original = read_json(manifest_path)

    changed = json.loads(json.dumps(original))
    changed["source_kind"] = "real"
    changed["input_snapshot"] = {"source": "real", "snapshot": SNAPSHOT, "files": {}}
    write_json(manifest_path, changed)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_SOURCE)

    changed = json.loads(json.dumps(original))
    changed["snapshot"] = "sim99"
    changed["input_snapshot"] = {"source": SOURCE, "snapshot": "sim99", "files": {}}
    write_json(manifest_path, changed)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    expect_code(excinfo, freeze_guard.E_SNAPSHOT)


# ---------------------------------------------------------------------------
# Caller assertions: config / source / snapshot / history / run_id
# ---------------------------------------------------------------------------


def test_validate_rejects_config_mismatch(layout):
    build(layout)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout, config={**BASE_CONFIG, "top_k": 31})
    expect_code(excinfo, freeze_guard.E_CONFIG)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, config={**BASE_CONFIG, "config_sha256": "f" * 64})
    expect_code(excinfo, freeze_guard.E_CONFIG)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, config=str(layout.tmp_path / "does-not-exist.toml"))
    expect_code(excinfo, freeze_guard.E_CONFIG_INVALID)


def test_validate_rejects_source_snapshot_history_and_run_id_mismatch(layout):
    build(layout)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, source="real")
    expect_code(excinfo, freeze_guard.E_SOURCE)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, snapshot="sim300")
    expect_code(excinfo, freeze_guard.E_SNAPSHOT)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, history="hist01")
    expect_code(excinfo, freeze_guard.E_HISTORY)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, require_history=True)
    expect_code(excinfo, freeze_guard.E_HISTORY_REQUIRED)

    with pytest.raises(VerificationError) as excinfo:
        validate(layout, run_id="dev-02")
    expect_code(excinfo, freeze_guard.E_RUN_ID_MISMATCH)

    ok = validate(layout, source=SOURCE, snapshot=SNAPSHOT, history=SNAPSHOT, require_history=True)
    assert all(c["passed"] for c in ok["checks"])


def test_validate_accepts_real_toml_and_json_config_paths(tmp_path, pinned_code):
    toml_path = tmp_path / "demo.toml"
    shutil.copyfile(PROJECT_ROOT / "configs" / "demo.toml", toml_path)
    cfg = load_config(toml_path)
    runs_root = tmp_path / "runs"
    freezes_root = tmp_path / "freezes"
    write_dev_run(runs_root, config=cfg, config_sha256=cfg["config_sha256"])
    freeze_guard.build_freeze_record(
        RUN_ID, FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
    )

    def check(**kwargs):
        return freeze_guard.validate_freeze(
            FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root, **kwargs
        )

    # Mapping straight from load_config (includes config_path + config_sha256).
    assert check(config=cfg)["config_sha256"] == cfg["config_sha256"]
    # Raw TOML path: sha256 and canonical effective config both match.
    assert check(config=toml_path)["freeze_id"] == FREEZE_ID
    # Run's written effective config JSON: canonical config matches.
    assert check(config=runs_root / RUN_ID / "config.json")["freeze_id"] == FREEZE_ID

    # A different config file must be rejected (raw sha differs).
    other = tmp_path / "base.toml"
    shutil.copyfile(PROJECT_ROOT / "configs" / "base.toml", other)
    with pytest.raises(VerificationError) as excinfo:
        check(config=other)
    expect_code(excinfo, freeze_guard.E_CONFIG)

    # A byte-different copy of the same TOML is rejected by raw config_sha256.
    modified = tmp_path / "demo-modified.toml"
    modified.write_text(toml_path.read_text(encoding="utf-8") + "# trailing note\n", encoding="utf-8")
    with pytest.raises(VerificationError) as excinfo:
        check(config=modified)
    expect_code(excinfo, freeze_guard.E_CONFIG)


def test_final_stage_snapshot_is_allowed_with_bound_history(layout):
    build(layout)

    # Final stage: a new evaluation snapshot, with --history bound to the
    # frozen dev snapshot.  This must validate.
    result = validate(
        layout,
        config=BASE_CONFIG,
        source=SOURCE,
        snapshot="test01",
        history=SNAPSHOT,
        require_history=True,
    )
    history_check = next(c for c in result["checks"] if c["name"] == "freeze.history")
    assert history_check["passed"] is True
    assert history_check["detail"] == SNAPSHOT
    snapshot_check = next(c for c in result["checks"] if c["name"] == "freeze.snapshot_caller")
    assert "test01" in snapshot_check["detail"]
    assert "evaluation snapshot" in snapshot_check["detail"]

    # Without a matching history, a different snapshot is still rejected.
    with pytest.raises(VerificationError) as excinfo:
        validate(layout, snapshot="test01")
    expect_code(excinfo, freeze_guard.E_SNAPSHOT)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout, snapshot="test01", history="hist01")
    expect_code(excinfo, freeze_guard.E_HISTORY)

    # Supplying the frozen dev snapshot directly still works.
    direct = validate(layout, snapshot=SNAPSHOT)
    assert direct["freeze_id"] == FREEZE_ID
    final_direct = validate(
        layout, snapshot=SNAPSHOT, history=SNAPSHOT, require_history=True
    )
    assert final_direct["freeze_id"] == FREEZE_ID


# ---------------------------------------------------------------------------
# Code fingerprint semantics
# ---------------------------------------------------------------------------


def test_validate_detects_current_code_fingerprint_change(layout, monkeypatch):
    build(layout)
    monkeypatch.setattr(freeze_guard, "code_fingerprint", lambda: "changed-code-fingerprint")
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    exc = expect_code(excinfo, freeze_guard.E_CODE)
    assert "current code" in str(exc)


def test_build_records_manifest_fingerprint_and_validate_requires_it(layout, monkeypatch):
    # Manifest fingerprint differs from the patched current fingerprint.
    write_dev_run(layout.runs_root, "dev-02", code_fp="manifest-fingerprint")
    record = freeze_guard.build_freeze_record(
        "dev-02", "lock-02", runs_root=layout.runs_root, freezes_root=layout.freezes_root
    )
    assert record["code_fingerprint"] == "manifest-fingerprint"
    with pytest.raises(VerificationError) as excinfo:
        freeze_guard.validate_freeze(
            "lock-02", runs_root=layout.runs_root, freezes_root=layout.freezes_root
        )
    expect_code(excinfo, freeze_guard.E_CODE)

    # Manifest fingerprint changed after freezing also fails.
    build(layout)
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    manifest["code_version"]["fingerprint"] = "other-manifest-fingerprint"
    write_json(manifest_path, manifest)
    with pytest.raises(VerificationError) as excinfo:
        validate(layout)
    exc = expect_code(excinfo, freeze_guard.E_CODE)
    assert "manifest code fingerprint" in str(exc)


def test_code_fingerprint_wrapper_delegates_to_artifacts(monkeypatch):
    # Exercises the lazy delegation path without hashing the concurrently
    # edited package tree.
    import quantlab.artifacts as artifacts

    monkeypatch.setattr(artifacts, "code_fingerprint", lambda: "delegated-fingerprint")
    assert freeze_guard.code_fingerprint() == "delegated-fingerprint"


# ---------------------------------------------------------------------------
# Input validation / safety
# ---------------------------------------------------------------------------


def test_build_rejects_missing_run_and_invalid_ids(layout):
    with pytest.raises(InputError) as excinfo:
        build(layout, run_id="does-not-exist")
    expect_code(excinfo, freeze_guard.E_RUN_NOT_FOUND)

    for bad_id in ("../escape", "a/b", "a\\b", "", " ", ".", ".."):
        with pytest.raises(InputError) as excinfo:
            freeze_guard.freeze_path(bad_id, freezes_root=layout.freezes_root)
        expect_code(excinfo, freeze_guard.E_INVALID_ID)
        with pytest.raises((InputError, VerificationError)) as excinfo:
            freeze_guard.build_freeze_record(
                RUN_ID, bad_id, runs_root=layout.runs_root, freezes_root=layout.freezes_root
            )
        expect_code(excinfo, freeze_guard.E_INVALID_ID)

    # No escape files were created outside freezes_root.
    assert not (layout.tmp_path / "escape.json").exists()


def test_build_rejects_manifest_missing_required_fields(layout):
    manifest_path = layout.run_dir / "manifest.json"
    manifest = read_json(manifest_path)
    del manifest["config_sha256"]
    write_json(manifest_path, manifest)
    with pytest.raises(InputError) as excinfo:
        build(layout)
    exc = expect_code(excinfo, freeze_guard.E_MANIFEST_INVALID)
    assert "config_sha256" in str(exc)


def test_build_rejects_malformed_manifest_json(layout):
    (layout.run_dir / "manifest.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(InputError) as excinfo:
        build(layout)
    expect_code(excinfo, freeze_guard.E_MANIFEST_INVALID)


def test_verify_run_can_be_monkeypatched_on_guard(tmp_path, pinned_code, monkeypatch):
    runs_root = tmp_path / "runs"
    freezes_root = tmp_path / "freezes"
    write_dev_run(runs_root, tamper_summary=True)  # the real verifier would fail it

    calls: list[str] = []

    def fake_verify(run_id, *, runs_root=None):
        calls.append(run_id)
        return {"passed": True, "n_checks": 1, "n_failed": 0, "errors": []}

    monkeypatch.setattr(freeze_guard, "verify_run", fake_verify)
    freeze_guard.build_freeze_record(
        RUN_ID, FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
    )
    validated = freeze_guard.validate_freeze(
        FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
    )
    assert calls == [RUN_ID, RUN_ID]
    assert any(c["name"] == "freeze.verify_run_passed" for c in validated["checks"])

    # A failing monkeypatched verifier is rejected with the explicit code.
    monkeypatch.setattr(
        freeze_guard,
        "verify_run",
        lambda run_id, *, runs_root=None: {
            "passed": False,
            "n_checks": 1,
            "n_failed": 1,
            "errors": ["synthetic verification failure"],
        },
    )
    with pytest.raises(VerificationError) as excinfo:
        freeze_guard.validate_freeze(
            FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
        )
    exc = expect_code(excinfo, freeze_guard.E_VERIFY_FAILED)
    assert "synthetic verification failure" in str(exc)


def test_verify_run_can_be_monkeypatched_on_verifier_module(
    tmp_path, pinned_code, monkeypatch
):
    runs_root = tmp_path / "runs"
    freezes_root = tmp_path / "freezes"
    write_dev_run(runs_root, tamper_summary=True)  # the real verifier would fail it

    calls: list[str] = []

    def fake_verify(run_id, *, runs_root=None):
        calls.append(run_id)
        return {"passed": True, "n_checks": 1, "n_failed": 0, "errors": []}

    import quantlab.reporting.verify as verify_module

    monkeypatch.setattr(verify_module, "verify_run", fake_verify)
    freeze_guard.build_freeze_record(
        RUN_ID, FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
    )
    freeze_guard.validate_freeze(FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root)
    assert calls == [RUN_ID, RUN_ID]
