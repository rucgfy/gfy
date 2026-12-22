# 拾集 RUC · 种子数据与本地图片素材说明

> 对应任务：`task-4`（data-seed）。实现文件：`server/seed.ts`；图片：`public/images/items/`、`public/images/editorial/`；校验/抓图脚本：`scripts/`。
> 本文档记录：数据规模、演示账号与体验路线、36 件商品与图片来源授权、账本不变量、维护任务兼容性与验证证据。
> 说明：所有姓名、学号、聊天内容、订单与纠纷均为**虚构的课程演示数据**，不指向任何真实个人。

---

## 1. 快速开始

在 `D:\agent1` 下执行（**建议先停止占用 DB 的 API 进程**）：

```powershell
# 清空全部业务表 + sqlite_sequence 并写入种子（等价于 npm run reset）
npx tsx server/seed.ts --reset

# 空库时写入；已有用户时跳过（server/index.ts 启动时自动调用 seedIfEmpty）
npx tsx server/seed.ts

# 深度一致性校验（482 项断言）
npx tsx scripts/verify-seed.ts

# 图片：可读性、尺寸（商品图 ≥800 宽、每张 ≤300KB）、DB 引用
python scripts/verify-assets.py

# 自动维护任务不应立刻改变种子订单
npx tsx scripts/check-maintenance.ts

# 真实 API 冒烟（需先启动 API；脚本会读会话/浏览等，跑完建议再 reset 一次）
$env:PORT = "3104"; npx tsx server/index.ts     # 另开一个终端
node scripts/smoke-api.mjs
```

- 种子时间全部相对「执行 seed 的此刻」生成（`Date.now()`），所以**任何时候 reset 都是新鲜的**（最近 14 天内）。
- DB 路径：`data/app.db`（`APP_DB_PATH` 可覆盖，默认 `cwd/data/app.db`）。`data/app.db` 在 `.gitignore` 中，不纳入仓库，需要时由 seed 生成。
- 运行 seed 时会**校验每一张商品图真实存在**（`public/images/items/...` 缺失会直接报错）；请勿删除 `public/images` 下的种子图片。
- **`pending_payment` 的 `expires_at` = seed 执行时刻 + 45 分钟**。若 demo 在 seed 45 分钟后才进行，`runOrderMaintenance()` 会按契约自动取消该单（相机回到 active，无流水变动，自洽）；想让「待支付」演示始终存在，在演示前重新执行 `--reset` 即可。
- `pending_confirm` 的 `auto_confirm_at` = 交接时间 + 72h（seed 后约 2 天）；`disputed` / `pending_handover` 的 `auto_confirm_at` 为 `NULL` —— 启动维护任务**不会**立即改变任何种子订单（见 §7）。

---

## 2. 数据总览（reset 后的真实统计）

| 表 | 数量 | 说明 |
|---|---|---|
| users | **23** | 1 管理员 + 22 学生（含演示账号 2 名）；覆盖 4 校区、12 个学院、本科/硕士/博士/留学生/交换生 |
| categories | **8** | 固定 8 个 slug，图标与 `CATEGORY_ICONS` 一致 |
| listings | **36** | active 23 · pending 3 · reserved 4 · sold 3 · rejected 1 · draft 1 · off_shelf 1 |
| listing_images | 36 | 每件 1 张本地图（36 张独立图，全部被引用） |
| orders | **10** | completed 3 · pending_payment 1 · pending_handover 1 · pending_confirm 1 · disputed 1 · cancelled 2 · refunded 1 |
| order_events | 32 | 每单时间线完整、时间递增；type 与 api-trade 约定一致 |
| offers | **10** | pending 4（陈屿收到 3 + 知夏收到 1）· accepted 1 · rejected 2 · withdrawn 1 · expired 2 |
| conversations / messages | **8 / 42** | 知夏↔陈屿：JBL 音箱 9 条 + XM4 5 条；其余 6 个会话 |
| favorites | **59** | 知夏 8 条；陈屿收到收藏；`favorite_count` 由触发器与 rows 保持一致 |
| follows | **21** | 无自关注；陈屿粉丝 6、知夏粉丝 4 |
| wanted_posts | **8** | open 6 · fulfilled 1 · closed 1；含「求购 2025 考研英语一真题」 |
| reviews | **5** | 两单双评（XM4、新闻学概论）；一单单评（台灯）；含 1 条 4 星建设性意见 |
| disputes | **2** | #1 humid 已仲裁退款（resolved_refund）；#2 kindle **open**（管理员待处理） |
| reports | **5** | pending 3（2 商品 + 1 用户）· resolved 1（已下架护肤套装）· dismissed 1（教材盗版误报） |
| notifications | **102** | 知夏未读 3 / 陈屿未读 8 / 管理员未读 7；已读若干 |
| announcements | **6** | active 5 + 1 条已结束的内测公告（active=0） |
| audit_logs | **8** | listing.approve / listing.reject / dispute.refund / report.takedown / report.dismiss / announcement.create |
| checkins | **56** | 知夏今天未签、昨天/前天/大前天已签（连续 3 天）；陈屿今天已签（连续 5 天）；维桢连续 7 天 |
| point_transfers / point_ledger | 91 / 184 | 22 注册礼 + 56 签到 + 13 笔订单冻结/结算/退款，全部经 `postTransfer` |

**积分账本（`auditLedger()`）：**

```
balanced = true
totalUserAvailable = 43779
totalUserFrozen    = 768     (知夏 360 + 乐仪 320 + 一诺 88)
mint               = -44560  (22×2000 注册礼 + 56×10 签到)
fee                = +13     (XM4 12 + 台灯 1；新闻学概论手续费 0)
43779 + 768 + (-44560) + 13 = 0
```

- 所有学生注册礼 2000 分（`grant`，memo「新用户注册礼」）；管理员不发积分（0/0）。
- `release` 分录按 lead 裁决的新符号：`buyer frozen -amount`、`seller available +sellerReceives`、`system fee +fee`（fee>0 时；fee=0 省略）。`mint` 为负、`fee` 为正。
- `freeze`：`buyer available -amount / buyer frozen +amount`；`refund`：`buyer frozen -amount / buyer available +amount`。
- 无负余额；账户余额 = 该用户最后一条流水的 `balance_after`；每个 transfer 的 `SUM(delta)=0`；`fee` 桶余额 = fee 流水合计；冻结总额 = `pending_handover + pending_confirm + disputed` 金额之和（360+88+320=768）。

**演示账号余额：**

| 登录 ID | 姓名 / 昵称 | 可用 | 冻结 | 说明 |
|---|---|---|---|---|
| `2023200123` / `ruc123456` | 林知夏 / 知夏 | **1080** | **360** | 买过 XM4（600 已结算）+ JBL 音箱（360 冻结中） |
| `2024100567` / `ruc123456` | 陈屿 / 陈屿 | **2638** | 0 | 初始 2000 + 卖 XM4 到账 588 + 签到 50 |
| `admin` / `admin123456` | 平台管理员 / 拾集小管家 | 0 | 0 | 管理员不参与积分交易 |

> 付费订单完成后卖家实收 = amount − fee：XM4 600→588（fee 12）、台灯 72→71（fee 1）、新闻学概论 36→36（fee 0，release 省略 fee 分录）。所有金额在 `orders.fee_points / seller_receives` 与 `point_ledger` 中一一对应（`scripts/verify-seed.ts` 逐单校验）。

---

## 3. 演示账号与体验路线

### 3.1 买家体验 · 林知夏（`2023200123` / `ruc123456`，新闻学院 2023 级本科，中关村校区）

- 积分：**可用 1080 / 冻结 360**；今日**未签到**（连续 3 天：昨天、前天、大前天；点一下「签到」即可 +10）。
- 订单（2 单，`GET /api/orders?role=all`）：
  - `#9` **待交接**（买家）：`JBL Flip 5 便携蓝牙音箱`（卖家 陈屿，360 积分，交接码 **382615**，交接地点 图书馆南门，昨晚已支付、冻结 360）。→ 我的订单 → 待交接 → 可看到 6 位交接码。
  - `#1` **已完成**（买家）：`索尼 WH-1000XM4 头戴式降噪耳机`（卖家 陈屿，600 积分，11 天前完成；已双评 5★+5★，`canReview=false`）。
- 商品（`/api/me/listings`，2 件）：active `富士 instax mini 11 拍立得（奶白）+ 20 张相纸`（260 分，收到 1 条待回报价）；draft 草稿 `换季衣橱整理｜卫衣 + 衬衫 + 针织开衫（M 码打包）`。
- 收藏 8 件（`/api/me/favorites`）：MacBook、MX Keys、吉他、曼昆经济学、X100F、大行折叠车、JBL 音箱、NB 574。
- 报价：收到 **青禾 230 分** 对拍立得的待回报价（`/api/me/offers?box=received` → pending 1）；自己发出的 XM4 600 分报价已被接受（`box=sent` accepted 1）。
- 消息（3 个会话）：`/messages/1` 与陈屿关于 JBL 音箱（**9 条**自然对话，最后一条「好嘞，麻烦学长啦～」）；`/messages/2` 与陈屿关于 XM4（5 条）；`/messages/5` 与嘉禾约看吉他（4 条，最后一条未读 → 未读消息 1）。
- 未读通知 3 条：待交接提醒 / 青禾的新报价 / 嘉禾的新消息；已读 5 条（审核通过、交易完成、收到评价、卖家已确认交接、欢迎）。
- **推荐路线**：登录 → 首页（毕业季/推荐）→ 我的订单（待交接 `#9` 看交接码、已完成 `#1` 看双评）→ 消息（JBL 9 条）→ 我的收藏 → 我收到的报价（青禾 230 可接受/拒绝）→ 积分（签到按钮可点、3 天连续、流水含冻结 360）→ 我的商品（拍立得在售 + 草稿）→ 发布闲置。

### 3.2 卖家体验 · 陈屿（`2024100567` / `ruc123456`，信息学院 2024 级硕士，中关村校区）

- 积分：**可用 2638 / 冻结 0**；今日**已签到**（连续 5 天）。
- 商品（8 件，`/api/me/listings`）：**active 5** = `罗技 MX Keys 无线键盘 + 原装掌托`(280)、`Anker 65W 氮化镓三口充电器`(65)、`小米手环 8 NFC 版 + 2 条备用表带`(95)、`《算法导论》第三版 英文影印版 + 习题册`(68)、`捷安特 公路自行车 S 码`(520)；**reserved 2** = `Kindle 电子书阅读器 8G`（纠纷中）、`JBL Flip 5`（待交接）；sold 1 = XM4。
- 报价（`/api/me/offers?box=received`）：**待回 3 条** —— 予安 250 分（MX Keys）、见山 450 分（捷安特）、星野 80 分（小米手环）；另有 accepted 1（知夏 600 → 关联订单 `#1`）、rejected 1（苏晚 230）、withdrawn 1（星野 50 充电器）、expired 2（予安 580 XM4、叙白 300 Kindle）。→ 可直接「接受」予安 250：应生成 250 分 `pending_payment` 订单（`expires_at` = 现在 +15 分钟）。
- 卖家订单（`/api/orders?role=seller`，3 单）：`#9` **待交接**（知夏 JBL，待输入交接码 382615）、`#5` **纠纷处理中**（乐仪 Kindle，320 冻结，等管理员仲裁）、`#1` 已完成（知夏 XM4，588 到账 5.0 分）。
- 消息（4 个会话，3 条未读）：`/messages/1` JBL（知夏）、`/messages/2` XM4（知夏）、`/messages/4` 捷安特（见山 450 报价前沟通）、`/messages/6` Kindle（乐仪：已申请纠纷）。
- 未读通知 8 条：买家已支付（JBL）、3 条新报价、发起纠纷、3 条未读私信通知；已读 5 条。
- **推荐路线**：登录 → 我的商品（5 件在售）→ 报价管理（3 条待回 → 接受/拒绝/继续聊）→ 订单（待交接 `#9` 输入交接码；纠纷 `#5`）→ 消息 → 通知 → 签到 → 积分流水（XM4 结算 588、签到 5 天）。

### 3.3 管理员 · 拾集小管家（`admin` / `admin123456`）

- `/api/admin/stats`（真实接口值）：`users=22`（学生数）、`activeListings=23`、`pendingListings=3`、`totalOrders=10`、`completedOrders=3`、`openDisputes=1`、`pendingReports=3`、`totalPointsIssued=44560`、`totalPointsCirculating=44547`、`totalFees=13`。
- 待审核商品 3 件：`法硕联考《考试分析》+ 配套背诵手册（2025 版）`（一诺，通州）、`AirPods Pro 2 USB-C 国行`（予安）、`全新未拆 iPhone 15 128G 国行（浅蓝色）`（星野，已被 2 次举报 + 1 次用户举报）。
- 待处理纠纷 1 件：`#2` Kindle（乐仪 申请人，陈屿 卖家，320 冻结）→ 可在后台「退款」（退回乐仪 320、Kindle 重新上架 active）或「放款」（扣 fee 6，陈屿到账 314，Kindle → sold），两条路径账本都自洽。
- 待处理举报 3 件（列表 `/admin/reports?status=pending`）：#1 予安举报 iPhone「疑似诈骗」、#2 白露举报 iPhone「虚假描述」、#3 予安举报用户 星野「疑似诈骗」；已处理：#4 resolved（护肤套装已下架，同时写入 `report.takedown` 审计）、#5 dismissed（教材盗版误报）。
- 运营配置：8 分类、6 条公告（5 active + 1 已结束）、8 条审计日志（含 `listing.approve`×3、`listing.reject`、`dispute.refund`、`report.takedown`、`report.dismiss`、`announcement.create`）。
- **推荐路线**：登录 → 管理后台 → 商品审核（3 件 pending，通过/驳回）→ 纠纷处理（先看 `#2` Kindle 再仲裁）→ 举报处理（3 pending）→ 订单/用户/审计/公告/分类。

### 3.4 其他 20 个学生账号（密码均为 `ruc123456`）

| 学号 | 姓名 / 昵称 | 学院 · 学历 · 年级 · 校区 | 在种子里的角色（示例） |
|---|---|---|---|
| 2022200331 | 苏晚 / 苏晚 | 文学院 · 本科 2022级 · 中关村 | 买《新闻学概论》并留下 4★ 建设性评价；卖考研英语真题；羽绒服订单取消后获退款 |
| 2023100418 | 周予安 / 予安 | 新闻学院 · 本科 2023级 · 中关村 | 卖黑胶唱机、挂出 AirPods（pending）；对 MX Keys 报价 250 待回；举报 2 次 |
| 2023200775 | 沈嘉禾 / 嘉禾 | 艺术学院 · 本科 2023级 · 中关村 | 卖吉他、X100F（被叙白拍下待支付）；与知夏约看吉他 |
| 2023100229 | 梁书宁 / 书宁 | 公共管理学院 · 本科 2023级 · 中关村 | 卖传播学教程、新闻学概论（已售，收到 4★） |
| 2022200586 | 唐乐仪 / 乐仪 | 外国语学院 · 本科 2022级 · 中关村 |  Kindle 纠纷申请人；挂出被驳回的网课（rejected）；羽绒服卖家 |
| 2021100208 | 顾承宇 / 承宇 | 经济学院 · 本科 2021级 · 中关村 | 毕业季卖家：台灯（已售）、哲学史、原木衣柜 |
| 2024200910 | 宋知微 / 知微 | 统计学院 · 硕士 2024级 · 中关村 | 加湿器纠纷买家（已仲裁退款 85） |
| 2023300105 | 何见山 / 见山 | 商学院 · 本科 2023级 · 通州 | 卖羽毛球拍（待确认）、大行折叠车；对捷安特报价 450 待回 |
| 2023300246 | 陆一诺 / 一诺 | 法学院 · 本科 2023级 · 通州 | 挂出法硕资料（pending）；买羽毛球拍已交接待确认（88 冻结） |
| 2022300117 | 温以宁 / 以宁 | 应用经济学院 · 本科 2022级 · 通州 | 加湿器卖家（已退款）；签到连续 3 天 |
| 2024200233 | 江叙白 / 叙白 | 高瓴人工智能学院 · 硕士 2024级 · 中关村 | 卖 MacBook、哑铃；拍下 X100F（pending_payment 1380）；Kindle 报价已失效 |
| 2025100188 | 叶青禾 / 青禾 | 信息资源管理学院 · 本科 2025级 · 中关村 | 买台灯并 5★ 评价；对知夏拍立得报价 230 待回 |
| 2025200319 | 许星野 / 星野 | 数学学院 · 本科 2025级 · 中关村 | 挂出被多次举报的 iPhone（pending）；报价手环 80 待回；发布求购 |
| 2022400102 | 程子墨 / 子墨 | 国际关系学院 · 本科 2022级 · 苏州 | 卖露营椅套装（苏州） |
| 2023400121 | 白露 / 白露 | 国际学院 · 本科 2023级 · 苏州 | 卖小书桌；对 NB 鞋报价 160 被拒；举报 iPhone |
| 2021500109 | 米娅 / Mia | 国际学院 · 留学生 2022级 · 苏州 | 卖 NB 574；拒绝 160 报价 |
| 2023500217 | 尹在熙 / 在熙 | 商学院 · 交换生 2023级 · 中关村 | 护肤套装卖家（被举报后下架 off_shelf）；举报教材被驳回 |
| 2022200714 | 秦书言 / 书言 | 历史学院 · 本科 2022级 · 张自忠路 | 卖双肩包、行李箱；发布考研英语求购 |
| 2020000301 | 罗维桢 / 维桢 | 社会与人口学院 · 博士 2020级 · 中关村 | 连续签到 7 天；收藏哲学史、传播学教程等 |
| 2024200440 | 贺云舒 / 云舒 | 财政金融学院 · 硕士 2024级 · 中关村 | 卖曼昆教材（被星野拍下后取消，商品回到在售）；收藏 MX Keys、吉他 |

> 说明：为避免剧透/脚本耦合，表中只列部分角色；完整关系见数据库与 seed 源码。所有账号均 `active`。

---

## 4. 商品 ↔ 图片清单

- 图片编号 `I-01`～`I-36` 与 `public/images/items/` 36 个文件一一对应；每件商品恰好 1 张图（图片 URL：`/images/items/<file>`）。
- 来源代码：**U** = Unsplash（Unsplash License，可免费使用）；**SS** = StockSnap（CC0 1.0）；**WM** = Wikimedia Commons（CC0 或 CC BY-SA，署名见 §5）。
- 商品 id 与 `listings.id` 一致（reset 后稳定）；这些 id 由插入顺序决定。

| id | 商品（标题） | 卖家 | 状态 | 积分 | 校区 | 图片文件（编号） | 来源 |
|---|---|---|---|---|---|---|---|
| 1 | 索尼 WH-1000XM4 头戴式降噪耳机（黑色） | 陈屿 | sold | 600 | 中关村 | `digital-headphones-sony.jpg` (I-01) | U |
| 2 | 雅马哈 F310 民谣吉他 41 寸 + 原装琴包 | 嘉禾 | active | 380 | 中关村 | `hobbies-guitar.jpg` (I-02) | U |
| 3 | 罗技 MX Keys 无线键盘 + 原装掌托 | 陈屿 | active | 280 | 中关村 | `digital-keyboard-mxkeys.jpg` (I-03) | U |
| 4 | Kindle 电子书阅读器 8G（带保护套 + 充电线） | 陈屿 | reserved（disputed） | 320 | 中关村 | `digital-kindle.jpg` (I-04) | SS |
| 5 | 北欧风 金属护眼台灯（黑色，可调角度） | 承宇 | sold | 72 | 中关村 | `dorm-desk-lamp.jpg` (I-05) | U |
| 6 | 《传播学教程》郭庆光 第二版 + 手写框架笔记 | 书宁 | active | 28 | 中关村 | `books-communication.jpg` (I-06) | U |
| 7 | 优衣库 轻型羽绒服 女 M 码 明黄色 | 乐仪 | active | 150 | 中关村 | `fashion-down-jacket.jpg` (I-07) | U |
| 8 | 考研英语一 黄皮书真题 2015–2024 + 高频词汇本 | 苏晚 | active | 45 | 中关村 | `books-kaoyan-english.jpg` (I-08) | U |
| 9 | MacBook Air M1 13 寸 8G+256G 深空灰 | 叙白 | active | 1680 | 中关村 | `digital-macbook.jpg` (I-09) | U |
| 10 | 捷安特 公路自行车 S 码｜通勤骑行两用 | 陈屿 | active | 520 | 中关村 | `transport-giant-bike.jpg` (I-10) | U |
| 11 | 小鲸鱼 桌面加湿器 2.5L（静音带夜灯） | 以宁 | active | 85 | 通州 | `dorm-humidifier.jpg` (I-11) | WM |
| 12 | Anker 65W 氮化镓三口充电器（2C1A） | 陈屿 | active | 65 | 中关村 | `digital-charger-anker.jpg` (I-12) | U |
| 13 | 《新闻学概论》李良荣 第七版 + 期末复习提纲 | 书宁 | sold | 36 | 中关村 | `books-journalism.jpg` (I-13) | U |
| 14 | 宿舍小书桌 100×60cm｜白色简约款 | 白露 | active | 48 | 苏州 | `dorm-bed-desk.jpg` (I-14) | U |
| 15 | 铁三角 AT-LP60X 黑胶唱机 + 唱针 + 2 张唱片 | 予安 | active | 520 | 中关村 | `hobbies-vinyl.jpg` (I-15) | U |
| 16 | 曼昆《经济学原理》第八版 上下册 + 课后题答案 | 云舒 | active | 62 | 中关村 | `books-economics.jpg` (I-16) | U |
| 17 | 小米手环 8 NFC 版 + 2 条备用表带 | 陈屿 | active | 95 | 中关村 | `digital-smartband.jpg` (I-17) | U |
| 18 | 《西方哲学史》罗素 上下卷（商务印书馆） | 承宇 | active | 55 | 中关村 | `books-philosophy.jpg` (I-18) | U |
| 19 | 迪卡侬 羽毛球拍 BR 590 对拍 + 6 只球 | 见山 | reserved（pending_confirm） | 88 | 通州 | `sports-badminton.jpg` (I-19) | U |
| 20 | New Balance 574 复古跑鞋 38 码 卡其棕 | Mia | active | 180 | 苏州 | `fashion-sneakers.jpg` (I-20) | U |
| 21 | 富士 instax mini 11 拍立得（奶白）+ 20 张相纸 | 知夏 | active | 260 | 中关村 | `digital-instant-camera.jpg` (I-21) | U |
| 22 | 大行 DAHON EEZZ 折叠自行车｜16 寸 9 速 | 见山 | active | 420 | 通州 | `transport-folding-bike.jpg` (I-22) | WM |
| 23 | 《算法导论》第三版 英文影印版 + 习题册 | 陈屿 | active | 68 | 中关村 | `books-algorithms.jpg` (I-23) | U |
| 24 | JBL Flip 5 便携蓝牙音箱（黑色） | 陈屿 | reserved（pending_handover） | 360 | 中关村 | `hobbies-speaker.jpg` (I-24) | U |
| 25 | 学院风双肩包 可放 14 寸电脑（灰蓝色） | 书言 | active | 58 | 张自忠路 | `fashion-backpack.jpg` (I-25) | U |
| 26 | 富士 X100F 复古数码相机 + 原装皮套 | 嘉禾 | reserved（pending_payment） | 1380 | 中关村 | `digital-camera-fuji.jpg` (I-26) | U |
| 27 | 毕业季｜原木色两门衣柜（可拆装，自提） | 承宇 | active | 128 | 中关村 | `dorm-wardrobe.jpg` (I-27) | U |
| 28 | 骆驼 户外露营折叠椅两把 + 防潮垫 + 露营灯 | 子墨 | active | 78 | 苏州 | `sports-camping.jpg` (I-28) | U |
| 29 | 法硕联考《考试分析》+ 配套背诵手册（2025 版） | 一诺 | pending | 78 | 通州 | `books-law.jpg` (I-29) | U |
| 30 | AirPods Pro 2 USB-C 国行 + 原装充电仓 | 予安 | pending | 520 | 中关村 | `digital-earbuds-airpods.jpg` (I-30) | U |
| 31 | 奶白色 24 寸行李箱（万向轮 + TSA 海关锁） | 书言 | active | 120 | 张自忠路 | `other-suitcase.jpg` (I-31) | U |
| 32 | 迪卡侬 六角包胶哑铃一对（单只 10kg） | 叙白 | active | 145 | 中关村 | `sports-dumbbells.jpg` (I-32) | U |
| 33 | 2026 考研英语全程班网课（可共享账号） | 乐仪 | rejected | 120 | 中关村 | `digital-online-course.jpg` (I-33) | U |
| 34 | 换季衣橱整理｜卫衣 + 衬衫 + 针织开衫（M 码打包） | 知夏 | draft | 88 | 中关村 | `fashion-clothes-bundle.jpg` (I-34) | U |
| 35 | 兰蔻 水乳护肤套装（全新未拆，朋友送的） | 在熙 | off_shelf | 199 | 中关村 | `other-skincare.jpg` (I-35) | U |
| 36 | 全新未拆 iPhone 15 128G 国行（浅蓝色） | 星野 | pending | 1888 | 中关村 | `digital-iphone.jpg` (I-36) | U |

**状态说明**：`active` 在售 23、`pending` 待审核 3（#29/#30/#36）、`reserved` 交易中 4（#4 纠纷 / #19 待确认 / #24 待交接 / #26 待支付）、`sold` 已售 3（#1/#5/#13）、`rejected` 未通过 1（#33：虚拟网课/账号共享存在版权风险）、`draft` 草稿 1（#34）、`off_shelf` 已下架 1（#35：举报核查后下架）。

- **毕业季专区**（active 且 `tags` 含「毕业季」）：#2 吉他、#18 哲学史、#21 拍立得、#22 大行折叠车、#27 衣柜、#31 行李箱 —— 共 **6** 件（`/api/home` 的 `graduation` 返回 6 件；此外 #5 台灯（sold）、#24 JBL 音箱（reserved）、#26 富士 X100F（reserved）也带「毕业季」标签，合计 9 件）。
- **四校区**（全部 36 件）：中关村 27、通州 4（#11/#19/#22/#29）、苏州 3（#14/#20/#28）、张自忠路 2（#25/#31）；其中 active 23 件：中关村 16、苏州 3、通州 2、张自忠路 2 —— 四个校区均有在售商品。
- **成色**：轻微使用 19、几乎全新 13、明显使用 2、全新未拆 2；**交易方式**：仅面交 26、面交/快递 9、仅快递 1（#11 加湿器，走快递服务站）—— 三种均有。
- 文字校验：标题 2–40 字、描述 40–200 字、标签 3–10 个且每个 ≤12 字（`verify-seed.ts` 全量检查）。
- **图片为免费图库的示意图**：与商品品类/气质匹配（耳机、相机、书、自行车、台灯、吉他、黑胶、露营等），个别为近似款式（如 Kindle 通用电子书阅读器、富士旁轴风相机、JBL 便携音箱、兰蔻护肤套装为示意），课程演示场景下不构成对具体品牌实物的承诺；`README/SEED_DATA` 中已记录来源，避免误导。

---

## 5. 图片素材来源与授权

### 5.1 Editorial（`public/images/editorial/`，6 张，全部 ≤300KB、宽 ≥1200px）

| 文件 | 尺寸 | 用途建议 | 来源 / 作者 / 授权 |
|---|---|---|---|
| `hero-1.jpg` | 1200×1500（4:5 竖版） | 首页主视觉 / 登录页左图 | Unsplash `photo-1524995997946-a1c2e315a42f`（图书馆弧形书架；Unsplash License） |
| `hero-2.jpg` | 1200×800 | 首页「毕业季」卡片 / 横幅 | Unsplash `photo-1541339907198-e08756dedf3f`（毕业抛帽；Unsplash License） |
| `hero-3.jpg` | 1200×800 | 首页「同学共读」/ 社区卡片 | Unsplash `photo-1523240795612-9a054b0db644`（图书馆自习；Unsplash License） |
| `campus-1.jpg` | 1200×800 | 首页/浏览页校园氛围（前端 `BrowsePage.tsx` 已引用） | Wikimedia Commons **File:20210601 IMG 9807.jpg**，作者 **David290**，**CC BY-SA 4.0** |
| `campus-2.jpg` | 1200×800 | 备用校园图（明德楼） | Wikimedia Commons **File:Mingde Complex.JPG**，作者 **阳之下光**，**CC BY 3.0** |
| `books-1.jpg` | 1200×800 | 书籍/阅读主题区块 | Unsplash `photo-1481627834876-b7833e8f5570`（图书馆书架；Unsplash License） |

> 署名要求：`campus-1.jpg` 与 `campus-2.jpg` 为 Wikimedia Commons 的 CC BY-SA / CC BY 素材，公开使用时请保留作者与许可信息。其余 Unsplash 图片按 Unsplash License 可免费使用（无需署名，建议注明来源）。`hero-2.jpg` / `hero-3.jpg` 的 Unsplash 原图链接见 `scripts/_candidates/final_manifest.json`。

### 5.2 非 Unsplash 商品图（3 张，其余 33 张为 Unsplash）

| 文件 | 说明 | 来源 / 作者 / 授权 |
|---|---|---|
| `digital-kindle.jpg` | 960×640，Kindle E-Reader 实拍 | StockSnap《Kindle E-Reader》by **Mik Skuza**，**CC0 1.0**，<https://stocksnap.io/photo/kindle-e-reader-TA94K26OX5> |
| `dorm-humidifier.jpg` | 1050×1500，白色鲸鱼加湿器 | Wikimedia Commons《Humidifier》by **Holmes**，**CC0 1.0**，<https://commons.wikimedia.org/w/index.php?curid=115584358> |
| `transport-folding-bike.jpg` | 1200×1278，DAHON 折叠车 | Wikimedia Commons《DAHON EEZZ Vertical Folding Bicycle》by **DAHON North America**，**CC BY-SA 4.0**，<https://commons.wikimedia.org/w/index.php?curid=45083367> |

> 其余 33 张商品图 = Unsplash License（每个文件对应的 `photo-...` 原始链接保存在 `scripts/_candidates/final_manifest.json` 的 `items[].landing`）。完整逐图来源（含 Unsplash photo id、候选编号、作者、许可）见该 manifest。

### 5.3 选图流程（可复现）

1. `scripts/probe_candidates.py`：为每个商品主题准备 3–4 个候选图（Unsplash 直链、Openverse 的 StockSnap/Wikimedia 等），并发下载到 `scripts/_candidates/`；同时读取 Wikimedia「中国人民大学」分类获取真实校园图候选。
2. `scripts/make_contact_sheet.py`：生成带编号的 contact sheet（`sheet-1..6.jpg`），人工检查内容是否与品类匹配、是否有明显不合适的素材。
3. `scripts/openverse_gap_search.py`：对 Kindle / 加湿器 / 折叠车 / 收纳 做补充检索（Openverse 匿名搜索配额有限）。
4. `scripts/finalize_assets.py`：按选定映射裁剪/缩放/压缩（Pillow；目标宽 1200，最长边按比例；迭代 JPEG 质量确保 ≤300KB；`hero-1` 从 2400px 原图裁 4:5 到 1200×1500），写入 `public/images/items/`、`public/images/editorial/`，并输出 `scripts/_candidates/final_manifest.json`。
5. `scripts/verify-assets.py`：Pillow 验证可读性 + 尺寸 + 体积 + DB 引用；结果写入 `scripts/_candidates/asset_report.json`。

**最终素材实测**：36 张商品图共 4.64 MB（最大 281 KB，最小 33 KB；宽 960–1200px）；editorial 6 张 122–291 KB；`hero-1.jpg` 1200×1500（≥1200 宽、4:5）。`public/images/placeholder.svg` 未改动（其它模块的前端兜底图）。
**素材清单/候选证据**（保留在 `scripts/_candidates/`）：`final_manifest.json`（最终来源/许可/尺寸）、`asset_report.json`、`seed_ids.json`（稳定 id 映射）、`final-sheet-1.jpg` / `final-sheet-2.jpg`（最终图总览 contact sheet）、`candidates.json` / `openverse_gap.json` / `ruc_meta.json`（来源记录）。原始候选图不纳入交付以控制体积；重新运行 `probe_candidates.py` 可按记录复现（Openverse 检索配额可能受限）。

---

## 6. 订单、账本与时间线设计

### 6.1 10 笔订单（id 与订单号 reset 后稳定）

| id | 订单号 | 商品（id） | 买家 → 卖家 | 金额 / fee / 实收 | 状态 | 关键时间（D-n = n 天前；T = seed 时刻） | 账本流水 |
|---|---|---|---|---|---|---|---|
| 1 | `SJ20261209-7C2A91` | 索尼 XM4（1） | 知夏 → 陈屿 | 600 / 12 / 588 | completed | D-12 09:55 创建，10:00 支付；D-11 19:00 交接，19:30 完成；D-10 双评 | freeze 600 → release（frozen −600 / 陈屿 +588 / fee +12） |
| 2 | `SJ20261212-3B8E52` | 加湿器（11） | 知微 → 以宁 | 85 / 1 / 84 | refunded | D-9 10:00 创建，10:06 支付；D-8 16:00 交接，20:00 纠纷；D-7 11:00 管理员退款 | freeze 85 → refund 85（frozen −85 / 知微 +85） |
| 3 | `SJ20261214-D14F6A` | 新闻学概论（13） | 苏晚 → 书宁 | 36 / 0 / 36 | completed | D-7 10:00 创建，10:03 支付；D-6 15:00 交接，15:20 完成；D-5 双评（4★+5★） | freeze 36 → release（frozen −36 / 书宁 +36；fee=0 省略） |
| 4 | `SJ20261216-9A6C30` | 台灯（5） | 青禾 → 承宇 | 72 / 1 / 71 | completed | D-5 09:00 创建，09:05 支付；D-4 18:00 交接；D-3 12:00 完成；D-2 青禾 5★ | freeze 72 → release（frozen −72 / 承宇 +71 / fee +1） |
| 5 | `SJ20261217-E275B4` | Kindle（4） | 乐仪 → 陈屿 | 320 / 6 / 314 | disputed | D-4 14:00 创建，14:05 支付；D-3 18:30 交接；约 10h 前买家发起纠纷（open） | freeze 320（frozen 320 待仲裁） |
| 6 | `SJ20261218-5F8D12` | 曼昆教材（16） | 星野 → 云舒 | 62 / 1 / 61 | cancelled | D-3 19:40 创建，20:26 买家取消（未支付） | 无流水 |
| 7 | `SJ20261218-B93E77` | 羽绒服（7） | 苏晚 → 乐仪 | 150 / 3 / 147 | cancelled | D-3 11:00 创建，11:04 支付；13:00 买家取消（尺码） | freeze 150 → refund 150 |
| 8 | `SJ20261219-C46A08` | 羽毛球拍（19） | 一诺 → 见山 | 88 / 1 / 87 | pending_confirm | D-2 18:00 创建，18:03 支付；D-1 12:30 卖家确认交接；`auto_confirm_at` = 交接 +72h（约 D+2 12:30，未来） | freeze 88 |
| 9 | `SJ20261220-2D9F63` | JBL 音箱（24） | 知夏 → 陈屿 | 360 / 7 / 353 | pending_handover | D-1 20:08 创建，20:09 支付；交接码 382615；`expires_at=NULL` | freeze 360 |
| 10 | `SJ20261221-F1A7D5` | 富士 X100F（26） | 叙白 → 嘉禾 | 1380 / 27 / 1353 | pending_payment | T-3min 创建；`expires_at = T+45min`（未来） | 尚未支付，无流水 |

- 订单 1 使用**接受的报价**（报价 #1：知夏 600 → accepted，`orders.offer_id=1`，`offers.order_id=1`）；其余订单为标价直购（`amount = listing.price_points`）。订单 1 商品标价 = offer 金额 = 600。
- 同 listing 的其它 pending 报价在订单创建时已过期：予安 580（XM4，expired）、叙白 300（Kindle，expired）。
- 订单事件 `type` 与 api-trade 实现一致：`created / paid / handed_over / completed / disputed / dispute_refunded / cancelled`（分别见各订单时间线；note 文案沿用 api-trade 的写法）。订单 1/3/4 事件为 `created → paid → handed_over → completed`；订单 8/9 为 `created → paid → (handed_over)`；订单 6/7 有 `cancelled`；订单 5 为 `created → paid → handed_over → disputed`；订单 2 为 `created → paid → handed_over → disputed → dispute_refunded`。
- `handover_location` 与对应商品 `pickup_location` 一致（#9 图书馆南门、#8 食堂门口、#2 快递服务站、#5 图书馆南门、#10 学生活动中心）。
- 进行中订单 → listing `reserved`；completed → `sold` + `sold_at`；cancelled/refunded → listing 回到 `active`（#16 曼昆、#7 羽绒服、#11 加湿器、#13 新闻学概论？否 —— #13 已售 sold）。**已逐一校验**（见 §7）。

### 6.2 纠纷 / 举报 / 关键交互

- **纠纷 #1**（订单 2，humidifier）：`resolved_refund`，申请人 知微，原因「商品破损」，管理员备注「经核对开箱照片与物流记录，出雾口确有裂纹，支持退款 85 积分；商品由卖家自行处理。」；退款 85、商品回到 active；审计 `dispute.refund`。
- **纠纷 #2**（订单 5，Kindle）：`open`，申请人 乐仪，原因「屏幕有划痕，与描述不符」；订单冻结 320，商品 reserved；管理员可在 `/admin/disputes` 裁决（refund → 退乐仪 320 + Kindle active；release → 扣 fee 6，陈屿 +314 + Kindle sold；两种结果都可继续演示账本平衡）。
- **举报 5 条**：3 pending（iPhone 的疑似诈骗、虚假描述；对用户 星野的举报）→ 管理员可处理；1 resolved（护肤套装被下架 → listing #35 off_shelf，审计 `report.takedown`）；1 dismissed（传播学教程盗版误报）。
- **报价 10 条**：见 §3；陈屿待回 3 条、知夏待回 1 条；accepted 关联 order 1；expired 2 条对应已成交/已取消的报价失效；withdrawn 1 条（星野 50 分充电器）。
- **会话 8 个**：1 JBL（知夏↔陈屿 9 条）、2 XM4（5 条）、3 新闻学概论（苏晚↔书宁 5 条）、4 捷安特（见山↔陈屿 4 条）、5 吉他（知夏↔嘉禾 4 条）、6 Kindle（乐仪↔陈屿 6 条）、7 NB 鞋（白露↔Mia 4 条）、8 曼昆（星野↔云舒 5 条）。每个会话的 `updated_at` = 最后一条消息时间；未读消息：陈屿 3 条（会话 1/4/6 的最后一条）、知夏 1 条（会话 5 的最后一条）。
- **通知 102 条**：与订单/报价/纠纷/举报/审核/评价等事件对齐（如「买家已支付，等待交接」「卖家已确认交接，请确认收货」「收到新报价」「买家发起了售后纠纷」「商品审核通过」「举报处理结果」等）；`link` 指向 `/me/orders/:id`、`/me/offers`、`/messages/:conversationId`、`/admin/*`、`/me/listings`、`/user/:id`、`/item/:id` 等前端已有路由（已与 `src/App.tsx` 逐条核对：用户主页为单数 `/user/:id`，商品详情为 `/item/:id`）。
- **签到**：知夏今天未签、昨天/前天/大前天已签（连续 3 天，签到按钮可点）；陈屿连续 5 天含今天；维桢 7 天；每个签到 10 分（`checkin` 流水，mint −10）；`checkins.date` 按 `todayInShanghai()`。
- **评价**：XM4 双评（5★+5★）；新闻学概论双评（苏晚→书宁 **4★**，含「等了几分钟，如果提前说一声就更好了」建设性意见；书宁→苏晚 5★）；台灯青禾→承宇 5★（卖家未评）；评分均 4–5 星、均带标签。

### 6.3 时间与维护任务兼容性

- 所有 `created_at` / 事件 / 消息 / 通知 / 流水时间都在**最近 14 天内**，无未来时间（`verify-seed.ts` 逐表检查）。
- 唯一未来时间是：订单 10 的 `expires_at`（seed 时刻 +45 分钟）与订单 8 的 `auto_confirm_at`（交接 +72h，约 +2 天）——均为契约要求。
- `runOrderMaintenance()` 在 reset 后立即执行的结果：`{ expired: 0, autoCompleted: 0 }`，订单/商品/账本**完全不变**（`scripts/check-maintenance.ts` 验证）。启动 `server/index.ts` 时的 `startOrderMaintenance()` 同理。
- `pending_payment` 过期后：维护任务会取消订单（无流水，因为未支付）、listing 回 active、通知双方（这是 api-trade 的正常逻辑，数据自洽）；重新 reset 即可恢复「待支付」演示。
- `disputed` / `pending_handover` 的 `auto_confirm_at` 为 NULL；`pending_confirm` 的 `auto_confirm_at` 必为未来 —— 与 api-trade 新契约一致。
- 所有 `point_transfers.created_at` 与 `point_ledger.created_at` 已回填为业务发生时间（不是 seed 执行时间），用户积分流水按真实时间顺序展示。

---

## 7. 验证记录（2026-12-21，本机实测）

> 以下为 `D:\agent1` 的实测输出摘要；时间类断言随执行时刻相对判断，重跑均通过。DB：`data/app.db`。

### 7.1 `npx tsx server/seed.ts --reset`

```
✓ 已清空全部业务表并重新写入种子数据（--reset）
 用户 23（学生 22 / 管理员 1） · 分类 8
 商品 36：active=23 · draft=1 · off_shelf=1 · pending=3 · rejected=1 · reserved=4 · sold=3
 订单 10：cancelled=2 · completed=3 · disputed=1 · pending_confirm=1 · pending_handover=1 · pending_payment=1 · refunded=1
 报价 10：accepted=1 · expired=2 · pending=4 · rejected=2 · withdrawn=1 · 会话 8 / 消息 42
 收藏 59 · 关注 21 · 求购 8（open 6）· 评价 5 · 纠纷 2
 举报 5 · 通知 102 · 公告 6 · 审计 8 · 签到 56
 未读：知夏 通知 3 / 消息 1；陈屿 通知 8 / 消息 3；管理员 通知 7
 账本：balanced=true · 用户可用 43779 · 用户冻结 768 · mint -44560 · fee 13
 演示账号 admin（平台管理员 / admin）：密码校验 PASS，可用 0，冻结 0
 演示账号 2023200123（林知夏 / student）：密码校验 PASS，可用 1080，冻结 360
 演示账号 2024100567（陈屿 / student）：密码校验 PASS，可用 2638，冻结 0
```

### 7.2 `npx tsx scripts/verify-seed.ts`

```
✓ 全部通过：482 项显式断言 + 逐项汇总检查，种子数据一致。
```

覆盖：用户/密码/演示账号字段、8 分类与图标、36 商品文字/标签/图片/状态一致性、`favorite_count` 与 favorites 一致、无自收藏/自关注、10 订单状态/金额/fee/时间线/事件/交接码/唯一进行中订单、报价状态与关联、评价（双评/4★/标签）、纠纷、举报、通知未读、群聊时间递进、签到日期、时间窗、逐单账本（freeze/release/refund 分录、fee=+fee）、`balance_after`、冻结总额、系统账户。

### 7.3 `python scripts/verify-assets.py`

```
36 item images, 4.64 MB total, max 281 KB
books-1.jpg 1200x800 122.2 KB / campus-1.jpg 1200x800 291.3 KB / campus-2.jpg 1200x800 249.7 KB
hero-1.jpg 1200x1500 280.5 KB / hero-2.jpg 1200x800 175.6 KB / hero-3.jpg 1200x800 154.4 KB
listings with images: 36; distinct image urls: 36; all files used: True
OK: asset checks passed - 36 item images + required editorial set, all local/readable/within limits
```

逐项断言：商品图可 Pillow 解码、JPEG、宽 ≥800、单张 ≤300KB；editorial 必需文件齐全（`hero-1/2/3`、`campus-1`、`books-1`，另加 `campus-2`）、`hero-1` 宽 ≥1200 且 4:5、全部 ≤300KB；DB 中 36 个 listing 各有 1 张本地 `/images/items/...`、36 张文件全部被引用、无远程 URL。`asset_report.json` 记录逐图尺寸/字节。

### 7.4 `npx tsx scripts/check-maintenance.ts`

```
runOrderMaintenance() -> {"expired":0,"autoCompleted":0}
orders/listings/ledger unchanged: true
auditLedger balanced: true
✓ 维护任务未改变种子订单（pending_payment 还有 30+ 分钟，pending_confirm auto_confirm_at 在未来）
```

### 7.5 `npx tsc --noEmit`

无输出（整个仓库类型检查通过，含 `server/seed.ts`、`scripts/verify-seed.ts`、`scripts/check-maintenance.ts`）。

### 7.6 真实 API 冒烟（PORT=3104，`node scripts/smoke-api.mjs`）

先 `PORT=3104 APP_DB_PATH=D:\agent1\data\app.db npx tsx server/index.ts`，对真实 seed 库跑完 **180 项断言全部通过（180 passed, 0 failed）**，包括：

- `/api/health` 200、未登录 `/api/auth/me` 401、学生访问 `/api/admin/stats` 403；
- `/api/meta` 8 分类；`/api/home`：announcements 3、featured 4、latest 8、graduation 6、wanted 3、stats `{activeListings:23, completedOrders:3, students:22, campuses:4}`；
- `/api/listings` total 23、books 分类 5、搜索「吉他」命中、`/api/listings/:id` 详情（MX Keys offersCount=1、related 4）；`/api/wanted` open 6 且含考研英语；`/api/users/:id`（陈屿：activeListings 5、completedAsSeller 1、ratingAvg 5.0、followerCount 6）；
- 知夏登录（cookie `ruc_session`）、`/api/auth/me`、points 1080/360、checkin `{checkedInToday:false, streak:3}`、`/api/me/listings`（active1/draft1）、favorites 8、收到报价 pending 1（青禾 230）、发出的报价 accepted 1、orders `{all:2, completed:1, pending_handover:1}`；订单 #9 详情交接码 382615、events 2、listing reserved；订单 #1 详情双评 myReview/otherReview 5★、fee 12、sellerReceives 588；notifications unread 3；conversations 3（JBL 9 条、吉他 4 条）；badges、/me/wanted；
- 陈屿登录：points 2638/0、checkin `{checkedInToday:true, streak:5}`、me/listings `{all:8, active:5, reserved:2, sold:1}`、收到报价 `{all:8, pending:3, accepted:1, rejected:1, withdrawn:1, expired:2}`、orders seller `{all:3, completed:1, disputed:1, pending_handover:1}`、会话 4、收藏 4、卖家视角纠纷订单不展示交接码、dispute open；
- 管理员：`/api/admin/stats` 各计数（users 22、activeListings 23、pendingListings 3、totalOrders 10、completedOrders 3、openDisputes 1、pendingReports 3、totalPointsIssued 44560、totalPointsCirculating 44547、totalFees 13）、trend 7 天、pendingQueue 3；pending listings 3 / all 36；disputes total 2（open 1/resolved 1）；reports pending 3 / all 5；orders 10；users 23；audit-logs 8；announcements 6；categories 8。

> 冒烟过程中会读取会话（将未读标为已读）并增加浏览数；**完成冒烟后已重新执行 `--reset`**，当前 `data/app.db` 为未被打扰的干净种子状态（`verify-seed.ts` 再次 482 项通过、`check-maintenance.ts` 通过）。请以 reset 后状态为准。

---

## 8. 文件清单与维护提示

**新增/负责文件**

- `server/seed.ts`：导出 `seedIfEmpty()`、`resetAndSeed()`、`getSeedSummary()`、`printSeedSummary()`；支持 `tsx server/seed.ts [--reset]`。内含数据：23 用户、8 分类、36 商品、10 订单、10 报价、8 会话/42 消息、59 收藏、21 关注、8 求购、5 评价、2 纠纷、5 举报、102 通知、6 公告、8 审计、56 签到；`postTransfer` 91 笔。
- `public/images/items/`：36 张商品图（jpg，960–1200px 宽，≤300KB）。
- `public/images/editorial/`：`hero-1.jpg`（1200×1500）、`hero-2.jpg`、`hero-3.jpg`、`campus-1.jpg`、`campus-2.jpg`、`books-1.jpg`（均 1200×800，除 hero-1）。
- `docs/SEED_DATA.md`：本文件。
- `scripts/verify-seed.ts`、`scripts/check-maintenance.ts`、`scripts/verify-assets.py`、`scripts/smoke-api.mjs`：校验/冒烟脚本（只读或可丢弃 DB 使用）。
- `scripts/probe_candidates.py`、`scripts/make_contact_sheet.py`、`scripts/openverse_gap_search.py`、`scripts/finalize_assets.py`：素材抓取/评审/落盘辅助（可复现；详见 §5.3）。
- `scripts/_candidates/`：`final_manifest.json`、`asset_report.json`、`seed_ids.json`、`candidates.json`、`openverse_gap.json`、`ruc_meta.json`、`final-sheet-1.jpg`、`final-sheet-2.jpg`（来源与评审记录；原始候选大图已清理）。

**未改动**：`server/app.ts`、`server/index.ts`、`server/schema.sql`、`server/ledger.ts`、`server/auth.ts`、`server/presenters.ts`、`server/services/*`、`server/routes/*`、`shared/*`、`src/*`、其他 lead 文件。

**维护提示 / 已知边界**

1. `resetAndSeed()` 会清空全部业务表并重置 `sqlite_sequence`，且用 `transaction` 包裹：任何一步失败都会整体回滚（不会留下半套数据）；重复执行无报错。
2. 种子依赖 `public/images/items/` 下 36 张图片存在；缺图时 seed 会显式报错（避免生成断图数据）。请勿删除 `public/images` 里的种子图片。
3. 时间相对生成：在演示当天 reset 一次，所有「n 天前 / 几小时前」都新鲜；最近 14 天内活动时间均合理。
4. 数字 id 稳定（reset 后）：订单 1..10 对应 §6.1 顺序；商品 1..36 对应 §4 顺序；用户 1=admin、2=知夏、3=陈屿；纠纷 1=humid（resolved_refund）、2=kindle（open）；会话 1=JBL、5=吉他、4=捷安特、6=Kindle；举报 1..5。QA 可直接按 id 写断言（映射见 `scripts/_candidates/seed_ids.json`）。
5. 商品图为**免费图库示意图**（个别品牌型号为近似外观），用于课程演示；不要据此认定真实商品/品牌。图片授权记录见 §5；CC BY-SA/BY 素材公开再分发时请保留署名。
6. 支付/订单/报价/纠纷流程仍由 `api-trade` / `api-admin` 路由操作；种子仅预置状态与历史，不占用任何长驻服务。所有订单/账本操作未来继续通过 `postTransfer`。
7. 若需要补充商品/调整演示情节，建议改 `server/seed.ts` 的 `LISTINGS / buildOrders / OFFERS / CONVERSATIONS` 数据后跑 `--reset` + `verify-seed.ts`；涉及图片的话同步更新 §4 与 manifest。
