"""v2.1.1 cache-binding regression tests for Codex's new counterexamples.

Covers every case in Codex independent verification report §1.1 / cache.json:
sidecar JSON null, manifest JSON null, suite changed, sidecar written_utc
changed, sidecar trailing whitespace, missing manifest files_manifest_sha256,
tampered sidecar/manifest sha256, raw byte tamper, plus JSON arrays/truncated
JSON and missing required fields.  Restore (run_single_task), aggregate
(validate_aggregate) and analysis (load_validated_run) must agree: every damaged
case is rejected, never silently reused; damaged bytes are quarantined and a
valid entry in the same batch is still reused without recomputation.  The
legitimate interrupted-run case (no manifest yet / pending entry) is tested
separately.
"""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from quantlab.artifacts import hash_object, sha256_file
from quantlab.experiments import synthetic_v2 as sv2
from quantlab.experiments.synthetic_v2 import (
    expected_identities_for_protocol,
    run_single_task,
    run_suite,
    write_content_manifest,
    write_content_sidecar,
)
from quantlab.experiments.synthetic_v2_analysis import load_validated_run
from quantlab.experiments.task_identity import (
    CONTENT_MANIFEST_NAME,
    content_sidecar_path,
    inspect_cache_file,
    validate_aggregate,
)

ROOT = Path(__file__).resolve().parents[1]
CFG = __import__("quantlab.config", fromlist=["load_config"]).load_config(str(ROOT / "configs" / "demo.toml"))
DEMO_CONFIG = ROOT / "configs" / "demo.toml"


def _load_base():
    spec = importlib.util.spec_from_file_location(
        "_cache_validation_base", Path(__file__).with_name("test_cache_validation_v2_1.py")
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BASE = _load_base()


def _make_probe(tmp_path: Path, mode: str = "ok"):
    """Build one formal-suite production-format probe directory (like Codex's challenge.py)."""

    proto_p, protocol, psha = BASE._protocol_file(tmp_path)
    conditions = [{"scenario": "linear", "strength": 0.003, "tag": "linear_s0.003"}]
    expected = expected_identities_for_protocol(
        protocol,
        CFG,
        suite="formal",
        protocol_sha256=psha,
        seeds=[3101],
        conditions=conditions,
        code_fingerprint_override=protocol["code_fingerprint"],
    )
    key = ("linear", 0.003, 3101)
    ident = expected[key]
    rec = BASE._record(ident, with_digest=True)
    run_dir = tmp_path / f"probe_{mode}"
    raw_path = run_dir / "raw" / "linear_s0.003_3101.json"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    write_content_sidecar(raw_path, rec)
    manifest = write_content_manifest(
        run_dir,
        [{"out_path": str(raw_path), "identity": ident}],
        suite="formal",
        protocol_sha256=psha,
        code_fingerprint=ident["code_fingerprint"],
        partial=True,
        n_expected_total=2,
    )
    return {
        "run_dir": run_dir,
        "raw_path": raw_path,
        "sidecar_path": content_sidecar_path(raw_path),
        "manifest_path": run_dir / CONTENT_MANIFEST_NAME,
        "manifest": manifest,
        "identity": ident,
        "record": rec,
        "protocol_path": proto_p,
        "expected": expected,
        "key": key,
    }


def _load(probe):
    return load_validated_run(
        probe["run_dir"],
        probe["protocol_path"],
        DEMO_CONFIG,
        suite="formal",
        allow_partial=True,
        enforce_lock=False,
    )


def _task(probe, calls: list[int], *, include_suite: bool = False):
    def evaluator(task):
        calls.append(1)
        return BASE._record(probe["identity"])

    task = {
        "out_path": str(probe["raw_path"]),
        "identity": probe["identity"],
        "scenario": "linear",
        "strength": 0.003,
        "seed": 3101,
        "label": "probe",
        "resume": True,
        "quarantine_dir": str(probe["run_dir"] / "quarantine"),
        "config_path": str(DEMO_CONFIG),
        "protocol_path": str(probe["protocol_path"]),
    }
    if include_suite:
        task["suite"] = "formal"
    return task, evaluator


def _mutate_ok(probe):
    return None


def _mutate_side_null(probe):
    probe["sidecar_path"].write_bytes(b"null")


def _mutate_manifest_null(probe):
    probe["manifest_path"].write_bytes(b"null")


def _mutate_time_changed(probe):
    obj = json.loads(probe["sidecar_path"].read_text(encoding="utf-8"))
    obj["written_utc"] = "0000"
    probe["sidecar_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_suite_changed(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["suite"] = "pilot"
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_missing_hash(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj.pop("files_manifest_sha256", None)
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_bad_hash(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["files_manifest_sha256"] = "0000"
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_extra_space(probe):
    probe["sidecar_path"].write_bytes(probe["sidecar_path"].read_bytes() + b" ")


def _mutate_bad_side_sha(probe):
    obj = json.loads(probe["sidecar_path"].read_text(encoding="utf-8"))
    obj["sha256"] = "0000"
    probe["sidecar_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_bad_raw(probe):
    probe["raw_path"].write_bytes(probe["raw_path"].read_bytes() + b" ")


def _mutate_sidecar_list(probe):
    probe["sidecar_path"].write_bytes(b"[]")


def _mutate_sidecar_truncated(probe):
    probe["sidecar_path"].write_bytes(b'{"schema_version":')


def _mutate_manifest_list(probe):
    probe["manifest_path"].write_bytes(b"[]")


def _mutate_manifest_truncated(probe):
    probe["manifest_path"].write_bytes(b'{"schema_version":')


def _mutate_manifest_protocol(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["protocol_sha256"] = "0" * 64
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_manifest_code(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["code_fingerprint"] = "0" * 64
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_sidecar_missing_written(probe):
    obj = json.loads(probe["sidecar_path"].read_text(encoding="utf-8"))
    obj.pop("written_utc", None)
    probe["sidecar_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_manifest_missing_sidecar_sha(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["files"][0].pop("sidecar_sha256", None)
    # keep the manifest digest self-consistent so rejection is about the required field
    obj["files_manifest_sha256"] = hash_object(obj["files"])
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_manifest_entry_not_object(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["files"] = ["not-an-object"]
    obj["n_files"] = 1
    obj["files_manifest_sha256"] = hash_object(obj["files"])
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _mutate_manifest_duplicate_entry(probe):
    obj = copy.deepcopy(probe["manifest"])
    obj["files"] = obj["files"] + [copy.deepcopy(obj["files"][0])]
    obj["n_files"] = 2
    obj["files_manifest_sha256"] = hash_object(obj["files"])
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


REJECT_CASES = [
    ("side_null", _mutate_side_null, "content_digest_mismatch"),
    ("manifest_null", _mutate_manifest_null, "content_manifest_corrupt"),
    ("time_changed", _mutate_time_changed, "content_manifest_mismatch"),
    ("suite_changed", _mutate_suite_changed, "content_manifest_mismatch"),
    ("missing_hash", _mutate_missing_hash, "content_manifest_corrupt"),
    ("bad_hash", _mutate_bad_hash, "content_manifest_mismatch"),
    ("extra_space", _mutate_extra_space, "content_manifest_mismatch"),
    ("bad_side_sha", _mutate_bad_side_sha, "content_digest_mismatch"),
    ("bad_raw", _mutate_bad_raw, "content_digest_mismatch"),
    ("sidecar_list", _mutate_sidecar_list, "content_digest_mismatch"),
    ("sidecar_truncated", _mutate_sidecar_truncated, "content_digest_mismatch"),
    ("manifest_list", _mutate_manifest_list, "content_manifest_corrupt"),
    ("manifest_truncated", _mutate_manifest_truncated, "content_manifest_corrupt"),
    ("manifest_protocol_changed", _mutate_manifest_protocol, "content_manifest_mismatch"),
    ("manifest_code_changed", _mutate_manifest_code, "content_manifest_mismatch"),
    ("sidecar_missing_written_utc", _mutate_sidecar_missing_written, "content_digest_mismatch"),
    ("manifest_missing_sidecar_sha", _mutate_manifest_missing_sidecar_sha, "content_manifest_corrupt"),
    ("manifest_entry_not_object", _mutate_manifest_entry_not_object, "content_manifest_corrupt"),
    ("manifest_duplicate_entry", _mutate_manifest_duplicate_entry, "content_manifest_corrupt"),
]


def test_ok_control_is_valid_reused_and_bound(tmp_path):
    probe = _make_probe(tmp_path, "ok")
    insp = inspect_cache_file(probe["raw_path"], probe["identity"])
    assert insp["status"] == "valid" and insp["usable"] is True
    assert insp["content_binding"] == "production_manifest"
    load = _load(probe)
    assert load["aggregate"]["ok"] and load["aggregate"]["n_bound"] == 1
    assert load["content_binding"]["mode"] == "production_manifest"
    calls: list[int] = []
    task, evaluator = _task(probe, calls)
    res = run_single_task(task, evaluator=evaluator)
    assert res["status"] == "skipped" and calls == []
    # inspect and load did not mutate any byte
    assert json.loads(probe["raw_path"].read_text(encoding="utf-8"))["meta"]["content_digest"]


@pytest.mark.parametrize("label,mutate,expected_status", REJECT_CASES)
def test_codex_counterexamples_rejected_by_inspect_aggregate_load_and_resume(tmp_path, label, mutate, expected_status):
    probe = _make_probe(tmp_path, label)
    mutate(probe)
    raw_bytes = probe["raw_path"].read_bytes()
    sidecar_bytes = probe["sidecar_path"].read_bytes() if probe["sidecar_path"].exists() else None
    manifest_bytes = probe["manifest_path"].read_bytes()

    insp = inspect_cache_file(probe["raw_path"], probe["identity"])
    assert insp["usable"] is False, (label, insp)
    assert insp["status"] == expected_status, (label, insp["status"], insp.get("errors"))
    assert isinstance(insp.get("errors"), list) and insp["errors"]

    rec = json.loads(raw_bytes.decode("utf-8"))
    agg = validate_aggregate(
        [{"path": str(probe["raw_path"]), "record": rec, "validation": {"ok": True}}],
        probe["expected"],
        allow_partial=True,
        expected_suite="formal",
    )
    assert agg["ok"] is False and agg["invalid"], (label, agg["errors"])

    with pytest.raises(ValueError):
        _load(probe)

    calls: list[int] = []
    task, evaluator = _task(probe, calls)
    res = run_single_task(task, evaluator=evaluator)
    assert res["status"] == "ok" and calls == [1], (label, res)
    assert res["quarantine"] and res["quarantine"]["original_status"] == expected_status, (label, res)
    q_raw = Path(res["quarantine"]["quarantine_path"])
    assert q_raw.exists() and q_raw.read_bytes() == raw_bytes
    if sidecar_bytes is not None:
        q_sidecar = Path(res["quarantine"]["sidecar_quarantine_path"])
        assert q_sidecar.exists() and q_sidecar.read_bytes() == sidecar_bytes
    # corrupt run-level manifest bytes are never rewritten by a single-task resume
    assert probe["manifest_path"].read_bytes() == manifest_bytes
    # The recomputed raw + fresh sidecar are internally consistent.  The old
    # manifest still points at the quarantined bytes; run_suite rewrites it.
    fresh = json.loads(probe["raw_path"].read_text(encoding="utf-8"))
    fresh_sc = json.loads(probe["sidecar_path"].read_text(encoding="utf-8"))
    assert fresh_sc["sha256"] == sha256_file(probe["raw_path"])
    assert fresh_sc["bytes"] == probe["raw_path"].stat().st_size
    assert fresh_sc["content_digest"] == fresh["meta"]["content_digest"]


def test_sidecar_null_quarantines_both_and_recomputes(tmp_path):
    probe = _make_probe(tmp_path, "side_null_explicit")
    probe["sidecar_path"].write_bytes(b"null")
    old_raw = probe["raw_path"].read_bytes()
    calls: list[int] = []
    task, evaluator = _task(probe, calls)
    res = run_single_task(task, evaluator=evaluator)
    assert res["status"] == "ok" and calls == [1]
    assert res["quarantine"]["original_status"] == "content_digest_mismatch"
    assert Path(res["quarantine"]["quarantine_path"]).read_bytes() == old_raw
    assert Path(res["quarantine"]["sidecar_quarantine_path"]).read_bytes() == b"null"
    assert json.loads(probe["sidecar_path"].read_text(encoding="utf-8"))["sha256"] == sha256_file(probe["raw_path"])


def test_pending_manifest_absent_is_allowed_only_for_resume(tmp_path):
    probe = _make_probe(tmp_path, "pending_absent")
    probe["manifest_path"].unlink()
    # genuine interrupted run: sidecar exists, run-level manifest not produced yet
    insp_resume = inspect_cache_file(probe["raw_path"], probe["identity"], allow_pending_manifest=True)
    assert insp_resume["usable"] is True and insp_resume["content_binding"] == "production_sidecar"
    # analysis still requires the run-level manifest whenever a bound record exists
    with pytest.raises(ValueError):
        _load(probe)
    calls: list[int] = []
    task, evaluator = _task(probe, calls)
    res = run_single_task(task, evaluator=evaluator)
    assert res["status"] == "skipped" and calls == []


def test_pending_entry_in_valid_manifest_is_tolerated_only_for_resume(tmp_path):
    probe = _make_probe(tmp_path, "pending_entry")
    obj = copy.deepcopy(probe["manifest"])
    obj["files"] = []
    obj["n_files"] = 0
    obj["partial"] = True
    obj["files_manifest_sha256"] = hash_object([])
    probe["manifest_path"].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    strict = inspect_cache_file(probe["raw_path"], probe["identity"])
    assert strict["usable"] is False and strict["status"] == "content_manifest_mismatch"
    resume_insp = inspect_cache_file(probe["raw_path"], probe["identity"], allow_pending_manifest=True)
    assert resume_insp["usable"] is True
    with pytest.raises(ValueError):
        _load(probe)
    calls: list[int] = []
    task, evaluator = _task(probe, calls)
    res = run_single_task(task, evaluator=evaluator)
    assert res["status"] == "skipped" and calls == []


def test_run_suite_quarantines_corrupt_manifest_preserves_it_and_reuses_valid_sidecars(tmp_path, monkeypatch):
    proto_p, protocol, psha = BASE._protocol_file(tmp_path)
    out = tmp_path / "run_manifest_null"
    calls: list[int] = []

    def evaluator(task):
        calls.append(1)
        return BASE._record(task["identity"])

    monkeypatch.setattr(sv2, "_default_evaluate", evaluator)
    summary = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary["status"] == "complete" and summary["n_ok"] == 2
    manifest_path = out / CONTENT_MANIFEST_NAME
    raw_hashes = {p.name: sha256_file(p) for p in sorted((out / "raw").glob("*.json")) if not p.name.endswith(".sha256.json")}
    manifest_path.write_bytes(b"null")
    calls.clear()
    summary2 = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary2["status"] == "complete"
    assert summary2["n_skipped"] == 2 and summary2["n_ok"] == 0 and summary2["n_error"] == 0, summary2
    assert calls == []
    assert summary2["content_binding_ok"] is True
    assert {p.name: sha256_file(p) for p in sorted((out / "raw").glob("*.json")) if not p.name.endswith(".sha256.json")} == raw_hashes
    qdir = out / "quarantine"
    preserved = sorted(qdir.glob("content_manifest.*.json"))
    assert preserved, "corrupt null manifest bytes must be preserved"
    assert any(p.read_bytes() == b"null" for p in preserved)
    assert inspect_cache_file(out / "raw" / "linear_s0.003_3001.json", expected_identities_for_protocol(
        protocol, CFG, suite="pilot", protocol_sha256=psha, seeds=[3001],
        code_fingerprint_override=protocol["code_fingerprint"],
    )[("linear", 0.003, 3001)], expected_suite="pilot")["usable"] is True


def test_run_suite_single_file_damage_reuses_valid_entry_and_preserves_manifest_and_bad_bytes(tmp_path, monkeypatch):
    proto_p, protocol, psha = BASE._protocol_file(tmp_path)
    out = tmp_path / "run_one_damaged"
    calls: list[int] = []

    def evaluator(task):
        calls.append(1)
        return BASE._record(task["identity"])

    monkeypatch.setattr(sv2, "_default_evaluate", evaluator)
    summary = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary["status"] == "complete" and summary["n_ok"] == 2
    raw_files = sorted(p for p in (out / "raw").glob("*.json") if not p.name.endswith(".sha256.json"))
    assert len(raw_files) == 2
    good = raw_files[0]
    bad = raw_files[1]
    good_hash = sha256_file(good)
    bad_bytes = bad.read_bytes() + b" "
    bad.write_bytes(bad_bytes)
    old_manifest = (out / CONTENT_MANIFEST_NAME).read_bytes()
    calls.clear()
    summary2 = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary2["status"] == "complete", summary2
    assert summary2["n_skipped"] == 1 and summary2["n_ok"] == 1 and summary2["n_error"] == 0, summary2
    assert calls == [1]
    assert sha256_file(good) == good_hash
    qdir = out / "quarantine"
    q_raw = sorted(qdir.glob(f"{bad.stem}.content_digest_mismatch.*.json"))
    assert q_raw and any(p.read_bytes() == bad_bytes for p in q_raw)
    preserved_old = sorted(qdir.glob("content_manifest.before_rewrite.*.json"))
    assert preserved_old and any(p.read_bytes() == old_manifest for p in preserved_old)
    # new manifest is complete and binds both entries
    new_manifest = json.loads((out / CONTENT_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert new_manifest["n_files"] == 2 and new_manifest["binding_complete"] is True
    assert new_manifest["files_manifest_sha256"] == hash_object(new_manifest["files"])


def test_run_suite_suite_mismatch_manifest_is_preserved_and_valid_sidecars_reused(tmp_path, monkeypatch):
    proto_p, protocol, psha = BASE._protocol_file(tmp_path)
    out = tmp_path / "run_suite_mismatch"
    calls: list[int] = []

    def evaluator(task):
        calls.append(1)
        return BASE._record(task["identity"])

    monkeypatch.setattr(sv2, "_default_evaluate", evaluator)
    summary = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary["status"] == "complete"
    manifest_path = out / CONTENT_MANIFEST_NAME
    obj = json.loads(manifest_path.read_text(encoding="utf-8"))
    obj["suite"] = "formal"
    tampered = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    manifest_path.write_bytes(tampered)
    calls.clear()
    summary2 = run_suite(suite="pilot", protocol_path=proto_p, config_path=DEMO_CONFIG, out_dir=out, workers=1, seeds=[3001])
    assert summary2["n_skipped"] == 2 and summary2["n_ok"] == 0 and calls == []
    qdir = out / "quarantine"
    preserved = sorted(qdir.glob("content_manifest.content_manifest_mismatch.*.json"))
    assert preserved and any(p.read_bytes() == tampered for p in preserved)
