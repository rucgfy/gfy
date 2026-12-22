# 拾集 RUC · 端到端测试与验收报告（QA）

> 版本：2026-12-21 最终验收运行 · 负责人：`qa-e2e`（task-9）
> 范围：`tests/e2e/**`、`docs/screenshots/**`、`scripts/qa-screenshots.ts`、本报告
> 本报告中的数字均来自实际运行输出，**没有编造通过数据**；未覆盖项在 §7 如实列出。

## 1. 结论速览

| 检查项 | 命令 | 结果 |
|---|---|---|
| 后端接口/状态机测试 | `npm test`（Vitest） | **24 / 24 通过**（1 个测试文件，约 5.0s） |
| Playwright 端到端测试 | `npm run test:e2e` | **22 / 22 通过**（7 个 spec，1 worker，1.4 分钟） |
| 生产构建 | `npm run build`（由 `pretest:e2e` 自动触发） | 成功（2318 modules，约 1s） |
| 验收截图 | `npx tsx scripts/qa-screenshots.ts` | **29 张 PNG** 写入 `docs/screenshots/`（1440×960 桌面 / 390×844 手机） |

- 最终全量 E2E（2026-12-21 16:34 左右）：`22 passed (1.4m)`，`test-results/.last-run.json` 为 `{"status":"passed","failedTests":[]}`。
- 每个 E2E 测试都通过真实 UI 操作 + 真实 API 断言验证；除 `02` 的登录回跳、`03` 的双向评价与 `04` 的后台操作外，所有测试数据均为**当次运行内新建的独立账号、独立商品与订单**，不依赖 seed 中的特定订单，可重复执行（每次 `test:e2e` 重建 `.e2e/e2e.db` 并重新 seed）。
- 运行时 console error / 未捕获异常：**0 条未预期错误**（`consoleGuard` 自动断言；仅放行游客 `/api/auth/me` 的 401 探测、错误密码 401、错误交接码 400 三处预期内 4xx）。

## 2. 环境与运行方式

| 项目 | 值 |
|---|---|
| 操作系统 | Windows（PowerShell 7 / `pwsh`） |
| Node / npm | v24.16.0 / 11.13.0 |
| 浏览器 | Microsoft Edge 159.0.4402.72（Playwright `channel: 'msedge'`，无头） |
| Playwright | `@playwright/test` 1.66.1 |
| 前端 | React 19 + Vite 8.4.4 + Tailwind v4（生产构建 `dist/` 由 3100 服务静态提供） |
| 后端 | Express 5 + `node:sqlite`，独立 E2E 库 `.e2e/e2e.db`，端口 **3100** |
| 视口 | 桌面 1440×960（`playwright.config.ts`）；手机 390×844（`07-mobile.spec.ts` 内 `test.use`） |
| 本地化 | `locale: zh-CN`，`timezoneId: Asia/Shanghai` |
| 并发 | `workers: 1`，`fullyParallel: false`，`trace: retain-on-failure` |

### 运行命令

```powershell
cd D:\agent1

# 1) 接口级回归（独立临时库 .vitest-data，不影响 e2e 库）
npm test

# 2) 全量 E2E：pretest:e2e 会先 vite build，然后 Playwright 启动 3100 的
#    scripts/e2e-server.ts（重置 .e2e/e2e.db 并重新 seed），结束后自动停止。
#    运行前请确认 3100 空闲。
npm run test:e2e

# 3) 重新生成验收截图（脚本会等 3100 空闲，再自行启动/关闭 e2e 服务；约 1 分钟）
npx tsx scripts/qa-screenshots.ts

# 可选：单独跑某个文件 / 某个用例
npm run test:e2e -- tests/e2e/03-trade-mainline.spec.ts
npm run test:e2e -- tests/e2e/04-admin.spec.ts -g "管理员仲裁纠纷"
```

> 说明：`scripts/e2e-server.ts` 不负责构建，前端页面来自 `dist/`；`package.json` 已加 `"pretest:e2e": "npm run build"`，因此 `npm run test:e2e` 一条命令即可。
> 截图脚本在结束时用 `taskkill /T /F` 关闭自己启动的服务；如 3100 正被 E2E 占用会等待其结束。设置 `QA_SCREENSHOT_REUSE=1` 可复用已就绪的服务。

## 3. 测试组成与最终运行记录

### 3.1 最终全量 E2E 输出（摘要）

```
Running 22 tests using 1 worker
  ok  1 tests\e2e\01-auth-home.spec.ts:38:3  › 登录页 › 展示表单、演示账号入口；错误密码给出明确提示且停留在登录页 (3.7s)
  ok  2 tests\e2e\01-auth-home.spec.ts:88:3  › 登录页 › 演示账号一键体验：自动登录买家账号 → 首页 → 头像菜单 → 退出登录 (2.8s)
  ok  3 tests\e2e\01-auth-home.spec.ts:121:3 › 登录页 › 新注册学生用学号 + 密码登录成功，已登录访问 /login 自动回首页 (2.8s)
  ok  4 tests\e2e\01-auth-home.spec.ts:154:3 › 首页 › 主视觉、公告、分类、精选、毕业季、求购墙、最新上架与图片均可加载 (6.6s)
  ok  5 tests\e2e\01-auth-home.spec.ts:219:3 › 首页 › 首页分类入口 → 带 category 参数进入逛闲置 (1.9s)
  ok  6 tests\e2e\02-browse-detail.spec.ts:65:3 › 逛闲置列表 › 列表加载、分页、关键字搜索、组合筛选、排序与空状态 (7.0s)
  ok  7 tests\e2e\02-browse-detail.spec.ts:188:3 › 商品详情与收藏/出价 › 未登录点「立即兑换」被引导登录，登录后回跳详情并展示购买确认弹窗（不支付） (1.6s)
  ok  8 tests\e2e\02-browse-detail.spec.ts:230:3 › 商品详情与收藏/出价 › 详情页信息完整；收藏后出现在「我的收藏」；出价校验、提交成功并跳转「我发出的」 (5.4s)
  ok  9 tests\e2e\03-trade-mainline.spec.ts:60:1 › 买家下单支付 → 卖家交接码 → 买家确认收货 → 双向评价 → 积分与状态一致 (8.4s)
  ok 10 tests\e2e\04-admin.spec.ts:129:3 › 后台权限 › 普通学生访问 /admin 被重定向回首页，管理 API 返回 403 (1.8s)
  ok 11 tests\e2e\04-admin.spec.ts:153:3 › 管理后台核心操作 › 管理员登录 → 运营总览 → 商品审核：通过一件、驳回一件（必填原因） (3.6s)
  ok 12 tests\e2e\04-admin.spec.ts:235:3 › 管理后台核心操作 › 管理员仲裁纠纷：查看待处理纠纷 → 退款给买家（两步确认）→ 订单退款、积分解冻、商品重新上架 (1.9s)
  ok 13 tests\e2e\04-admin.spec.ts:296:3 › 管理后台核心操作 › 管理员处理举报：填写说明并勾选「同时下架该商品」→ 举报已处理、商品已下架 (1.5s)
  ok 14 tests\e2e\04-admin.spec.ts:345:3 › 管理后台核心操作 › 管理员调整用户积分：+50 并必填原因 → 余额与流水即时更新 (2.0s)
  ok 15 tests\e2e\04-admin.spec.ts:402:3 › 管理后台核心操作 › 审计日志：审核、纠纷、举报、积分操作均写入并可在后台查看 (1.2s)
  ok 16 tests\e2e\05-extra-flows.spec.ts:83:3 › 报价与取消与售后 › 卖家在「收到的报价」接受报价 → 生成待支付订单 → 买家在订单详情支付 (4.3s)
  ok 17 tests\e2e\05-extra-flows.spec.ts:139:3 › 报价与取消与售后 › 买家在待支付订单详情取消 → 订单已取消、商品重新上架、积分未动 (1.8s)
  ok 18 tests\e2e\05-extra-flows.spec.ts:165:3 › 报价与取消与售后 › 买家在待确认订单申请售后 → 订单进入纠纷处理中并生成 open 纠纷 (2.1s)
  ok 19 tests\e2e\06-messages-points.spec.ts:46:3 › 聊天 › 买家从详情「聊一聊」发起会话并发送消息；卖家有未读→打开会话回复；买家看到回复 (3.4s)
  ok 20 tests\e2e\06-messages-points.spec.ts:136:3 › 签到与积分 › 新用户签到 +10：按钮变为已签到、余额与流水即时更新，刷新后仍保持 (1.7s)
  ok 21 tests\e2e\07-mobile.spec.ts:58:1 › 移动端学生主链路：登录→首页→逛闲置→详情→订单→积分→个人中心→消息 均无横向溢出 (5.4s)
  ok 22 tests\e2e\07-mobile.spec.ts:134:1 › 移动端管理后台：总览 / 商品审核 / 纠纷 / 用户 / 举报 无横向溢出、标题与关键操作可见 (2.6s)
  22 passed (1.4m)
```

### 3.2 接口测试

```
$ npm test
 ✓ tests/api.test.ts (24 tests) 4549ms
 Test Files  1 passed (1)
      Tests  24 passed (24)
   Duration  4.98s
```

### 3.3 分文件调试记录（非最终证据，仅供追溯）

在最终全量运行前，各 spec 曾分别独立跑过并全部通过：`01` 5/5、`02` 3/3、`03` 1/1、`04` 6/6、`05` 3/3、`06` 2/2、`07` 2/2（`05`–`07` 三文件合跑 7/7，30.4s）。调试过程中出现的失败用例均定位为测试选择器/断言、测试数据问题或退出竞态 BUG-02（最终集成时已修复，见 §6），不是最终仍存在的功能失败；最终全量 22/22 通过。

## 4. E2E 用例清单（22 条）

### `tests/e2e/01-auth-home.spec.ts` — 登录 / 演示账号 / 退出 / 首页（5 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 1 | 登录页结构与错误密码 | 标题「回到拾集」；`#loginId`/`#password` 的 label 关联；3 个演示账号卡片与「一键体验」按钮；密码显示/隐藏切换；空提交的 inline 校验；错误密码 → 401 → `role=alert`「学号或密码不正确」且停留 `/login`、输入保留；390 无溢出在手机用例覆盖 |
| 2 | 演示账号一键体验 → 首页 → 退出 | 一键登录后进入 `/`；`/api/auth/me` 返回学号 `2023200123` 的林知夏；头像菜单含「我的中心/我的订单/积分明细/退出登录」；退出后 header 恢复「登录/加入拾集」，`/api/auth/me` 变 401 |
| 3 | 新注册学号密码登录 | UI 登录成功；`/api/auth/me` 返回学生角色与昵称；已登录访问 `/login` 自动回首页；`/me` 可进入；退出后会话清除 |
| 4 | 首页内容与视觉 smoke | Hero 主视觉 + 搜一搜；公告条；6 大区块（分类/精选/毕业季/求购墙/最新上架/信任/CTA）；≥8 个分类入口；≥8 张商品卡；懒加载图片全部 `naturalWidth>0` 且 `alt` 非空；可见 `a/button` 均有可访问名称；Hero 搜索跳 `/browse?q=教材` 并显示活跃条件；console error 0 |
| 5 | 首页分类入口 | 点「教材书籍」→ `/browse?category=books`；分类 chip `aria-pressed=true`；「已按 1 个条件筛选」 |

### `tests/e2e/02-browse-detail.spec.ts` — 浏览 / 详情 / 收藏 / 出价（3 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 6 | 逛闲置列表全流程 | 首屏 12 张卡片、总数 ≥22；分页下一页/回第 1 页（URL `page`、`aria-current`）；搜索唯一关键词 → 仅 1 条、活跃条件 chip、其他商品不出现；清空搜索；分类+校区+成色+交易方式 4 条件组合（每张卡片文字满足条件，URL/活跃 chips/「已按 4 个条件筛选」）；清除全部；`price_asc` 排序后的 UI 标题序列与 API 完全一致；无结果空态 + 清空筛选恢复；图片加载与 alt；桌面无横向溢出 |
| 7 | 未登录拦截 → 登录回跳 → 购买弹窗 | 未登录点「立即兑换」→ `/login?redirect=/item/:id`；UI 登录后回详情；弹窗标题「确认兑换这件好物」、托管说明、当前可用积分 2,000、支付后余额、`确认支付 300 积分`；点「再想想」关闭且**不创建订单、不扣积分** |
| 8 | 详情 / 收藏 / 出价 / 我的报价 | 详情 6 大信息区、卖家链接、相关推荐、图库与懒加载图片全部加载、无溢出；收藏 → `aria-label` 变「取消收藏」、API 收藏夹含该商品、「我的收藏」显示 1 件、刷新后仍已收藏；出价高于标价被客户端拦截（不产生请求）；选八折 240 + 留言提交 → 「报价已送达」→ 查看我的报价 → `/me/offers?box=sent`（回归 BUG-01）→「我发出的」选中、240/等待回复/撤回报价/留言正确；买家「收到的报价」为空态 |

### `tests/e2e/03-trade-mainline.spec.ts` — 完整交易主线（1 条，重点）

独立新注册买家/卖家 + 独立新商品（300 积分，审核通过，关键词唯一），全程 UI + API 交叉验证：

1. 买家 UI 登录 → 详情 → 立即兑换 → 确认支付弹窗 → 支付成功跳转订单详情。
2. 买家待交接：H1「积分已托管，等待当面交接」、状态「待交接」、`交接码 x x x x x x` 可访问分组与 6 位数字、交接码只买家可见；API 验证订单 `pending_handover`、金额 300、手续费 6、卖家实收 294、6 位交接码；买家积分 2000 → 可用 1700 / 冻结 300，流水含 `freeze -300`，header 积分显示 1,700。
3. 卖家独立 browser context UI 登录 → 订单详情（H1「买家已付款，等待当面交接」，且**不出现交接码**）；输入错误交接码 → 弹窗内错误提示「交接码不正确，请与买家核对」、订单仍待交接；输入正确交接码 → H1「已确认交接，等待买家确认收货」、待确认、自动确认时间；API 验证 `pending_confirm` + `handedOverAt`/`autoConfirmAt`。
4. 买家刷新 → H1「卖家已确认交接，请确认收货」→ 确认收货弹窗展示结算预览（平台服务费 2%）→ 确认 → H1「交易已完成，积分已结算」；API：订单 completed、`canReview=true`、买家 1700/冻结 0、卖家 2000 → **2294**（= 300−6）、卖家流水 `release +294`；商品 `sold` 且 soldAt 存在；按关键词逛闲置 total=0。
5. 买家评价卖家：5 星 + 标签「描述相符/沟通顺畅」+ 内容；API `myReview.rating=5`、tags、canReview=false；页面显示「我的评价」与内容，不再有「评价卖家」按钮。
6. 卖家刷新 → H1「交易已完成，积分已到账」→ 评价买家：5 星 + 「准时守约/爽快交易」+ 内容；API 双向评价 `myReview`/`otherReview` 正确；买家刷新看到「卖家给我的评价」及内容。
7. 买家 `/me/orders` 出现该商品与「已完成」；卖家 `/me/listings?status=sold` 显示商品与「已售出」；`/browse?q=关键词` 为空态；详情页标记「已售出」且兑换按钮 disabled。
8. 买家 `/me/points`：可用积分 1,700；积分流水含「交易冻结」「交易结算」「新用户礼」。

### `tests/e2e/04-admin.spec.ts` — 管理后台与权限（6 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 10 | 普通学生访问后台被拒 | 已登录学生访问 `/admin`、`/admin/users` 均被重定向 `/`，无后台导航/标题；学生 session 调 `/api/admin/stats`、`/api/admin/users` 均返回 **403** |
| 11 | 管理员登录 → 总览 → 商品审核 | 管理员 UI 登录后落在 `/admin`，H1 问候 +「近 7 日流转趋势/待审核队列/在售商品·分类分布/待处理纠纷」可见；侧栏进入 `/admin/listings`；搜索唯一待审商品 →「通过」→ toast → API `active` + publishedAt；另一件搜索 →「驳回」→ 空原因客户端提示 → 填原因 → 确认 → API `rejected` + rejectReason 一致；卖家（独立 context）登录 `/me/listings?status=rejected` 看到该商品与驳回原因 |
| 12 | 纠纷仲裁（退款） | `/admin/disputes` 待处理列表可见 `查看并处理纠纷 #id` → 纠纷弹窗展示原因/说明/裁决单选；选「退款给买家」+ 仲裁说明 →「下一步：确认裁决」→ 确认页展示说明/不可撤销提示 → 确认退款；toast；API：订单 `refunded`、dispute `resolved_refund` + resolutionNote/resolvedBy；买家可用 2000、冻结 0、流水含 refund；商品重新 `active`；已处理列表出现并展示「裁决结果：退款给买家」 |
| 13 | 举报处理 + 同时下架 | `/admin/reports` 待处理列表 → 处理举报弹窗 → 勾选「同时下架该商品」+ 处理说明 → 确认处理；toast；API：举报 `resolved` + resolutionNote；商品 `off_shelf`；举报人收到 report 类型通知 |
| 14 | 用户积分调整 +50 | `/admin/users` 搜索唯一用户 →「调整积分」弹窗 → 空提交校验（数量/原因）→ 填 +50 与原因 → 预览 2,050 → 确认；toast；用户 API：可用 2050、流水 `admin_adjust +50` 且 memo 含原因、收到 points 通知；管理用户 API 余额 2050 |
| 15 | 审计日志 | API `/api/admin/audit-logs` 含 `listing.approve`、`listing.reject`、`dispute.refund`、`report.takedown`、`points.adjust`，detail 含仲裁说明/昵称；后台 `/admin/audit` 页面可见中文动作标签；搜索被驳回商品标题可定位「驳回商品审核」+ 原因（页面默认 12 条/页，故用搜索定位） |

### `tests/e2e/05-extra-flows.spec.ts` — 报价接受 / 取消 / 买家侧售后（3 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 16 | 报价接受 → 支付 | 买家 API 向新商品出价 260；卖家 UI 登录 `/me/offers` 收到报价（金额/留言）→「接受报价」弹窗 → 接受 → 跳订单详情 H1「买家已下单，等待完成支付」；API：`pending_payment`、金额 260、offerId、报价 `accepted` + orderId；切买家 UI 登录 → 订单详情「支付积分」→ 确认支付 260 → 待交接；买家 2000 → 1740、冻结 260，交接码生成 |
| 17 | 待支付取消 | 买家 UI 订单详情「取消订单」→ 弹窗说明（未支付不扣积分/商品重新上架）→ 确认 → H1「订单已取消」；API：`cancelled` + cancelReason；积分仍 2000 / 冻结 0；商品回 `active` |
| 18 | 买家申请售后 | 待确认订单 UI「申请售后」→ 弹窗原因/情况说明 → 提交 → H1「订单进入纠纷处理，等待平台仲裁」；API：`disputed`、dispute `open`、原因与说明落库；买家 1850 可用 / 冻结 150 保持 |

### `tests/e2e/06-messages-points.spec.ts` — 聊天 / 签到积分（2 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 19 | 详情「聊一聊」→ 聊天 | 买家 UI 点「聊一聊」→ `/messages/:id`；发送消息出现、输入框清空；卖家 `/api/me/badges` 未读 ≥1、会话摘要 lastMessage=买家消息、unreadCount ≥1；卖家独立 context 登录 `/messages` → 会话链接含买家昵称/商品标题/最后消息 → 打开后回复；买家刷新看到回复与自己的消息；API 会话详情按序含两条、`unreadCount=0`、买家 badges 消息未读 0 |
| 20 | 签到 +10 与积分流水 | `/me/points` H1、可用积分 2,000、今日待签到、流水有新用户礼无每日签到；点「签到领取 +10 积分」→ toast「签到成功，+10 积分已到账」、按钮变「今日已签到，明天再来」且 disabled、可用 2,010、今日已签到、流水出现「每日签到」、header 积分 2,010；API：available 2010、checkedInToday、streak 1、recentDates、`checkin +10`；刷新后保持；重复调用 checkin 幂等（awarded 0 / alreadyCheckedIn true） |

### `tests/e2e/07-mobile.spec.ts` — 移动端 390×844（2 条）

| # | 用例 | 关键断言 |
|---|---|---|
| 21 | 移动端学生主链路 | 390×844 下依次校验：登录页（标题/登录按钮/演示账号、无横向溢出）→ UI 登录 → 首页（Hero、移动底部导航、搜索框、无溢出）→ 逛闲置（卡片、无溢出）→ 点「筛选」开 sheet → 选「中关村」→ URL 更新 → 点「查看 N 件好物」关闭 → 活跃条件可见、无溢出 → 商品详情（H1、立即兑换可点、聊一聊可见、无溢出）→ 打开购买确认弹窗并点「再想想」关闭 → 订单详情（H1 待交接、6 位交接码分组可见、确认收货按钮可见、无溢出）→ 积分明细（可用 1,880、签到按钮、无溢出）→ 个人中心（H1、导航、无溢出）→ 消息页（H1、无溢出）。全部视口 `document.scrollWidth`、`body.scrollWidth` ≤ 391（innerWidth + 1） |
| 22 | 移动端管理后台 | 以 admin cookie 进入：`/admin`（问候 H1、近 7 日趋势、无溢出）→ `/admin/listings`（H1、搜索框、切到「待审核」Tab 后移动卡片上的「通过商品「…」的审核」按钮可见、无溢出）→ `/admin/disputes`（H1、「查看/并处理纠纷 #」按钮可见、无溢出）→ `/admin/users`（H1、搜索框、无溢出）→ `/admin/reports`（H1、「处理举报 #」按钮可见、无溢出） |

## 5. 需求覆盖对照

| 任务要求 | 覆盖用例 |
|---|---|
| 1. 登录/首页：主视觉、列表/分类/专题、演示账号或学号登录、退出、错误密码 | 01-①~⑤、06-③ |
| 2. 浏览与详情：首页/逛闲置搜索/筛选 → 详情、收藏、出价 UI | 01-④⑤、02-⑥⑦⑧ |
| 3. 完整交易主线（两个独立账号/独立商品/UI 支付→交接码→确认→完成→评价→积分/状态/售出） | 03-⑨（另 05-⑯ 覆盖报价接受→支付） |
| 4. 订单取消/纠纷/管理后台：审核通过+驳回、纠纷列表+仲裁、举报处理、用户积分调整、普通学生 /admin 被拒 | 04-⑩~⑮、05-⑰⑱ |
| 5. 聊天：详情/订单发起会话、发送、未读、回复 | 06-⑲（另 03 中「联系卖家/联系买家」按钮可见） |
| 6. 签到、积分流水与积分增加 | 06-⑳、03-⑨（8 步）、04-⑭ |
| 7. 响应式 390×844：登录/首页/列表/详情/订单/个人中心/后台无横向溢出、关键操作可点 | 07-㉑㉒ |
| 8. 视觉/可访问性 smoke：console error 0、标题/按钮可见、图片加载/回退 | consoleGuard（全部 22 条）；01-④、02-⑥⑧、07；`assertImagesLoaded`（`naturalWidth>0` + 非空 alt）；首页可见 `a/button` 均有可访问名称；登录表单 label 关联；评分星/交接码等有 aria-label |

## 6. 缺陷发现与修复跟踪

| ID | 严重度 | 现象与最小复现 | 根因/证据 | 状态 |
|---|---|---|---|---|
| **BUG-01** | 中（影响主 CTA） | 买家在详情页出价成功 → 弹窗「报价已送达」→ 点「查看我的报价」→ 落到 `/me/offers` 的「收到的报价」空态（买家自己的报价在 `box=sent`）。复现：任一在售商品 → 出价 → 提交 → 查看我的报价 | `src/components/storefront/offer-modal.tsx` `goOffers()` 原先 `navigate('/me/offers')`；`src/pages/me/OffersPage.tsx` 默认 `box = received` | **已修复并回归**：web-store 改为 `/me/offers?box=sent`；`02` 用例 8 断言 URL box=sent、「我发出的」pressed、240/等待回复/撤回报价可见，全量通过 |
| **BUG-02** | 低（次要 UX 竞态） | 在受保护页面（如 `/me/orders/13`）点「退出登录」：偶发短暂到 `/` 后立刻被带到 `/login?redirect=%2Fme%2Forders%2F13`，而不是停留首页（从首页/公开页退出正常）。本次 `05` 调试时实际捕获到该落点 | `src/components/SiteLayout.tsx` `handleLogout()` 先 `await logout()`（`applyAuth(null)` 触发 `RequireAuth` 重定向）再 `navigate('/')`；`src/lib/auth.tsx` `RequireAuth` 在 user=null 时 `<Navigate to="/login?redirect=…">`。两处跳转竞态 | **已修复（最终集成时）**。修复：`src/components/SiteLayout.tsx` 的 `handleLogout()` 改为先 `navigate('/', { replace: true })` 再 `await logout()`，先离开受保护页面再清用户，避免 `RequireAuth` 带着原路径重定向；修复后全量 `npm run test:e2e` 复跑 22/22 通过。 |
| **BUG-03** | 中（协作项，非本套件首报） | 移动端 390px 下部分后台页面横向溢出 | 由其他 QA/lead 定位并转 web-admin 修复 | **已修复并回归**：`07` 用例 22 对 `/admin`、`/admin/listings`、`/admin/disputes`、`/admin/users`、`/admin/reports` 断言 `document.scrollWidth/body.scrollWidth ≤ 391`，全部通过 |
| **BUG-04** | 低（协作项，非本套件首报） | 首页移动端裁切 / Browse 筛选按钮 / goOffers 等由 lead 汇总的修复 | web-store 修复 | 本套件相关断言（`01` 首页、`02` 筛选/我的报价、`07` 首页）全部通过 |
| **OBS-01** | 低（可访问性建议） | 共享 `Alert` 组件是普通 `<div>`，没有 `role="alert"`/`aria-live`；交接码错误、积分调整校验等动态错误不会被读屏器主动播报。测试中改用文本断言 | `src/components/ui.tsx` `Alert` 实现；`OrderModals.tsx` 的 Handover 错误直接 `<Alert tone="error">{error}</Alert>`（同为 `Alert` 的 OfferModal 外面额外包了 `role="alert"`） | **未修改（建议后续在 Alert 加 `role="alert"`/tone 映射）**；不影响功能与本次验收 |

### 调试期排除的“假缺陷”（均为测试侧问题，记录以便复用）

- 顶部用户菜单在断言菜单项后再次点击按钮会**关闭**菜单（`logoutViaUi` 改为按菜单是否已打开决定是否点击）。
- 分类 chip 的可访问名带数量（如「教材书籍 5」），与「移除筛选条件：分类 · 教材书籍」同时命中 `/教材书籍/` —— 改用锚定正则 `/^教材书籍\s*\d*$/`。
- 出价成功弹窗的 accessible name 由「向卖家出个价」变为「报价已送达」，应重新定位 dialog。
- 详情页相关推荐的懒加载图片未滚动不会 `complete` —— 先 `primeLazyImages` 再 `assertImagesLoaded`。
- `GET /api/conversations/:id` 返回 `{conversation: …}` 而非扁平对象（测试误读为扁平 → `.map` of undefined）。
- 管理后台仪表盘「近 7 日流转趋势」同时是 `h2` 与图表 `<caption>`；改用 heading 角色。审计页默认 12 条/页，改用搜索定位较早日志。
- 移动端：已支付订单会把对应商品置为「交易中」，详情页按钮变「交易中，暂不可兑换」；移动端 `07` 另建一个 active 商品来验证购买弹窗；后台审核默认按最新排序，先切「待审核」Tab 再断言通过按钮。
- 购物/收藏等操作后金额断言使用 API 为准（避免 toast 文案或千分位差异造成的脆弱断言）。

## 7. 已知限制与未覆盖项（如实声明）

**未纳入本套 E2E 的页面/流程**（由 24 条接口测试或人工走查部分覆盖，但不在本次 22 条 E2E 断言内）：

- 注册页 UI 流程（`/register` 客户端校验）；发布/编辑商品、图片上传（`/publish`）；求购墙与我的求购（`/wanted`、`/me/wanted`）；用户主页/关注、举报商品/用户弹窗；通知中心 `/notifications`（未读点/全部已读）；规则页 `/rules`；404 页；「我的发布」的下架/重新上架/删除；我的报价的拒绝/撤回；订单「联系卖家/联系买家」按钮点击后的会话跳转（仅断言按钮可见，聊天从详情发起已在 06 覆盖）。
- 管理后台：订单管理列表/详情弹窗、运营配置（公告/分类 CRUD）、举报「驳回」分支、用户禁用/启用（含会话失效/商品下架）、审核详情弹窗、后台退出登录、管理员在移动端抽屉/快捷导航中的全部交互。
- 交易状态机的定时分支：15 分钟支付超时、72 小时自动确认、自动确认后的通知（由接口测试/服务维护任务覆盖，E2E 未实际等待）。
- 异常/容错：接口 500/网络断开时的重试 UI、图片 `onError` 回退到 `/images/placeholder.svg` 的故障注入。本次仅验证所有实际图片加载成功、都有 alt；`ListingCard`/`SmartImage` 的 onError 回退代码与 `public/images/placeholder.svg` 资源经源码走查存在，**未故意注入坏图触发**（因为会制造 404 console error）。
- 浏览器矩阵：仅 Microsoft Edge（Playwright 配置固定 msedge），未跑 Firefox/WebKit/Safari；未做真机测试。
- 可访问性：未引入 axe-core，只做了基于角色/标签的 smoke（H1/H2 可见、按钮/链接可访问名、表单 label、评分星/交接码 aria-label、图片 alt）。未做完整 WCAG 对比度/键盘焦点链路审计。
- 视觉回归：未做像素 diff 基线；截图仅作人工验收素材。
- 预约式说明：`npm run test:e2e` 依赖 `pretest:e2e` 构建 `dist/`；单独用 `npx playwright test` 而不先构建会得到 3100 的纯文本提示。
- `test-results/` 仅保留最近一次运行（当前为全量 22 passed）；截图为单独脚本在重新 seed 的演示库上生成，与 E2E 运行库互不影响。

## 8. 截图索引（`docs/screenshots/`，29 张，约 16:29 生成）

生成方式：`npx tsx scripts/qa-screenshots.ts`。脚本启动独立 e2e 服务并重新 seed（23 用户 / 36 商品 / 10 订单），用预置演示账号（知夏 `2023200123`、admin `admin123456`）走真实页面访问后截图；等待字体、图片与主要标题就绪，禁用动画；若 PNG < 12KB 视为空白直接报错。**桌面 1440×960，手机 390×844**；`*-full.png` 为整页长图，`*-code.png` 为交接码特写。

截图使用的真实演示数据（与 seed 当前状态一致）：知夏的待交接订单 **#9**（JBL 音箱，360 积分，卖家陈屿，买家端交接码截图显示 `382615`）；热门商品详情为 **#2「雅马哈 F310 民谣吉他 41 寸 + 原装琴包」**；与陈屿的会话 **#1**；后台仪表盘：22 位学生、23 件在售、3 件待审核、10 笔订单、1 起待处理纠纷、3 条待处理举报、流通积分 44,547、累计手续费 13。

### 8.1 桌面 1440 宽（16 张）

| 文件 | 尺寸 | 内容 |
|---|---|---|
| `desktop-login.png` | 1440×960 | 登录页整屏：左侧品牌美术区 + 右侧表单/3 个演示账号一键体验 |
| `desktop-home.png` | 1440×960 | 首页首屏：公告条 + Hero 主视觉（杂志拼贴、搜索、数据）|
| `desktop-home-full.png` | 1440×5186 | 首页整页长图（分类/精选/毕业季/求购墙/最新上架/信任/CTA）|
| `desktop-browse.png` | 1440×960 | 逛闲置：标题区 + 搜索/排序 + 分类 chips + 左侧筛选 + 卡片网格 |
| `desktop-graduation.png` | 1440×960 | 毕业季专题（`tag=毕业季`）深色编辑头图 + 筛选结果 |
| `desktop-listing-detail.png` | 1440×960 | 商品详情：图库 + 购买卡（价格/卖家/收藏/聊一聊/出价）+ 描述 |
| `desktop-order-detail.png` | 1440×960 | **买家待交接订单**：状态 Hero + 6 位交接码 + 下一步操作/摘要 |
| `desktop-order-detail-code.png` | 1440×960 | 交接码特写（同屏含「向卖家出示这 6 位交接码」与确认收货/申请售后/取消订单）|
| `desktop-order-detail-full.png` | 1440×2434 | 订单详情整页长图（商品/交接信息/时间线/费用/评价区）|
| `desktop-points.png` | 1440×960 | 积分明细：可用/冻结/累计 + 签到卡 + 规则 + 流水（知夏真实数据）|
| `desktop-messages.png` | 1440×960 | 消息中心：会话列表（知夏↔陈屿等）+ 聊天窗口 + 快捷回复 |
| `desktop-admin-dashboard.png` | 1440×960 | 管理后台总览：指标卡 + 7 日趋势 + 待审核队列 + 分类/校区分布 |
| `desktop-admin-dashboard-full.png` | 1440×2140 | 后台总览整页长图 |
| `desktop-admin-listings.png` | 1440×960 | 商品审核（待审核 Tab）：审核队列行 + 通过/驳回操作 |
| `desktop-admin-disputes.png` | 1440×960 | 纠纷处理列表（待处理优先）|
| `desktop-admin-users.png` | 1440×960 | 用户管理：搜索/筛选/用户表格/调分与禁用入口 |

### 8.2 手机 390 宽（13 张）

| 文件 | 尺寸 | 内容 |
|---|---|---|
| `mobile-login.png` | 390×844 | 手机登录页（品牌区简化 + 表单 + 演示账号）|
| `mobile-home.png` | 390×844 | 手机首页首屏（公告 + Hero + 搜索 + 数据）|
| `mobile-home-full.png` | 390×8182 | 手机首页整页长图（可抽查所有区块单列布局）|
| `mobile-browse.png` | 390×844 | 手机逛闲置（搜索/筛选按钮/排序/分类 chips/双列卡片）|
| `mobile-listing-detail.png` | 390×844 | 手机商品详情（图库 + 购买卡 + 价格/卖家/底部操作条）|
| `mobile-order-detail.png` | 390×844 | 手机订单详情首屏（待交接 Hero + 进度）|
| `mobile-order-detail-code.png` | 390×844 | 手机订单详情滚动到 6 位交接码特写 |
| `mobile-order-detail-full.png` | 390×4725 | 手机订单详情整页长图 |
| `mobile-points.png` | 390×844 | 手机积分明细（可用积分卡 + 签到卡 + 规则）|
| `mobile-me.png` | 390×844 | 手机个人中心（用户卡 + 横向导航 + 概览）|
| `mobile-messages.png` | 390×844 | 手机聊天页（单栏会话 + 消息气泡 + 输入区）|
| `mobile-admin-dashboard.png` | 390×844 | 手机管理后台总览（顶部栏 + 快捷导航 + 指标卡）|
| `mobile-admin-listings.png` | 390×844 | 手机商品审核列表（搜索 + 移动卡片 + 查看/审核操作）|

### 8.3 报告 / PPT 推荐用图（优先引用）

- 首页/登录：`desktop-login.png`、`desktop-home.png`、`mobile-home.png`、`mobile-login.png`
- 浏览/详情：`desktop-browse.png`、`desktop-listing-detail.png`、`desktop-graduation.png`、`mobile-listing-detail.png`
- 交易核心：`desktop-order-detail.png`（含交接码 382615）、`desktop-order-detail-code.png`、`mobile-order-detail-code.png`、`desktop-order-detail-full.png`
- 积分/消息：`desktop-points.png`、`desktop-messages.png`、`mobile-points.png`、`mobile-messages.png`
- 后台：`desktop-admin-dashboard.png`、`desktop-admin-listings.png`、`desktop-admin-disputes.png`、`desktop-admin-users.png`、`mobile-admin-dashboard.png`
- 长图备选：`desktop-home-full.png`、`desktop-admin-dashboard-full.png`、`mobile-home-full.png`、`mobile-order-detail-full.png`

> 所有截图均为真实页面、真实预置数据；没有任何后期合成或占位图。尺寸与文件大小明细见上表（亦可在 `docs/screenshots/` 直接查看）。

## 9. 测试实现备注（可维护性）

- **独立数据**：`tests/e2e/helpers.ts` 的 `ApiActors` 管理独立 `APIRequestContext`（各自 cookie jar），每个用例/文件通过 `register()` 生成唯一学号（`27` + 时间戳 + 序号 + 随机）与唯一昵称；`createListing()` 发布并（默认）经管理员 API 审核通过；标题含唯一关键词，便于搜索/筛选断言。测试不依赖种子订单；`03` 的买家/卖家/商品与订单全部当次创建。
- **真实 UI + API 双证**：关键状态均既断言 UI（标题/按钮/aria/文本）又用 `page.request`/独立 API 会话校验服务端状态（余额、冻结、订单状态、流水、sold/off_shelf、审计日志等），避免只测“表面文案”。
- **consoleGuard**（`fixtures.ts` 自动 fixture）：收集 `console.error` 与 `pageerror`，忽略游客 `GET /api/auth/me` 401 与 favicon；测试可显式 `allow()` 预期 4xx（错误密码 401、错交接码 400）；fixture teardown 断言为 0。第二 browser context 用 `consoleGuard.attach(page)` 一并守护。
- **稳健选择器**：优先 role/label/可访问名（如 `通过商品「…」的审核`、`交接码 x x x x x x`、`确认支付 300 积分`、`查看并处理纠纷 #id`），避免样式类名与 nth-child；数字/格式断言多通过 API，仅关键文案做 UI 断言。
- **等待策略**：`expect` 自动重试（默认 10s）+ `waitForURL`/`expect.poll` 等状态，不用硬 sleep；截图脚本才有 400–900ms 的排版稳定等待。
- **测试隔离**：`workers: 1`、`fullyParallel: false`；单次运行内各 spec 用唯一账号与数据，允许单独跑任一 spec。`04` 内部按声明顺序共享其当次创建的数据（审核→纠纷→举报→调分→审计）；独立跑 `04` 整体通过。
- **可重复性**：每次 `npm run test:e2e` 由 `scripts/e2e-server.ts` 先 `resetAndSeed()` 重建 `.e2e/e2e.db`；上传目录在 `.e2e/uploads`；不触碰 `data/app.db`。
- **截图脚本**：`scripts/qa-screenshots.ts` 自行管理 3100 服务生命周期（等待空闲→启动→`/api/health` 就绪→截图→`taskkill`），使用 Edge 无头；API discovery 选取演示数据（知夏待交接订单、热门多图商品、陈屿会话）；PNG 体积下限 12KB 防空白；输出清单与大小。

---

*报告生成时间：2026-12-21 · 测试执行：`qa-e2e` · 产品代码/seed/样式未由 QA 修改（写作用域仅 `tests/e2e/**`、`docs/screenshots/**`、`docs/TEST_REPORT.md`、`scripts/qa-screenshots.ts`）。*
