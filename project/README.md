<div align="center">
  <img src="docs/screenshots/desktop-home.png" alt="拾集 RUC 桌面端首页：暖纸色与人大红交织的校刊编辑感版面" width="100%" />
</div>

<br/>

<div align="center">

# 拾集 RUC

### 让好物，在校园里再走一程

**中国人民大学校园二手交易平台 · 课程设计项目**

学号 + 密码登录　·　积分模拟交易　·　从发布、议价、托管、交接到评价的完整二手平台闭环

[![React 19](https://img.shields.io/badge/React-19-9b1c2c?style=flat-square&logo=react&logoColor=white)](#技术栈)
[![TypeScript](https://img.shields.io/badge/TypeScript-7-3a4a5c?style=flat-square&logo=typescript&logoColor=white)](#技术栈)
[![Express 5](https://img.shields.io/badge/Express-5-221c17?style=flat-square&logo=express&logoColor=white)](#技术栈)
[![SQLite](https://img.shields.io/badge/node%3Asqlite-SQLite-4e6a55?style=flat-square&logo=sqlite&logoColor=white)](#技术栈)
[![Vite 8](https://img.shields.io/badge/Vite-8-ae8547?style=flat-square&logo=vite&logoColor=white)](#技术栈)
[![Tests 24/24](https://img.shields.io/badge/API%20tests-24%2F24%20passed-4e6a55?style=flat-square)](#测试与质量)

</div>

> **课程设计 / 教学演示，不代表中国人民大学官方。** 站内姓名、学号、聊天、订单与纠纷均为虚构的课程演示数据；积分不可充值、提现或转让；商品图片为免费图库示意图，仅用于课程展示。

---

## 目录

- [项目简介](#项目简介)
- [亮点](#亮点)
- [功能全景](#功能全景)
- [截图画廊](#截图画廊)
- [演示账号](#演示账号)
- [快速开始](#快速开始)
- [核心机制](#核心机制)
- [架构与目录](#架构与目录)
- [测试与质量](#测试与质量)
- [设计说明](#设计说明)
- [已知限制与后续方向](#已知限制与后续方向)
- [素材来源与授权](#素材来源与授权)
- [文档索引](#文档索引)

---

## 项目简介

**拾集 RUC** 是一套面向中国人民大学校园场景的二手交易 Web 应用。它没有停在“商品列表 + 下单按钮”的演示层面，而是把校园里一件闲置真正会经历的全过程做完整：

> 发布闲置 → 管理员审核 → 上架 → 搜索 / 收藏 / 聊一聊 → 出价或直接兑换 → 支付并冻结积分 → 卖家输入 6 位交接码 → 买家确认收货（或 72 小时后自动确认）→ 平台按 2% 收取手续费、余款结算给卖家 → 双向评价；中途还可以取消、退款、发起售后，由管理员仲裁。

“拾集”取“拾起、汇集”之意，也呼应“实事求是，物尽其用”。视觉上以**暖纸色 + 人大红 + 衬线标题**构造校刊编辑感，而非通用的 SaaS 模板；交互上以**学号 + 密码**登录、**积分**计价、**复式账本**记账，让“信任”成为可被代码验证的东西。

项目按课程设计规模完成：**23 个账号、36 件商品、10 笔覆盖全部状态的订单、24 张数据表、70 个 REST 路由、24 个后端集成测试**，并准备了可重复重置的种子数据与一键演示脚本。

## 亮点

| | 亮点 | 说明 |
|---|---|---|
| 01 | **一条真正走通的交易主链路** | 待支付 → 待交接 → 待确认 → 已完成；另有取消、退款、纠纷仲裁分支。15 分钟支付超时、72 小时自动确认、2% 手续费、6 位交接码、双向评价，均有实现与测试。 |
| 02 | **可审计的积分复式账本** | 所有余额只经 `postTransfer()`：每笔 `transfer` 的 `Σdelta = 0`，`available / frozen ≥ 0`；`mint` 为负（累计发行）、`fee` 为正（累计手续费）。种子账本 `43,779 + 768 + (−44,560) + 13 = 0`。 |
| 03 | **并发与幂等不是口号** | 同一商品并发下单只成功 1 人（事务内状态校验 + 部分唯一索引 `idx_orders_one_active` 兜底）；重复支付被拒、重复确认幂等返回、不重复结算。API 测试真实发起并发请求验证。 |
| 04 | **像一本校刊的界面** | 暖纸色 `#f4efe6`、人大红 `#9b1c2c`、Noto Serif SC 衬线大标题、编号章节、小印章、编辑感留白；36 张本地商品图 + 6 张编辑图；覆盖 390–1440 宽度。 |
| 05 | **不是摆设的管理后台** | 独立后台布局：仪表盘（8 项指标 / 7 日趋势 / 分类与校区分布）、商品审核、用户管理、订单、纠纷仲裁、举报处理、审计日志、公告与分类运营配置。 |
| 06 | **真实可复现的种子与测试** | `npm run reset` 可重复重建 23 用户 / 36 商品 / 10 订单；`verify-seed` 482 项断言；`npm test` 24/24；Playwright E2E 7 个 spec / 22 个用例全过；QA 实测结果见 [TEST_REPORT](docs/TEST_REPORT.md)。 |

## 功能全景

| 模块 | 能力 |
|---|---|
| **用户端 · 逛与找** | 首页（公告、分类、精选、毕业季专区、求购墙、最新上架、信任说明、发布 CTA）；逛闲置（关键词、8 分类、4 校区、成色、交易方式、积分区间、排序、分页、URL 同步、筛选抽屉）；商品详情（图集与放大、卖家卡、关注、收藏、举报、相关推荐、交易信息）；求购墙；用户主页；规则页；404。 |
| **交易核心** | 发布 / 编辑 / 草稿 / 提交审核 / 驳回原因 / 下架 / 重新上架 / 删除；购买（余额预检、积分托管说明）；出价（发起、接受、拒绝、撤回、失效）；订单（待支付、待交接、待确认、已完成、已取消、已退款、纠纷处理中）；6 位交接码（仅买家可见）；确认收货；双向评价（每方每单一次、1–5 星 + 标签 + 文字）；取消与全额退款；售后纠纷（管理员退款 / 放款）。 |
| **社交沟通** | 商品会话私信（按商品建立、未读计数、快捷回复、4.5 秒轮询）；通知中心（订单、报价、审核、评价、纠纷、举报、积分、私信，支持单条 / 全部已读与深链）；收藏；关注；求购帖（发布 / 编辑 / 标记已收到 / 关闭）。 |
| **积分体系** | 注册礼 2000 积分；每日签到 +10（连续天数、幂等、上海时区）；2% 手续费（`floor` 向下取整）；可用 / 冻结账户；逐笔流水与余额；管理员调分（正 / 负）；账本审计。 |
| **运营后台** | 仪表盘（学生数、在售、待审、订单、待仲裁、待处理举报、流通积分、累计手续费）；近 7 日趋势；商品审核（通过 / 驳回并填写原因）；用户管理（禁用 / 启用 / 调分）；订单查询；纠纷仲裁（退款 / 放款）；举报处理（含下架）；审计日志；公告与分类管理。 |
| **质量与数据** | 24 个 API 集成用例；7 个 Playwright spec / 22 个 E2E 用例；482 项种子一致性断言；180 项 API 冒烟断言；`npm run reset` 事务化重置；账本实时审计。 |

## 截图画廊

> 以下均为真实运行截图（QA 使用 Edge 实测落盘，位于 `docs/screenshots/`）。桌面视口 1440×960，移动视口 390×844（共 29 张 PNG，14.7 MB）。

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/desktop-login.png" alt="登录页：左侧图书馆影像，右侧演示账号一键体验" /><br/><sub><b>登录</b> · 学号 + 密码，以及买家、卖家、管理员三个演示账号一键体验</sub></td>
    <td width="50%"><img src="docs/screenshots/desktop-listing-detail.png" alt="商品详情页：图集、价格、卖家与托管提示" /><br/><sub><b>商品详情</b> · 图集、积分价、卖家卡、立即兑换 / 出价 / 聊一聊 / 收藏 / 举报</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/desktop-order-detail.png" alt="订单详情页：待交接订单与 6 位交接码" /><br/><sub><b>订单详情</b> · 待交接状态、6 位交接码、进度条、时间线与售后入口</sub></td>
    <td width="50%"><img src="docs/screenshots/desktop-points.png" alt="积分明细页：可用、冻结、签到与积分规则" /><br/><sub><b>积分明细</b> · 可用 / 冻结、累计流入 / 使用、连续签到与规则说明</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/desktop-messages.png" alt="消息页：会话列表与聊天窗口" /><br/><sub><b>消息</b> · 按商品建立的会话、未读、快捷回复与商品上下文卡片</sub></td>
    <td width="50%"><img src="docs/screenshots/desktop-admin-dashboard.png" alt="管理后台仪表盘：指标、趋势与待审队列" /><br/><sub><b>管理后台</b> · 8 项核心指标、7 日趋势、分类 / 校区分布、待审队列</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/desktop-browse.png" alt="逛闲置页：筛选、排序与商品网格" /><br/><sub><b>逛闲置</b> · 分类、校区、成色、交易方式、积分区间、排序与空状态</sub></td>
    <td width="50%"><img src="docs/screenshots/desktop-admin-disputes.png" alt="管理后台纠纷处理页" /><br/><sub><b>纠纷处理</b> · 查看争议订单与理由，仲裁「退款」或「放款」，写入审计日志</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="30%"><img src="docs/screenshots/mobile-home.png" alt="移动端首页 390 宽" /><br/><sub><b>移动端 · 首页</b></sub></td>
    <td width="30%"><img src="docs/screenshots/mobile-browse.png" alt="移动端逛闲置 390 宽" /><br/><sub><b>移动端 · 逛闲置</b></sub></td>
    <td width="30%"><img src="docs/screenshots/mobile-order-detail.png" alt="移动端订单详情 390 宽" /><br/><sub><b>移动端 · 订单详情</b></sub></td>
  </tr>
</table>

> 更多界面与逐页解说见 [课程设计报告](docs/课程设计报告.pdf) 第 5 章；完整截图索引见 [TEST_REPORT](docs/TEST_REPORT.md)。

## 演示账号

| 角色 | 姓名 / 昵称 | 登录 ID（学号） | 密码 | 种子状态速览 | 适合演示 |
|---|---|---|---|---|---|
| **买家体验** | 林知夏 / 知夏 | `2023200123` | `ruc123456` | 可用 **1,080** · 冻结 **360**；2 笔订单：待交接 `#9` JBL 音箱（交接码 `382615`）、已完成 `#1` 索尼 XM4（双评 5★）；今日未签到（连续 3 天）；收到 1 条待回报价 | 首页 → 详情 → 下单 / 出价 → 待交接交接码 → 确认收货 → 评价；积分流水与签到 |
| **卖家体验** | 陈屿 / 陈屿 | `2024100567` | `ruc123456` | 可用 **2,638** · 冻结 **0**；在售 5 件、待交接 `#9`、纠纷中 `#5`（Kindle）；收到 3 条待回报价；今日已签到（连续 5 天） | 我的商品 → 报价管理 → 输入交接码 `382615` → 纠纷订单 → 积分流水 |
| **管理后台** | 平台管理员 / 拾集小管家 | `admin` | `admin123456` | 0 / 0（管理员不参与积分交易）；待审核 3 件、待仲裁 1 件、待处理举报 3 件；审计日志 8 条 | 仪表盘 → 商品审核 → 纠纷仲裁 → 举报处理 → 用户 / 订单 / 审计 / 运营配置 |

- 其余 20 个学生种子账号密码均为 `ruc123456`，学号与人物关系见 [SEED_DATA.md](docs/SEED_DATA.md) §3.4。
- 以上均为**课程模拟账号**，不是学校统一身份认证账号；“校园认证”为演示标记，未连接真实学籍系统。
- 种子里的“待支付”订单 `#10`（富士 X100F，1380 积分）有效期 = reset 后 45 分钟（常规下单为 15 分钟）；“待确认”订单 `#8` 将在交接后 72 小时自动确认。**建议现场演示前执行一次 `npm run reset`**，让时间与余额回到初始状态。

## 快速开始

**环境要求**：Node.js **≥ 22.5**（使用内置 `node:sqlite`，无需安装原生模块或外部数据库）；npm；首次安装依赖需联网。E2E 使用本机 Microsoft Edge（Playwright `channel: 'msedge'`）。

```bash
# 1. 安装依赖
npm install

# 2. 重建种子数据（清空业务表并写入 23 用户 / 36 商品 / 10 订单；建议先停掉占用数据库的 API 进程）
npm run reset

# 3. 开发模式：Vite 5173 + API 3000（已配置 /api 与 /uploads 代理）
npm run dev
#    打开 http://127.0.0.1:5173
```

**生产模式**（单端口提供页面 + API）：

```bash
npm run build
npm start          # http://127.0.0.1:3000
```

**测试与校验**：

```bash
npm test             # Vitest 后端集成测试：24 个用例，独立临时数据库
npm run test:e2e     # Playwright 端到端（Edge）：自动 build，在 127.0.0.1:3100 启动独立服务
npm run typecheck    # tsc --noEmit
npx tsx scripts/verify-seed.ts     # 种子 482 项一致性断言（需先 reset）
npx tsx scripts/check-maintenance.ts   # 验证维护任务不会立刻改动种子订单
```

**可选环境变量**（见 [`.env.example`](.env.example)；项目不会自动加载 `.env`，请在启动进程的环境中设置）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `PORT` | `3000` | API / 生产静态站点端口 |
| `APP_DB_PATH` | `./data/app.db` | SQLite 数据文件路径 |
| `APP_DATA_DIR` | `./data` | 数据目录（数据库、上传目录的默认父目录） |
| `APP_UPLOAD_DIR` | `./data/uploads` | 用户上传图片目录 |
| `COOKIE_SECURE` | `false` | 仅 HTTPS 部署时设为 `true` |

**数据与文件**：

- `data/app.db` —— SQLite 业务库（WAL 模式，24 张表）；`data/uploads/` —— 用户上传图片。两者都在 `.gitignore` 中，由 `npm run reset` / 首次启动自动生成。
- `public/images/items/`（36 张商品图）与 `public/images/editorial/`（6 张编辑图）随仓库提交，种子依赖它们存在。
- 首次启动时若库为空会自动写入种子（`seedIfEmpty`）；`npm run reset` 则清空并重写，可反复执行。
- 所有种子时间相对 reset 时刻生成；若演示拖过 45 分钟，待支付订单 `#10` 会被维护任务自动取消（商品回到在售），重新 `reset` 即可恢复。详见 [SEED_DATA.md](docs/SEED_DATA.md) §6.3。

## 核心机制

### 1. 订单状态机

7 个状态、10 条有向迁移：主链路 4 个正向状态，另设取消、退款、纠纷分支。完整迁移图见 [`docs/report/assets/diagrams/state-machine.png`](docs/report/assets/diagrams/state-machine.png)。

```mermaid
flowchart LR
    P["待支付<br/>pending_payment"] -->|"支付 · 冻结积分"| H["待交接<br/>pending_handover"]
    H -->|"卖家输入 6 位交接码"| C["待确认<br/>pending_confirm"]
    C -->|"买家确认 / 72h 自动"| D["已完成<br/>completed"]
    H -->|"买家直接确认收货"| D
    P -->|"取消 / 15 分钟超时"| X["已取消<br/>cancelled"]
    H -->|"双方取消 · 全额退款"| X
    H -.->|"发起售后"| S["纠纷处理中<br/>disputed"]
    C -.->|"发起售后"| S
    S -->|"管理员仲裁退款"| R["已退款<br/>refunded"]
    S -->|"管理员仲裁放款 · 扣 2% 手续费"| D
```

| 动作 | 触发者 | 积分与商品 | 依据 |
|---|---|---|---|
| 下单 | 买家 | 未动积分；订单 `pending_payment`，商品 `reserved`；15 分钟内需支付；该商品其它待回报价置为失效 | `POST /api/orders` |
| 支付 | 买家 | 冻结 `amount`：可用 → 冻结；生成 6 位交接码（**仅买家可见**）；订单 `pending_handover` | `POST /api/orders/:id/pay` |
| 交接 | 卖家 | 输入买家出示的 6 位码；订单 `pending_confirm`；写入 `auto_confirm_at = now + 72h` | `POST /api/orders/:id/handover` |
| 确认收货 | 买家 | 结算：冻结 → 卖家可用 `+sellerReceives` + 系统 `fee`；订单 `completed`，商品 `sold`；重复确认幂等 | `POST /api/orders/:id/confirm` |
| 取消 / 超时 | 买卖双方 / 维护任务 | `pending_payment` 直接取消（未动积分）；`pending_handover` 全额退回冻结；商品回 `active` | `POST /api/orders/:id/cancel`；`runOrderMaintenance()` |
| 自动确认 | 维护任务 | `pending_confirm` 且 `auto_confirm_at ≤ now`：按正常结算并完成 | `runOrderMaintenance()`，每 20 秒 + 读取前先跑 |
| 售后 | 买卖双方 | 仅 `pending_handover` / `pending_confirm`；订单转 `disputed`、冻结保留 | `POST /api/orders/:id/dispute` |
| 仲裁 | 管理员 | 退款：冻结 → 买家可用，商品回 `active`；放款：按正常结算给卖家（扣 fee），商品 `sold` | `POST /api/admin/disputes/:id/resolve` |

**设计取舍**：所有状态检查、订单 / 商品更新、积分流水、`order_events` 时间线与通知均放在**同一个 SQLite 事务**（`BEGIN IMMEDIATE`，嵌套用 `SAVEPOINT`）。条件 `UPDATE ... WHERE status = ?` 校验 `changes === 1`；订单表的部分唯一索引 `idx_orders_one_active` 只覆盖 `pending_payment / pending_handover / pending_confirm / disputed` 四个活跃状态，既防超卖，又允许同一商品在取消 / 退款 / 售出后继续成交。

### 2. 积分复式记账

**规则**：`fee = floor(amount × 2%)`，`sellerReceives = amount − fee`。以一笔 **300 积分** 的订单为例：`fee = 6`，`sellerReceives = 294`。

| 阶段 | `kind` | 分录（delta） | Σdelta | 结果 |
|---|---|---|---|---|
| ① 支付冻结 | `freeze` | 买家 · 可用 **−300**；买家 · 冻结 **+300** | 0 | 积分进入平台托管，卖家还拿不到 |
| ② 确认结算 | `release` | 买家 · 冻结 **−300**；卖家 · 可用 **+294**；系统 · 手续费 **+6** | 0 | 托管释放；平台收 2% |
| 取消 / 仲裁退款 | `refund` | 买家 · 冻结 **−300**；买家 · 可用 **+300** | 0 | 原路退回，不动卖家 |
| 注册礼 | `grant` | 新用户 · 可用 **+2000**；系统 · `mint` **−2000** | 0 | 发行积分 |
| 每日签到 | `checkin` | 用户 · 可用 **+10**；系统 · `mint` **−10** | 0 | 发行积分 |
| 管理员调分 | `admin_adjust` | 目标用户 ±N；系统 · `mint` ∓N | 0 | 可增可减，余额不足拒绝 |
| 仲裁放款 | `release` | 同正常结算（如 320 → fee 6 / 卖家 314） | 0 | 与普通成交一致 |

**符号约定**：`mint` 是**负数**（累计发行，contra account）；`fee` 是**正数**（累计手续费收入）。因此恒等式为：

```text
Σ用户可用 + Σ用户冻结 + mint + fee = 0
```

**种子账本实测**：`43,779 + 768 + (−44,560) + 13 = 0`，`auditLedger().balanced === true`。其中 `mint = −44,560`（22 × 2000 注册礼 + 56 × 10 签到），`fee = 13`（XM4 12 + 台灯 1；36 积分的《新闻学概论》手续费为 0，省略 fee 分录）。

**唯一写入口** `server/ledger.ts` 的 `postTransfer()`：

```ts
const sum = entries.reduce((acc, e) => acc + e.delta, 0);
if (sum !== 0) throw new Error(`积分复式记账不平衡：${sum}`);
// 事务内写 point_transfers → point_ledger → 更新 point_accounts / point_system_accounts
// 用户 available / frozen 不得为负（HttpError 400 · INSUFFICIENT_POINTS）
```

- 每条分录记录 `balance_after`，账户余额 = 该用户最后一条流水的 `balance_after`；禁止直接 `UPDATE point_accounts`。
- `point_ledger` 有 `UNIQUE(transfer_id, account_key)`，`point_transfers` 以 UUID 为主键；`auditLedger()` 按 `transfer_id` 分组核对 `SUM(delta) <> 0` 的异常流水，并核对全局守恒。
- 302 / 300 等所有金额在 `orders.fee_points / seller_receives`、`point_transfers` 与 `point_ledger` 中互相可对账。

### 3. 关键风控

| 风险 | 机制 | 落点 |
|---|---|---|
| **并发超卖**：两人同时买同一件 | 事务内校验商品 `active` 与是否存在活跃订单；`orders` 表部分唯一索引兜底；冲突统一 409 | `services/orders.ts`、`schema.sql`（`idx_orders_one_active`） |
| **重复支付 / 重复确认** | 事务内检查当前状态 + 条件更新；`confirm` 在已完成时直接返回当前订单（幂等，不重复结算）；重复 `pay` 返回 409 | `payOrder` / `confirmOrder` |
| **余额写错 / 透支** | 余额只经 `postTransfer`；分录和为 0 校验；`available / frozen ≥ 0` + 表级 `CHECK` 双保险；缺额提示 400 `INSUFFICIENT_POINTS` | `ledger.ts` |
| **支付后长期悬空** | 15 分钟支付超时自动取消并释放商品；维护任务 20 秒轮询 + 所有读取 / 操作前先跑 `runOrderMaintenance()` | `orders.ts`、`index.ts` |
| **交接后买家不确认** | 交接时写 `auto_confirm_at = now + 72h`；到期自动确认并结算，写入 `auto_completed` 事件与通知 | `runOrderMaintenance()` |
| **交接码泄露** | 交接码仅买家视角返回（卖家始终为 `null`）；错误交接码 400 且状态不变；仅卖家可提交 | `presenters.ts`、`handoverOrder` |
| **越权访问** | `requireAuth` 401 / `requireAdmin` 403；订单、会话、报价、求购等资源级归属校验，越权按 404；非管理员调后台接口 403 | `auth.ts` + 各路由 |
| **违规商品与纠纷** | 发布先审后上架（`pending → active / rejected`）；编辑在售商品需重审；举报 → 管理员处理 / 下架；纠纷由管理员选择退款或放款 | `admin.ts`、`services/orders.ts` |
| **管理动作不可追溯** | 审核、驳回、禁用、调分、仲裁、举报处理、公告 / 分类变更等均写 `audit_logs`（管理员、动作、目标、摘要、时间） | `logAudit()`、`/admin/audit` |
| **口令与会话** | `scrypt` + 16 字节随机盐 + `timingSafeEqual`；会话令牌 32 字节随机、仅存 SHA-256；Cookie `HttpOnly`、`SameSite=Lax`、30 天；禁用账号立即销毁其全部会话 | `auth.ts` |
| **上传滥用** | MIME + 扩展名白名单（jpeg/png/webp/gif）；单张 ≤ 5 MB；随机文件名；本地 `/uploads` 静态服务 | `routes/catalog.ts`、`multer` |
| **签到刷分** | `checkins(user_id, date)` 主键 + 事务；当日重复签到返回 `awarded: 0`，不重复发放 | `trade.ts`、`schema.sql` |
| **SQL 注入 / XSS** | 全部参数化预编译语句；React 默认转义文本，不注入 HTML；统一安全响应头（`nosniff`、`SAMEORIGIN`、`Referrer-Policy`） | `db.ts`、`app.ts` |

### 4. 审核 · 举报 · 权限 · 审计 · 签到

- **审核**：发布默认进入 `pending`；管理员 `approve`（`published_at = now`）或 `reject`（必填 2–200 字原因，卖家可修改后重新提交）。在售商品被编辑后重新进入 `pending` 待审。种子中有 3 件待审、1 件驳回（虚拟网课 / 版权风险）。
- **举报**：登录用户可举报商品或用户（7 类原因 + 说明）；同一举报者对同一目标仅可有一条 `pending` 举报。管理员 `resolve`（可同时下架商品）或 `dismiss`，处理结果通知举报人 / 卖家并写审计。种子里 5 条举报，3 条待处理。
- **权限**：三种视角——游客（`optionalAuth` 可浏览公开内容）、学生（`requireAuth`）、管理员（`requireAdmin`）。前端路由守卫 `RequireAuth` / `RequireAdmin` 仅用于体验，真正的权限判断全部在服务端完成。
- **审计**：`audit_logs` 记录 8 类管理动作；后台审计页按时间倒序展示操作者、动作、目标与摘要；种子预置 8 条（`listing.approve ×3`、`listing.reject`、`dispute.refund`、`report.takedown`、`report.dismiss`、`announcement.create`）。
- **签到**：每日 +10 积分，按 `Asia/Shanghai` 日期计算；`checkins` 主键防重复；返回今日是否已签、连续天数与近 7 天记录。知夏连续 3 天（今天未签，可现场点）；陈屿连续 5 天（今天已签）；维桢 7 天。
- **通知**：订单、报价、审核、评价、纠纷、举报、积分、私信等事件均生成站内通知，带深链（订单详情 / 报价页 / 商品详情 / 后台页）；未读徽标由 `/api/me/badges` 汇总，支持单条已读与全部已读。

## 架构与目录

### 总体架构

![拾集 RUC 总体架构：React 19 SPA → Express 5 模块化单体 → SQLite 本地数据层](docs/report/assets/diagrams/architecture.png)

**模块化单体**：一个 Node.js 进程同时提供 REST API 与构建后的前端静态资源；没有外部数据库、缓存、消息队列或第三方鉴权服务，`npm install` 后即可在本机完整运行。分层与边界：

- **表现层**：React 19 SPA，按「逛与找 / 我的拾集 / 运营后台 / 设计系统」组织；`src/lib/api.ts` 统一封装 JSON 请求与错误；`AuthProvider` 维护登录态与未读徽标。
- **应用层**：Express 5 路由按域拆分为 `auth`、`catalog`、`trade`、`admin` 四个路由模块（`server/app.ts` 统一挂载 `/api`，统一错误处理），领域逻辑沉淀在 `services/orders.ts`、`services/trade-offers.ts`、`ledger.ts`、`presenters.ts`。
- **数据层**：`node:sqlite`（`DatabaseSync`）直连 `data/app.db`，`transaction()` 封装 `BEGIN IMMEDIATE` / 嵌套 `SAVEPOINT`；`PRAGMA foreign_keys = ON` + WAL；24 张表、外键与 CHECK、部分唯一索引兜底并发。
- **维护任务**：`startOrderMaintenance(20s)` 定时处理支付超时与自动确认；所有订单读取 / 操作前也先调用 `runOrderMaintenance()`，避免只依赖定时器。

### 技术栈

| 层 | 选型 | 用途与说明 |
|---|---|---|
| 前端框架 | **React 19** · **React Router 7** · **TypeScript 7** | 30 个页面组件；路由守卫；全量类型共享 `shared/types.ts` |
| 构建与样式 | **Vite 8** · **Tailwind CSS 4** | 开发代理 `/api`、`/uploads` → 3000；自定义 `@theme` 设计令牌；构建到 `dist/` |
| UI 细节 | **lucide-react** · **sonner** | 线性图标；轻量 toast；无重型组件库 |
| 后端 | **Express 5** · **Zod 4** · **multer 2** · **cookie-parser** · **tsx** | 路由 / 校验 / 上传 / Cookie 解析；开发与生产均用 `tsx` 直接运行 TypeScript |
| 数据库 | **node:sqlite**（Node ≥ 22.5 内置） | 零原生编译；参数化 SQL；WAL；事务与 savepoint |
| 测试 | **Vitest 5** · **supertest** · **Playwright**（Edge） | 24 个 API 集成用例；浏览器级 E2E；独立测试库与 `.e2e` 数据目录 |
| 工程 | **TypeScript `tsc --noEmit`** · **concurrently** · **dayjs** | 类型检查；并行启动 API 与 Vite；日期处理 |

### 数据表（24 张）

| 域 | 表 |
|---|---|
| 账号与权限 | `users`、`sessions` |
| 商品与内容 | `categories`、`listings`、`listing_images`、`favorites`、`follows`、`wanted_posts` |
| 交易主链路 | `offers`、`orders`、`order_events`、`disputes`、`reviews` |
| 沟通 | `conversations`、`messages` |
| 积分账本 | `point_accounts`、`point_system_accounts`、`point_transfers`、`point_ledger`、`checkins` |
| 治理与运营 | `reports`、`notifications`、`announcements`、`audit_logs` |

核心 ER 关系（10 张核心表 + 14 张附属表）见 [`docs/report/assets/diagrams/er.png`](docs/report/assets/diagrams/er.png)；字段级定义以 [`server/schema.sql`](server/schema.sql) 为准。

### 目录结构

```text
.
├─ README.md                    项目首页（本文件）
├─ docs/                        契约、种子说明、测试报告、课程设计报告、答辩 PPT、演示脚本
│  ├─ CONTRACT.md               后端与数据契约（API / 状态机 / 账本 / 权限 / 验收清单）
│  ├─ FRONTEND_CONTRACT.md      前端契约与设计规范（视觉 / 路由 / 页面职责）
│  ├─ SEED_DATA.md              种子统计、演示路线、图片授权、验证记录
│  ├─ TEST_REPORT.md            QA 的 E2E / 视觉 / 缺陷跟踪报告
│  ├─ DEMO_SCRIPT.md            5 分钟现场演示脚本（含备用路径与应急）
│  ├─ 课程设计报告.pdf           A4 课程设计报告（HTML → Edge print-to-PDF）
│  ├─ 答辩演示.pptx              16:9 答辩演示（python-pptx）
│  ├─ report/                   report.html 源文件、图表与截图副本、构建脚本
│  └─ screenshots/              QA 实测桌面 / 移动截图
├─ server/                      Express 5 后端
│  ├─ index.ts                  API 入口：seedIfEmpty + 维护任务 + 监听 3000
│  ├─ app.ts                    Express 实例、安全头、静态资源、统一错误处理
│  ├─ db.ts                     node:sqlite 连接、transaction / savepoint、查询助手
│  ├─ schema.sql                24 张表、索引、触发器、CHECK 约束
│  ├─ auth.ts                   scrypt 口令、会话令牌、requireAuth / requireAdmin
│  ├─ ledger.ts                 postTransfer 复式记账、auditLedger、getUserLedger
│  ├─ presenters.ts             snake_case 行 → camelCase API 视图（按视角脱敏）
│  ├─ seed.ts                   种子数据（23 用户 / 36 商品 / 10 订单 / 91 笔积分流水）
│  ├─ routes/                   auth.ts · catalog.ts · trade.ts · admin.ts
│  └─ services/                 orders.ts（状态机）· trade-offers.ts · helpers.ts
├─ shared/                      constants.ts（积分规则 / 状态 / 校区等）· types.ts
├─ src/                         React 19 前端
│  ├─ pages/                    首页、逛闲置、详情、求购、登录注册、发布、消息、通知、规则… 
│  │  ├─ me/                    个人中心：概览 / 发布 / 收藏 / 订单 / 报价 / 积分 / 求购
│  │  └─ admin/                 管理后台 8 页：仪表盘 / 审核 / 用户 / 订单 / 纠纷 / 举报 / 审计 / 运营
│  ├─ components/               ui.tsx 基础组件、site 布局、storefront / trade / account / admin 域组件
│  ├─ lib/                      api.ts、auth.tsx、format.ts、cn.ts
│  └─ index.css                 设计令牌、工具类、动画与 prefers-reduced-motion
├─ public/                      favicon、placeholder、images/items（36）· images/editorial（6）
├─ tests/                       api.test.ts（24 用例）+ e2e/*.spec.ts（Playwright）
├─ scripts/                     verify-seed / verify-assets / check-maintenance / smoke-api / e2e-server
├─ data/                        运行期生成：app.db、uploads/（git 忽略）
└─ dist/                        运行期生成：前端构建产物（git 忽略）
```

### API 概览

共 **70 个 REST 路由处理器**（另有 `/api/health`），全部返回 JSON；错误体统一为 `{ error: string, code?: string, details?: unknown }`（例如 `{"error":"学号或密码不正确","code":"UNAUTHORIZED"}`）。完整契约、参数与示例见 [`docs/CONTRACT.md`](docs/CONTRACT.md)。

| 模块（文件） | 路由数 | 代表接口 |
|---|---|---|
| 认证与账号 `routes/auth.ts` | 5 | `POST /api/auth/login` · `POST /api/auth/register` · `GET /api/auth/me` · `PATCH /api/users/me` |
| 目录与内容 `routes/catalog.ts` | 20 | `GET /api/home` · `GET /api/listings` · `GET /api/listings/:id` · `POST /api/listings` · `GET /api/wanted` · `POST /api/users/:id/follow` · `POST /api/upload` |
| 交易与积分 `routes/trade.ts` | 24 | `POST /api/orders` · `POST /api/orders/:id/pay` · `POST /api/orders/:id/handover` · `POST /api/orders/:id/confirm` · `POST /api/orders/:id/dispute` · `POST /api/listings/:id/offers` · `POST /api/offers/:id/accept` · `GET /api/points` · `POST /api/points/checkin` · `GET /api/conversations` |
| 运营与治理 `routes/admin.ts` | 21 | `GET /api/admin/stats` · `POST /api/admin/listings/:id/review` · `POST /api/admin/disputes/:id/resolve` · `POST /api/admin/reports/:id/resolve` · `POST /api/admin/users/:id/points` · `GET /api/admin/audit-logs` · `POST /api/reports` |

**约定**：未登录 401；角色不符 403；他人资源 / 不存在 404；状态冲突 / 并发冲突 409；校验失败 400；成功创建 201。所有金额时间为 ISO-8601 UTC 字符串，签到日期按 `Asia/Shanghai`。

## 测试与质量

> 以下均来自本机真实运行与 QA 报告，不预估、不美化。完整 E2E 场景、断言与缺陷记录见 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)。

| 检查 | 结果 | 说明 |
|---|---|---|
| `npm test`（Vitest + supertest） | **24 / 24 通过** | 1 个测试文件，约 4 秒；独立临时库 + 完整种子，不污染 `data/app.db` |
| `npm run test:e2e`（Playwright + Edge） | **7 个 spec、22 个用例全部通过（约 1.4 分钟）** | 真实浏览器走查认证首页、浏览详情、交易主线、管理后台、报价售后、消息签到、移动端 390；最后一次全量运行 `status: "passed"`、`failedTests: []`（详见 [TEST_REPORT](docs/TEST_REPORT.md)） |
| `npx tsx scripts/verify-seed.ts` | **482 项断言通过** | 种子全量一致性：余额、分录、状态、时间线、未读、图片引用等 |
| `npm run typecheck` | 通过 | `tsc --noEmit`，前后端与脚本全量类型检查 |
| 种子资产校验 `verify-assets.py` | 通过 | 36 张商品图 + 6 张编辑图，可解码、尺寸与体积达标、全部被引用 |
| API 冒烟 `scripts/smoke-api.mjs` | **180 项断言通过** | data-seed 记录：针对真实 seed 库的只读冒烟（跑完已重新 reset） |

**后端 24 个用例覆盖（`tests/api.test.ts`）**：

| 分组 | 用例数 | 覆盖要点 |
|---|---|---|
| 种子数据与基础接口 | 2 | 首页 / 元数据 / 8 分类 / 4 校区 / 演示账号可登录；未登录 401、学生访问后台 403、越权保护 |
| 认证、资料与账号生命周期 | 3 | 注册送 2000、重复学号 409、弱密码 400；登录失败 / 修改资料 / 登出；禁用账号后会话失效 |
| 商品、搜索、收藏与求购 | 3 | 上传 → 发布 → 审核 → 详情 → 浏览计数；收藏 / 关注 / 权限 / 上下架；驳回重提 / 草稿 / 求购 |
| 订单状态机、积分账本与评价 | 8 | 完整成交链路 + 300→6→294 + 幂等；支付后取消退款；报价→接受→成交；拒绝 / 撤回；纠纷退款；纠纷放款；**并发下单仅 1 人成功 + 超时释放**；交接后 72h 自动确认结算 |
| 签到、聊天、通知与举报 | 4 | 签到幂等与流水；会话 / 未读 / 已读 / 徽标；卖家通过订单联系买家；举报 / 处理 / 下架 / 非管理员 403 |
| 管理后台与积分账本 | 4 | 统计结构与 7 日趋势；调分（正 / 负 / 超额拒绝）；后台列表与分类公告运营；**账本始终平衡且无负余额** |

**Playwright E2E（7 个 spec / 22 个用例，QA 全量通过）**：

| Spec | 用例 | 覆盖要点 |
|---|---|---|
| `01-auth-home.spec.ts` | 5 | 错误密码提示、演示账号一键体验与退出、注册后登录、首页模块与图片、分类入口 |
| `02-browse-detail.spec.ts` | 3 | 列表 / 分页 / 搜索 / 组合筛选 / 排序 / 空态；未登录拦截与回跳；详情 + 收藏 + 出价 |
| `03-trade-mainline.spec.ts` | 1 | 买家下单支付 → 卖家交接码 → 买家确认 → 双向评价 → 积分与状态一致 |
| `04-admin.spec.ts` | 6 | 后台仪表盘、商品审核、用户 / 调分、举报与下架、纠纷仲裁、审计 |
| `05-extra-flows.spec.ts` | 3 | 报价接受 → 待支付订单 → 支付；取消退款；发起售后与管理员仲裁 |
| `06-messages-points.spec.ts` | 2 | 详情发起会话 / 未读 / 回复；签到 +10 与流水、刷新后仍保持 |
| `07-mobile.spec.ts` | 2 | 移动端学生主链路与移动端管理后台：390×844 无横向溢出、关键操作可见 |

> QA 通过真实浏览器（本机 Edge）在独立 `:3100` 服务上运行；桌面视口 1440×960，移动 390×844。截图 29 张已归档 `docs/screenshots/`（含整页与局部变体）；逐条记录与缺陷跟踪以 QA 的 `docs/TEST_REPORT.md` 为准。

**关键事实（来自真实测试断言）**：

- 300 积分订单：`amountPoints = 300`、`feePoints = 6`、`sellerReceives = 294`；支付后买家 `available −300`、`frozen +300`；确认后买家 `frozen` 归零、卖家 `available +294`。
- 并发：`Promise.all` 同时下单两次 → 恰好 1 个 201、1 个 409；库存状态为 `reserved`。
- 幂等：重复 `pay` → 409 且冻结不增加；重复 `confirm` → 200 但卖家余额不变；重复评价 → 409。
- 超时：手动把 `expires_at` 拨到过去 → `runOrderMaintenance()` 返回 `expired ≥ 1`，订单 `cancelled`、商品回 `active`、再支付 409；`auto_confirm_at` 拨到过去 → `autoCompleted ≥ 1`、`completed`、卖家到账 49（50 − fee 1）。
- 纠纷：退款退回 85 / 100 等冻结金额并回滚商品到 `active`；放款按 `amount − fee` 给卖家并置 `sold`；重复仲裁 409。
- 账本：`audit.imbalanceTransfers === []`、`balanced === true`、无负余额；`totalPointsCirculating + totalFees === totalPointsIssued`。
- 安全：未登录访问 `/api/orders`、`/api/auth/me`、`/api/admin/stats` 均 401；学生访问后台 403；他人会话 404；卖家视角交接码为 `null`。

**测试命令**：

```bash
npm test                          # 24 个 API 集成用例
npm run test:e2e                  # Playwright E2E（自动 build + 独立 :3100 服务）
npx tsx scripts/verify-seed.ts    # 种子断言（需先 reset）
npx tsx scripts/check-maintenance.ts
npm run typecheck
```

**截图索引**：全部实测截图在 [`docs/screenshots/`](docs/screenshots/)；命名与 QA 的 [TEST_REPORT](docs/TEST_REPORT.md) 截图索引一致。报告与 PPT 中使用的图片副本位于 [`docs/report/assets/shots/`](docs/report/assets/shots/)。

## 设计说明

### 视觉语言：暖纸色、人大红、校刊编辑感

| 设计令牌 | 取值 | 用法 |
|---|---|---|
| 纸色 `paper` | `#f4efe6` | 全站底色，带极轻的暖色径向渐变，模拟纸面受光 |
| 卡片 `card` / `cream` | `#fffdf8` / `#fbf8f2` | 内容卡片、表单与次级面板 |
| 墨色 `ink` | `#221c17` | 标题与正文主色（不是纯黑） |
| 人大红 `crimson-600` | `#9b1c2c` | 主按钮、品牌标记、强调数字、印章 |
| 金 `gold` / 鼠尾草绿 `sage` / 雾蓝 `sky` | `#ae8547` / `#4e6a55` / `#4b6879` | 积分、成功 / 完成态、信息提示 |
| 字体 | `Noto Serif SC`（标题）· `Noto Sans SC`（正文）· `tabular-nums`（数字） | 中文衬线标题 + 克制的无衬线正文；英文小标签大写加宽字距 |
| 圆角 / 阴影 | 卡片 24px、图片 20px、按钮 pill；暖色轻阴影 | 避免默认粗黑阴影与通用 SaaS 观感 |

界面语言上的几个刻意选择：首页用“**让好物，在校园里再走一程**”做衬线大标题，叠放两张氛围小图与「实事求是 · 物尽其用」小印章；区块以 `01 / CATEGORIES` 这类编号与英文小标组织，像校刊目录；毕业季专区使用深色 / 红色编辑版面；积分页把「可用 / 冻结 / 累计流入 / 累计使用」做成一张深红资产卡，签到做成连续日期圆点；后台则切换为深色侧栏 + 暖色内容区，保持同一套色彩血缘。全站使用真实本地图片（36 张商品图、6 张编辑图）而非远程热链或占位图。

### 响应式与可访问性

- **390–1440 响应式**：桌面 4 列 / 3 列商品网格，移动端 2 列；移动端底部导航（首页 / 逛闲置 / 发布 / 消息 / 我的）与吸底操作条（考虑 66px 导航高度）；筛选在移动端收进抽屉；表格与信息卡在窄屏重排为单列，无横向滚动。
- **加载 / 空 / 错误三态**：列表与首页有骨架屏；空结果给出插画式空态 + 重置筛选按钮；请求失败有可重试文案；图片加载失败回退本地占位图。
- **可访问性基线**：语义化按钮 / 链接、表单 `label` 与 `htmlFor`、可见的 `focus-visible` 焦点环（2px 人大红 + 3px offset）、`aria-label`、弹窗 `role="dialog"` / `aria-modal` 与 Esc 关闭 / 初始聚焦（确认与求购弹窗另有 `useFocusTrap` 焦点循环）、图片 `alt`、`prefers-reduced-motion` 下停用动效；不使用仅用 `div` 模拟的按钮。
- **反馈与表单**：`sonner` toast + 行内校验错误；按钮 `loading` 态防重复点击；危险操作（下架、删除、取消订单、仲裁）均有确认弹窗或明确原因输入；成功 / 失败路径都有可理解的文案。
- **时间与数字**：金额使用 `tabular-nums` 等宽数字；倒计时每秒刷新；日期统一由 `src/lib/format.ts` 格式化。

## 已知限制与后续方向

**作为课程设计项目的边界（如实说明）**：

1. **模拟积分，不涉及真实资金**：积分不可充值、提现或转让；无真实支付渠道、订单发票、物流与退款到账流程；“手续费”只是账本上的系统账户演练。
2. **身份是模拟账号**：学号 + 密码由种子 / 注册产生，未接入学校统一身份认证（CAS / SSO）；“校园认证”仅为演示标记，没有学籍核验；尚无短信 / 邮箱验证、找回密码或修改密码。
3. **非实时通信**：没有 WebSocket / SSE。消息页每 4.5 秒轮询，订单详情约每 12 秒静默刷新，未读徽标在路由切换 / 定时器触发时更新；多端看到状态有秒级延迟。
4. **本地单机存储**：SQLite 单文件 + `data/uploads/` 本地磁盘；无对象存储 / CDN、无图片压缩与内容安全扫描；多实例部署需要改成共享数据库与对象存储。
5. **单管理员角色**：权限模型只有 `student` / `admin` 两级，无细粒度 RBAC、多管理员分权与双人复核；审计日志只读展示，未提供导出。
6. **规则化推荐与搜索**：首页“精选”按 `favorite_count × 3 + view_count`、列表“人气优先”按 `view_count + favorite_count × 5` 排序；搜索是 `LIKE` 模糊匹配，未使用 FTS5 或个性化推荐。
7. **维护任务单进程**：`setInterval(20s)` 依赖单个 Node 进程；虽然所有读 / 写前都会先调用 `runOrderMaintenance()` 兜底，但没有分布式锁，不适合多实例同时运行。
8. **内容治理仍是人工**：无自动内容审核 / 风控模型；举报与纠纷完全依赖管理员判断；退款 / 放款不可撤销。
9. **测试范围**：后端 24 个集成用例 + 7 个 Playwright spec / 22 个 E2E 用例；未做压力测试、长时间稳定性测试与完整 WCAG 审计；移动端主要验证 390px 视口，浏览器仅覆盖 Edge；图片版权仅记录免费图库来源。
10. **素材为示意**：商品图来自 Unsplash / StockSnap / Wikimedia Commons 的免费图库，个别品牌型号为近似外观，不代表真实商品成色与交易；详见 [SEED_DATA](docs/SEED_DATA.md) §5。

**后续方向**：接入学校统一身份认证与邮箱验证；更细的 RBAC 与管理员操作复核；对象存储 + 图片压缩 / 审核；WebSocket 或 SSE 实时消息；SQLite FTS5 全文搜索与个性化推荐；压测与可观测性（日志、指标、错误上报）；完整无障碍审计与键盘走查；多校区线下交接点地图与信用分体系；数据导出与年度校园循环报告。

## 素材来源与授权

- **商品图片（36 张）**：33 张来自 Unsplash（Unsplash License），1 张来自 StockSnap（CC0 1.0，Kindle），1 张来自 Wikimedia Commons（CC0 1.0，加湿器），1 张来自 Wikimedia Commons（CC BY-SA 4.0，DAHON 折叠车，作者 DAHON North America）。合计 4.64 MB，单张 ≤ 281 KB，宽 960–1200px，全部本地托管于 `public/images/items/`。
- **编辑图片（6 张）**：`hero-1` / `hero-2` / `hero-3` / `books-1` 来自 Unsplash；`campus-1`（Wikimedia Commons，David290，CC BY-SA 4.0）、`campus-2`（Wikimedia Commons，阳之下光，CC BY 3.0）——**公开再分发时请保留作者与许可署名**。
- **逐图来源、许可与筛选过程**：见 [`docs/SEED_DATA.md`](docs/SEED_DATA.md) §5 与 `scripts/_candidates/final_manifest.json`；全部为免费图库示意图，仅用于课程演示。
- **字体**：Noto Serif SC / Noto Sans SC（SIL Open Font License 1.1）；界面图标来自 lucide-react（ISC License）。
- **数据**：所有用户、商品、聊天、订单、纠纷、评价均为课程演示虚构数据，不指向任何真实个人；学号为虚构编号。

## 文档索引

| 文档 | 说明 |
|---|---|
| [课程设计报告（PDF）](docs/课程设计报告.pdf) | A4 排版主报告：封面、摘要、目录、背景与需求、系统设计（架构 / ER / 状态机 / 账本 / 安全）、详细实现、界面展示、测试与质量、总结与展望、参考文献 |
| [答辩演示（PPTX）](docs/答辩演示.pptx) | 16:9 答辩演示：定位、产品全景、真实截图、架构、状态机、账本、风控、测试、不足与展望 |
| [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 5 分钟现场演示脚本：准备、逐步操作、讲解词、备用路径与应急 |
| [TEST_REPORT.md](docs/TEST_REPORT.md) | QA 的 E2E 结果、截图索引、视觉走查与缺陷跟踪（真实数据以此为准） |
| [CONTRACT.md](docs/CONTRACT.md) | 后端与数据契约：API、订单状态机、积分规则、权限、验收清单 |
| [FRONTEND_CONTRACT.md](docs/FRONTEND_CONTRACT.md) | 前端契约与设计规范：视觉方向、路由归属、页面职责 |
| [SEED_DATA.md](docs/SEED_DATA.md) | 种子统计、演示账号与路线、36 件商品清单、图片授权、验证记录 |
| [report.html](docs/report/report.html) | 课程设计报告的 HTML + CSS 源文件（可用 Edge 打印为 PDF） |
| [report/assets/](docs/report/assets/) | 架构 / ER / 状态机 / 账本图与截图副本、字体与构建脚本 |

---

<div align="center">
<sub><b>拾集 RUC</b> · 让好物，在校园里再走一程　·　实事求是，物尽其用</sub><br/>
<sub>中国人民大学 · 课程设计项目 · 2026 年 12 月　｜　教学演示用途，不代表学校官方</sub>
</div>
