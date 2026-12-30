"""Render completed trials offline. --archive adds one read-only Studio entry."""
import argparse
import json
import time
import uuid
from datetime import datetime
from html import escape
from pathlib import Path

import run
from judge import CATEGORIES

TITLE = "四组对照实验 · 多因子回测"
ROLES = ["规划", "实现", "复审"]
MODELS = {"A": "Codex", "B": "DeepSeek Flash"}
REVIEWS = {True: "通过", False: "返工建议", None: "未复审"}


def collect(root):
    def load(name):
        return json.loads((root / name).read_text(encoding="utf8"))

    meta = load("manifest.json")
    stats = load("results.json")
    if (meta["hashes"] != run.freeze() or set(stats) != set(run.ARM)
            or sorted(meta["order"]) != sorted(stats)):
        raise ValueError("实验材料已变化或记录不完整")
    rows, logs = [], []
    expected = set(run.judge.cases())
    for arm in meta["order"]:
        data = stats[arm]
        subs = data["submissions"]
        steps = load(arm + "/responses.json")
        if data["status"] != "submitted" or not subs or data["calls"] != len(steps):
            raise ValueError(f"{arm} 组未完成，不能生成完整对比")
        for sub in subs:
            if set(sub["cases"]) != expected or sum(sub["cases"].values()) != sub["hidden"]:
                raise ValueError(f"{arm} 组评分数据不一致")
        last = subs[-1]
        scores = {label: sum(ok for key, ok in last["cases"].items() if key.startswith(cat + "_"))
                  for cat, label in CATEGORIES.items()}
        code = []
        for name in run.NAMES:
            path = root / arm / str(len(subs)) / (name + ".py")
            code.append(f"# {name}.py\n" + (path.read_text(encoding="utf8") if path.is_file() else "缺失"))
        phases = [0.0, 0.0, 0.0]
        for step in steps:
            i = step["role"]
            phases[i] += step["seconds"]
            label = f"{arm} 组 · {ROLES[i]} · {MODELS[step['provider']]}"
            logs.append([f"{step['seconds']:.2f} 秒", label + (" · 调用失败" if "error" in step else "")])
        rows.append(dict(arm=arm, name=run.LABEL[arm], public=last["public"],
                         first=subs[0]["hidden"], hidden=last["hidden"], scores=scores,
                         seconds=data["seconds"], phases=phases, rounds=len(subs), calls=len(steps),
                         review=" → ".join(REVIEWS[s["review"]] for s in subs),
                         codex=data["cx"], deepseek=data["ds"], cxCache=data["cx_cache"],
                         dsCache=data["ds_cache"], reference=data["ref"], code="\n".join(code),
                         failed=[key for key, ok in last["cases"].items() if not ok],
                         asked=any(s["asked"] for s in subs)))
    rows.sort(key=lambda r: r["arm"])
    return meta, rows, logs


def tables(rows):
    yield ["组别", "公开", "首次隐藏", "最终隐藏", "用时（秒）", "调用", "返工", "审查"], [
        [f"{r['arm']} · {r['name']}", f"{r['public']}/8", f"{r['first']}/40", f"{r['hidden']}/40",
         f"{r['seconds']:.2f}", r["calls"], r["rounds"] - 1, r["review"]] for r in rows]
    yield ["组别", "规划", "实现", "复审", "测试及其他", "总计"], [
        [r["arm"]] + [f"{x:.2f}" for x in [*r["phases"], r["seconds"] - sum(r["phases"]), r["seconds"]]]
        for r in rows]
    yield ["组别", "Codex 总量", "其中缓存", "扣除缓存后", "DS 总量", "其中缓存", "DS 参考价"], [
        [r["arm"], *[f"{v:,}" for v in [r["codex"], r["cxCache"], r["codex"]-r["cxCache"],
                                          r["deepseek"], r["dsCache"]]], f"¥ {r['reference']:.4f}"] for r in rows]
    yield ["隐藏类别"] + [r["arm"] for r in rows], [
        [label] + [f"{r['scores'][label]}/4" for r in rows] for label in CATEGORIES.values()]


def render(root, meta, rows, comment, notes):
    subtitle = f"{meta['start'][:10]}　执行顺序 {' → '.join(meta['order'])}　·　每组一次独立开发，最多返工一次"
    md = ["# " + TITLE, subtitle, comment]
    page = (run.ROOT / "board.html").read_text(encoding="utf8").replace("{{title}}", TITLE)
    page += f"<p>{escape(subtitle)}</p></header><aside>{escape(comment)}</aside>"
    titles = ["交付结果", "分阶段耗时（秒）", "模型用量（token）", "隐藏验收"]
    hints = ["A、B 各自规划、实现和复审。C 由 Codex 规划和复审，DeepSeek 实现。D 由 DeepSeek 规划和实现，公开测试失败或主动求助才请 Codex 诊断。",
             "包含进程启动、请求、公开测试与重试，不含统一判分。各阶段加总可能有舍入误差。",
             "两侧总量含缓存输入，不能直接换算订阅额度。DS 使用账号 Flash，参考价按 API 高峰费率估计。失败调用缺少回执时，用量为下界。",
             "共 75 个用例，分 10 类，每类 4 组，组内所有用例匹配才算通过。公开和隐藏均满分才达标。合成行情只检验软件行为。"]
    for title, hint, (head, body) in zip(titles, hints, tables(rows)):
        md.extend(["## " + title, "\n".join("| " + " | ".join(map(str, line)) + " |"
                  for line in (head, ["---"] * len(head), *body)), hint])
        page += f"<article><h2>{title}</h2><div class='scroll'><table><thead><tr>"
        page += "".join(f"<th>{escape(h)}</th>" for h in head) + "</tr></thead><tbody>"
        for line in body:
            page += "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in line) + "</tr>"
        page += f"</tbody></table></div><p>{hint}</p></article>"
    failed = [r["arm"] + " 组 · " + ", ".join(r["failed"]) for r in rows if r["failed"]]
    if failed:
        md.extend(failed)
        page += "<aside>" + escape("\n".join(failed)) + "</aside>"
    if notes:
        md.append(notes)
        page += "<article>"
        for block in notes.strip().split("\n\n"):
            tag = "h2" if block.startswith("## ") else "p"
            page += f"<{tag}>" + escape(block.removeprefix("## ")) + f"</{tag}>"
        page += "</article>"
    page += "<h2>展开查看规划、代码和审查意见</h2>"
    for r in rows:
        arm = r["arm"]
        page += f"<article><h2>{arm} · {r['name']}</h2>"
        for step in json.loads((root / arm / "responses.json").read_text(encoding="utf8")):
            label = f"{ROLES[step['role']]} · {MODELS[step['provider']]}　{step['seconds']:.2f} 秒"
            answer = step.get("answer", step.get("error", ""))
            page += f"<details><summary>{label}</summary><pre>{escape(answer)}</pre></details>"
        page += "</article>"
    (root / "实验看板.html").write_text(page + "</main></body></html>", encoding="utf8")
    (root / "结果报告.md").write_text("\n\n".join(md) + "\n", encoding="utf8")


def archive(root, meta, rows, logs, comment):
    import studio
    job_id = uuid.uuid5(uuid.NAMESPACE_URL, root.as_uri()).hex[:12]
    checks = "\n".join(f"{r['arm']} 组 · 公开 {r['public']}/8 · 隐藏 {r['hidden']}/40 · {r['seconds']:.2f} 秒"
                       for r in rows)
    record = dict(id=job_id, origin="对照实验", goal=TITLE + "\n" + (run.ROOT / "题目.md").read_text(encoding="utf8"),
                  root=str(root), paths=["实验看板.html", "结果报告.md", "results.json", "manifest.json"],
                  unit=True, route="四组实测", retries=1, budget=2, logs=logs, notes=[],
                  tokens=sum(r["deepseek"] for r in rows), codex=sum(r["codex"] for r in rows),
                  cost=sum(r["reference"] for r in rows), session="", round=1, files={}, diff="",
                  feedback=comment, checks=checks, plan=None, state="done",
                  created=datetime.fromisoformat(meta["start"]).strftime("%m-%d %H:%M"),
                  trial=dict(rows=rows, order=meta["order"], hiddenTotal=40))
    with studio.db() as db:
        db.execute("INSERT INTO jobs VALUES(?,?,?)", (job_id, time.time(), json.dumps(record, ensure_ascii=False)))
    print("Studio", job_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--archive", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    meta, rows, logs = collect(root)
    review = root / "实验复盘.md"
    comment, _, notes = review.read_text(encoding="utf8").strip().partition("\n\n") if review.exists() else (
        "以下为本轮实测结果。单次运行无法衡量稳定性。", "", "")
    render(root, meta, rows, comment, notes)
    if args.archive:
        archive(root, meta, rows, logs, comment)
