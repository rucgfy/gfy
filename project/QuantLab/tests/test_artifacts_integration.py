from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from quantlab.reporting.verify import verify_run

ROOT = Path(__file__).resolve().parents[1]


def _find_completed_demo() -> Path | None:
    """Use any completed demo run, not a hard-coded run id.

    A fresh clone has no runs at all; after running a demo (or clean-clone
    verification), the artifact tests discover it.  This keeps the tests
    independent of the original demo-01 run while still exercising real
    artifacts when one exists.
    """

    candidates: list[Path] = []
    runs = ROOT / "runs"
    if not runs.exists():
        return None
    for p in sorted(runs.iterdir()):
        m = p / "manifest.json"
        if not p.is_dir() or not m.exists():
            continue
        try:
            meta = json.loads(m.read_text(encoding="utf-8"))
        except Exception:
            continue
        if meta.get("stage") == "demo" and (p / "verification.json").exists():
            candidates.append(p)
    if not candidates:
        return None
    # Prefer the clean-environment run when present, then any other demo.
    for name in ["demo-clean-01", "clean-demo-01", "demo-01"]:
        for c in candidates:
            if c.name == name:
                return c
    return candidates[0]


DEMO = _find_completed_demo()


@pytest.mark.skipif(DEMO is None, reason="run a demo first; artifact tests exercise a completed run")
def test_verify_passes_and_detects_tampering(tmp_path):
    a = tmp_path / "copy-a"
    shutil.copytree(DEMO, a)
    res = verify_run("copy-a", runs_root=tmp_path)
    assert res["passed"], res["errors"]

    # Mutate one hashed metric and verify must fail explicitly.
    p = a / "metrics" / "summary.csv"
    df = pd.read_csv(p)
    df.loc[0, "mean_monthly_return"] = df.loc[0, "mean_monthly_return"] + 1.0
    df.to_csv(p, index=False)
    res2 = verify_run("copy-a", runs_root=tmp_path)
    assert not res2["passed"]
    assert any("hashes_match_manifest" in e for e in res2["errors"])


@pytest.mark.skipif(DEMO is None, reason="run a demo first; artifact tests exercise a completed run")
def test_verify_compare_same_inputs_is_reproducible(tmp_path):
    a = tmp_path / "copy-a"
    b = tmp_path / "copy-b"
    shutil.copytree(DEMO, a)
    shutil.copytree(DEMO, b)
    res = verify_run("copy-a", compare_run_id="copy-b", runs_root=tmp_path)
    assert res["passed"], res["errors"]
    assert res["compare"]["other_run"] == "copy-b"
    assert any(c["name"] == "compare.metrics/monthly_returns.csv" for c in res["checks"])
