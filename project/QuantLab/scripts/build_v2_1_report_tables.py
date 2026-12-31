#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Build and validate the QuantLab synthetic v2.1 report tables.

Reads the frozen v2 analysis CSV outputs (verified by the v2 acceptance), generates:
  * linear and nonlinear direction tables (positive / negative / two-sided %, 7x4 + 8x4 = 60 cells),
  * the 80% Wilson scope table for the five pre-specified primary endpoints,
  * the structural-prior control table (B, C2, C2-C, C2-A),
and then parses the same two direction tables out of reports/synthetic_v2_1/main_report.md
and compares every one of the 60 cells against the CSV.  It also asserts the four corrected
nonlinear C-A cells, all 80% lower bounds < 0.80, the structural-prior lower bounds, the v1
null Wilson values, the 900/200/170 input counts, and that the old v2 evidence is unchanged.

Outputs (all under reports/synthetic_v2_1/; the 验收1228 directory is read-only here):
  reports/synthetic_v2_1/tables/v2_formal_direction_tables.md
  reports/synthetic_v2_1/tables/report_table_checks.json
  reports/synthetic_v2_1/report_mismatches_v2_1.csv
  reports/synthetic_v2_1/old_report_mismatches_v2_1_recheck.csv

Exit code is 0 only when every check passes and the 60-cell comparison has 0 mismatches.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
V2_TABLES = ROOT / "reports" / "synthetic_v2" / "tables"
V2_1 = ROOT / "reports" / "synthetic_v2_1"
OUT_TABLES = V2_1 / "tables"
DEFAULT_REPORT = V2_1 / "main_report.md"
OLD_REPORT = ROOT / "reports" / "synthetic_v2" / "main_report.md"
OLD_PROTOCOL = ROOT / "docs" / "SYNTHETIC_V2_PROTOCOL.md"
# 验收1228 is a sibling of the F: project tree; the G: junction exposes only QuantLab, so try both.
OLD_MISMATCHES_CANDIDATES = [
    ROOT.parent / "验收1228" / "report_mismatches.csv",
    Path("F:/量化/验收1228/report_mismatches.csv"),
    Path("G:/量化/验收1228/report_mismatches.csv"),
]

DATE_STR = "2026-12-29"
FINAL_CODE_FINGERPRINT = "d7f6bd2f9bdd6a757cba716c72115bbaa1a7250da9baf0f69caaa4a0667369bc"

# Hashes recorded before any v2.1 work (reports/synthetic_v2_1/baseline_before/before_key_hashes.json).
OLD_KEY_HASHES = {
    "code_fingerprint": "6db2be67c5649155f7d9c8df11fdf0a8cbb152673b415e7e795713729d4defa5",
    "reports/synthetic_v2/main_report.md": "e407f63d8e26589e75b011966501b1f71e98188cb529caf0747888d3350ecbcb",
    "docs/SYNTHETIC_V2_PROTOCOL.md": "1673842350ff226f0ed0a9c7697c5cd139036fdc6935d84475c46fd5122aba92",
    "reports/synthetic_v2/tables/v2_formal_power_summary.csv": "52a2a80f7c0261b09b6a3e38a4cbac765dcc63b3452938714516c7848860db79",
}
OLD_MISMATCHES_SHA256 = "71481de6bdc22fee3550f287c3af11c77374b4b57477ac6601b12bba6a5ae1a3"

# Pre-specified endpoints in the two direction tables (order reproduced from the v2 report).
# role strings are labels only; the bold/primary flag is taken from CSV is_primary.
# D-C is the baseline comparison for the interaction experiment: it uses D and C
# directly and does not involve C2. C2-C (and the other C2-involving contrasts) are the
# C2 controls; do not label D-C as a C2 control (Codex v2.1 review item 4).
D_MINUS_C_ROLE = "交互项实验的基线对比"
D_MINUS_C_NOTE = "D−C 是交互项实验的基线对比（直接使用 D 与 C，不直接涉及 C2），C2−C 才是 C2 对照。"
LINEAR_ENDPOINTS = [
    ("ic_C", "主，预测层"),
    ("ret_C_minus_A", "主，经济层"),
    ("ret_D_minus_C", f"次要；{D_MINUS_C_ROLE}"),
    ("ret_D_minus_A", "次要"),
    ("ic_D_minus_C", f"次要；{D_MINUS_C_ROLE}"),
    ("ic_C2_minus_C", "C2 对照"),
    ("ret_C2_minus_C", "C2 对照"),
]
NONLINEAR_ENDPOINTS = [
    ("ic_D_minus_C", f"主，预测层；{D_MINUS_C_ROLE}"),
    ("ret_D_minus_C", f"主，经济层；{D_MINUS_C_ROLE}"),
    ("ret_D_minus_A", "主，经济层"),
    ("ret_C_minus_A", "次要"),
    ("ic_C2_minus_C", "C2 对照"),
    ("ret_C2_minus_C", "C2 对照"),
    ("ic_D_minus_C2", "C2 对照"),
    ("ret_D_minus_C2", "C2 对照"),
]
ENDPOINTS = {"linear": LINEAR_ENDPOINTS, "nonlinear": NONLINEAR_ENDPOINTS}
SCENARIO_CN = {"linear": "线性", "nonlinear": "非线性"}

# The five pre-specified primary endpoints for the 80% question.
PRIMARY_80 = [
    ("linear", "ic_C"),
    ("linear", "ret_C_minus_A"),
    ("nonlinear", "ic_D_minus_C"),
    ("nonlinear", "ret_D_minus_C"),
    ("nonlinear", "ret_D_minus_A"),
]

# Structural-prior controls: these are NOT the pre-specified primary endpoints above.
STRUCTURAL = [
    ("linear", "ic_B", "B=8因子等权（线性结构先验）"),
    ("nonlinear", "ic_C2_minus_C", "C2−C（结构先验预测层增益）"),
    ("nonlinear", "ret_C2_minus_C", "C2−C（结构先验经济层增益）"),
    ("nonlinear", "ic_C2", "C2=Ridge+交互（结构先验模型）"),
    ("nonlinear", "ret_C2_minus_A", "C2−A（结构先验经济层）"),
]

MARKERS = {
    "linear": ("<!-- V2_1_DIRECTION_LINEAR_START -->", "<!-- V2_1_DIRECTION_LINEAR_END -->"),
    "nonlinear": ("<!-- V2_1_DIRECTION_NONLINEAR_START -->", "<!-- V2_1_DIRECTION_NONLINEAR_END -->"),
    "wilson80": ("<!-- V2_1_WILSON80_START -->", "<!-- V2_1_WILSON80_END -->"),
    "structural": ("<!-- V2_1_STRUCTURAL_PRIOR_START -->", "<!-- V2_1_STRUCTURAL_PRIOR_END -->"),
}

# The four corrected nonlinear C-A cells (old report had 5/4/9, 4/4/8, 4/5/9, 4/7/11).
EXPECTED_CORRECTED_CA = ["2/5/7", "0/4/4", "3/2/5", "5/3/8"]
WRONG_OLD_CA = ["5/4/9", "4/4/8", "4/5/9", "4/7/11"]

# v1 null L=6 two-sided zero-value rejection rates and Wilson bounds (p0_2_null_directional_rejection.csv).
V1_WILSON_EXPECTED = {
    "ret_D_minus_C": {"count": 6, "rate": 0.06, "low": 0.0277861239631881, "high": 0.1247681544589592},
    "ret_C_minus_A": {"count": 12, "rate": 0.12, "low": 0.0699940643701948, "high": 0.1981209942671142},
    "ret_B_minus_A": {"count": 14, "rate": 0.14, "low": 0.0852634365993913, "high": 0.2213718821096383},
}

# Exact phrases that reports/synthetic_v2_1/main_report.md must contain (checked near the end).
REQUIRED_REPORT_PHRASES = [
    "S1_offline",
    "2026-12-29",
    "SYNTHETIC_V2_PROTOCOL_ERRATUM.md",
    "预先指定的线性 C 排序",
    "均没有一档的 Wilson 95% 下界达到 80%",
    "900 份正式",
    "200 份参考",
    "170 份试跑",
    "100 个不同评价种子",
    "900 条正式记录不是 900 个独立样本",
    "正式记录 900 条（100 个评价种子 × 9 条件）",
    "3,527,253",
    "交互项实验的基线对比",
    "C2−C 才是 C2 对照",
    "60/60",
    "旧正 λ 结论撤回",
    "P2.3",
    "not_run",
    "S2/S3",
    "未推进",
    "d7f6bd2f9bdd6a757cba716c72115bbaa1a7250da9baf0f69caaa4a0667369bc",
    "p2_turnover_penalty_v2_1.md",
    "cache_validation_v2_1.md",
    "corporate_action_cost_accounting.md",
]
FORBIDDEN_REPORT_PHRASES = [
    "3,525,566",
    "与 900 份评估种子无重叠",
    "与 900 个评估种子无重叠",
    "评估种子 900 条",
    "（次要；C2 对照）",
    "（主，预测层；C2 对照）",
    "（主，经济层；C2 对照）",
    "本轮没有任何条件达到 80%",
    "Wilson 区间包含 5%",
    "〔待补",
    "[BENCH_SUMMARY_TABLE]",
    "[BENCH_PHASE_TABLE]",
    "[TEST_RESULTS_PLACEHOLDER]",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pct_from_count(count: int, n: int) -> str:
    # All tables have n=100; use integer percentage exactly consistent with count/n.
    value = 100.0 * count / n
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value))}%"
    return f"{value:.1f}%"


def wilson_pct(x: float) -> str:
    return f"{100.0 * x:.1f}%"


def cell_triplet(row) -> str:
    return f"{int(row.positive_reject_count)}/{int(row.negative_reject_count)}/{int(row.zero_value_reject_count)}"


def cell_text(row, primary: bool, last: bool) -> str:
    text = f"{pct_from_count(int(row.positive_reject_count), int(row.n_seeds))} / " \
           f"{pct_from_count(int(row.negative_reject_count), int(row.n_seeds))} / " \
           f"{pct_from_count(int(row.zero_value_reject_count), int(row.n_seeds))}"
    if primary and last:
        return f"**{text}**"
    return text


def load_and_validate(power_path: Path, condition_path: Path, seed_ci_path: Path):
    power = pd.read_csv(power_path, low_memory=False)
    cond = pd.read_csv(condition_path, low_memory=False)
    seed_ci = pd.read_csv(seed_ci_path, low_memory=False)
    needed = ["scenario", "strength", "condition", "endpoint", "block_len", "n_seeds",
              "positive_reject_count", "negative_reject_count", "zero_value_reject_count",
              "positive_reject_rate", "negative_reject_rate", "zero_value_reject_rate",
              "positive_reject_wilson_low", "positive_reject_wilson_high", "is_primary"]
    missing = [c for c in needed if c not in power.columns]
    if missing:
        raise AssertionError(f"power summary missing columns: {missing}")
    p6 = power[power["block_len"] == 6].copy()
    if len(p6) != 160:
        raise AssertionError(f"expected 160 rows at block_len=6 in power summary, got {len(p6)}")
    # 1) Every used row must agree with the all-block-length condition table at L=6.
    c6 = cond[cond["block_len"] == 6].copy()
    if len(c6) != 180:
        raise AssertionError(f"expected 180 rows at block_len=6 in condition summary, got {len(c6)}")
    key = ["scenario", "endpoint", "condition"]
    cond_map = c6.set_index(key)
    for r in p6.itertuples(index=False):
        k = (r.scenario, r.endpoint, r.condition)
        if k not in cond_map.index:
            raise AssertionError(f"missing condition-summary row: {k}")
        c = cond_map.loc[k]
        for f in ["positive_reject_count", "negative_reject_count", "zero_value_reject_count"]:
            if int(getattr(r, f)) != int(c[f]):
                raise AssertionError(f"power vs condition summary mismatch {k} {f}: {getattr(r, f)} vs {c[f]}")
    # 2) Recompute the L=6 counts from the seed-level CI table.
    s6 = seed_ci[seed_ci["block_len"] == 6].copy()
    grp = s6.groupby(key).agg(
        n=("seed", "size"),
        pos=("positive_reject", "sum"),
        neg=("negative_reject", "sum"),
        zero=("reject_zero", "sum"),
    ).reset_index()
    if len(grp) != 160:
        raise AssertionError(f"expected 160 groups at L=6 in seed_ci (linear/nonlinear only), got {len(grp)}")
    grp_map = grp.set_index(key)
    for r in p6.itertuples(index=False):
        k = (r.scenario, r.endpoint, r.condition)
        g = grp_map.loc[k]
        if int(g["n"]) != int(r.n_seeds) or int(g["pos"]) != int(r.positive_reject_count) or \
           int(g["neg"]) != int(r.negative_reject_count) or int(g["zero"]) != int(r.zero_value_reject_count):
            raise AssertionError(f"seed_ci recount mismatch for {k}: {dict(g)} vs {r}")
    # 3) Internal consistency of counts/rates and zero = positive + negative.
    for r in p6.itertuples(index=False):
        n = int(r.n_seeds)
        for c, rate_col in [("positive_reject_count", "positive_reject_rate"),
                            ("negative_reject_count", "negative_reject_rate"),
                            ("zero_value_reject_count", "zero_value_reject_rate")]:
            if abs(float(getattr(r, rate_col)) - int(getattr(r, c)) / n) > 1e-9:
                raise AssertionError(f"count/rate mismatch {r.condition} {r.endpoint} {c}")
        if int(r.positive_reject_count) + int(r.negative_reject_count) != int(r.zero_value_reject_count):
            raise AssertionError(f"positive+negative != zero for {r.condition} {r.endpoint}")
    return power, cond, seed_ci


def get_rows(p6: pd.DataFrame, scenario: str, endpoint: str):
    g = p6[(p6["scenario"] == scenario) & (p6["endpoint"] == endpoint)].sort_values("strength")
    if len(g) != 4:
        raise AssertionError(f"expected 4 strength rows for {scenario} {endpoint}, got {len(g)}")
    return g


def build_direction_block(p6: pd.DataFrame, scenario: str) -> str:
    eps = ENDPOINTS[scenario]
    if scenario == "linear":
        heading = "**表 1｜线性场景方向表（L=6，n=100；单元格=正拒绝 / 负拒绝 / 双侧零值拒绝）**"
    else:
        heading = "**表 2｜非线性场景方向表（L=6，n=100；单元格=正拒绝 / 负拒绝 / 双侧零值拒绝）**"
    strengths = sorted(p6[p6["scenario"] == scenario]["strength"].unique())
    headers = [f"alpha {float(s):.5f}" for s in strengths]
    out = [heading, "", "| 端点（正 / 负 / 双侧） | " + " | ".join(headers) + " |",
           "|:--|" + "--:|" * len(headers)]
    for ep, role in eps:
        g = get_rows(p6, scenario, ep)
        primary = bool(g.iloc[0]["is_primary"])
        label = f"`{ep}`（{role}）"
        if primary:
            label = f"**{label}**"
        cells = [cell_text(r, primary, j == len(g) - 1) for j, r in enumerate(g.itertuples(index=False))]
        out.append("| " + label + " | " + " | ".join(cells) + " |")
    out.append("")
    out.append("注：正拒绝=95% block bootstrap 区间下界>0；负拒绝=上界<0；双侧零值拒绝=两端排除 0（区间不含 0）；n=100，块长 L=6。加粗=预先指定主端点（其最高档单元格加粗）；“C2 对照”为预注册配对对比，其余次要/探索性端点仅作补充，不得替代主端点结论。" + D_MINUS_C_NOTE)
    return "\n".join(out)


def build_wilson80_block(p6: pd.DataFrame):
    rows = []
    for scenario, ep in PRIMARY_80:
        g = get_rows(p6, scenario, ep)
        for r in g.itertuples(index=False):
            rows.append({
                "scenario": scenario, "endpoint": ep, "strength": float(r.strength),
                "alpha": f"{float(r.strength):.5f}",
                "n": int(r.n_seeds),
                "positive_count": int(r.positive_reject_count),
                "positive_rate": float(r.positive_reject_rate),
                "wilson_low": float(r.positive_reject_wilson_low),
                "wilson_high": float(r.positive_reject_wilson_high),
                "lower_ge_80": bool(float(r.positive_reject_wilson_low) >= 0.80),
            })
    out = ["**表 3｜预先指定主端点的 80% 检出率范围（正拒绝率与 Wilson 95% 区间，L=6，n=100）**", "",
           "| 场景 | 主端点 | alpha | 正拒绝 | Wilson 95% 下界 | Wilson 95% 上界 | 下界 ≥ 80%？ |",
           "|:--|:--|--:|--:|--:|--:|:--:|"]
    for r in rows:
        out.append(f"| {SCENARIO_CN[r['scenario']]} | `{r['endpoint']}` | {r['alpha']} | "
                   f"{pct_from_count(r['positive_count'], r['n'])} | {wilson_pct(r['wilson_low'])} | "
                   f"{wilson_pct(r['wilson_high'])} | {'是' if r['lower_ge_80'] else '否'} |")
    out.append("")
    max_row = max(rows, key=lambda r: r["wilson_low"])
    n_ge = sum(1 for r in rows if r["lower_ge_80"])
    out.append(f"注：共 20 行（5 个预先指定主端点 × 4 档强度），其中下界≥80% 的行数为 {n_ge}。最大 Wilson 下界为 {wilson_pct(max_row['wilson_low'])}（{SCENARIO_CN[max_row['scenario']]} `{max_row['endpoint']}`，alpha={max_row['alpha']}，点估计 {pct_from_count(max_row['positive_count'], max_row['n'])}）。只有线性 `ic_C` 最高档点估计（86%）达到 80%，但其 Wilson 下界仍低于 80%。本结论只覆盖这 5 个预先指定主端点；结构先验对照见表 4，不得与主端点 80% 范围混为一谈。")
    return "\n".join(out), rows


def build_structural_block(p6: pd.DataFrame):
    rows = []
    out = ["**表 4｜结构先验对照（非预先指定主端点；不得与表 3 的 80% 范围混为一谈）**", "",
           "| 场景 | 端点 | 角色 | alpha | 正拒绝 | Wilson 95% 下界 | Wilson 95% 上界 |",
           "|:--|:--|:--|--:|--:|--:|--:|"]
    for scenario, ep, role in STRUCTURAL:
        g = get_rows(p6, scenario, ep)
        for r in g.itertuples(index=False):
            rows.append({
                "scenario": scenario, "endpoint": ep, "role": role,
                "strength": float(r.strength), "alpha": f"{float(r.strength):.5f}",
                "n": int(r.n_seeds), "positive_count": int(r.positive_reject_count),
                "positive_rate": float(r.positive_reject_rate),
                "wilson_low": float(r.positive_reject_wilson_low),
                "wilson_high": float(r.positive_reject_wilson_high),
                "lower_ge_80": bool(float(r.positive_reject_wilson_low) >= 0.80),
            })
            out.append(f"| {SCENARIO_CN[scenario]} | `{ep}` | {role} | {float(r.strength):.5f} | "
                       f"{pct_from_count(int(r.positive_reject_count), int(r.n_seeds))} | "
                       f"{wilson_pct(float(r.positive_reject_wilson_low))} | {wilson_pct(float(r.positive_reject_wilson_high))} |")
    out.append("")
    out.append("注：B=8 因子等权打分（线性场景中与注入的线性结构一致，属已知线性结构先验）；C2=Ridge+预指定 INTERACTION（非线性结构先验模型）；`ic_C2_minus_C`/`ret_C2_minus_C` 衡量相对无交互 Ridge(C) 的增益，`ret_C2_minus_A` 衡量相对同池等权(A)的净收益。它们均不是协议 4.2 的线性/非线性主端点，仅作结构先验对照单列；其 Wilson 下界达到 80% 不改变表 3 的主端点结论，也不能写成“预先指定主端点达到 80%”。")
    return "\n".join(out), rows


def extract_block(text: str, start_marker: str, end_marker: str, label: str):
    if start_marker not in text or end_marker not in text:
        raise AssertionError(f"marker missing for {label}: {start_marker} / {end_marker}")
    start = text.index(start_marker) + len(start_marker)
    end = text.index(end_marker, start)
    return text[start:end].strip(), start, end


def parse_direction_block(text: str, scenario: str, p6: pd.DataFrame, markers):
    start_marker, end_marker = markers
    block, start, _ = extract_block(text, start_marker, end_marker, f"direction {scenario}")
    expected_eps = [ep for ep, _ in ENDPOINTS[scenario]]
    rows = []
    for line in block.splitlines():
        s = line.strip()
        if not s.startswith("|") or "`" not in s:
            continue
        if "---" in s or "端点（正" in s:
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) != 5:
            raise AssertionError(f"unexpected column count in {scenario} direction row: {s}")
        label, cells = parts[0], parts[1:]
        m = re.search(r"`([^`]+)`", label)
        if not m:
            continue
        rows.append({"endpoint": m.group(1), "cells": cells, "label": label, "raw": s})
    if [r["endpoint"] for r in rows] != expected_eps:
        raise AssertionError(f"direction table rows/order mismatch in {scenario}: "
                             f"{ [r['endpoint'] for r in rows] } vs {expected_eps}")
    checked = []
    for r in rows:
        ep = r["endpoint"]
        g = get_rows(p6, scenario, ep)
        for j, (cell, rec) in enumerate(zip(r["cells"], g.itertuples(index=False))):
            vals = re.findall(r"(\d+)%\s*/\s*(\d+)%\s*/\s*(\d+)%", cell.replace("*", ""))
            parsed = None
            if len(vals) == 1:
                parsed = "/".join(vals[0])
            recalc = cell_triplet(rec)
            checked.append({
                "scenario": scenario, "endpoint": ep, "condition": rec.condition,
                "strength": float(rec.strength), "cell_index": j, "report_raw": cell,
                "report_pos_neg_total_pct": parsed, "recalc_pos_neg_total_pct": recalc,
                "match": parsed == recalc,
            })
    return checked, block


def parse_wilson80_rows_from_report(block: str):
    rows = []
    for line in block.splitlines():
        s = line.strip()
        if not s.startswith("|") or "`" not in s:
            continue
        if "---" in s:
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) != 7:
            continue
        m = re.search(r"`([^`]+)`", parts[1])
        if not m:
            continue
        nums = re.findall(r"(\d+(?:\.\d+)?)%", s)
        # columns: 正拒绝, 下界, 上界, plus the >=80 column has no percent
        if len(nums) < 3:
            continue
        rows.append({
            "scenario_cn": parts[0], "endpoint": m.group(1), "alpha": parts[2],
            "positive": nums[0] + "%", "low": nums[1] + "%", "high": nums[2] + "%",
            "lower_ge_80": parts[6],
        })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--v2-tables", default=str(V2_TABLES))
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    ap.add_argument("--out-dir", default=str(OUT_TABLES))
    ap.add_argument("--checks", default=None, help="default: <out-dir>/report_table_checks.json")
    ap.add_argument("--tables-md", default=None, help="default: <out-dir>/v2_formal_direction_tables.md")
    ap.add_argument("--mismatches", default=None, help="default: reports/synthetic_v2_1/report_mismatches_v2_1.csv")
    ap.add_argument("--old-recheck", default=None, help="default: reports/synthetic_v2_1/old_report_mismatches_v2_1_recheck.csv")
    args = ap.parse_args(argv)

    v2_tables = Path(args.v2_tables).resolve()
    report_path = Path(args.report).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    checks_path = Path(args.checks).resolve() if args.checks else out_dir / "report_table_checks.json"
    tables_md_path = Path(args.tables_md).resolve() if args.tables_md else out_dir / "v2_formal_direction_tables.md"
    mismatches_path = Path(args.mismatches).resolve() if args.mismatches else V2_1 / "report_mismatches_v2_1.csv"
    old_recheck_path = Path(args.old_recheck).resolve() if args.old_recheck else V2_1 / "old_report_mismatches_v2_1_recheck.csv"

    assertions = []
    def add_assertion(name, passed, details):
        assertions.append({"name": name, "passed": bool(passed), "details": details})

    # ---------- load inputs ----------
    power_path = v2_tables / "v2_formal_power_summary.csv"
    cond_path = v2_tables / "v2_formal_condition_endpoint_summary.csv"
    seed_ci_path = v2_tables / "v2_formal_seed_ci.csv"
    power, cond, seed_ci = load_and_validate(power_path, cond_path, seed_ci_path)
    p6 = power[power["block_len"] == 6].copy()
    add_assertion("power_summary_matches_condition_and_seed_ci", True,
                  {"power_rows_L6": int(len(p6)), "condition_rows_L6": 180, "seed_ci_L6_groups": 160})

    # ---------- generate tables ----------
    linear_block = build_direction_block(p6, "linear")
    nonlinear_block = build_direction_block(p6, "nonlinear")
    wilson80_block, wilson80_rows = build_wilson80_block(p6)
    structural_block, structural_rows = build_structural_block(p6)
    blocks = {
        "linear": linear_block, "nonlinear": nonlinear_block,
        "wilson80": wilson80_block, "structural": structural_block,
    }
    full_md = [
        "# QuantLab v2.1 报告表格（自动生成）", "",
        f"> 生成脚本：`scripts/build_v2_1_report_tables.py`；生成时间（UTC）：{datetime.now(timezone.utc).isoformat(timespec='seconds')}；报告日期：{DATE_STR}。",
        "> 输入（SHA-256）：" + "；".join([f"`{p.name}`={sha256_file(p)}" for p in [power_path, cond_path, seed_ci_path]]) + "。",
        "> 本文件由脚本从已验证 CSV 自动生成；主报告的线性/非线性方向表、80% Wilson 范围表、结构先验对照表与本文件逐字一致。",
        "> 口径：L=6（主块长），n=100 种子；方向单元格为「正拒绝 / 负拒绝 / 双侧零值拒绝」百分比；正拒绝=95% block bootstrap 区间下界>0，负拒绝=上界<0，双侧=两端排除 0。",
        "",
        MARKERS["linear"][0], linear_block, MARKERS["linear"][1], "",
        MARKERS["nonlinear"][0], nonlinear_block, MARKERS["nonlinear"][1], "",
        MARKERS["wilson80"][0], wilson80_block, MARKERS["wilson80"][1], "",
        MARKERS["structural"][0], structural_block, MARKERS["structural"][1], "",
    ]
    tables_md_path.write_text("\n".join(full_md) + "\n", encoding="utf-8")

    # ---------- parse main report and check 60 cells ----------
    if not report_path.exists():
        raise AssertionError(f"main report not found: {report_path}")
    report_text = report_path.read_text(encoding="utf-8")
    all_checked = []
    main_blocks = {}
    for scenario in ["linear", "nonlinear"]:
        checked, block = parse_direction_block(report_text, scenario, p6, MARKERS[scenario])
        all_checked.extend(checked)
        main_blocks[scenario] = block
    mismatches = [c for c in all_checked if not c["match"]]
    mm_cols = ["line", "scenario", "endpoint", "condition", "report_pos_neg_total_pct", "recalc_pos_neg_total_pct"]
    mismatch_rows = []
    # Map each parsed cell back to its line number in the report for diagnostics.
    report_lines = report_text.splitlines()
    for c in mismatches:
        line_no = None
        for i, ln in enumerate(report_lines, 1):
            if c["report_raw"] and c["report_raw"] in ln and f"`{c['endpoint']}`" in ln:
                line_no = i
                break
        mismatch_rows.append({
            "line": line_no if line_no is not None else "",
            "scenario": c["scenario"], "endpoint": c["endpoint"],
            "condition": c["condition"],
            "report_pos_neg_total_pct": c["report_pos_neg_total_pct"] or "UNPARSED",
            "recalc_pos_neg_total_pct": c["recalc_pos_neg_total_pct"],
        })
    mm_df = pd.DataFrame(mismatch_rows, columns=mm_cols)
    mismatches_path.parent.mkdir(parents=True, exist_ok=True)
    mm_df.to_csv(mismatches_path, index=False, encoding="utf-8-sig")
    total_cells = len(all_checked)
    add_assertion("direction_60_cells_match_csv", total_cells == 60 and len(mismatches) == 0,
                  {"expected_cells": 60, "checked_cells": total_cells,
                   "linear_cells": sum(1 for c in all_checked if c["scenario"] == "linear"),
                   "nonlinear_cells": sum(1 for c in all_checked if c["scenario"] == "nonlinear"),
                   "mismatch_count": len(mismatches),
                   "mismatches_csv": str(mismatches_path.relative_to(ROOT))})

    # Four corrected nonlinear C-A cells (from the parsed markdown, not from CSV).
    ca_cells = [c["report_pos_neg_total_pct"] for c in all_checked
                if c["scenario"] == "nonlinear" and c["endpoint"] == "ret_C_minus_A"]
    add_assertion("four_corrected_nonlinear_C_minus_A_cells",
                  ca_cells == EXPECTED_CORRECTED_CA,
                  {"parsed_from_main_report": ca_cells, "expected": EXPECTED_CORRECTED_CA,
                   "old_wrong_values": WRONG_OLD_CA})

    # Exact block equality between generated markdown and main report.
    block_matches = {}
    for key in ["linear", "nonlinear", "wilson80", "structural"]:
        block, _, _ = extract_block(report_text, MARKERS[key][0], MARKERS[key][1], key)
        main_blocks[key] = block
        block_matches[key] = block == blocks[key]
    add_assertion("report_blocks_exact_match_generated_tables", all(block_matches.values()), block_matches)

    # 80% Wilson range: every one of the 20 lower bounds must be below 0.80.
    n_rows_80 = len(wilson80_rows)
    n_lower_ge = sum(1 for r in wilson80_rows if r["wilson_low"] >= 0.80)
    max_row = max(wilson80_rows, key=lambda r: r["wilson_low"])
    expected_max_low = 0.7786281
    add_assertion("primary_80pct_all_wilson_lower_below_0.80",
                  n_rows_80 == 20 and n_lower_ge == 0 and max_row["wilson_low"] < 0.80
                  and abs(max_row["wilson_low"] - expected_max_low) < 1e-6
                  and max_row["endpoint"] == "ic_C" and max_row["scenario"] == "linear"
                  and abs(max_row["positive_rate"] - 0.86) < 1e-9,
                  {"rows": n_rows_80, "rows_with_lower_ge_80": n_lower_ge,
                   "max_lower": max_row["wilson_low"],
                   "max_lower_rounded": wilson_pct(max_row["wilson_low"]),
                   "max_row": max_row, "expected_max_lower": expected_max_low})
    report_80_rows = parse_wilson80_rows_from_report(main_blocks["wilson80"])
    add_assertion("report_80pct_table_has_20_negative_rows",
                  len(report_80_rows) == 20 and all(r["lower_ge_80"] == "否" for r in report_80_rows),
                  {"parsed_rows": len(report_80_rows),
                   "all_lower_ge_80_no": all(r["lower_ge_80"] == "否" for r in report_80_rows)})

    # Structural-prior lower bounds and highlighted rows.
    def structural_row(scenario, endpoint, strength):
        for r in structural_rows:
            if r["scenario"] == scenario and r["endpoint"] == endpoint and abs(r["strength"] - strength) < 1e-12:
                return r
        raise AssertionError(f"structural row not found: {scenario} {endpoint} {strength}")
    sp_c2c_ic = structural_row("nonlinear", "ic_C2_minus_C", 0.00833)
    sp_c2c_ret = structural_row("nonlinear", "ret_C2_minus_C", 0.00833)
    sp_b_ic = structural_row("linear", "ic_B", 0.00452)
    sp_c2_ic = structural_row("nonlinear", "ic_C2", 0.00833)
    sp_c2a_ret = structural_row("nonlinear", "ret_C2_minus_A", 0.00833)
    sp_ok = (
        abs(sp_c2c_ic["positive_rate"] - 1.00) < 1e-9 and abs(sp_c2c_ic["wilson_low"] - 0.9630065) < 1e-6
        and abs(sp_c2c_ret["positive_rate"] - 0.93) < 1e-9 and abs(sp_c2c_ret["wilson_low"] - 0.8625049) < 1e-6
        and abs(sp_b_ic["positive_rate"] - 0.91) < 1e-9 and abs(sp_b_ic["wilson_low"] - 0.8377379) < 1e-6
        and abs(sp_c2_ic["positive_rate"] - 1.00) < 1e-9 and abs(sp_c2_ic["wilson_low"] - 0.9630065) < 1e-6
        and abs(sp_c2a_ret["positive_rate"] - 0.95) < 1e-9 and abs(sp_c2a_ret["wilson_low"] - 0.8882495) < 1e-6
    )
    add_assertion("structural_prior_lower_bounds", sp_ok, {
        "nonlinear_C2_minus_C_ic": {"rate": sp_c2c_ic["positive_rate"], "wilson_low": sp_c2c_ic["wilson_low"], "wilson_high": sp_c2c_ic["wilson_high"], "rounded_low": wilson_pct(sp_c2c_ic["wilson_low"])},
        "nonlinear_C2_minus_C_ret": {"rate": sp_c2c_ret["positive_rate"], "wilson_low": sp_c2c_ret["wilson_low"], "wilson_high": sp_c2c_ret["wilson_high"], "rounded_low": wilson_pct(sp_c2c_ret["wilson_low"])},
        "linear_B_ic": {"rate": sp_b_ic["positive_rate"], "wilson_low": sp_b_ic["wilson_low"], "wilson_high": sp_b_ic["wilson_high"], "rounded_low": wilson_pct(sp_b_ic["wilson_low"])},
        "nonlinear_C2_ic": {"rate": sp_c2_ic["positive_rate"], "wilson_low": sp_c2_ic["wilson_low"]},
        "nonlinear_C2_minus_A_ret": {"rate": sp_c2a_ret["positive_rate"], "wilson_low": sp_c2a_ret["wilson_low"]},
    })

    # v1 null L=6 Wilson values.
    v1 = pd.read_csv(v2_tables / "p0_2_null_directional_rejection.csv", low_memory=False)
    v1_6 = v1[v1["block_len"] == 6]
    v1_rows = {}
    v1_ok = True
    for ep, exp in V1_WILSON_EXPECTED.items():
        row = v1_6[v1_6["endpoint"] == ep]
        if len(row) != 1:
            v1_ok = False
            v1_rows[ep] = {"error": f"rows={len(row)}"}
            continue
        r = row.iloc[0]
        vals = {
            "count": int(r["two_sided_reject_count"]),
            "rate": float(r["two_sided_reject_rate"]),
            "low": float(r["two_sided_reject_wilson_low"]),
            "high": float(r["two_sided_reject_wilson_high"]),
            "n_seeds": int(r["n_seeds"]),
            "contains_5pct": bool(float(r["two_sided_reject_wilson_low"]) <= 0.05 <= float(r["two_sided_reject_wilson_high"])),
        }
        vals["rounded"] = f"[{100 * vals['low']:.1f}%, {100 * vals['high']:.1f}%]"
        v1_rows[ep] = vals
        v1_ok = v1_ok and vals["count"] == exp["count"] and abs(vals["rate"] - exp["rate"]) < 1e-12 \
            and abs(vals["low"] - exp["low"]) < 1e-9 and abs(vals["high"] - exp["high"]) < 1e-9 \
            and vals["n_seeds"] == 100
    v1_ok = v1_ok and v1_rows["ret_D_minus_C"]["contains_5pct"] is True \
        and v1_rows["ret_C_minus_A"]["contains_5pct"] is False \
        and v1_rows["ret_B_minus_A"]["contains_5pct"] is False \
        and v1_rows["ret_C_minus_A"]["low"] > 0.05 and v1_rows["ret_B_minus_A"]["low"] > 0.05
    add_assertion("v1_null_L6_two_sided_wilson_values", v1_ok, v1_rows)

    # Input counts: 900 formal + 200 reference in the formal analysis manifest (1100), 170 pilot.
    ident_formal = json.loads((v2_tables / "v2_formal_analysis_identity.json").read_text(encoding="utf-8-sig"))
    ident_pilot = json.loads((v2_tables / "v2_pilot_analysis_identity.json").read_text(encoding="utf-8-sig"))
    formal_files = ident_formal["inputs"]["files"]
    pilot_files = ident_pilot["inputs"]["files"]
    def classify(files):
        out = {"formal": 0, "reference": 0, "pilot": 0, "other": 0}
        for f in files:
            p = f["path"]
            if "formal_3101_3200_v1" in p:
                out["formal"] += 1
            elif "reference_null_4001_4200_v1" in p:
                out["reference"] += 1
            elif "pilot_3001_3010_v1" in p:
                out["pilot"] += 1
            else:
                out["other"] += 1
        return out
    formal_cls = classify(formal_files)
    pilot_cls = classify(pilot_files)
    # Verify every manifest payload hash against the file on disk (read-only) and count raw files.
    payload_checked = 0
    payload_bad = []
    for f in list(formal_files) + list(pilot_files):
        fp = ROOT / f["path"]
        if not fp.exists():
            payload_bad.append({"path": f["path"], "reason": "missing"})
            continue
        if fp.stat().st_size != int(f["bytes"]) or sha256_file(fp) != f["sha256"]:
            payload_bad.append({"path": f["path"], "reason": "sha256_or_bytes_mismatch"})
            continue
        payload_checked += 1
    raw_counts = {
        "formal": len(list((ROOT / "runs/synthetic_v2/formal_3101_3200_v1/raw").glob("*.json"))),
        "reference": len(list((ROOT / "runs/synthetic_v2/reference_null_4001_4200_v1/raw").glob("*.json"))),
        "pilot": len(list((ROOT / "runs/synthetic_v2/pilot_3001_3010_v1/raw").glob("*.json"))),
    }
    input_counts_ok = (
        int(ident_formal["inputs"]["n_files"]) == 1100 and len(formal_files) == 1100
        and formal_cls == {"formal": 900, "reference": 200, "pilot": 0, "other": 0}
        and int(ident_pilot["inputs"]["n_files"]) == 170 and len(pilot_files) == 170
        and pilot_cls == {"formal": 0, "reference": 0, "pilot": 170, "other": 0}
        and raw_counts == {"formal": 900, "reference": 200, "pilot": 170}
        and payload_checked == 1270 and not payload_bad
    )
    add_assertion("input_counts_900_formal_200_reference_170_pilot", input_counts_ok, {
        "formal_analysis_identity": {"n_files": int(ident_formal["inputs"]["n_files"]), **formal_cls,
                                       "protocol_sha256": ident_formal["protocol_sha256"],
                                       "code_fingerprint": ident_formal["code_fingerprint"],
                                       "analysis_identity_sha256": ident_formal.get("analysis_identity_sha256"),
                                       "aggregate_validation_ok": ident_formal.get("aggregate_validation", {}).get("ok")},
        "pilot_analysis_identity": {"n_files": int(ident_pilot["inputs"]["n_files"]), **pilot_cls,
                                     "protocol_sha256": ident_pilot["protocol_sha256"],
                                     "code_fingerprint": ident_pilot["code_fingerprint"],
                                     "analysis_identity_sha256": ident_pilot.get("analysis_identity_sha256"),
                                     "aggregate_validation_ok": ident_pilot.get("aggregate_validation", {}).get("ok")},
        "raw_json_counts": raw_counts,
        "manifest_payloads_verified": payload_checked,
        "manifest_payloads_bad": payload_bad[:10],
        "manifest_payloads_bad_count": len(payload_bad),
    })

    # Old evidence must remain byte-identical.
    old_hashes = {}
    old_ok = True
    for rel, exp in OLD_KEY_HASHES.items():
        if rel == "code_fingerprint":
            continue
        actual = sha256_file(ROOT / rel)
        old_hashes[rel] = {"expected": exp, "actual": actual, "unchanged": actual == exp}
        old_ok = old_ok and actual == exp
    old_mm_path = next((p for p in OLD_MISMATCHES_CANDIDATES if p.exists()), None)
    old_mm_ok = old_mm_path is not None and sha256_file(old_mm_path) == OLD_MISMATCHES_SHA256
    old_hashes[str(old_mm_path if old_mm_path is not None else OLD_MISMATCHES_CANDIDATES[0])] = {
        "expected": OLD_MISMATCHES_SHA256,
        "actual": sha256_file(old_mm_path) if old_mm_path is not None else None,
        "unchanged": old_mm_ok,
    }
    old_ok = old_ok and old_mm_ok
    add_assertion("old_v2_evidence_unchanged", old_ok, old_hashes)

    # Legacy recheck of the old v2 report (fixed line window, mirrors 验收1228/check_report_tables.py).
    old_lines = OLD_REPORT.read_text(encoding="utf-8").splitlines()
    legacy_mismatches = []
    legacy_cells = 0
    for i, row in enumerate(old_lines, 1):
        if not (149 <= i <= 169) or not row.startswith("| `"):
            continue
        endpoint = row.split("`")[1]
        scenario = "linear" if i <= 156 else "nonlinear"
        g = p6[(p6["scenario"] == scenario) & (p6["endpoint"] == endpoint)].sort_values("strength")
        for cell, rec in zip(row.split("|")[2:6], g.itertuples(index=False)):
            vals = re.findall(r"(\d+)%\s*/\s*(\d+)%\s*/\s*(\d+)%", cell.replace("*", ""))
            if not vals:
                continue
            legacy_cells += 1
            old = list(map(int, vals[0]))
            new = [int(rec.positive_reject_count), int(rec.negative_reject_count), int(rec.zero_value_reject_count)]
            if old != new:
                legacy_mismatches.append({
                    "line": i, "endpoint": endpoint, "condition": rec.condition,
                    "report_pos_neg_total_pct": "/".join(map(str, old)),
                    "recalc_pos_neg_total_pct": "/".join(map(str, new)),
                })
    legacy_df = pd.DataFrame(legacy_mismatches,
                             columns=["line", "endpoint", "condition",
                                      "report_pos_neg_total_pct", "recalc_pos_neg_total_pct"])
    legacy_df.to_csv(old_recheck_path, index=False, encoding="utf-8-sig")
    legacy_ok = (legacy_cells == 60 and len(legacy_mismatches) == 4
                 and all(m["endpoint"] == "ret_C_minus_A" and m["condition"].startswith("nonlinear_")
                         for m in legacy_mismatches)
                 and [m["report_pos_neg_total_pct"] for m in legacy_mismatches] == WRONG_OLD_CA
                 and [m["recalc_pos_neg_total_pct"] for m in legacy_mismatches] == EXPECTED_CORRECTED_CA)
    # Compare to the old acceptance mismatch CSV (read-only).
    old_mm_df = pd.read_csv(old_mm_path) if old_mm_path is not None else pd.DataFrame()
    legacy_ok = legacy_ok and len(old_mm_df) == 4
    if legacy_ok:
        for a, b in zip(legacy_mismatches, old_mm_df.to_dict("records")):
            legacy_ok = legacy_ok and int(a["line"]) == int(b["line"]) and a["endpoint"] == b["endpoint"] \
                and a["condition"] == b["condition"] \
                and a["report_pos_neg_total_pct"] == b["report_pos_neg_total_pct"] \
                and a["recalc_pos_neg_total_pct"] == b["recalc_pos_neg_total_pct"]
    add_assertion("legacy_v2_report_recheck_finds_exactly_four_errors", legacy_ok, {
        "old_report_sha256": sha256_file(OLD_REPORT),
        "cells_checked": legacy_cells,
        "mismatch_count": len(legacy_mismatches),
        "mismatches": legacy_mismatches,
        "old_acceptance_mismatches_csv_matches": legacy_ok,
        "output_csv": str(old_recheck_path.relative_to(ROOT)),
    })

    # Cross-document consistency: final fingerprint, required v2.1 report files, no unresolved placeholders.
    fp_path = V2_1 / "fingerprints_current.json"
    fp_json = json.loads(fp_path.read_text(encoding="utf-8-sig")) if fp_path.exists() else {}
    status_text = (V2_1 / "STATUS_v2_1.md").read_text(encoding="utf-8") if (V2_1 / "STATUS_v2_1.md").exists() else ""
    root_status_text = (ROOT / "STATUS.md").read_text(encoding="utf-8") if (ROOT / "STATUS.md").exists() else ""
    p2_report = V2_1 / "p2_turnover_penalty_v2_1.md"
    p2_text = p2_report.read_text(encoding="utf-8") if p2_report.exists() else ""
    required_docs = {
        "main_report": report_path,
        "p2_turnover_report": p2_report,
        "cache_report": V2_1 / "cache_validation_v2_1.md",
        "cost_report": V2_1 / "corporate_action_cost_accounting.md",
        "clean_env_report": V2_1 / "clean_env_report_v2_1.md",
        "reproduction_guide": V2_1 / "reproduction_guide.md",
        "protocol_erratum_report": V2_1 / "protocol_erratum.md",
        "protocol_erratum_docs": ROOT / "docs" / "SYNTHETIC_V2_PROTOCOL_ERRATUM.md",
        "status_v2_1": V2_1 / "STATUS_v2_1.md",
        "cost_tests": V2_1 / "tables" / "p2_2_cost_tests.xml",
    }
    missing_docs = [str(p.relative_to(ROOT)) for p in required_docs.values() if not p.exists()]
    add_assertion("required_v2_1_evidence_files_exist", not missing_docs, {"missing": missing_docs})
    junit_alternatives = {
        "p2_turnover_tests": ["p2_turnover_tests.xml"],
        "cache_tests": ["cache_tests.xml", "cache_tests_v2_1.xml"],
    }
    junit_found = {
        k: [str((V2_1 / "tables" / n).relative_to(ROOT)) for n in names if (V2_1 / "tables" / n).exists()]
        for k, names in junit_alternatives.items()
    }
    missing_junit = [k for k, v in junit_found.items() if not v]
    add_assertion("required_junit_files_exist", not missing_junit, {"found": junit_found, "missing": missing_junit})
    p2_placeholders = [x for x in ["[BENCH_SUMMARY_TABLE]", "[BENCH_PHASE_TABLE]", "[TEST_RESULTS_PLACEHOLDER]"] if x in p2_text]
    fp_docs = {
        "fingerprints_current_code_fingerprint": fp_json.get("code_fingerprint"),
        "main_report_has_final_fp": FINAL_CODE_FINGERPRINT in report_text,
        "status_v2_1_has_final_fp": FINAL_CODE_FINGERPRINT in status_text,
        "root_status_has_final_fp": FINAL_CODE_FINGERPRINT in root_status_text,
        "p2_report_has_final_fp": FINAL_CODE_FINGERPRINT in p2_text,
        "p2_report_placeholders": p2_placeholders,
    }
    fp_docs["ok"] = (fp_docs["fingerprints_current_code_fingerprint"] == FINAL_CODE_FINGERPRINT
                     and all(v is True for k, v in fp_docs.items() if k.endswith("_has_final_fp"))
                     and not p2_placeholders)
    add_assertion("final_code_fingerprint_and_p2_report_no_placeholders", bool(fp_docs["ok"]), fp_docs)

    # Report text presence / absence checks.
    missing_phrases = [p for p in REQUIRED_REPORT_PHRASES if p not in report_text]
    present_forbidden = [p for p in FORBIDDEN_REPORT_PHRASES if p in report_text]
    add_assertion("report_required_phrases_present", not missing_phrases,
                  {"missing": missing_phrases})
    add_assertion("report_overbroad_or_old_wrong_phrases_absent", not present_forbidden,
                  {"present_forbidden": present_forbidden})

    # ---------- write checks JSON ----------
    all_passed = all(a["passed"] for a in assertions) and len(mismatches) == 0
    checks = {
        "generated_by": "scripts/build_v2_1_report_tables.py",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "report_date": DATE_STR,
        "script_sha256": sha256_file(Path(__file__)),
        "inputs": {str(p.relative_to(ROOT)): sha256_file(p) for p in [power_path, cond_path, seed_ci_path,
                                                                        v2_tables / "p0_2_null_directional_rejection.csv",
                                                                        v2_tables / "v2_formal_analysis_identity.json",
                                                                        v2_tables / "v2_pilot_analysis_identity.json",
                                                                        report_path]},
        "outputs": {
            "tables_md": str(tables_md_path.relative_to(ROOT)),
            "checks_json": str(checks_path.relative_to(ROOT)),
            "mismatches_csv": str(mismatches_path.relative_to(ROOT)),
            "old_report_mismatches_recheck_csv": str(old_recheck_path.relative_to(ROOT)),
        },
        "direction_tables": {
            "expected_cells": 60,
            "checked_cells": total_cells,
            "linear_cells": sum(1 for c in all_checked if c["scenario"] == "linear"),
            "nonlinear_cells": sum(1 for c in all_checked if c["scenario"] == "nonlinear"),
            "mismatch_count": len(mismatches),
            "all_match": len(mismatches) == 0 and total_cells == 60,
            "cells": [{k: v for k, v in c.items() if k != "report_raw"} for c in all_checked],
        },
        "legacy_v2_recheck": {
            "legacy_cells": legacy_cells,
            "mismatch_count": len(legacy_mismatches),
            "mismatches": legacy_mismatches,
        },
        "wilson_80pct_primary": {
            "endpoints": [f"{s}:{e}" for s, e in PRIMARY_80],
            "rows": wilson80_rows,
            "rows_with_lower_ge_80": n_lower_ge,
            "all_lower_below_0.80": n_lower_ge == 0,
            "max_lower": max_row["wilson_low"],
            "max_row": max_row,
        },
        "structural_prior": {
            "note": "Structural-prior controls are not the five pre-specified primary endpoints in the 80% scope table.",
            "rows": structural_rows,
            "highlighted": {
                "nonlinear_C2_minus_C_ic": sp_c2c_ic,
                "nonlinear_C2_minus_C_ret": sp_c2c_ret,
                "linear_B_ic": sp_b_ic,
                "nonlinear_C2_ic": sp_c2_ic,
                "nonlinear_C2_minus_A_ret": sp_c2a_ret,
            },
        },
        "v1_null_wilson_L6": v1_rows,
        "input_counts": {
            "formal_analysis_identity": {"n_files": int(ident_formal["inputs"]["n_files"]), **formal_cls},
            "pilot_analysis_identity": {"n_files": int(ident_pilot["inputs"]["n_files"]), **pilot_cls},
            "raw_json_counts": raw_counts,
            "manifest_payloads_verified": payload_checked,
            "manifest_payloads_bad_count": len(payload_bad),
        },
        "old_v2_evidence_unchanged": old_ok,
        "assertions": assertions,
        "assertions_passed": sum(1 for a in assertions if a["passed"]),
        "assertions_total": len(assertions),
        "all_assertions_passed": all_passed,
    }
    checks_path.parent.mkdir(parents=True, exist_ok=True)
    checks_path.write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- console summary ----------
    print("=== build_v2_1_report_tables ===")
    print(f"report: {report_path}")
    print(f"direction cells checked: {total_cells}/60; mismatches: {len(mismatches)}")
    if mismatch_rows:
        print(mm_df.to_string(index=False))
    print(f"legacy v2 report recheck: cells={legacy_cells}, mismatches={len(legacy_mismatches)} (expected 4)")
    print(f"80% primary rows: {n_rows_80}; lower>=0.80 rows: {n_lower_ge}; max lower={max_row['wilson_low']:.7f} ({wilson_pct(max_row['wilson_low'])}, {max_row['scenario']} {max_row['endpoint']} alpha={max_row['alpha']})")
    print(f"structural: C2-C IC={sp_c2c_ic['positive_rate']:.0%} low={sp_c2c_ic['wilson_low']:.7f}; C2-C ret={sp_c2c_ret['positive_rate']:.0%} low={sp_c2c_ret['wilson_low']:.7f}; B IC={sp_b_ic['positive_rate']:.0%} low={sp_b_ic['wilson_low']:.7f}")
    print("v1 null L=6:", "; ".join(f"{k} {v['count']}% [{100*v['low']:.1f}%,{100*v['high']:.1f}%]" for k, v in v1_rows.items()))
    print(f"input counts: formal manifest={ident_formal['inputs']['n_files']} (formal={formal_cls['formal']}, reference={formal_cls['reference']}); pilot manifest={ident_pilot['inputs']['n_files']}; raw formal/reference/pilot={raw_counts['formal']}/{raw_counts['reference']}/{raw_counts['pilot']}; payload hashes verified={payload_checked}/1270")
    print(f"assertions passed: {sum(1 for a in assertions if a['passed'])}/{len(assertions)}")
    for a in assertions:
        if not a["passed"]:
            print(f"FAILED assertion: {a['name']}: {json.dumps(a['details'], ensure_ascii=False)[:1000]}")
    print(f"all_assertions_passed: {all_passed}")
    print(f"checks JSON: {checks_path}")
    print(f"tables md: {tables_md_path}")
    print(f"mismatches CSV: {mismatches_path}")
    print("PASS" if all_passed else "FAIL")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
