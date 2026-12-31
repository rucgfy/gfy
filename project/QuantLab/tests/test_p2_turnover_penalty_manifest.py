"""Regression tests for P2.4 v2.1 output-manifest path/base/dedup/validation logic.

These tests exercise the path and manifest helpers of
scripts/p2_turnover_penalty.py in new temporary directories only.  They never run
the 58-period P2.4 pipeline and never write into runs/ or reports/.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "p2_turnover_penalty.py"
OLD_MANIFEST = ROOT / "runs" / "synthetic_v2_1" / "p2_turnover_actual" / "run_manifest.json"


def _load_p2():
    spec = importlib.util.spec_from_file_location("p2_turnover_penalty_manifest", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


p2 = _load_p2()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_bytes(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _make_external_tree(tmp_path: Path, name: str = "p24_external"):
    base = tmp_path / name
    paths = {
        "run_dir": base / "run",
        "tables_dir": base / "tables",
        "figures_dir": base / "figures",
    }
    for directory in paths.values():
        directory.mkdir(parents=True, exist_ok=True)
    return base, paths


def _populate_formal_outputs(paths):
    """Create a small external tree that mirrors a formal P2.4 run output layout."""
    run_dir = paths["run_dir"]
    tables_dir = paths["tables_dir"]
    figures_dir = paths["figures_dir"]
    written: list[Path] = []

    def add(path: Path, payload: bytes) -> None:
        _write_bytes(path, payload)
        written.append(path)

    # script-generated run outputs (including the top-level timing.json)
    add(run_dir / "targets" / "targets_all_lambda.parquet", b"PARQUET-TARGETS\n")
    add(run_dir / "targets" / "targets_all_lambda.csv", b"lambda,signal_date\n")
    add(run_dir / "ledger" / "nav_daily.parquet", b"PARQUET-NAV\n")
    add(run_dir / "ledger" / "nav_daily.csv", b"strategy_id,date\n")
    add(run_dir / "audit" / "future_invariance_probe.json", b"{}\n")
    add(run_dir / "summary" / "strategy_summary.csv", b"strategy_id\n")
    add(run_dir / "strategies" / "E2_turn_lam0" / "timing.json", b'{"strategy": 0}\n')
    add(run_dir / "strategies" / "E2_turn_lam0" / "worker.log", b"worker log\n")
    add(run_dir / "shared" / "date_context.pkl", b"pickle-bytes")
    add(run_dir / "config.json", b'{"run": "test"}\n')
    add(run_dir / "input_hash_checks.csv", b"role,path\n")
    add(run_dir / "timing.json", b'{"total_elapsed_s": 1.0}\n')
    # formal tables and figures, all explicitly enumerated by FORMAL_TABLE_KEYS
    for key in p2.FORMAL_TABLE_KEYS:
        add(tables_dir / p2.TABLE_NAMES[key], f"key={key}\n".encode("utf-8"))
    for name in p2.FORMAL_FIGURE_NAMES:
        add(figures_dir / name, b"\x89PNG\r\n\x1a\n" + name.encode("utf-8"))

    # Files that must never be claimed as this run's outputs.
    _write_bytes(run_dir / "run_manifest.json", b'{"legacy": true}\n')
    _write_bytes(run_dir / "tests_junit.xml", b"<testsuite/>\n")
    _write_bytes(run_dir / "logs" / "run.log", b"parent log\n")
    _write_bytes(run_dir / "benchmark" / "workers_1" / "timing.json", b"{}\n")
    _write_bytes(run_dir / "benchmark" / "workers_1" / "run_manifest.json", b"{}\n")
    _write_bytes(tables_dir / "p2_turnover_tests.xml", b"<testsuite/>\n")
    _write_bytes(tables_dir / "p2_turnover_benchmark_summary.csv", b"worker_count\n")
    _write_bytes(tables_dir / "unrelated_other_task.csv", b"x\n")
    _write_bytes(figures_dir / "unrelated.png", b"png\n")
    return written


def _paths_under_base(base: Path) -> dict[str, Path]:
    return {
        "run_dir": base / "run",
        "tables_dir": base / "tables",
        "figures_dir": base / "figures",
    }


# ---------------------------------------------------------------------------
# external output directories: base, outputs, dedupe and validation
# ---------------------------------------------------------------------------
def test_external_three_dirs_use_common_parent_and_valid_manifest(tmp_path):
    base, paths = _make_external_tree(tmp_path)
    written = _populate_formal_outputs(paths)

    manifest = p2._finalize_output_manifest(paths, {"run_id": "external_test", "synthetic_only": True})
    on_disk = json.loads((paths["run_dir"] / "run_manifest.json").read_text(encoding="utf-8"))
    assert on_disk == manifest
    assert Path(on_disk["output_base"]).resolve() == base.resolve()
    assert on_disk["output_base_kind"] == "output_base"

    outputs = on_disk["outputs"]
    expected_rel = {p.resolve().relative_to(base.resolve()).as_posix() for p in written}
    assert {item["path"] for item in outputs} == expected_rel
    assert len(outputs) == len(written) == 12 + len(p2.FORMAL_TABLE_KEYS) + 2
    assert len({item["path"] for item in outputs}) == len(outputs)

    # Every output is a base-relative POSIX path matching the bytes on disk.
    for item in outputs:
        assert not Path(item["path"]).is_absolute()
        assert "\\" not in item["path"]
        resolved = (base / item["path"]).resolve()
        assert resolved.is_file()
        assert item["bytes"] == resolved.stat().st_size
        assert item["sha256"] == _sha(resolved)

    # Top-level timing.json is registered exactly once; per-strategy timing.json is a separate path.
    top_timing = paths["run_dir"] / "timing.json"
    top_entries = [i for i in outputs if (base / i["path"]).resolve() == top_timing.resolve()]
    assert len(top_entries) == 1
    assert top_entries[0]["path"] == "run/timing.json"
    assert any(i["path"] == "run/strategies/E2_turn_lam0/timing.json" for i in outputs)

    # run_manifest itself and non-formal outputs are excluded.
    names = {Path(i["path"]).name for i in outputs}
    assert "run_manifest.json" not in names
    assert "tests_junit.xml" not in names
    assert all("benchmark" not in Path(i["path"]).parts for i in outputs)
    assert "run/logs/run.log" not in {i["path"] for i in outputs}
    assert "tables/p2_turnover_tests.xml" not in {i["path"] for i in outputs}
    assert "tables/unrelated_other_task.csv" not in {i["path"] for i in outputs}

    validation = on_disk["outputs_validation"]
    assert validation["n_outputs"] == len(outputs) == len(written)
    assert validation["unique_paths"] == len(outputs)
    assert validation["all_exist"] is True
    assert validation["all_bytes_match"] is True
    assert validation["all_sha256_match"] is True
    assert validation["all_unique"] is True
    assert validation["manifest_excluded"] is True
    # run_dir/timing.json is seen by the directory scan and appended explicitly;
    # normalized-path dedupe collapses it back to one entry.
    assert validation["duplicates_removed"] == 1

    # All formerly relative_to(ROOT) path fields are produced by the same helper.
    fields = p2._manifest_path_fields(paths, base, run_dir=paths["run_dir"])
    assert fields["revision_metrics_table"] == "tables/" + p2.TABLE_NAMES["revision_comparison"]
    assert fields["wprev_revision_table"] == "tables/" + p2.TABLE_NAMES["wprev_revision"]
    assert fields["benchmark_directory"] == "run/benchmark"
    assert fields["tests_junit_path"] == "tables/" + p2.TABLE_NAMES["tests_junit"]
    assert fields["future_invariance_evidence"] == "run/audit/future_invariance_probe.json"
    expected_repo_paths = {
        "snapshot": p2.SNAPSHOT_DIR,
        "demo_run": p2.DEMO_RUN,
        "old_report": p2.OLD_REPORT_PATH,
        "old_run_dir": p2.OLD_RUN_DIR,
        "before_failure_evidence": p2.BEFORE_FAILURE_PATH,
        "report_path": p2.REPORT_PATH,
    }
    cross_drive = Path(base).anchor.lower() != p2.ROOT.anchor.lower()
    for key, expected_path in expected_repo_paths.items():
        rendered = fields[key]
        resolved = Path(rendered) if Path(rendered).is_absolute() else (base / rendered)
        assert resolved.resolve() == expected_path.resolve()
        if cross_drive:
            assert Path(rendered).is_absolute()
        else:
            assert not Path(rendered).is_absolute()
            assert "\\" not in rendered


def test_legacy_style_duplicate_timing_entry_is_deduped(tmp_path):
    base, paths = _make_external_tree(tmp_path, "duplicate_case")
    run_dir = paths["run_dir"]
    timing = _write_bytes(run_dir / "timing.json", b'{"total_elapsed_s": 2.0}\n')
    extra = _write_bytes(run_dir / "config.json", b'{"run": "dup"}\n')
    table = _write_bytes(paths["tables_dir"] / p2.TABLE_NAMES["summary"], b"x\n")

    fresh = {"path": "run/timing.json", "bytes": timing.stat().st_size, "sha256": _sha(timing)}
    stale = {"path": "run/timing.json", "bytes": 999, "sha256": "0" * 64}
    absolute_fresh = {"path": str(timing), "bytes": timing.stat().st_size, "sha256": _sha(timing)}
    entries = [
        stale,
        {"path": "run/config.json", "bytes": extra.stat().st_size, "sha256": _sha(extra)},
        {"path": "tables/" + p2.TABLE_NAMES["summary"], "bytes": table.stat().st_size, "sha256": _sha(table)},
        absolute_fresh,
        fresh,
    ]

    raw = p2._validate_output_entries(entries, base, strict=False)
    assert raw["n_outputs"] == 5
    assert raw["unique_paths"] == 3
    assert raw["all_unique"] is False
    assert raw["all_exist"] is True
    assert raw["all_bytes_match"] is False
    assert raw["all_sha256_match"] is False
    with pytest.raises(RuntimeError):
        p2._validate_output_entries(entries, base, strict=True)

    deduped = p2._dedupe_output_entries(entries, base)
    assert len(deduped) == 3
    timing_entries = [e for e in deduped if (base / e["path"]).resolve() == timing.resolve()]
    assert len(timing_entries) == 1
    assert timing_entries[0] == fresh  # last entry wins, stale early row is discarded
    validation = p2._validate_output_entries(deduped, base, strict=True)
    assert validation["n_outputs"] == validation["unique_paths"] == 3
    assert validation["all_exist"] and validation["all_bytes_match"] and validation["all_sha256_match"]


@pytest.mark.skipif(not OLD_MANIFEST.exists(), reason="old P2.4 v2.1 run_manifest.json not present")
def test_legacy_manifest_179_outputs_duplicate_and_hash_mismatch_are_detected_then_deduped():
    manifest = json.loads(OLD_MANIFEST.read_text(encoding="utf-8"))
    outputs = manifest["outputs"]
    assert len(outputs) == 179

    raw = p2._validate_output_entries(outputs, p2.ROOT, manifest_path=OLD_MANIFEST, strict=False)
    assert raw["n_outputs"] == 179
    assert raw["unique_paths"] == 178
    assert raw["all_unique"] is False
    assert raw["all_exist"] is True
    assert raw["all_bytes_match"] is False
    assert raw["all_sha256_match"] is False
    with pytest.raises(RuntimeError):
        p2._validate_output_entries(outputs, p2.ROOT, manifest_path=OLD_MANIFEST, strict=True)

    deduped = p2._dedupe_output_entries(outputs, p2.ROOT)
    assert len(deduped) == 178
    timing_entries = [e for e in deduped if e["path"].replace("\\", "/").endswith("p2_turnover_actual/timing.json")]
    assert len(timing_entries) == 1
    assert timing_entries[0]["bytes"] == 1246
    repaired = p2._validate_output_entries(deduped, p2.ROOT, manifest_path=OLD_MANIFEST, strict=True)
    assert repaired["n_outputs"] == repaired["unique_paths"] == 178
    assert repaired["all_exist"] and repaired["all_bytes_match"] and repaired["all_sha256_match"]
    assert repaired["all_unique"] and repaired["manifest_excluded"]


def test_missing_or_tampered_output_fails_validation(tmp_path):
    base, paths = _make_external_tree(tmp_path, "tamper_case")
    _populate_formal_outputs(paths)
    manifest = p2._finalize_output_manifest(paths, {"run_id": "tamper"})
    outputs = manifest["outputs"]
    manifest_path = paths["run_dir"] / "run_manifest.json"
    original_manifest = manifest_path.read_bytes()

    # Use a formal table so the same deletion is also visible to the finalizer's
    # explicit table list (run-directory files are discovered from disk).
    target_rel = "tables/" + p2.TABLE_NAMES["summary"]
    target_abs = paths["tables_dir"] / p2.TABLE_NAMES["summary"]
    original = target_abs.read_bytes()

    # same-size tamper: bytes checksum passes, sha256 must fail
    tampered = bytes([original[0] ^ 0x01]) + original[1:]
    assert len(tampered) == len(original) and tampered != original
    target_abs.write_bytes(tampered)
    report = p2._validate_output_entries(outputs, base, manifest_path=manifest_path, strict=False)
    assert report["all_exist"] is True
    assert report["all_bytes_match"] is True
    assert report["all_sha256_match"] is False
    assert any(item["path"] == target_rel for item in report["sha256_mismatch"])
    with pytest.raises(RuntimeError, match="validation failed"):
        p2._validate_output_entries(outputs, base, manifest_path=manifest_path, strict=True)

    # The manifest written before the tamper did not validate and stays unchanged.
    assert manifest_path.read_bytes() == original_manifest
    # Deleted file: existence, byte and hash checks all fail.
    target_abs.write_bytes(original)
    target_abs.unlink()
    report2 = p2._validate_output_entries(outputs, base, strict=False)
    assert report2["all_exist"] is False
    assert report2["all_bytes_match"] is False
    assert report2["all_sha256_match"] is False
    assert target_rel in report2["missing"]
    with pytest.raises(RuntimeError):
        p2._validate_output_entries(outputs, base, strict=True)
    # The finalizer must fail loudly for a missing required output and must
    # leave the previous manifest untouched.
    with pytest.raises(RuntimeError, match="validation failed"):
        p2._finalize_output_manifest(paths, {"run_id": "tamper"})
    assert manifest_path.read_bytes() == original_manifest


def test_missing_timing_json_fails_instead_of_listing_it_silently(tmp_path):
    base, paths = _make_external_tree(tmp_path, "missing_timing")
    _populate_formal_outputs(paths)
    manifest_path = paths["run_dir"] / "run_manifest.json"
    before = manifest_path.read_bytes()
    (paths["run_dir"] / "timing.json").unlink()
    with pytest.raises(RuntimeError, match="validation failed"):
        p2._finalize_output_manifest(paths, {"run_id": "missing_timing"})
    assert manifest_path.read_bytes() == before


def test_run_manifest_itself_is_rejected_as_an_output(tmp_path):
    base, paths = _make_external_tree(tmp_path, "manifest_self")
    _populate_formal_outputs(paths)
    manifest = p2._finalize_output_manifest(paths, {"run_id": "self"})
    assert all(Path(item["path"]).name != "run_manifest.json" for item in manifest["outputs"])
    manifest_path = paths["run_dir"] / "run_manifest.json"
    entry = {
        "path": "run/run_manifest.json",
        "bytes": manifest_path.stat().st_size,
        "sha256": _sha(manifest_path),
    }
    report = p2._validate_output_entries([entry], base, manifest_path=manifest_path, strict=False)
    assert report["manifest_excluded"] is False
    with pytest.raises(RuntimeError):
        p2._validate_output_entries([entry], base, manifest_path=manifest_path, strict=True)


# ---------------------------------------------------------------------------
# base selection: repo root, external common parent, drive-root fallback, cross-drive
# ---------------------------------------------------------------------------
def test_repo_internal_outputs_use_repo_root_as_base(tmp_path, monkeypatch):
    fake_repo = tmp_path / "fake_repo"
    paths = {
        "run_dir": fake_repo / "runs" / "p24",
        "tables_dir": fake_repo / "reports" / "tables",
        "figures_dir": fake_repo / "reports" / "figures",
    }
    for directory in paths.values():
        directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(p2, "ROOT", fake_repo.resolve())

    base, kind = p2._manifest_base(paths)
    assert kind == "repo_root"
    assert base == fake_repo.resolve()
    assert p2._manifest_path(paths["tables_dir"] / "x.csv", base) == "reports/tables/x.csv"
    assert p2._manifest_path(paths["run_dir"] / "timing.json", base) == "runs/p24/timing.json"


def test_commonpath_fallback_when_three_external_dirs_share_only_drive_root(tmp_path):
    anchor = Path(tmp_path.anchor)
    run_dir = anchor / "p24_commonpath_probe_run" / "run"
    paths = {
        "run_dir": run_dir,
        "tables_dir": anchor / "p24_commonpath_probe_tables" / "tables",
        "figures_dir": anchor / "p24_commonpath_probe_figures" / "figures",
    }
    base, kind = p2._manifest_base(paths)
    assert kind == "output_base"
    assert base == run_dir.parent.resolve()
    rendered = p2._manifest_path(paths["tables_dir"] / "x.csv", base)
    assert not Path(rendered).is_absolute()
    assert "\\" not in rendered
    assert (base / rendered).resolve() == (paths["tables_dir"] / "x.csv").resolve()


def test_cross_drive_paths_are_absolute_and_base_falls_back(tmp_path):
    if os.name != "nt":
        pytest.skip("cross-drive semantics are Windows-specific")
    if Path(tmp_path).anchor.lower() == p2.ROOT.anchor.lower():
        pytest.skip("tmp_path and repository are on the same drive")

    rendered = p2._manifest_path(SCRIPT, tmp_path / "run")
    assert Path(rendered).is_absolute()
    assert Path(rendered).resolve() == SCRIPT.resolve()

    base, kind = p2._manifest_base({
        "run_dir": tmp_path / "ext" / "run",
        "tables_dir": p2.ROOT / "reports" / "synthetic_v2_1" / "tables",
        "figures_dir": p2.ROOT / "reports" / "synthetic_v2_1" / "figures",
    })
    assert kind == "output_base"
    assert base == (tmp_path / "ext").resolve()


# ---------------------------------------------------------------------------
# default paths, output guard and repo-relative inputs
# ---------------------------------------------------------------------------
def test_default_paths_base_and_guard_are_preserved(tmp_path):
    default_paths = p2._default_paths()
    assert default_paths == {
        "run_dir": p2.RUN_DIR,
        "tables_dir": p2.TABLES_DIR,
        "figures_dir": p2.FIGURES_DIR,
    }
    parsed = p2._paths_from_args(argparse.Namespace(run_dir=None, tables_dir=None, figures_dir=None))
    assert parsed == default_paths
    base, kind = p2._manifest_base(default_paths)
    assert kind == "repo_root"
    assert base == p2.ROOT.resolve()

    # Never touch the real default outputs: exercise the guard on temp directories.
    _, guard_paths = _make_external_tree(tmp_path, "guard_case")
    p2._guard_outputs(False, guard_paths)  # empty directories are allowed
    _write_bytes(guard_paths["tables_dir"] / p2.TABLE_NAMES["summary"], b"x\n")
    with pytest.raises(SystemExit):
        p2._guard_outputs(False, guard_paths)
    p2._guard_outputs(True, guard_paths)  # explicit overwrite still allowed

    _, guard_paths2 = _make_external_tree(tmp_path, "guard_case2")
    _write_bytes(guard_paths2["run_dir"] / "existing.txt", b"x")
    with pytest.raises(SystemExit):
        p2._guard_outputs(False, guard_paths2)


def test_file_row_uses_helper_and_never_raises_for_external_paths(tmp_path):
    external_input = _write_bytes(tmp_path / "ext_input.txt", b"input-bytes")
    row = p2._file_row("external_input", external_input, base=tmp_path)
    assert row is not None
    assert row["path"] == "ext_input.txt"
    assert row["bytes"] == len(b"input-bytes")
    assert row["sha256"] == _sha(external_input)
    mismatch = p2._file_row("external_input", external_input, expected="0" * 64, base=tmp_path)
    assert mismatch is not None and mismatch["match"] is False

    repo_row = p2._file_row("repo_script", SCRIPT)
    assert repo_row is not None
    assert repo_row["path"] == "scripts/p2_turnover_penalty.py"
    assert repo_row["sha256"] == _sha(SCRIPT)

    default_base_row = p2._file_row("external_default_base", external_input)
    assert default_base_row is not None
    rendered = Path(default_base_row["path"])
    resolved = rendered if rendered.is_absolute() else p2.ROOT / rendered
    assert resolved.resolve() == external_input.resolve()


def test_script_no_longer_calls_relative_to_root_and_uses_finalizer():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "relative_to(ROOT)" not in source
    assert "_manifest_path_fields" in source
    assert "_finalize_output_manifest" in source
    assert "output_base_kind" in source
    assert "outputs_validation" in source
