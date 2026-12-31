"""Safety regression tests for v2.1.1 reproduction evidence isolation.

Covers:
* ``scripts/new_evidence_dir.py`` refuses existing targets (directory, file, CLI
  nonzero exit) and leaves every old evidence file byte-identical; a fresh target
  is created without touching existing siblings.
* ``reports/synthetic_v2_1/reproduction_guide.md`` commands create brand-new
  snapshot/clean/evidence directories, derive ``$ev`` from ``new_evidence_dir.py``
  with an existence refusal before any write, route all logs/pip output/JUnit to
  that same new ``$ev``, contain no forced copy, and never write back to the old
  v2.1 evidence directory or the old tables JUnit.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "new_evidence_dir.py"
GUIDE = ROOT / "reports" / "synthetic_v2_1" / "reproduction_guide.md"


def _load_new_evidence_dir():
    spec = importlib.util.spec_from_file_location("new_evidence_dir_target", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


new_evidence_dir = _load_new_evidence_dir()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_state(root: Path) -> dict[str, tuple]:
    """Full tree state (dirs, file sizes, file hashes) to prove nothing changed."""

    state: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_dir():
            state[rel] = ("dir", 0, None)
        else:
            state[rel] = ("file", path.stat().st_size, _sha256(path))
    return state


@pytest.fixture
def old_evidence(tmp_path):
    """An old-style v2.1 clean-env evidence directory that must never change."""

    root = tmp_path / "old_v2_1" / "clean_env_evidence"
    (root / "command_logs").mkdir(parents=True)
    files = {
        "clean_env_junit.xml": '<testsuites><testsuite name="v2.1-old" tests="1"/></testsuites>\n',
        "command_logs/pip_freeze.txt": "pandas==2.3.3\nnumpy==2.5.5\n",
        "command_logs/pip_install.log": "Successfully installed old-package\n",
        "command_logs/pip_check.log": "No broken requirements found.\n",
        "command_logs/freeze_checks.log": "passed 10/10\n",
        "clean_env_runs.json": json.dumps({"freeze_id": "v2-1-rework-20261229", "phase": "runs"}) + "\n",
        "clean_env_tests.json": json.dumps({"totals": {"total": 766, "passed": 720, "skipped": 46}}) + "\n",
        "clean_env_manifest.json": json.dumps({"schema": "quantlab.clean_env_baseline.v2", "historical": True}) + "\n",
    }
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_new_evidence_dir_source_has_no_delete_or_overwrite_calls():
    source = SCRIPT.read_text(encoding="utf-8")
    for token in (
        "shutil.rmtree",
        "TemporaryDirectory",
        "rmtree",
        ".unlink(",
        ".rmdir(",
        "Remove-Item",
        "shutil.copy",
        "shutil.move",
        "os.remove",
        "os.unlink",
        "write_text",
    ):
        assert token not in source, token


def test_create_new_evidence_dir_refuses_existing_and_preserves_old_evidence(old_evidence):
    before = _tree_state(old_evidence)
    with pytest.raises(new_evidence_dir.EvidenceDirExistsError):
        new_evidence_dir.create_new_evidence_dir(old_evidence)
    assert _tree_state(old_evidence) == before

    # A target that is an existing regular file is refused too and is unchanged.
    junit = old_evidence / "clean_env_junit.xml"
    junit_bytes = junit.read_bytes()
    with pytest.raises(new_evidence_dir.EvidenceDirExistsError):
        new_evidence_dir.create_new_evidence_dir(junit)
    assert junit.read_bytes() == junit_bytes
    assert _tree_state(old_evidence) == before


def test_create_new_evidence_dir_creates_fresh_tree_and_keeps_siblings(tmp_path):
    parent = tmp_path / "evidence_parent"
    parent.mkdir()
    sibling = parent / "prior_run"
    (sibling / "command_logs").mkdir(parents=True)
    sentinel = sibling / "command_logs" / "pip_freeze.txt"
    sentinel.write_text("old==1.0\n", encoding="utf-8")
    sibling_before = _tree_state(sibling)

    target = parent / "fresh_run"
    created = new_evidence_dir.create_new_evidence_dir(
        target, subdirs=["command_logs", "tables", "command_logs"]
    )
    assert created == target and target.is_dir()
    assert sorted(p.name for p in target.iterdir()) == ["command_logs", "tables"]
    assert sorted(p.name for p in sibling.iterdir()) == ["command_logs"]
    assert sentinel.read_text(encoding="utf-8") == "old==1.0\n"

    before = _tree_state(target)
    with pytest.raises(new_evidence_dir.EvidenceDirExistsError):
        new_evidence_dir.create_new_evidence_dir(target)
    with pytest.raises(new_evidence_dir.EvidenceDirExistsError):
        new_evidence_dir.create_new_evidence_dir(target, subdirs=["another"])
    assert _tree_state(target) == before
    assert _tree_state(sibling) == sibling_before

    # Invalid subdirectories are rejected before anything is created.
    bad = tmp_path / "bad_target"
    with pytest.raises(ValueError):
        new_evidence_dir.create_new_evidence_dir(bad, subdirs=["../escape"])
    assert not bad.exists()


def _run_cli(*args: str):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def test_cli_refuses_existing_evidence_with_nonzero_and_keeps_hashes(old_evidence, tmp_path):
    before = _tree_state(old_evidence)
    proc = _run_cli("--path", str(old_evidence), "--subdir", "command_logs")
    assert proc.returncode != 0
    assert "already exists" in (proc.stdout + proc.stderr)
    assert _tree_state(old_evidence) == before

    # In-process CLI entry point returns nonzero as well.
    assert new_evidence_dir.main(["--path", str(old_evidence)]) != 0
    assert _tree_state(old_evidence) == before

    fresh = tmp_path / "fresh_cli_ev"
    ok = _run_cli("--path", str(fresh), "--subdir", "command_logs")
    assert ok.returncode == 0, ok.stderr
    assert Path(ok.stdout.strip()) == fresh
    assert (fresh / "command_logs").is_dir()

    fresh_before = _tree_state(fresh)
    again = _run_cli("--path", str(fresh), "--subdir", "command_logs")
    assert again.returncode != 0
    assert _tree_state(fresh) == fresh_before


def _guide_text() -> str:
    if not GUIDE.is_file():
        pytest.skip(
            "reproduction guide is main-repo documentation, not included in the clean-env source snapshot"
        )
    return GUIDE.read_text(encoding="utf-8")


def _powershell_blocks(text: str) -> list[str]:
    lines = text.splitlines()
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        match = re.match(r"^\s*```(\w*)\s*$", lines[i])
        if not match:
            i += 1
            continue
        info = match.group(1).lower()
        body: list[str] = []
        i += 1
        while i < len(lines) and not re.match(r"^\s*```\s*$", lines[i]):
            body.append(lines[i])
            i += 1
        if info == "powershell":
            blocks.append("\n".join(body))
        i += 1
    return blocks


def test_guide_uses_new_dirs_and_no_force_or_old_writeback():
    text = _guide_text()
    blocks = _powershell_blocks(text)
    assert blocks, "guide must contain PowerShell reproduction commands"
    joined = "\n".join(blocks)

    # Reproduction commands contain no forced copy/overwrite switch at all.
    assert "-Force" not in text
    assert "-Force" not in joined

    # Old fixed v2.1 evidence locations are never mentioned as targets or used.
    normalized = text.replace("\\", "/")
    assert "reports/synthetic_v2_1/clean_env_evidence" not in normalized
    assert "reports/synthetic_v2_1/tables/clean_env_v2_1_junit.xml" not in normalized
    assert "clean_env_v2_1_junit.xml" not in normalized
    assert "_clean_verify_quantlab_v2_1_20261229" not in joined
    assert "quantlab_src_v2_1_final_20261229" not in joined
    assert "clean_env_report_v2_1.md" not in joined

    # No recursive cleanup/delete commands in the reproduction commands.
    for token in ("Remove-Item", "rmtree", "TemporaryDirectory", "rmdir", "rm -rf"):
        assert token not in joined, token

    # The only Copy-Item copies the new snapshot to the new clean directory.
    copy_lines = [line.strip() for line in joined.splitlines() if "Copy-Item" in line]
    assert copy_lines == ["Copy-Item -LiteralPath $snap -Destination $clean -Recurse"]
    assert not re.search(r"Copy-Item[^\n]*junit", joined, flags=re.IGNORECASE)
    assert not re.search(r"tables[\\/]", joined)

    # Old v2.1 numbers are explicitly historical; v2.1.1 has not been run.
    assert "v2.1.1 clean env 尚未运行" in text
    assert "v2.1 历史" in text
    for line in text.splitlines():
        if "766 total / 720 passed" in line:
            assert "历史" in line, line


def test_guide_evidence_derived_from_new_evidence_dir_and_gated_before_writes():
    text = _guide_text()
    blocks = _powershell_blocks(text)
    joined = "\n".join(blocks)

    assert "new_evidence_dir.py" in joined
    ev_blocks = [block for block in blocks if "new_evidence_dir.py" in block]
    assert len(ev_blocks) >= 2, "manual and one-click chains must both create a new evidence dir"

    for block in ev_blocks:
        assert "$stamp" in block
        assert "$evCandidate = Join-Path $evParent $stamp" in block
        assert "rework_v2_1_1\\clean_env_evidence" in block
        # Existence refusal for evidence happens before any creation or write.
        assert "if (Test-Path -LiteralPath $evCandidate)" in block
        assert block.index("if (Test-Path -LiteralPath $evCandidate)") < block.index("new_evidence_dir.py")
        # $ev is derived from the candidate path; the new-creation command creates it.
        assert "$ev = $evCandidate" in block
        assert "--path $evCandidate" in block
        assert "$created = & $py" in block
        assert block.index("if (Test-Path -LiteralPath $evCandidate)") < block.index("new_evidence_dir.py")
        assert block.index("new_evidence_dir.py") < block.index("if (-not (Test-Path -LiteralPath $ev))")
        # Snapshot, clean and evidence are all brand-new (existence checks + $stamp).
        assert "if (Test-Path -LiteralPath $snap)" in block
        assert "if (Test-Path -LiteralPath $clean)" in block
        assert "_clean_verify_quantlab_v2_1_1_20261229_$stamp" in block
        assert "quantlab_src_v2_1_1_final_20261229_$stamp" in block

    # Every occurrence of clean_env_evidence in commands is the new v2.1.1 parent.
    for match in re.finditer("clean_env_evidence", joined):
        context = joined[max(0, match.start() - 80): match.end()]
        assert "rework_v2_1_1" in context, context

    # All manual logs/pip output go through the helper into $ev\command_logs.
    assert "$logDir = Join-Path $ev 'command_logs'" in joined
    assert "Tee-Object -FilePath $log" in joined
    assert "Invoke-QLogged" in joined
    for name in ("pip_install", "pip_freeze", "pip_check", "pytest_manual", "freeze_checks"):
        assert f"Invoke-QLogged '{name}'" in joined, name
    assert "--junitxml=$ev\\clean_env_junit.xml" in joined

    # One-click chain uses the same new dirs and writes its report inside $ev.
    all_blocks = [block for block in blocks if "--clean-dir $clean" in block]
    assert len(all_blocks) == 1
    for block in all_blocks:
        assert "--snapshot-dir $snap" in block
        assert "--evidence-dir $ev" in block
        assert "--report-path (Join-Path $ev 'clean_env_report_v2_1_1.md')" in block
        assert "--baseline-junit none" in block
        assert "clean_env_evidence" not in block.replace("rework_v2_1_1\\clean_env_evidence", "")
