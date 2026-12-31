"""Check the published synthetic summary numbers using only the standard library."""
import csv
from math import isclose
from pathlib import Path
from statistics import fmean

REPORTS = Path(__file__).resolve().parent / "reports"


def rows(path):
    with (REPORTS / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def paired(records, sample, group, value, left, right, count):
    def series(key):
        selected = [r for r in records if r["sample"] == sample and r[group] == key]
        values = {r["signal_date"]: float(r[value]) for r in selected}
        if len(selected) != count or len(values) != count:
            raise ValueError(f"Unexpected or duplicate observations for {sample}/{key}")
        return values

    d, c = series(left), series(right)
    if d.keys() != c.keys():
        raise ValueError("Mismatched signal dates")
    return fmean(d[t] - c[t] for t in d)


def check():
    ic = rows("tables/monthly_ic.csv")
    ledger = rows("tables/monthly_returns.csv")
    summary = rows("tables/comparisons.csv")
    for period, count in [("dev", 58), ("holdout", 12)]:
        rank = paired(ic, period, "model_id", "rank_ic", "lightgbm", "ridge", count)
        net = paired(ledger, period, "strategy_id", "net_return", "D_lightgbm", "C_ridge", count)
        for layer, value in [("ranking", rank), ("economic", net)]:
            expected, = [r for r in summary if r["sample"] == period and
                         r["layer"] == layer and r["comparison"] == "lightgbm_minus_ridge"]
            if not isclose(value, float(expected["mean_diff"]), abs_tol=1e-10):
                raise ValueError(f"Summary mismatch for {period}/{layer}")
        print(f"{period}: Rank IC delta {rank:+.4f}, net return delta {net * 100:+.3f} pp/month")

    folder = "synthetic_v2_1/tables/"
    grid = rows(folder + "p2_turnover_lambda_summary.csv")
    by_lambda = {float(r["lambda"]): r for r in grid}
    if len(grid) != 6 or set(by_lambda) != {0, .25, .5, 1, 2, 4}:
        raise ValueError("Unexpected penalty grid")
    start, end = by_lambda[0], by_lambda[4]
    before, after = [float(r["actual_turnover_excl_initial"]) for r in (start, end)]
    saving = 1 - float(end["total_fees"]) / float(start["total_fees"])
    print(f"One-way turnover {before:.2%} -> {after:.2%}, simulated fee reduction {saving:.2%}")
    tests = rows(folder + "p2_turnover_future_invariance.csv")
    if len(tests) != 19 or any(t["passed"].lower() != "true" for t in tests):
        raise ValueError("Unexpected future-invariance results")
    print("Archived future-invariance checks: 19/19. Synthetic data only.")


if __name__ == "__main__":
    check()
