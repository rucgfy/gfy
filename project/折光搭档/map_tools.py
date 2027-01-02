"""折光搭档 · Python 造图实验
把本文件和原版《index.html》放在同一目录。使用 Python 3.9 或更新版本运行。
改 GRID 的五行或光源行，重新运行即可另存一个替换首关的版本。无须安装第三方包。
练习目标：让三路都有可行的进攻方式，同时至少有一种路线值得放弃防守。
"""
from datetime import datetime
import json
from pathlib import Path

# 每行正好七个格子。点号是空位，* 是晶体，# 是墙。右侧第 1、3、5 行是 A、B、C。
GRID = (
    "...*...",
    ".#...#.",
    ".*.....",
    ".#...#.",
    "....*..",
)
SOURCE_ROW = 3  # 1 到 5，从上往下数
ROOT = Path(__file__).resolve().parent


def level(grid, row):
    if len(grid) != 5 or any(len(line) != 7 for line in grid):
        raise ValueError("地图需要 5 行，每行 7 个半角字符。")
    flat = "".join(grid)
    if set(flat) - set("#*."):
        raise ValueError("每格只允许 .、*、# 三种半角字符。")
    if type(row) is not int or not 1 <= row <= 5:
        raise ValueError("光源行必须是 1 到 5 的整数。")
    return dict(name="我的试验场", row=row-1,
                stars=[i for i, v in enumerate(flat) if v == "*"],
                walls=[i for i, v in enumerate(flat) if v == "#"])


def single_beams(layout):
    """枚举单束光的所有有效走法。直行也要记录，防止光束再次经过时放错镜子。
    这一关卡检查只算反射镜，分光镜的复杂组合留给网页或你自己的扩展。
    """
    plans = []
    cells = {}
    directions = ((1, 0), (0, 1), (-1, 0), (0, -1))  # 右、下、左、上

    def trace(x, y, direction, used, crystals, seen):
        if x == 7 and y in (0, 2, 4):
            plans.append(("ABC"[y//2], 3+len(crystals), used))
            return
        if not (0 <= x < 7 and 0 <= y < 5):
            return
        i = y * 7 + x
        state = (i, direction)
        if i in layout["walls"] or state in seen:
            return
        fixed = i in cells
        if i in layout["stars"]:
            crystals = crystals | {i}
            choices = (".",)
        elif fixed:
            choices = (cells[i],)
        else:
            choices = (".", "/", "\\") if used < 4 else (".",)
        for mirror in choices:
            cells[i] = mirror
            # 入射方向为右、下、左、上时，查出镜面对应的出射方向。
            after = {".": (0, 1, 2, 3), "/": (3, 2, 1, 0), "\\": (1, 0, 3, 2)}[mirror][direction]
            dx, dy = directions[after]
            extra = int(mirror != "." and not fixed)
            trace(x+dx, y+dy, after, used+extra, crystals, seen | {state})
        if not fixed:
            del cells[i]

    trace(0, layout["row"], 0, 0, set(), set())
    return plans


def inspect(layout):
    plans = single_beams(layout)
    if not plans:
        raise ValueError("单束光无法抵达任何得分口。试着移走最靠近光源的墙或晶体。")
    print("单束最高分，未考虑对方封锁。左列保留防守，右列允许用满四格电。")
    for port in "ABC":
        values = [max((score for p, score, cost in plans if p == port and cost <= cap),
                      default=0) for cap in (3, 4)]
        print(f"{port}  {values[0] or '不通'}  {values[1] or '不通'}")
    if len({p for p, _, _ in plans}) < 2:
        print("只有一个出口可达，对方只要一直封它即可。可以再开一条路。")
    if not any(cost <= 3 and cost > 0 for _, _, cost in plans):
        print("这张图没有能用一至三面反射镜搭出的单路，示例可能有限。")
    return plans


def write_game(layout, folder=ROOT):
    template = (ROOT / "index.html").read_text(encoding="utf-8")
    token = "const labMap=null;"
    if template.count(token) != 1:
        raise ValueError("请用原版的index.html 作为模板。")
    page = template.replace(token, "const labMap=" + json.dumps(layout) + ";")
    stamp = datetime.now().strftime("%m%d-%H%M%S-%f")
    dest = Path(folder) / f"自制首关-{stamp}.html"
    with dest.open("x", encoding="utf-8") as f:
        f.write(page)
    return dest


def main():
    layout = level(GRID, SOURCE_ROW)
    inspect(layout)
    print("打开新文件即可试玩，原版仍保留。")
    print(write_game(layout))


if __name__ == "__main__":
    main()
