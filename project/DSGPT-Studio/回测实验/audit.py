"""Recheck frozen submissions and run separate diagnostics. No model calls."""
import json
import sys
from pathlib import Path
from random import Random

import judge
import run


def extra():
    rng = Random(20261228)
    codes = ["A", "a", "AA", "01", "X.Y", "Z"]
    for i in range(300):
        bars = [{s: [10, rng.choice([7, 11, 10**22, 10**22+1]), "N"] for s in codes}
                for _ in range(2)]
        facts = [[rng.choice(codes), rng.randint(-3, 2), rng.randint(-2, 2),
                  rng.choice([None, -1, 0, 1, 2])] for _ in range(42)]
        yield judge.pick, [bars, facts, 1, rng.randint(1, 8)]
    for i in range(600):
        quotes = {s: [rng.choice([1, 5, 50, 16750, 16850, 10**18+13]), 100,
                      rng.choice("NNNNUDH")] for s in codes}
        pos = {s: 100*rng.randint(1, 80) for s in codes if rng.random() < .46}
        cash = rng.choice([0, 499, 500, 10500, 1675502, 1675503, 10**24])
        yield judge.rebalance, [cash, pos, quotes, rng.sample(codes, rng.randrange(7))]
    for i in range(100):
        bars, facts = judge.market(1000+i, 33)
        yield judge.run, [bars, facts, rng.randint(1, 10**7), rng.randint(1, 6), rng.randint(1, 8)]


# Serialization loses object identity, so check snapshot independence in the child.
TRACE = """
import sys,json
sys.path.insert(0,'.')
import engine, factors, broker, analytics
bars=[{'X':[100,100,'N']} for i in range(8)]
facts=[['X',0,1,1],['X',1,4,None]]
calls=[]
tracked={f.__code__:f.__name__ for f in
         (factors.pick,broker.rebalance,analytics.attribute,analytics.drawdown)}
def profile(frame, event, arg):
    if event=='call' and frame.f_code in tracked:
        calls.append(tracked[frame.f_code])
sys.setprofile(profile)
daily, _ = engine.run(bars,facts,11000,1,3)
sys.setprofile(None)
snapshots = [row[3] for row in daily]
print(json.dumps(dict(calls=calls, distinct=len({id(s) for s in snapshots}),
                      days=len(snapshots))))
"""


def invoke(folder, script, data=""):
    rc, out, err = run.sandbox(folder, script, data)
    if rc:
        raise RuntimeError(run.p.clean(err)[-300:])
    return json.loads(out)


def audit(root):
    stats = json.loads((root / "results.json").read_text(encoding="utf8"))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf8"))
    if run.freeze() != manifest["hashes"] or set(stats) != set(run.ARM):
        raise ValueError("实验材料变化或结果不完整")
    tests = [(func.__name__, args, func(*args)) for func, args in extra()]
    data = json.dumps([[name, args] for name, args, _ in tests])
    records = {}
    for arm, stat in sorted(stats.items()):
        responses = json.loads((root / arm / "responses.json").read_text(encoding="utf8"))
        answers = [s["answer"] for s in responses if s["role"] == 1 and "answer" in s]
        assert stat["status"] == "submitted" and len(answers) == len(stat["submissions"]) > 0
        for i, sub in enumerate(stat["submissions"], 1):
            folder = root / arm / str(i)
            files, _ = run.split(answers[i-1])
            files["test_public.py"] = (run.ROOT / "test_public.py").read_text(encoding="utf8")
            for name, src in files.items():
                assert (folder / name).read_text(encoding="utf8") == src
            assert run.public(folder)[0] == sub["public"]
            assert run.hidden(folder) == sub["cases"]
        actual = invoke(folder, judge.DRIVER, data)
        assert len(actual) == len(tests)
        missed = [i for i, (_, _, expect) in enumerate(tests) if actual[i] != expect]
        trace = invoke(folder, TRACE)
        rc, _, log = run.sandbox(folder, (run.ROOT / "gate.py").read_text(encoding="utf8"))
        if "Ran 2 tests" not in log:
            raise RuntimeError(run.p.clean(log)[-300:])
        records[arm] = dict(reproduced=len(answers), total=len(tests), failed=missed, trace=trace,
                            gate_passed=(rc == 0))
        print(arm, len(missed), "mismatches", trace, flush=True)
    run.dump(root / "audit.json", records)


if __name__ == "__main__":
    audit(Path(sys.argv[1]).resolve())
