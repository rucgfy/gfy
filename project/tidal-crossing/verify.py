"""《借桥》规则复核。Python 3.9+ 标准库。运行 python verify.py
可选 --cross 参数调用本机 Node.js，逐一与同目录 HTML 的实际判定结果比较。
枚举的是对称硬规则和可达性，不是对真实用户偏好的模拟。
"""
import csv
from itertools import product
from pathlib import Path
import sys

PORTS = "ABCDEFGH"
DEMAND = (0, 0, 2, 0, 4, 0, 2, 0)
ORDERS = list(product(range(6), range(8)))  # 0..3 造桥，4 抢运，5 留守
DIRECT, BORROW, COAST = (0, 4), (4, 4), (5, 2)
ROOT = Path(__file__).resolve().parent


def can(s, t, w, other=5):
    """两步内至多过一次对角桥。枚举先环行、先走桥以及全程走岸路三种情形。"""
    distance = min((s - t) % 8, (t - s) % 8)
    if distance <= 2:
        return True
    return s % 4 in (w, other) or t % 4 in (w, other)


def results(x, y, a, b, public=True, prices=DEMAND):
    m, u = a
    n, v = b
    ok = can(x, u, m, n if public else 5)
    valid = can(y, v, n, m if public else 5)
    left, right = (prices[u] if ok else 0), (prices[v] if valid else 0)
    if ok and valid and u == v:
        left = prices[u] if m == 4 and n != 4 else 0
        right = prices[v] if n == 4 and m != 4 else 0
    return (u if ok else x, v if valid else y, left, right,
            int(ok), int(valid), int(ok and not can(x, u, m)), int(valid and not can(y, v, n)))


def matrix(public=True):
    plans = (DIRECT, BORROW, COAST)
    def diff(a, b):
        res = results(0, 0, a, b, public)
        return res[2]-res[3]
    return [[diff(a, b) for b in plans] for a in plans]


def check(cross=False):
    assert matrix() == [[0, -4, 2], [4, 0, -2], [-2, 2, 0]]
    assert matrix(False)[1][0] == -4
    # 抢运同优先级、同岛撞单、留在原地、无路失败、从桥后走一步。
    assert results(0, 0, (4, 2), (4, 2))[2:4] == (0, 0)
    assert results(0, 0, DIRECT, DIRECT)[2:4] == (0, 0)
    assert results(2, 6, (5, 2), (5, 2))[:6] == (2, 6, 2, 0, 1, 0)
    assert results(2, 0, (5, 6), COAST)[0:4] == (2, 2, 0, 2)
    assert results(0, 0, (4, 5), DIRECT)[4:7] == (1, 1, 1)
    # 验证不能在交叉点换桥。
    assert not can(0, 4, 1, 2)
    print("首轮青队分差矩阵，行列依次为架桥、借桥抢运、走岸路")
    print("公共桥", matrix())
    print("私有桥", matrix(False))
    # 只针对三项对手选择。忽略余旗和下一轮站位的机会成本。
    rival = [DIRECT, BORROW, COAST]
    weights = [1, 1, 2]
    def margins(order):
        pairs = [results(0, 0, order, other)[2:4] for other in rival]
        return [x-y for x, y in pairs]
    def gain(order):
        return sum(m*w for m, w in zip(margins(order), weights)) / sum(weights)
    assert [gain(move) for move in rival] == [0, 0, 0]
    fourth = (4, 2)
    assert margins(fourth) == [-2, 2, 2] and gain(fourth) == 1
    print("赤帆以 1/4、1/4、1/2 选三种策略时，青帆用旗走 C 的分差", margins(fourth))
    print("用旗走 C 的当轮期望分差", gain(fourth), "未计算后续回合的旗与站位价值。")
    all_rows = []
    records = []
    for public in (False, True):
        n = reach = free = steal = can_score = 0
        for x, y, a, b in product(range(8), range(8), ORDERS, ORDERS):
            r = results(x, y, a, b, public)
            mirror = results(y, x, b, a, public)
            assert r == (mirror[1], mirror[0], mirror[3], mirror[2],
                         mirror[5], mirror[4], mirror[7], mirror[6])
            assert r[2]+r[3] <= 6
            n += 1
            reach += r[4]
            free += r[6]
            if x == y == 0 and r[6] and r[2]:
                can_score += 1
                if a[0] == 4 and a[1] == b[1] and r[5]:
                    steal += 1
            if cross:
                all_rows.append(bytes(r))
        records.append([int(public), n, reach, free, can_score, steal])
        print("公共桥" if public else "私有桥", "局面指令组合", n, "青队到达", reach,
              "因借桥到达", free, "开局借桥得分组合", can_score, "其中同岛抢运取胜", steal)
    print("每种规则包含 8×8 种站位与 48×48 个指令对，假设双方都还持有旗。")
    print("位置和指令等权，分数固定为首轮货单。计数不代表真实玩家的选择率或胜率。")
    if cross:
        compare(b"".join(all_rows))
    return records


def compare(expected):
    """只在本人信任的离线原型上使用 --cross。需要本机 PATH 有 node。"""
    import subprocess
    body = (ROOT / "index.html").read_text(encoding="utf-8").split('<script id="engine">', 1)[1].split("</script>", 1)[0]
    code = body + """
const buf=Buffer.alloc(2*8*8*48*48*8); let j=0;
for(const share of [false,true])for(let x=0;x<8;x++)for(let y=0;y<8;y++)
for(const a of Coast.acts(2))for(const b of Coast.acts(2)){
 const r=Coast.resolve([x,y],[a,b],Coast.cargo[0],share);
 for(const v of [...r.end,...r.points,...r.reached,...r.borrow])buf[j++]=Number(v);
}
process.stdout.write(buf);
"""
    got = subprocess.run(["node", "-"], input=code.encode("utf-8"), check=True, stdout=subprocess.PIPE).stdout
    if got != expected:
        raise ValueError("网页与 Python 结果不一致")
    print("网页与 Python 逐条复核通过，共", len(got)//8, "组。每组比较站位、得分、抵达及借桥状态。")


if __name__ == "__main__":
    summary = check("--cross" in sys.argv[1:])
    if "--csv" in sys.argv[1:]:
        from datetime import datetime
        target = ROOT / ("规则复核-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".csv")
        with target.open("x", encoding="utf-8-sig", newline="") as out:
            w = csv.writer(out)
            w.writerow(["公共桥开关","组合数","青队可达","青队借桥可达","首轮借桥得分","首轮同岛抢运取胜"])
            w.writerows(summary)
        print(target)
