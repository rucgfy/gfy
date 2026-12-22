# 拾集 RUC · 工程契约（后端与数据）

> 项目根目录：**`D:\agent1`**（当前机器的 `G:\agent1` 没有写权限，请勿使用）。
> 产品：中国人民大学校园二手交易平台，Web 端，学号 + 密码登录，积分模拟交易，课程设计项目。
> 所有 API 返回 JSON。TypeScript 契约以 `shared/types.ts` 和 `shared/constants.ts` 为准；本文档补充行为规则。

## 0. 协作边界（必须遵守）

| 角色 | 写作用域 | 说明 |
|---|---|---|
| Lead | `shared/`, `server/db.ts`, `server/schema.sql`, `server/http.ts`, `server/auth.ts`, `server/ledger.ts`, `server/presenters.ts`, `server/services/helpers.ts`, `server/app.ts`, `server/index.ts`, `src/` 基础层（后续） | 已写好，勿改；需要修改请发消息给 lead |
| backend-catalog | `server/routes/auth.ts`, `server/routes/catalog.ts`, 可加 `server/routes/catalog-*.ts` | 账号、商品、搜索、求购、用户主页、收藏、上传 |
| backend-trade | `server/routes/trade.ts`, `server/services/orders.ts`, 可加 `server/services/trade-*.ts` | 订单状态机、积分接口、报价、聊天、通知 |
| backend-admin | `server/routes/admin.ts`（可加 `server/routes/admin-*.ts`） | 后台、举报、审核、纠纷处理、运营配置 |
| data-seed | `server/seed.ts`, `public/images/**`, 可选 `scripts/fetch-assets.*` | 真实感种子数据与图片素材 |
| QA/docs | `tests/**`, `docs/**`（非 CONTRACT）, `README.md`, 报告/PPT | 测试与交付材料 |

- 路由模块必须 `export default router`（`express.Router()`），由 `server/app.ts` 统一挂载在 `/api`。
- 不要修改 `server/app.ts`、`server/index.ts`、`server/schema.sql`、`shared/*`、`server/presenters.ts`、`server/ledger.ts` 等 Lead 文件。如果契约缺字段，先按现有类型实现并给 lead 发消息；不要私自改接口形状。
- 不要执行 `npm install` 新依赖（现有依赖够用：express 5、zod 4、multer、cookie-parser、dayjs、node:sqlite、react-router-dom 7、tailwind 4、lucide-react、sonner）。不要删除或回滚别人的文件。
- 如需要运行服务：`cd D:\agent1; npm run dev:api` 或直接 `npx tsx server/index.ts`（端口 3000）。运行前 `server/seed.ts` 必须存在；data-seed 负责。
- 若用 `node:sqlite`，统一通过 `server/db.ts` 的 `get/all/run/transaction`，不要另开 DB 连接。
- 一切时间用 `nowIso()`（ISO UTC 字符串），日期比较用字符串/时间戳；签到日期用 `todayInShanghai()`。

## 1. 现有基础模块速查

```ts
// server/db.ts
getDb(); all<T>(sql, ...params); get<T>(sql, ...params); run(sql, ...params); // run -> {changes,lastInsertRowid}
transaction<T>(fn: () => T): T; // 嵌套使用 savepoint，可放心嵌套
nowIso(); parseId(raw,label); parseJsonArray(value);

// server/http.ts
HttpError(status,message,code?,details?); badRequest(msg); unauthorized(); forbidden(); notFound(); conflict(msg);
requireInt(value,label,{min,max}); optionalInt(...); queryInt(value,fallback,{min,max}); queryStr(value);
pagination(req, defaultPageSize=12, maxPageSize=50) -> {page,pageSize,offset};
// Express 5 会自动把 async 路由抛出的错误送到全局错误处理，直接 throw 即可。

// server/auth.ts
hashPassword(pw); verifyPassword(pw,hash); normalizeLoginId(raw);
createSession(userId); destroySessionToken(token); destroyAllSessions(userId);
setSessionCookie(res, token); clearSessionCookie(res);
optionalAuth; requireAuth; requireAdmin; getAuthUser(req); // req.user: AuthUserRow
// 登录 cookie 名 ruc_session；GET /api/auth/me 未登录返回 401。

// server/presenters.ts
serializeCategory, getCategoryById, getCategoriesWithCounts,
getPublicUser(id), getPublicUsers(ids), getMeUser(id),
getListingRow(id), serializeListing(row, viewerId), serializeListingRows(rows, viewerId), getListingDetail(id, viewerId),
serializeReview, findReview, getReviewsForUser, serializeDispute, getDisputeByOrderId,
serializeOrderSummary(orderRow, viewerId), getOrderSummaryById(id, viewerId), serializeOrderSummaries,
getOrderDetail(orderId, viewerId) // -> OrderDetail|null
// 列表接口一律用 serializeListingRows(rows, viewerId) 返回 Listing[]。

// server/ledger.ts
postTransfer({kind, orderId?, memo, entries:[{userId?, bucket:'available'|'frozen'|'mint'|'fee', delta}]}) -> {transferId}
// 必须满足 sum(delta) === 0。用户可用/冻结余额不得为负。已自动包裹事务。
getPointBalances(userId); ensurePointAccount(userId); getSystemBalances(); auditLedger(); getUserLedger(userId, limit);

// server/services/helpers.ts
notify(userId,type,title,content,link?); notifyAdmins(type,title,content,link?);
addOrderEvent(orderId, actorId, type, note); logAudit(adminId, action, targetType, targetId, detail);
generateOrderNo(); generateHandoverCode(); getUnreadCounts(userId);
todayInShanghai(); shiftDate(dateStr, days);
```

### 数据表提示

完整字段见 `server/schema.sql`。列名为 snake_case（如 `price_points`、`seller_id`、`created_at`），API 出参用 `shared/types.ts` 的 camelCase；**统一用 presenters** 可避免手写映射。核心表：`users, sessions, categories, listings, listing_images, favorites, follows, wanted_posts, conversations, messages, offers, orders, order_events, point_accounts, point_system_accounts, point_transfers, point_ledger, checkins, reviews, disputes, reports, notifications, announcements, audit_logs`。

积分账本不变量：每个 transfer 的 `point_ledger.delta` 之和为 0；用户 `available,frozen >= 0`；`sum(user available+frozen) + system mint + system fee = 0`。`mint` 为负数余额（累计发行），`fee` 为**正数**余额（累计手续费收入）。任何余额变动只能经 `postTransfer`，禁止直接 UPDATE `point_accounts`。

## 2. 认证与账号（backend-catalog）

已挂在 `/api` 下，路径写全。

- `POST /api/auth/login` body `{loginId:string, password:string}`。用 `normalizeLoginId`，查 `login_id` 或 `student_no`。失败 401「学号或密码不正确」；禁用 403。`createSession` + `setSessionCookie`。返回 `AuthMeResponse`（`{user: MeUser, unreadMessages, unreadNotifications}`）。登录页演示账号见 `DEMO_ACCOUNTS`。
- `POST /api/auth/register` body `{studentNo,name,nickname,password,school,degree,grade,campus}`。
  - `studentNo` 6–20 位字母数字，trim 后唯一；`name` 2–20；`nickname` 2–16；`password` 6–64；`school` ∈ `SCHOOLS`；`degree` ∈ `DEGREES`；`grade` ∈ `GRADES`；`campus` ∈ `CAMPUSES`。重复学号 409。`login_id = student_no`、role=`student`、随机 `avatarColor`（`AVATAR_COLORS`）。
  - 在一个事务内建用户 + 通过 `postTransfer` 发放 `POINT_RULES.signupBonus` 积分（kind `grant`，memo「新用户注册礼」，entries: user available +N, system mint -N）。随后建 session 并设 cookie。返回 201 `AuthMeResponse`。
- `POST /api/auth/logout`：若有 token 则销毁，清 cookie，返回 `{ok:true}`（未登录也 200）。
- `GET /api/auth/me`：`requireAuth`；返回 `AuthMeResponse`。AuthProvider 靠 401 判断未登录，所以未登录必须 401（`requireAuth` 已处理）。
- `PATCH /api/users/me`：`requireAuth`；可改 `nickname(2–16), bio(≤200), school, degree, grade, campus, avatarColor(hex)`；不可改学号/姓名/角色/积分。返回 `{user: MeUser}`。

## 3. 目录、商品、求购、用户（backend-catalog）

### 公共
- `GET /api/meta` → `MetaResponse`。categories 用 `getCategoriesWithCounts()`；其余值来自 shared/constants（`pickupSpots` 直接用 `PICKUP_SPOTS`；`pointRules` 用 `POINT_RULES`；tradeMethodLabels 用 `TRADE_METHOD_LABELS`）。
- `GET /api/home` → `HomeResponse`：
  - `announcements`: active=1，按 created_at desc 取 3；
  - `categories`: `getCategoriesWithCounts()`；
  - `featured`: active，按 `favorite_count*3 + view_count` 降序取 4；
  - `latest`: active，created_at desc 取 8；
  - `graduation`: active 且 `tags` 含 `"毕业季"`（`tags LIKE '%"毕业季"%'`），取 6；
  - `wanted`: open 求购，最新 3；
  - `stats`: `{activeListings, completedOrders, students(活跃学生数), campuses: CAMPUSES.length}`。
  - viewer 用 `optionalAuth`（`isFavorite` 随当前用户）。Listing 必须含 category、images、seller、isFavorite。
- `POST /api/upload`：`requireAuth`，multer `single('file')`，字段名 `file`；图片类型 jpeg/png/webp/gif（按 mime 和白名单扩展名），单文件 ≤ `POINT_RULES.maxImageMb` MB；存到 `resolveUploadDir()`（`fs.mkdirSync(..., {recursive:true})`），文件名用随机 hex + 安全扩展名；返回 201 `{url:'/uploads/<filename>'}`。路径由 `app.ts` 的静态路由提供。可导入 `resolveUploadDir` from `../db`。拒绝非图片返回 400；文件过大由 multer 错误交给全局处理。

### 商品浏览
- `GET /api/listings`（`optionalAuth`）query：`q, category (slug), campus, condition, tradeMethod, minPoints, maxPoints, tag, sort, page, pageSize`。
  - 只返回 `status='active'`；`q` 对 title/description/tags 模糊 AND；`tag` 过滤 `tags` JSON 文本包含 `"<tag>"`（如 `tag=毕业季`）；filters AND；排序 `latest`(published_at/created_at desc), `price_asc`, `price_desc`, `popular`(view_count + favorite_count*5 desc)。分页用 `pagination(req, 12, 48)`；返回 `ListingListResponse`。
  - 所有项通过 `serializeListingRows(rows, req.user?.id ?? null)`；同时返回 total/hasMore。
- `GET /api/listings/:id`（`optionalAuth`）→ `{listing: ListingDetail, related: Listing[]}`。
  - 不存在 404；`draft/pending/rejected/off_shelf` 仅卖家本人或 admin 可见，否则 404。active/reserved/sold 可公开查看。
  - 公开访问时 `view_count` +1（非卖家）。`related`: 同 category、active、非本商品，最新 4 件。`getListingDetail(id, viewerId)`；related 用 serialize。
- `POST /api/listings` `requireAuth`；body 即 `ListingPayload` + `action?:'draft'|'submit'`（默认 draft）。完整校验：
  - title 2–40；description 10–2000；categoryId 存在；condition ∈ CONDITIONS；pricePoints 整数 1–99999；originalPrice 可空，若填 0–9999999；campus ∈ CAMPUSES；tradeMethod ∈ TRADE_METHODS；pickupLocation ≤80；negotiable boolean；tags 数组 ≤5 个、每个 ≤12 字（去重）；images 数组 ≤9，非空时必须是 `/images/...` 或 `/uploads/...` 开头。
  - `submit` 时要求 ≥1 张图且 title/description 合格；`draft` 也执行基本校验但 images 可为空。`submit` 状态 `pending`，否则 `draft`。写 listing + listing_images。提交审核时调用 `notifyAdmins('listing','有新的闲置等待审核', title, '/admin/listings')`。
  - 返回 201 `{listing}`（owner viewer）。 
- `PATCH /api/listings/:id` owner；当前状态只允许 `draft|rejected|off_shelf|active`（pending/reserved/sold → 409）。部分字段校验同 POST。`action` 可为 `submit`/`draft`：
  - `submit` → status=`pending`，清 reject_reason；
  - `draft` → 仅当前 draft/rejected 时设为 draft；
  - 无 action：当前 active 被编辑 → `pending`（需重审）；其他保持当前状态。
  - 若提供 images 则全量替换。返回 `{listing}`。
- `POST /api/listings/:id/off-shelf` owner；`active|pending → off_shelf`；其他 409。返回 `{listing}`。
- `POST /api/listings/:id/relist` owner；`off_shelf|rejected → pending`，清 reject_reason；返回 `{listing}`。
- `DELETE /api/listings/:id` owner；只允许 `draft|rejected|off_shelf`，且无订单引用（有则 409）；删除 listing（images/favorites 级联）后返回 `{ok:true}`。
- `POST /api/listings/:id/favorite` `requireAuth`；商品须存在且 status 为 `active`（reserved/sold 不再可收藏）；不可收藏自己的商品（400）。toggle favorites，返回 `{isFavorite, favoriteCount}`（favorite_count 由 DB trigger 维护；重新查 listings.favorite_count）。
- `GET /api/me/listings` `requireAuth`；返回 `{items: Listing[], counts: {all, draft, pending, active, reserved, sold, off_shelf, rejected}}`；`?status=` 可过滤；按 updated_at desc。serialize with viewer。
- `GET /api/me/favorites` `requireAuth`；favorites JOIN listings，按 favorites.created_at desc；返回 `{items: Listing[]}`（保留 sold/reserved 状态，带 favoritedAt）。

### 用户主页与关注
- `GET /api/users/:id`（`optionalAuth`）→ `UserProfileResponse`。`user=getPublicUser(id)`（404 若不存在）；`listings`: 该用户 active 商品（created_at desc，最多 24）；`reviews=getReviewsForUser(id, 30)`；`stats` 需计算：`completedAsSeller`, `completedAsBuyer`, `ratingAvg`, `ratingCount`, `followerCount`, `followingCount`, `activeListings`；`isFollowing`、`isSelf`。
- `POST /api/users/:id/follow` `requireAuth`；目标存在；不可关注自己；toggle；返回 `{following, followerCount}`（目标最新粉丝数）。
- （可选）不实现“关注动态”接口；前端使用个人主页/关注按钮即可。

### 求购（Wanted）
- `GET /api/wanted`：query `category`(slug), `campus`, `status`(默认 open；传 `all` 返回全部), `page`, `pageSize`；返回 `{items: WantedPost[], total, page, pageSize, hasMore}`。每项含 user/category。
- `POST /api/wanted` `requireAuth`：body `WantedPayload`；title 2–40、description ≤500、categoryId 存在、budgetMin/Max 可空（0–99999，min≤max）、campus 可空或合法。返回 201 `{wanted}`。
- `PATCH /api/wanted/:id` owner；可改内容/状态（open/fulfilled/closed）。返回 `{wanted}`。
- `DELETE /api/wanted/:id` owner；返回 `{ok:true}`。
- `GET /api/me/wanted` `requireAuth`：自己的全部求购，created_at desc，`{items}`。

## 4. 交易、积分、消息（backend-trade）

### 订单状态机（必须严格遵守）

```
pending_payment ──pay(冻结积分)──▶ pending_handover
pending_payment ──cancel/超时──▶ cancelled（积分未动，商品回到 active）
pending_handover ──seller 输入交接码──▶ pending_confirm
pending_handover ──buyer/seller cancel──▶ cancelled（退款：冻结→买家可用；商品 active）
pending_handover ──buyer confirm──▶ completed（结算：冻结→卖家可用+平台手续费；商品 sold）
pending_confirm ──buyer confirm/72h 自动──▶ completed
pending_handover|pending_confirm ──dispute──▶ disputed
disputed ──admin refund──▶ refunded（冻结→买家可用；商品 active）
disputed ──admin release──▶ completed（按正常结算；商品 sold）
```

- 金额：`fee = Math.floor(amount * 0.02)`（`POINT_RULES.feeRate`），`sellerReceives = amount - fee`。
- 积分冻结（pay）：transfer kind `freeze`，entries: buyer available `-amount`, buyer frozen `+amount`。
- 结算（confirm/release）：transfer kind `release`，entries: buyer frozen `-amount`, seller available `+sellerReceives`, system fee **`+fee`**（fee 为 0 可省略）。三者和为 0（fee = amount - sellerReceives）。memo 写明订单号/手续费。
- 取消已支付/退款：transfer kind `refund`，entries: buyer frozen `-amount`, buyer available `+amount`。
- 每次状态变更：`orders.updated_at=nowIso()`，插入 `order_events`，并按下方规则发通知。
- 并发/幂等：状态机在同一事务内检查当前状态；重复 confirm/pay/cancel 等不允许重复扣款或重复结算；仅有一个未结束订单（schema 部分唯一索引兜底）。`pending_payment` 过期订单在读取/操作前先通过 `runOrderMaintenance()` 释放。不要直接 UPDATE `point_accounts`。
- 订单列表/详情读取前先调用 `runOrderMaintenance()`，以免用户看到过期状态。

**`server/services/orders.ts` 必须导出：**
```ts
export function runOrderMaintenance(): { expired: number; autoCompleted: number };
export function startOrderMaintenance(intervalMs?: number): NodeJS.Timeout;
export function resolveDisputeAsAdmin(args: {
  disputeId: number;
  resolution: 'refund' | 'release';
  note: string;
  adminId: number;
}): { orderId: number; status: 'refunded' | 'completed' };
```
- `resolveDisputeAsAdmin` 在事务中完成：校验 dispute 为 open、order 为 disputed；按退款/放款执行上述积分、状态、listing、事件、通知、dispute 状态更新（`resolved_refund`/`resolved_release`，`resolution_note`, `resolved_by`, `resolved_at`）。**不要**在 service 里写 audit log（由 admin 路由记录）；通知双方必须发。若 `note` 为空则 400。
- `startOrderMaintenance` 用 `setInterval` 调 `runOrderMaintenance`（`.unref?.()`），每 20 秒；`runOrderMaintenance` 自动取消过期 `pending_payment`（通知双方，listing active）与自动完成到期的 `pending_confirm`（按正常结算 + 通知 + 事件）。
- 超时取消事件/通知文案自行拟定，写清超时即可。

### 订单与售后接口
- `POST /api/orders` `requireAuth` body `{listingId}`：
  - 先 maintenance；listing 存在且 active，否则 409；不能买自己的；当前无活跃订单/已被锁定，否则 409。
  - 计算 amount=pricePoints、fee、sellerReceives；`handover_location = listing.pickup_location`；`expires_at = now+15min`；插入 order status `pending_payment`、order_no、event「买家发起订单，等待支付」；listing → reserved；将该 listing 所有 pending offers 置为 expired；通知卖家有新订单待支付（link `/me/orders/{id}`）。返回 201 `{order: OrderDetail}`。
- `POST /api/orders/:id/pay` buyer；若已过 expires_at 则先走超时取消后返回 409「订单已超时取消」；非 pending_payment → 409。校验可用积分 ≥ amount（不足 400 / code INSUFFICIENT_POINTS，提示去签到/出售闲置赚积分）；`postTransfer(freeze)`；生成 6 位 `handover_code`；status→`pending_handover`，paid_at=now，expires_at=null；event；通知卖家「买家已支付，等待交接」（link `/me/orders/{id}`）。返回 `{order}`。
- `POST /api/orders/:id/cancel` buyer 或 seller；body `{reason?:string}`；仅 `pending_payment|pending_handover`。pending_payment 直接 cancel；pending_handover 退款 `postTransfer(refund)`。listing→active；status→cancelled，cancel_reason（默认「买家取消」/「卖家取消」），cancelled_at，expires_at=null；event；通知对方。返回 `{order}`。
- `POST /api/orders/:id/handover` seller；body `{code:string}`；仅 pending_handover；code 必须与订单 6 位一致否则 400「交接码不正确，请与买家核对」；status→pending_confirm，handed_over_at=now，`auto_confirm_at=now+72h`；event「卖家已确认交接」；通知买家去确认收货。返回 `{order}`。
- `POST /api/orders/:id/confirm` buyer；允许 `pending_handover|pending_confirm`；若已 completed，直接返回当前订单（幂等，不重复结算）；其他状态 409。正常结算 release、order→completed、confirmed_at=now、auto_confirm_at=null、listing→sold、sold_at=now；event；通知双方（卖家到账、买家可评价）。返回 `{order}`。
- `POST /api/orders/:id/dispute` buyer 或 seller；body `{reason:string(2-50), description?:string(≤1000)}`；仅 `pending_handover|pending_confirm`；不能已有 open dispute；insert disputes(open)，order→disputed，event，通知对方 + `notifyAdmins('dispute','有新的售后纠纷待处理', ..., '/admin/disputes')`。返回 `{order}`（含 dispute）。
- `POST /api/orders/:id/reviews` buyer 或 seller；body `{rating:int 1-5, content?:string≤500, tags?:string[]≤5}`；仅 completed；未评价过；reviewee=对方；role `buyer_to_seller`/`seller_to_buyer`；insert reviews；通知对方「收到新评价」；返回 201 `{review}`。重复 409。
- `GET /api/orders` `requireAuth`；query `role=buyer|seller|all`（默认 buyer）、`status` 可选；先 maintenance。按 created_at desc 返回所有匹配订单（可 LIMIT 100）：`{items: OrderSummary[], counts}`；counts 统计当前 role 范围内各状态数量 + `all`（不受 status 筛选影响）。role=all 时返回自己买/卖全部（去重）。
- `GET /api/orders/:id` `requireAuth`；先 maintenance；仅 buyer/seller/admin 可看，否则 404。返回 `{order: OrderDetail}`。

### 报价 Offers
- `POST /api/listings/:id/offers` `requireAuth` body `{amount:int, message?:string≤200}`；listed active、不能自己、1≤amount≤pricePoints；不能已有 pending offer（同一 listing+buyer → 409「你已有一个待回复的报价」）；insert pending；通知卖家（link `/me/offers`）。返回 201 `{offer}`（用 presenters 构建 Offer）。
- `GET /api/me/offers` `requireAuth`；query `box=received|sent`（默认 received）、`status` 可选；返回 `{items: Offer[], counts: {...各状态, all}}`；按 created_at desc。Offer 必须含 listing、buyer、seller。
- `POST /api/offers/:id/accept` seller；仅 pending、listing active、买家可用积分 ≥ amount；创建 pending_payment 订单（金额=offer.amount，offer_id=offer.id，expires 15min；订单事件、listing reserved；其他 pending offers→expired；offer→accepted，order_id 写入；通知买家「卖家接受了报价，请在 15 分钟内支付」）。返回 201 `{order: OrderDetail}`（viewer=seller，不展示交接码）。若买家积分不足 400「买家当前积分不足，无法接受该报价」。
- `POST /api/offers/:id/reject` seller；pending→rejected，responded_at；通知买家；返回 `{offer}`。
- `POST /api/offers/:id/withdraw` buyer；pending→withdrawn；返回 `{offer}`。
- 订单因超时/取消回到 active 时，原 pending offers 已过期；用户可重新报价。`POST /api/orders` 创建时也将该 listing pending offers 置 expired。

### 积分
- `GET /api/points` `requireAuth` → `PointsResponse`：
  - available/frozen 来自 `getPointBalances`；
  - totalEarned/totalSpent：`point_ledger` 中该用户 `bucket='available'` 的正/负 delta 绝对值合计（可按流水口径写进 UI，如「累计流入/累计使用」）。
  - ledger = `getUserLedger(user.id, 100)`；
  - checkin: `{checkedInToday, streak, todayReward:10, recentDates}`。日期用 `todayInShanghai()`；连续天数从今天（若已签）或昨天往前数；recentDates 返回近 7 天已签到日期（YYYY-MM-DD，升序）。
- `POST /api/points/checkin` `requireAuth`：若今日已签 → 200 `{awarded:0, alreadyCheckedIn:true, available, streak}`；否则在事务中 insert checkins + `postTransfer({kind:'checkin', memo:'每日签到', entries:[{userId, bucket:'available', delta:10},{bucket:'mint',delta:-10}]})`；返回 `{awarded:10, alreadyCheckedIn:false, available, streak}`。
- 通知 type 约定：`order`（订单进度）、`offer`（报价）、`listing`（审核）、`message`（新私信）、`review`（新评价）、`dispute`（纠纷）、`report`（举报处理）、`points`（积分调整）、`system`（系统）。

### 聊天与通知
- `GET /api/conversations` `requireAuth` → `{items: ConversationSummary[]}`：仅 buyer/seller 是当前用户的会话；每项 {id, listing, otherUser, lastMessage, unreadCount, createdAt, updatedAt}；按 updated_at desc。lastMessage 用 Message 形状（`isMine` 可选）。
- `POST /api/conversations` `requireAuth` body `{listingId, buyerId?}`：
  - 买家发起：`buyerId` 省略，当前用户即买家；listing 存在且不是自己的；若未存在会话，仅允许 listing 状态 `active|reserved`；已存在会话则直接返回（即使已售出）。
  - 卖家发起（用于订单详情「联系买家」）：传 `buyerId`；必须当前用户是 listing 的卖家，且该 `buyerId` 与该 listing 之间存在订单（任意状态）；查找或创建 `(listing_id, buyer_id)` 会话。若未传 buyerId 且 listing 下只有一个历史会话，可返回它；否则 400「请提供买家信息」。
  - 返回 `{conversation: {id}}`。下单成功时（`POST /orders` 与接受报价）建议同时 `INSERT OR IGNORE` 一个 `(listing_id, buyer_id, seller_id)` 会话，方便卖家在消息列表中看到；空会话需兼容 `lastMessage: null`。
- `GET /api/conversations/:id` `requireAuth`：仅参与者，否则 404；查询消息升序；然后把「对方发给我的未读消息」`read_at=nowIso()`；返回 `{conversation: ConversationDetail}`（id, listing, otherUser, messages, unreadCount:0）。  
- `POST /api/conversations/:id/messages` `requireAuth`：参与者；body `{content:string}` 1–1000 字；insert messages(kind='text')；通知对方 `type:'message'`，title「来自 {nickname} 的新消息」，content 截断 ~60 字，link `/messages/{id}`；返回 201 `{message}`（isMine:true）。
- `GET /api/notifications` `requireAuth`；query `unread=1` 可选；返回 `{items: Notification[], unreadCount}`，按 created_at desc（limit 100）。
- `POST /api/notifications/:id/read`：仅自己的通知；置 read_at；返回 `{ok:true, unreadCount}`。
- `POST /api/notifications/read-all`：置全部已读；返回 `{ok:true, unreadCount:0}`。
- `GET /api/me/badges` `requireAuth` → `{messages, notifications}`（用 `getUnreadCounts`）。

## 5. 管理后台（backend-admin）

所有 `/api/admin/*` 必须 `requireAdmin`。`viewerId` 传当前 admin 的 id。每次管理动作写 `audit_logs`（action 用简短英文，如 `listing.approve`, `user.disable`, `points.adjust`, `dispute.refund`, `report.takedown`, `category.create`, `announcement.create`），detail 用中文摘要。返回结构以 `shared/types.ts` 为准。

- `GET /api/admin/stats` → `AdminStats`：
  - counts：users（学生数或全部用户数，自行明确；建议非 admin 学生数）、activeListings、pendingListings、totalOrders、completedOrders、openDisputes、pendingReports、totalPointsIssued = `-getSystemBalances().mint`、totalPointsCirculating = sum(available+frozen)、totalFees = `getSystemBalances().fee`（正数）。
  - trend：最近 7 天（含今日）每天的 listings 新建数、orders 新建数、completed 数（按 confirmed_at 日期）；date 用 `MM-DD`；必须补零。
  - categoryStats：各分类 active 数量；campusStats；recentOrders：最近 6 条订单（serialize，viewer=admin.id）；pendingQueue：最新 pending 商品 5 条（serialize with admin viewer）。
- `GET /api/admin/listings?status=all|pending|active|...&q=&page=&pageSize=` → `AdminListingListResponse`（默认 status=all，pageSize 10；q 查 title/seller nickname；created_at desc）。
- `POST /api/admin/listings/:id/review` body `{decision:'approve'|'reject', reason?:string}`：仅 pending；approve→active、published_at=now、reject_reason=null；reject 需要 reason 2–200，status=rejected、reject_reason。通知卖家（`listing`，区分通过/未通过，link `/me/listings`）；logAudit；返回 `{listing}`。
- `GET /api/admin/users?q=&status=&role=&page=&pageSize=` → `AdminUserListResponse`（q 查 login_id/student_no/name/nickname/school；默认 pageSize 10；created_at desc；含 point_accounts available/frozen、listingsCount、ordersCount）。
- `POST /api/admin/users/:id/status` body `{status:'active'|'disabled', reason?:string}`：不能操作自己（400）；更新 status；禁用时 `destroyAllSessions(id)` 并把该用户 active/pending 商品改为 off_shelf；通知用户（如适用）；logAudit；返回 `{user: AdminUser}`。
- `POST /api/admin/users/:id/points` body `{amount:int 非0, reason:string 2–100}`：不能给 admin 调整（400）；`postTransfer({kind:'admin_adjust', memo:'管理员调整：'+reason, entries: amount>0 ? [target available +amount, system mint -amount] : [target available +amount(负数), system mint -amount(正)]})`；余额不足由 ledger 抛 400；通知用户；logAudit；返回 `{available, frozen}`。
- `GET /api/admin/orders?status=&q=&page=&pageSize=` → `AdminOrderListResponse`（q 查 order_no、买家/卖家昵称、商品标题；先跑 maintenance；serialize with admin viewer；created_at desc；默认 pageSize 10）。
- `GET /api/admin/disputes?status=open|resolved|all` → `AdminDisputeListResponse`（items 按 open 优先/created_at desc；含 `order: OrderSummary`、`applicant: PublicUser`、`applicantName`；counts {open,resolved}）。
- `POST /api/admin/disputes/:id/resolve` body `{resolution:'refund'|'release', note:string}`；`requireAdmin`；调用 `resolveDisputeAsAdmin({disputeId, resolution, note, adminId})`；logAudit（`dispute.refund`/`dispute.release`）；返回 `{ok:true, ...result}`。
- `POST /api/reports` `requireAuth`（非 admin 也可）body `{targetType:'listing'|'user', targetId:int, reason:string, description?:string≤500}`：目标存在；不能举报自己/自己的商品；同一举报者对同一目标已有 pending 时 409；insert pending、`notifyAdmins('report','收到新的举报待处理', ..., '/admin/reports')`；返回 201 `{report}`。
- `GET /api/admin/reports?status=pending|resolved|dismissed|all&page=&pageSize=` → `AdminReportListResponse`（含 reporter、targetListing 若 listing、targetUser 若 user；默认 pending，pageSize 10；created_at desc）。
- `POST /api/admin/reports/:id/resolve` body `{action:'resolve'|'dismiss', note?:string, takedown?:boolean}`：仅 pending；`action=resolve` 可带 `takedown=true`（若目标是 listing 且 active/pending，则改为 off_shelf 并通知卖家；若目标 user 可选 `takedown` 不适用，不自动封号）；dismiss 无需 takedown；写 resolution_note、handled_by、handled_at；通知举报人处理结果；若下架通知卖家；logAudit；返回 `{ok:true}`。
- `GET /api/admin/audit-logs?limit=100` → `AdminAuditResponse`（JOIN admin nickname；按 id desc）。
- 运营配置：
  - `GET /api/admin/categories` → `{items: Category[]}`（含 listingCount）；`POST /api/admin/categories` body `AdminCategoryInput` → 201 `{category}`；`PATCH /api/admin/categories/:id`；`DELETE /api/admin/categories/:id`（有商品时 409）→ `{ok:true}`；logAudit。
  - `GET /api/admin/announcements` → `{items: Announcement[]}`（全部，含未启用）；`POST` body `{title,content,tag?,active?}` → 201 `{announcement}`；`PATCH /api/admin/announcements/:id`；`DELETE /api/admin/announcements/:id`；logAudit。
  - 注：`Announcement` 类型字段 `createdAt`，admin 返回时也映射 camelCase。

## 6. 种子数据要求（data-seed）

`server/seed.ts` 必须导出：
```ts
export function seedIfEmpty(): boolean; // users 为空时写入全部种子并返回 true
export function resetAndSeed(): void;   // 清空并重新写入（CLI: tsx server/seed.ts --reset）
```
- 直接脚本运行（`tsx server/seed.ts`，可加 `--reset`）：`--reset` 清空全部业务表（注意 FK 顺序）并重置 `sqlite_sequence`；不带参数时仅当空库时写入；打印摘要（用户数、商品数、订单数、账本是否平衡）。
- 必须使用 `server/ledger.ts` 的 `postTransfer` / `getPointBalances` 发放积分/冻结/结算/退款，最后调用 `auditLedger()` 验证 `balanced: true`。不得只手改 point_accounts。订单/账本状态需彼此一致。
- 用户：至少 16 个（含 1 个管理员 + 3 个演示账号 + 其他本科生/硕士/博士/留学生/交换生，覆盖四个校区与多个学院）。除管理员外所有用户密码 `ruc123456`（管理员 `admin` / `admin123456`），哈希用 `hashPassword`。登录 ID：`student_no` = `login_id`。演示账号必须存在：
  - `2023200123` 林知夏（新闻学院，本科生，2023级，中关村校区，nickname 知夏）
  - `2024100567` 陈屿（信息学院，硕士研究生，2024级，中关村校区，nickname 陈屿）
  - `admin`（role admin，name 平台管理员，nickname 拾集小管家）
  - 每个学生账户初始赠送 2000 积分（`grant`，memo「新用户注册礼」），随后种子交易按真实流程走账。
- 分类：8 个，slug 固定：`books` 教材书籍(BookOpen), `digital` 数码电子(Laptop), `transport` 出行工具(Bike), `dorm` 宿舍日用(Lamp), `fashion` 服饰鞋包(Shirt), `sports` 运动户外(Dumbbell), `hobbies` 兴趣好物(Music), `other` 其他闲置(Package)。描述参考 constants 的 CATEGORY_ICONS 与产品语境。
- 商品：≥26 个。其中 active ≥20；pending ≥2；rejected ≥1；draft ≥1；sold ≥2；reserved ≥1（来自进行中订单或纠纷）。覆盖 8 个分类、四个校区、多种成色/交易方式；商品要有真实感的中文标题（RUC 校园语境，如教材、自行车、宿舍台灯、耳机、吉他、毕业季打包等）、40–200 字描述、3–10 个标签；`毕业季` 标签至少 4 个（供首页毕业季专区）；每件配 1–3 张本地图片 `/images/items/<file>`（对应 `public/images/items/` 下真实文件）；部分商品搭配「面交点」（使用 `PICKUP_SPOTS` 中的点）。演示卖家陈屿应拥有 5–8 件 active 商品；演示买家知夏也应有 1–2 件 active 商品，方便双向体验。
- 图片：从 Unsplash 等可自由使用的来源下载到 `public/images/items/`（至少 26 张独立商品图，建议 30–36 张，压缩为 ≤300KB/张 的 jpg/webp）；另准备 2–3 张 editorial 图放 `public/images/editorial/`（首页 hero / 登录页可使用；文件名 `hero-1.jpg`、`campus-1.jpg`、`books-1.jpg` 等）。下载后须用 Pillow/PowerShell 检查可读性与尺寸，至少 800px 宽；README 里记录来源与用途。若下载遇到网络问题，可重试/换源，但最终必须是本地可用的真实图片，不使用远程热链。
- 互动：
  - 收藏 ≥18 条（知夏收藏 5+，陈屿收到收藏）；关注关系 5+；
  - 求购帖 ≥5 条（open 4+，含一条「求购 2025 考研英语真题」或教材类，带分类/预算/校区）；
  - 会话 ≥4 个（含知夏↔陈屿关于某件商品的 6+ 条自然对话；陈屿有未读消息/报价；其他用户之间 1–2 个会话）；每组消息时间递进；
  - 报价 ≥5 条，状态包含 pending（陈屿收到 2 个）、accepted、rejected、withdrawn；
  - 订单 ≥8 单，覆盖：completed（至少 3，含 2 单已双评）、pending_payment（1，未超时！expires_at 设为未来，或干脆用 `pending_handover`）、pending_handover（1，已支付冻结，给知夏一个待交接订单）、pending_confirm（1，已交接待确认）、disputed（1，已支付且纠纷 open）、cancelled（1，已取消）。**不要 seed 已过期订单**，否则服务启动会立刻取消它们。若用 pending_payment，请让 expires_at = 当前时间 + 30 分钟（以 seed 执行时刻计算）；更稳妥可使用 `pending_handover` 展现待支付场景就不强求。演示账号知夏应有：1 个待确认/待交接订单 + 1 个已完成订单；陈屿应有：待处理报价 + 待交接订单。
  - 订单事件时间线完整、通知若干（知夏/陈屿未读通知各 2+，已读若干）、举报 ≥3（pending 2+、resolved/dismissed 各 1）、公告 ≥3 active、审计日志 ≥3 条（来自已处理举报/审核等）；
  - 签到记录：知夏近 3 天已签（含今天？为了让签到按钮仍可点，建议知夏今天未签、昨天与前天已签；另一用户含今天已签），用于展示连续签到。
  - 评论内容自然，含评分分布 4–5 星与标签；至少一条 4 星带建设性意见。
- 账本核对：每个订单的金额/手续费/卖家所得必须与流水一致；**用户余额必须足够支付其所有冻结与已完成消费**；不能出现负余额。最后 `auditLedger()` balanced；可把结果打印出来。全局检查：`SELECT status, COUNT(*) FROM orders GROUP BY status`、总积分守恒等。
- 种子内容应契合 RUC 但不冒犯：可提「明德楼、图书馆、通州校区、苏州校区、中关村校区」；不要编造真实个人隐私/学号；姓名与学号均为虚构。可在 `docs/SEED_DATA.md` 列出演示账号与演示路径。
- 运行方式：`npm run reset`（等价 `tsx server/seed.ts --reset`）可重复执行且不报错。若数据库正在被占用，先停止服务再 reset。data-seed 完成后请跑一次 `npx tsx server/seed.ts --reset` 确认输出。
- 注意：`server/seed.ts` 目前不存在，需由 data-seed 创建；`server/index.ts` 会 import `seedIfEmpty`。请先尽早完成一个可运行的 seed 版本，再迭代内容。

## 7. 验收清单（后端）

- [ ] 学生登录/注册/登出可用，cookie 正确，401/403 语义正确；禁用账号无法登录。
- [ ] 所有公开列表不返回 draft/pending/rejected/off_shelf；详情越权 404。
- [ ] 发布→审核→上架→下架→重新上架→编辑重审 全流程可用。
- [ ] 购买/报价/接受报价→支付→交接码→确认→评价 完整走通；积分余额与流水一致；不超卖；重复操作不重复扣款。
- [ ] 取消、超时、退款、纠纷仲裁（refund/release）账实一致；维护任务能自动处理。
- [ ] 管理后台所有列表、统计、审核、举报、用户、积分、运营配置接口可用；非管理员 403。
- [ ] `auditLedger().balanced === true`；用户无负余额；`point_transfers` 借贷相等。
- [ ] `GET /api/health` 200；`npm run typecheck` 无错误（至少 server/shared 相关）；`npm test` 通过（QA 编写）。

如有契约歧义，优先按 `shared/types.ts` + 本文档；在任务完成消息中说明实现偏离与未完成项。
