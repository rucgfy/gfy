"""Verify lane gold gaps and opposing leads directly from games.csv without a network connection."""
from collections import Counter
import csv
from math import isclose
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parent / 'results'
LANES = ('对抗路', '打野', '中路', '发育路', '游走')
JUNGLE = '打野'


def table(name):
    with (ROOT / (name + '.csv')).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def verify():
    if not __debug__:
        raise RuntimeError('校验需要启用断言，请去掉 -O 或 -OO 参数。')
    games = table('games')
    for row in games:
        for field in (*LANES, '团队差', '胜方金币', '负方金币'):
            row[field] = int(row[field])
        assert sum(row[lane] for lane in LANES) == row['团队差'] == row['胜方金币'] - row['负方金币'], row['小局ID']
    assert len(games) == len({r['小局ID'] for r in games})
    events = table('coverage')
    dates = [r['赛事'] for r in events]
    assert len(dates) == 5 and Counter(r['赛事'] for r in games) == {r['赛事']: int(r['有效']) for r in events}
    selections = {name: [name] for name in dates}
    selections.update({'前四项': dates[:4], '26年三项': dates[1:4], '全部': dates})
    weights = {(r['组别'], r['分路']): r for r in table('roles')}
    conflicts = {(r['组别'], r['与打野比较'], r['筛选']): r for r in table('split')}
    assert len(weights) == len(selections) * 5 and len(conflicts) == len(selections) * 12
    for group, chosen in selections.items():
        subset = [r for r in games if r['赛事'] in chosen]
        total = sum(r['团队差'] for r in subset)
        assert total > 0
        print(f"\n{group}　{len(subset):,} 局　团队金币差合计 {total:,}")
        for lane in LANES:
            gaps = [r[lane] for r in subset]
            ratio = 100 * sum(gaps) / total
            ref = weights[group, lane]
            assert len(gaps) == int(ref['小局数'])
            for col, value in [('经济差权重', ratio), ('局均对位差', mean(gaps)), ('中位差', median(gaps)),
                               ('胜方对位领先', sum(x > 0 for x in gaps)), ('胜方对位落后', sum(x < 0 for x in gaps))]:
                assert isclose(value, float(ref[col]), abs_tol=1e-8), (group, lane, col)
            print(f"  {lane}　{sum(gaps):,} 金　{ratio:.2f}%")
        for lane in LANES:
            if lane == JUNGLE:
                continue
            opposed = [r for r in subset if (r[JUNGLE] < 0 < r[lane] or r[lane] < 0 < r[JUNGLE])]
            # 5% of the mean of two teams is (A+B)/40. Use exact integer comparisons.
            close = [r for r in opposed if abs(r['团队差']) * 40 <= r['胜方金币'] + r['负方金币']]
            similar = [r for r in opposed if abs(r[lane]) >= 500 and abs(r[JUNGLE]) >= 500
                       and abs(r[lane]) <= 2 * abs(r[JUNGLE]) and abs(r[JUNGLE]) <= 2 * abs(r[lane])]
            for condition, rows in [('对位领先分属两队', opposed), ('总经济差不超过两队均值5%', close),
                                    ('两路差距均超或等于500且大者不超过小者两倍', similar)]:
                wins = sum(r[JUNGLE] > 0 for r in rows)
                ref = conflicts[group, lane, condition]
                assert (wins, len(rows)) == (int(ref['打野经济领先方获胜']), int(ref['小局数'])), (group, lane, condition)
                if rows:
                    assert isclose(100 * wins / len(rows), float(ref['比例']), abs_tol=1e-8)
                else:
                    assert ref['比例'] == ''
            if group in ('全部', dates[-1]):
                print(f"  打野与{lane}领先分属两队时，打野领先方获胜 {sum(r[JUNGLE] > 0 for r in opposed)}/{len(opposed)}")
    print('\n核对通过。8 个样本组的 40 行分路经济统计和 96 行交叉统计均与逐局记录一致。')


if __name__ == '__main__':
    verify()
