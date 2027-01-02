"""Compare joint objective leads with and without common gold-margin weights.

Run python margin_check.py on the bundled games.csv with Python 3.10+.
No live data, third-party packages or user records are needed.
"""
import csv
from collections import defaultdict
from pathlib import Path
from random import Random

RESULTS = Path(__file__).resolve().parent / 'results'
REPEATS = 5000
SEED = 20270101


def series_tables(games, width):
    """Within event, each series contributes four rows of [A hits, A n, B hits, B n]."""
    blocks = defaultdict(lambda: defaultdict(lambda: [0] * 16))
    for game in games:
        margin = int(game['团队差'])
        gold = int(game['胜方金币']) + int(game['负方金币'])
        # Signed difference / mean. Negative margins also belong to the first bin.
        group = min(3, max(0, (200 * margin) // (gold * width)))
        diff = int(game['打野'])
        if diff == 0:
            raise ValueError('本快照没有打野平局，扩样时请单列平局')
        i = 4 * group + (2 if diff < 0 else 0)
        series = blocks[game['赛事']][game['系列赛']]
        series[i] += int(int(game['暗影暴君数量差']) > 0 and int(game['暗影主宰数量差']) > 0)
        series[i + 1] += 1
    return [list(event.values()) for event in blocks.values()]


def combine(blocks):
    total = list(map(sum, zip(*blocks)))
    return [total[i:i + 4] for i in range(0, 16, 4)]


def compare(bins):
    """Return raw and standardized proportions (%) for winning teams only."""
    if any(not a or not b for _, a, _, b in bins):
        raise ValueError('某档内有空组，不可直接加权')
    n = sum(a + b for _, a, _, b in bins)
    rates = []
    for group in (0, 2):
        raw = sum(row[group] for row in bins) / sum(row[group + 1] for row in bins)
        common = sum((row[1] + row[3]) * row[group] / row[group + 1] for row in bins) / n
        rates.append((100 * raw, 100 * common))
    return rates


def resample(pools):
    """Draw full series within each event and recompute pooled weights on each draw."""
    rng = Random(SEED)
    estimates = []
    for _ in range(REPEATS):
        bins = combine(row for p in pools for row in rng.choices(p, k=len(p)))
        if any(min(a, b) == 0 for _, a, _, b in bins):
            continue
        a, b = compare(bins)
        estimates.append(a[1] - b[1])
    estimates.sort()
    n = len(estimates)
    if not n:
        raise ValueError('没有可用的重抽样本')
    return n, estimates[int(n * .025)], estimates[int(n * .975)]


def run():
    with (RESULTS / 'games.csv').open(encoding='utf-8-sig', newline='') as f:
        games = list(csv.DictReader(f))
    if len(games) != len({g['小局ID'] for g in games}):
        raise ValueError('重复小局')
    print('有效局数', len(games), '胜方总经济落后', sum(int(g['团队差']) < 0 for g in games))
    strata, summary = [], []
    for width in (5, 4, 6):
        pools = series_tables(games, width)
        bins = combine(row for pool in pools for row in pool)
        for i, (x, a, y, b) in enumerate(bins):
            label = (f'低于 {width}%' if i == 0 else f'至少 {3*width}%' if i == 3
                     else f'{i*width}% 至不足 {(i+1)*width}%')
            strata.append(dict(档宽=width, 团队净差率=label, 领先命中=x, 领先局数=a, 落后命中=y,
                               落后局数=b, 共同权重=(a+b)/len(games)))
        (raw_a, std_a), (raw_b, std_b) = compare(bins)
        valid, low, high = resample(pools)
        summary.append(dict(档宽=width, 原始领先=raw_a, 原始落后=raw_b, 原始差=raw_a-raw_b,
                            同权领先=std_a, 同权落后=std_b, 同权差=std_a-std_b,
                            有效重抽=valid, 区间下限=low, 区间上限=high))
        print(width, bins, summary[-1])
    for name, rows in [('margin_bins', strata), ('margin_summary', summary)]:
        with (RESULTS / (name+'.csv')).open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == '__main__':
    run()
