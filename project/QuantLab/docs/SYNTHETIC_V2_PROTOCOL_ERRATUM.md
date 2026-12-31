# QuantLab 合成研究 v2 协议勘误（SYNTHETIC_V2_PROTOCOL_ERRATUM）

> **发布日期：2026-12-29｜适用：仅合成数据（S1_offline）｜性质：独立勘误，不修改锁定协议与协议锁。**
> 本勘误由 v2.1 返工单独发布，用于澄清 `docs/SYNTHETIC_V2_PROTOCOL.md` 第 99 行解释逻辑与输入清单计数表述。**锁定协议文件、协议锁、配置、DGP、冻结强度、20 个端点、统计定义、旧 raw 与旧结果均未改动**；旧协议/旧锁/旧报告继续保持原样，仅以本勘误与 v2.1 主报告作为后续引用时的解释依据。
> 副本位置：`docs/SYNTHETIC_V2_PROTOCOL_ERRATUM.md` 与 `reports/synthetic_v2_1/protocol_erratum.md`（内容一致）。

## 1. 勘误对象与锁定证据

- 被勘误的锁定协议：`docs/SYNTHETIC_V2_PROTOCOL.md`，SHA-256 `1673842350ff226f0ed0a9c7697c5cd139036fdc6935d84475c46fd5122aba92`（v2.1 修改前与修改后均如此；本勘误未改写该文件）。
- v2 协议锁：`reports/synthetic_v2_protocol_lock.json`，SHA-256 `ec39a1fae1b30c38a0c252568dea73fb2fb02d623b396315d90e72293db5d884`；锁内 protocol_sha256 为 `813b9e27b3ed535777bad914115ee263cc7ca899cdbc7e1cb511741db951527a`（`configs/synthetic_v2.json`）。锁内代码指纹 `6db2be67c5649155f7d9c8df11fdf0a8cbb152673b415e7e795713729d4defa5` 只绑定 v2 冻结快照与 v2 P1 原始结果。
- 旧 v2 主报告 `reports/synthetic_v2/main_report.md`，SHA-256 `e407f63d8e26589e75b011966501b1f71e98188cb529caf0747888d3350ecbcb`；旧差异表 `验收1228/report_mismatches.csv`，SHA-256 `71481de6bdc22fee3550f287c3af11c77374b4b57477ac6601b12bba6a5ae1a3`。两者在 v2.1 中只读保留，未覆盖。
- 以上哈希由 `scripts/build_v2_1_report_tables.py` 在每次运行时断言（`report_table_checks.json` 的 `old_v2_evidence_unchanged`）；v2.1 自动检查**不写** `验收1228/` 下任何文件。

## 2. 勘误条目一：协议第 99 行“参考均值区间证明目标非零”与 FPR 的关系写反

### 2.1 原文（锁定协议第 99 行，保留不改）

> 收益端点（扣费净收益差）在无信号市场中**不必**具有零均值：换手、最低佣金、现金闲置、整手取整等会使策略期望净收益不同。因此收益端点统一称为「零值拒绝率」（相对 0 的区间排除比例）与「区间含零比例」；除非参考均值区间证明目标非零，否则不得称为第一类错误率（FPR）。

### 2.2 为什么写反

1. **第一类错误的定义**：第一类错误率（FPR/显著性水平）是“**原假设 H0 为真时**拒绝 H0 的概率”P(reject H0 | H0 true)。只有**相应原假设为真**时，拒绝该原假设才构成第一类错误。是否称为 FPR 取决于所检验的原假设及其真值，而不是“参考均值区间是否证明目标非零”。
2. **原句方向颠倒**：按原句字面，参考均值区间“证明目标非零”时才“可以称为 FPR”。但若目标（H0: 端点均值=0）确实非零，H0 为假，此时拒绝 H0 是正确拒绝（功效/检出），**根本不是第一类错误**；反之，若 H0 为真，拒绝 H0 才是第一类错误，而此时参考均值区间“证明非零”在逻辑上不可能成立。原句把“非零”当成 FPR 的许可条件，方向写反。
3. **参考均值区间不能证明真值等于零或非零**：参考均值 95% t 区间包含零，只说明在当前参考种子与 MC 误差下不能排除零，**不能证明真实生成期望等于零**；参考均值区间不含零，也不能证明原假设为真或为假（仍有抽样误差、模型/DGP 设定误差与多重比较问题）。把“区间含零/不含零”当作原假设真值的逻辑证明，是把“未拒绝”误当“证明为真”、把“拒绝”误当“证明为假”。
4. **因此仍不足以把收益端点零值拒绝率直接解释为 FPR**：本轮收益端点的零均值未被证明；即使参考均值区间不含零，也不能据此把零值拒绝率改称 FPR。只有先明确 DGP 下原假设为真（例如理论构造保证零均值、或明确指定的零假设模型），才能使用 FPR 语言；否则统一称**零值拒绝率**，并同时报告**区间含零比例**（互为补集）与方向分解。

### 2.3 正确表述（v2.1 口径）

- **三层概念必须分开**：
  - **零值拒绝率**：100 个种子上，每个种子对“端点=0”的 95% block bootstrap 区间是否排除 0 的比例（本报告主口径；正拒绝=下界>0，负拒绝=上界<0，双侧=两端排除 0）。
  - **区间含零比例**：1 − 双侧零值拒绝率；与拒绝率互为补集，不是两份独立证据。
  - **DGP 下的原假设**：该端点在无信号 DGP 中的真实生成期望是否为 0。收益端点无理论零均值（换手、最低佣金、现金闲置、整手取整等会造成期望差）；参考均值 95% CI 含零/不含零只是有限精度证据，不能证明原假设真值。
- **IC 端点**：在无信号 DGP 的生成机制下，IC 差的理论期望为 0；若该原假设成立，可使用 FPR/覆盖率语言，但仍须注明这是 DGP 假设与有限样本，不能由单次数据事后“证明”；仍统一报告方向性分解与区间含零比例。
- **收益端点**：统一称“零值拒绝率”与“区间含零比例”；**不称 FPR/误报率**，除非明确限定相应原假设为真。参考均值区间包含零不能证明真值等于零，也不含零不能证明原假设为真/假。

### 2.4 对 v1 null L=6 数字的具体订正（旧报告第 76 行）

旧报告笼统称“Wilson 区间包含 5%”不成立。按 `reports/synthetic_v2/tables/p0_2_null_directional_rejection.csv`（L=6，n=100，双侧零值拒绝）复算：

| 对照（净收益差） | 双侧零值拒绝 | Wilson 95% 区间（精确） | 是否包含 5% |
|---|---:|---|---|
| D−C | 6/100 = 6% | [2.7786%, 12.4768%]（0.027786124, 0.124768154） | 包含 5% |
| C−A | 12/100 = 12% | [6.9994%, 19.8121%]（0.069994064, 0.198120994） | **不包含 5%** |
| B−A | 14/100 = 14% | [8.5263%, 22.1372%]（0.085263437, 0.221371882） | **不包含 5%** |

- **后两项不含 5%**：C−A 与 B−A 的 Wilson 下界高于 5%；只有 D−C 的区间包含 5%。这只能说明在无信号合成市场中这两个对照的零值拒绝率估计高于 5% 名义水平，**仍不足以解释为 FPR/误报率**（原假设真值未证明；Wilson 区间是拒绝率的有限样本区间，不是 FPR 校准证明）。
- 数值由 `scripts/build_v2_1_report_tables.py` 自动复算并断言（`report_table_checks.json` 的 `v1_null_wilson_L6`）；v2.1 主报告 §3.4、§10 及 `STATUS_v2_1.md` 均已使用订正表述。

## 3. 勘误条目二：输入清单计数——900 正式、200 参考、170 试跑必须区分

- **900 份正式**：正式协议 **100 个不同评价种子**（3101–3200）× **9 个条件** = **900 条正式记录**（900 条有效 raw）；这是 P1 的主要评估样本。同一评价种子在 9 个条件间共享基础路径，900 条正式记录不是 900 个独立样本。
- **200 份参考**：独立 null 参考种子（4001–4200）= 200 条；与上述 100 个评价种子无重叠；只用于参考均值/参考精度敏感性，**不是** 900 份正式的一部分。
- **1100 份正式分析清单**：`reports/synthetic_v2/tables/v2_formal_analysis_identity.json` 的 `inputs.n_files = 1100`，实际为 **900 份正式 + 200 份参考**（路径分别位于 `runs/synthetic_v2/formal_3101_3200_v1/raw/` 与 `runs/synthetic_v2/reference_null_4001_4200_v1/raw/`）；其 `aggregate_validation` 记录评估 900 条（`n_expected=900`、`n_valid=900`）与参考 200 条（`seed_sets.reference.n_records=200`）。旧报告 §5.2 中“绑定 900 个输入 raw SHA-256 清单”不准确，正确为 1100 个输入（900 正式 + 200 参考），但统计口径仍区分 900 评估与 200 参考。
- **170 份试跑**：pilot 10 个种子（3001–3010）× 17 条件 = 170 条；`reports/synthetic_v2/tables/v2_pilot_analysis_identity.json` 的 `inputs.n_files = 170`，是**单独的分析清单**，不并入 900 正式或 200 参考。
- **核对结果**：实际 raw JSON 文件数 formal/reference/pilot = 900/200/170；1,270 个 payload（1100 + 170）的 bytes 与 SHA-256 与清单全部一致；见 `scripts/build_v2_1_report_tables.py` 与 `report_table_checks.json` 的 `input_counts` / `assertions`（本项目 v2.1 运行结果：1,270/1,270 payload 校验通过）。
- **规范写法**：报告、状态与摘要中写“**正式 900、参考 200、试跑 170**”；不得写“900 条含参考”“1100 条正式”或把 170 试跑并入正式统计。`v2_formal_analysis_identity.json` 的 1100 是 formal analysis 清单含参考输入的总数，不等于 900。
- **v2.1 不重训**：上述 900/200/170 输入均来自 v2 冻结快照与旧指纹 `6db2be67…`；v2.1 未重训、未改写 raw，仅核对清单与引用口径。

## 4. 影响范围（只解释文字与清单计数，不改研究口径）

- **不改变**：DGP 机制/版本、冻结强度/alpha、9 条件、20 个端点、主端点定义（线性 `ic_C`/`ret_C_minus_A`；非线性 `ic_D_minus_C`/`ret_D_minus_C`/`ret_D_minus_A`）、L=6 主块长、10,000 次 bootstrap、bootstrap RNG 偏移、种子集合、方向性/双侧/含零定义、旧 raw、旧统计表、旧结果、旧判定、旧协议锁。
- **只改变/澄清**：① 收益端点零值拒绝率与 FPR 的解释文字；② v2 分析清单输入计数（1100 = 900 正式 + 200 参考；170 pilot 单独）；③ 报告/状态中相关表述与引用。
- **不修改锁定文件**：`docs/SYNTHETIC_V2_PROTOCOL.md`、`reports/synthetic_v2_protocol_lock.json`、`configs/synthetic_v2.json`、旧报告/旧表/旧 raw/旧快照均保持原字节；`验收1228/` 只读。
- **v2.1 报告同步订正**：`reports/synthetic_v2_1/main_report.md` §3.4（Wilson/FPR 与三层概念）、§3.6（输入清单）、§5.2/§5.3（80% 精确范围与结构先验）、§10（发现收窄）；`reports/synthetic_v2_1/STATUS_v2_1.md` 与根 `STATUS.md` 顶部 v2.1 节同步。旧 v2 文档保留为历史版本，解释冲突时以本勘误与 v2.1 报告为准。
- **80% 检出率范围**（报告订正，非协议条款变更）：预先指定的线性 C 排序（`ic_C`）、C−A 收益（`ret_C_minus_A`）及非线性 D−C 排序（`ic_D_minus_C`）、D−C 收益（`ret_D_minus_C`）、D−A 收益（`ret_D_minus_A`）的正向检出率，均没有一档的 Wilson 95% 下界达到 80%；结构先验对照（非线性最高档 C2−C IC 100% [96.3%,100%]、净收益 93% [86.3%,96.6%]；线性最高档 B IC 91% [83.8%,95.2%]）另列，不与主端点混同。

## 5. 复算与验证命令

```powershell
Set-Location -LiteralPath 'F:/量化/QuantLab'
.venv/Scripts/python.exe scripts/build_v2_1_report_tables.py
```

- 成功输出应包含：`direction cells checked: 60/60; mismatches: 0`、`legacy v2 report recheck: cells=60, mismatches=4 (expected 4)`、`all_assertions_passed: True`、`PASS`；具体断言条数与逐项细节以 `reports/synthetic_v2_1/tables/report_table_checks.json` 的 `assertions`/`assertions_total` 为准；对应证据 `report_table_checks.json`、`reports/synthetic_v2_1/report_mismatches_v2_1.csv`（0 行）、`reports/synthetic_v2_1/old_report_mismatches_v2_1_recheck.csv`（4 行）。
- 旧证据哈希、900/200/170 与 1,270 payload 校验、v1 Wilson 值均由脚本断言；详细字段见 `report_table_checks.json`。

## 6. 相关文件

- 锁定协议（只读）：`docs/SYNTHETIC_V2_PROTOCOL.md`
- 锁定：`reports/synthetic_v2_protocol_lock.json`、`freezes/synthetic_v2-protocol.json`
- v2.1 主报告：`reports/synthetic_v2_1/main_report.md`（§3.4、§3.6、§5.2、§5.3、§10）
- 自动核对：`scripts/build_v2_1_report_tables.py`、`reports/synthetic_v2_1/tables/report_table_checks.json`
- 输入身份：`reports/synthetic_v2/tables/v2_formal_analysis_identity.json`（1100）、`v2_pilot_analysis_identity.json`（170）
- 旧验收差异：`验收1228/report_mismatches.csv`（只读，4 行）

