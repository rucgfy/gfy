"""Safety regression tests for scripts/freeze_checks.py (v2.1.1).

The freeze-guard self-check must never perform recursive deletion.  Every run
must create and retain a unique work directory under ``<out>/work/`` with all
case directories left on disk, and the ``missing_dev_run`` case must reference a
runs_root that does not exist rather than copying and deleting a run directory.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
SCRIPT = ROOT / "scripts" / "freeze_checks.py"
for _p in (str(TESTS_DIR), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_freeze_guard as fg  # noqa: E402
from quantlab import freeze_guard  # noqa: E402

EXPECTED_CASES = [
    "valid",
    "missing_freeze_file",
    "tampered_freeze_record",
    "tampered_dev_artifact",
    "missing_dev_run",
    "config_mismatch",
    "history_mismatch",
    "snapshot_mismatch",
    "run_id_mismatch",
    "source_mismatch",
]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


freeze_checks = _load_module("freeze_checks_safe_target", SCRIPT)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): _sha256(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Isolated project root with a real fixture dev run and freeze record."""

    monkeypatch.setattr(freeze_checks, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(freeze_guard, "code_fingerprint", lambda: fg.CODE_FP)
    matching_config = {**fg.BASE_CONFIG, "config_sha256": fg.CONFIG_SHA}
    monkeypatch.setattr(freeze_checks, "load_config", lambda config_path: matching_config)
    runs_root = tmp_path / "runs"
    freezes_root = tmp_path / "freezes"
    fg.write_dev_run(runs_root)
    freeze_guard.build_freeze_record(
        fg.RUN_ID, fg.FREEZE_ID, runs_root=runs_root, freezes_root=freezes_root
    )
    return tmp_path


def test_freeze_checks_source_has_no_recursive_delete_or_tempdir():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "shutil.rmtree" not in source
    assert "TemporaryDirectory" not in source
    assert "rmtree" not in source
    assert ".rmdir(" not in source
    assert ".unlink(" not in source
    assert "Remove-Item" not in source
    assert "rm -rf" not in source
    # Per-case copies are still used for the other cases; nothing is deleted.
    assert "shutil.copytree" in source
    assert "_unique_work_root" in source
    assert '"work_root"' in source and '"case_dirs"' in source


def test_run_checks_all_cases_pass_and_retain_work_dirs(project, monkeypatch):
    rmtree_calls: list[tuple] = []

    def forbidden_rmtree(*args, **kwargs):
        rmtree_calls.append((args, kwargs))
        raise AssertionError("shutil.rmtree must never be called by freeze_checks")

    monkeypatch.setattr(shutil, "rmtree", forbidden_rmtree)

    src_run = project / "runs" / fg.RUN_ID
    src_freeze = project / "freezes" / f"{fg.FREEZE_ID}.json"
    run_before = _tree_hashes(src_run)
    freeze_before = src_freeze.read_bytes()

    out_dir = project / "freeze_checks_out"
    config_path = str(project / "configs" / "demo.toml")
    report = freeze_checks.run_checks(fg.RUN_ID, fg.FREEZE_ID, config_path, out_dir)

    # No recursive delete was invoked and the 10/10 result is unchanged.
    assert rmtree_calls == []
    assert report["n_cases"] == 10
    assert report["n_passed"] == 10
    assert report["all_passed"] is True
    assert [row["case"] for row in report["cases"]] == EXPECTED_CASES
    for row in report["cases"]:
        assert row["passed"] is True, row
        if row["expected"] == "pass":
            assert row["observed"] == "PASS", row
        else:
            assert row["observed"] == row["expected"], row
        for key in ("case", "expected", "observed", "passed", "detail", "case_dir", "runs_root", "freezes_root"):
            assert key in row, key

    # Original report fields are preserved; work_root/case_dirs are added.
    for key in ("generated_utc", "dev_run", "freeze_id", "n_cases", "n_passed", "all_passed", "cases", "notes"):
        assert key in report, key
    assert "work_root" in report and "case_dirs" in report
    disk_report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert disk_report["work_root"] == report["work_root"]
    assert disk_report["case_dirs"] == report["case_dirs"]
    assert (out_dir / "checks.csv").is_file()

    work_root = Path(report["work_root"])
    assert work_root.is_dir()
    assert work_root.parent == out_dir / "work"
    assert set(report["case_dirs"]) == set(EXPECTED_CASES)
    for label, case_dir_text in report["case_dirs"].items():
        case_dir = Path(case_dir_text)
        assert case_dir == work_root / label
        assert case_dir.is_dir(), label
        assert (case_dir / "freezes").is_dir()
        assert (case_dir / "freezes" / f"{fg.FREEZE_ID}.json").is_file()
        row = next(r for r in report["cases"] if r["case"] == label)
        assert row["case_dir"] == case_dir_text
        assert Path(row["freezes_root"]) == case_dir / "freezes"
        assert Path(row["runs_root"]) == case_dir / "runs"

    # missing_dev_run references a runs_root that was never created/deleted.
    missing_row = next(r for r in report["cases"] if r["case"] == "missing_dev_run")
    missing_runs_root = Path(missing_row["runs_root"])
    assert missing_runs_root == work_root / "missing_dev_run" / "runs"
    assert not missing_runs_root.exists()
    assert not (missing_runs_root / fg.RUN_ID).exists()
    assert missing_row["observed"] == "FREEZE_RUN_NOT_FOUND"

    # Other cases still copy the real fixture run into their retained case dir.
    for label in ("valid", "tampered_dev_artifact", "run_id_mismatch"):
        copied = Path(report["case_dirs"][label]) / "runs" / fg.RUN_ID
        assert copied.is_dir()
        assert (copied / "manifest.json").is_file()

    # The source dev run and freeze record were not modified.
    assert _tree_hashes(src_run) == run_before
    assert src_freeze.read_bytes() == freeze_before


def test_second_run_creates_new_work_root_and_keeps_old_dirs(project, monkeypatch):
    def forbidden_rmtree(*args, **kwargs):
        raise AssertionError("shutil.rmtree must never be called by freeze_checks")

    monkeypatch.setattr(shutil, "rmtree", forbidden_rmtree)
    out_dir = project / "freeze_checks_out"
    config_path = str(project / "configs" / "demo.toml")

    first = freeze_checks.run_checks(fg.RUN_ID, fg.FREEZE_ID, config_path, out_dir)
    first_work = Path(first["work_root"])
    first_hashes = _tree_hashes(first_work)
    first_case_dirs = dict(first["case_dirs"])

    second = freeze_checks.run_checks(fg.RUN_ID, fg.FREEZE_ID, config_path, out_dir)
    second_work = Path(second["work_root"])

    assert first["all_passed"] is True and second["all_passed"] is True
    assert second_work != first_work
    assert first_work.is_dir() and second_work.is_dir()
    assert sorted(p.name for p in (out_dir / "work").iterdir()) == sorted([first_work.name, second_work.name])

    # Old work root and all of its case directories are retained unchanged.
    assert _tree_hashes(first_work) == first_hashes
    for label, text in first_case_dirs.items():
        assert Path(text).is_dir(), label
        assert Path(text).parent == first_work
    # The second run has its own separate case directories.
    for label, text in second["case_dirs"].items():
        assert Path(text).is_dir(), label
        assert Path(text) != Path(first_case_dirs[label])
        assert Path(text).parent == second_work


def test_cli_exit_code_semantics(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(freeze_checks, "PROJECT_ROOT", tmp_path)
    calls: list[dict] = []
    state = {"all_passed": True, "n_passed": 10}

    def fake_run_checks(dev_run, freeze_id, config_path, out_dir):
        calls.append(
            {"dev_run": dev_run, "freeze_id": freeze_id, "config_path": config_path, "out_dir": out_dir}
        )
        rows = [
            {
                "case": "valid",
                "expected": "pass",
                "observed": "PASS",
                "passed": state["all_passed"],
                "detail": "checks=19",
            }
        ]
        return {
            "cases": rows,
            "n_passed": state["n_passed"],
            "n_cases": 10,
            "all_passed": state["all_passed"],
        }

    monkeypatch.setattr(freeze_checks, "run_checks", fake_run_checks)

    rc = freeze_checks.main(["--dev-run", "dev-01", "--freeze-id", "lock-01", "--out", "rel_out"])
    assert rc == 0
    assert calls[-1]["out_dir"] == tmp_path / "rel_out"
    assert "passed 10/10" in capsys.readouterr().out

    state.update(all_passed=False, n_passed=9)
    rc = freeze_checks.main(
        ["--dev-run", "dev-01", "--freeze-id", "lock-01", "--out", str(tmp_path / "abs_out")]
    )
    assert rc == 4
    assert calls[-1]["out_dir"] == tmp_path / "abs_out"
    assert "passed 9/10" in capsys.readouterr().out
