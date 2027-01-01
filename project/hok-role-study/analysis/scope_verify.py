"""离线核验。默认只读 analysis/results。可选 --extract CACHE 从本地旧缓存重建两张输入表。"""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean

DATA = Path(__file__).resolve().parent / "results"
LANES = ("对抗路", "打野", "中路", "发育路", "游走")
DAYS = ("2026-12-29", "2026-12-30", "2026-12-31")
METHODS = ("单标签", "首标签", "均分", "单标签等权")
FIELDS = {
    "分均经济": "avgEconomyPerMinute",
    "参团率": "avgJoinGamePercent",
    "输出比": "avgTotalHurtHeroCntPercent",
    "承伤比": "avgTotalBeHurtedCntPercent",
    "对建筑伤害": "avgDamageToBuildings",
    "分均伤害": "avgDamagePerMinute",
}


def table(stem):
    with (DATA / (stem + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def extract(cache, games):
    # 仅读取白名单字段。每个队局一行，参与击杀数为该位置击杀与助攻之和。
    teams, heroes = [], []
    for g in games:
        bid = g["小局ID"]
        d = json.loads((cache / "sources" / (bid + ".json")).read_bytes())["data"]
        assert d["battle_id"] == bid and d["win_camp"] in (1, 2)
        for camp in (1, 2):
            team = d[f"camp{camp}"]
            ppl = {p["position_desc"]: p for p in d["battle_player_list"] if p["camp"] == camp}
            assert set(ppl) == set(LANES)
            side = "胜方" if d["win_camp"] == camp else "负方"
            rec = {"小局ID": bid, "方": side, "总击杀": team["kill_num"]}
            spells = {k: ppl[k]["SummonerAbilityInfo"]["summoner_ability_name"] for k in LANES}
            assert all(spells.values())
            rec["惩击位"] = "/".join(k for k in LANES if spells[k] == "惩击")
            rec["MVP位"] = "/".join(k for k in LANES if ppl[k]["is_mvp"])
            for k in LANES:
                p = ppl[k]
                rec[k + "金币"] = p["gold"]
                rec[k + "输出"] = p["hurt_to_hero_total"]
                rec[k + "承伤"] = p["be_hurt_by_hero_total"]
                rec[k + "参与击杀"] = p["kill_num"] + p["assist_num"]
            teams.append(rec)
    for day in DAYS:
        data = json.loads((cache / "ranksearch" / (day + "peak.json")).read_bytes())
        for p in data:
            rec = {"日期": day, "英雄ID": p["heroId"], "标签": p["roles"], "登场率": p["pickRate"]}
            rec.update({k: p[v] for k, v in FIELDS.items()})
            heroes.append(rec)
    files = [(DATA / "role_inputs.csv", teams), (DATA / "peak_inputs.csv", heroes)]
    if any(path.exists() for path, _ in files):
        raise FileExistsError("请在不含两张输入表的副本中提取，以保留离线快照。")
    for path, rows in files:
        with path.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)


def check(row, key, actual):
    if not math.isclose(float(row[key]), actual, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError(f"{key} 不一致，重算 {actual}，表中 {row[key]}，记录 {row}")


def verify_kpl(games):
    matches = {g["小局ID"]: g for g in games}
    raw = table("role_inputs")
    by_side = {(r["小局ID"], r["方"]): r for r in raw}
    assert len(raw) == len(by_side) == 2 * len(matches) == 2 * len(games)
    for r in raw:
        game = matches[r["小局ID"]]
        r["赛事"] = game["赛事"]
        for key in ("总击杀", *(k + field for k in LANES for field in ("金币", "输出", "承伤", "参与击杀"))):
            r[key] = int(r[key])
            assert r[key] >= 0
        for field in ("金币", "输出", "承伤"):
            values = [r[k + field] for k in LANES]
            r["总" + field], r["最高" + field] = sum(values), max(values)
            assert r["总" + field] > 0
        check(game, r["方"] + "金币", r["总金币"])
        assert all(r[k + "参与击杀"] <= r["总击杀"] for k in LANES)
    for bid, g in matches.items():
        w, l = by_side[bid, "胜方"], by_side[bid, "负方"]
        for k in LANES:
            check(g, k, w[k + "金币"] - l[k + "金币"])

    event = [r["赛事"] for r in table("coverage")]
    groups = {name: [name] for name in event}
    groups.update({"全部": event, "前四项": event[:4], "26年三项": event[1:4]})
    stats = {(r["组别"], r["分路"]): r for r in table("roles")}
    objectives = {r["组别"]: r for r in table("objectives") if r["情况"] == "全部"}
    for name, selection in groups.items():
        teams = [r for r in raw if r["赛事"] in selection]
        live = [r for r in teams if r["总击杀"]]
        check(objectives[name], "仅打野带惩击", sum(r["惩击位"] == "打野" for r in teams))
        for k in LANES:
            ref = stats[name, k]
            check(ref, "队局", len(teams))
            for fld, key in (("金币", "平均经济占比"), ("输出", "输出比"), ("承伤", "承伤比")):
                check(ref, key, 100 * mean(r[k + fld] / r["总" + fld] for r in teams))
            check(ref, "参团有效队局", len(live))
            check(ref, "参团率", 100 * mean(r[k + "参与击杀"] / r["总击杀"] for r in live))
            check(ref, "持有惩击次数", sum(k in r["惩击位"].split("/") for r in teams))
            check(ref, "胜方MVP", sum(r["方"] == "胜方" and k in r["MVP位"].split("/") for r in teams))
            check(ref, "队内经济第一", sum(r[k + "金币"] == r["最高金币"] for r in teams))
            first = [r for r in teams if r[k + "输出"] == r["最高输出"]]
            check(ref, "队内英雄输出第一", len(first))
            check(ref, "输出第一但经济非第一", sum(r[k + "金币"] < r["最高金币"] for r in first))
            high = [r for r in live if 3 * r[k + "参与击杀"] >= 2 * r["总击杀"]]
            check(ref, "参团至少三分之二", len(high))
            check(ref, "高参团且承伤第一", sum(r[k + "承伤"] == r["最高承伤"] for r in high))
            low = [r for r in live if r["方"] == "胜方" and 2 * r[k + "参与击杀"] < r["总击杀"]]
            check(ref, "胜方参团不足半数", len(low))
            check(ref, "其中对位领先", sum(int(matches[r["小局ID"]][k]) > 0 for r in low))
    print(f"KPL 通过，{len(raw)} 个队局，{len(groups)} 个统计范围，{len(stats)} 行五路指标。")


def weight(row, method, lane):
    tags = row["标签"].split("/")
    if lane not in tags:
        return 0
    if method.startswith("单标签"):
        if len(tags) != 1:
            return 0
        if method == "单标签等权":
            return 1
    if method == "首标签" and lane != tags[0]:
        return 0
    return float(row["登场率"]) / (len(tags) if method == "均分" else 1)


def verify_peak():
    heroes = table("peak_inputs")
    assert {r["日期"] for r in heroes} == set(DAYS)
    assert all(set(r["标签"].split("/")) <= set(LANES) for r in heroes)
    stats = {(r["日期"], r["分类"], r["组别"]): r for r in table("peak")}
    sensitivity = {(r["日期"], r["分类"]): r for r in table("sensitivity")}
    coverage = {r["日期"]: r for r in table("peak_coverage")}
    for day in DAYS:
        pool = [r for r in heroes if r["日期"] == day]
        assert len(pool) == len({r["英雄ID"] for r in pool})
        solo = [r for r in pool if "/" not in r["标签"]]
        check(coverage[day], "英雄ID", len(pool))
        check(coverage[day], "单标签ID", len(solo))
        check(coverage[day], "多标签ID", len(pool) - len(solo))
        fraction = sum(float(r["登场率"]) for r in solo) / sum(float(r["登场率"]) for r in pool)
        check(coverage[day], "单标签占登场率总和", 100 * fraction)
        for method in METHODS:
            gold = {}
            for lane in LANES:
                ref = stats[day, method, lane]
                weighted = [(r, weight(r, method, lane)) for r in pool]
                # 计数包含零登场率的合格英雄，故单独判断是否纳入该分组。
                check(ref, "英雄ID个数", sum(weight({**r, "登场率": 1}, method, lane) > 0 for r in pool))
                for field in FIELDS:
                    score = sum(float(r[field]) * w for r, w in weighted) / sum(w for _, w in weighted)
                    if field in ("参团率", "输出比", "承伤比"):
                        score *= 100
                    if field == "分均经济":
                        gold[lane] = score
                    check(ref, field, score)
            a, b = gold["打野"], gold["发育路"]
            ref = sensitivity[day, method]
            check(ref, "打野", a)
            check(ref, "发育路", b)
            check(ref, "打野多出", a - b)
            check(ref, "相对发育路高百分之", (a / b - 1) * 100)
    print(f"巅峰榜通过，{len(heroes)} 条英雄记录，{len(stats)} 个分组，{len(sensitivity)} 项口径对照。")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请移除 Python 优化参数，使断言生效。")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="缓存目录，下含 sources 和 ranksearch")
    args = parser.parse_args()
    records = table("games")
    if args.extract:
        extract(args.extract, records)
    verify_kpl(records)
    verify_peak()
