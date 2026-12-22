#!/usr/bin/env node
/**
 * 种子数据 · 真实 API 冒烟（只读为主；请对可丢弃的临时 DB 或 reset 后的 DB 运行）。
 * 用法：先 PORT=3104 APP_DB_PATH=... npx tsx server/index.ts，然后
 *       node scripts/smoke-api.mjs
 * 可用 SMOKE_BASE 覆盖地址（默认 http://127.0.0.1:3104）。
 */
const BASE = process.env.SMOKE_BASE || 'http://127.0.0.1:3104';
let pass = 0;
const fails = [];
function ok(cond, label) {
  if (cond) pass += 1;
  else {
    fails.push(label);
    console.log('  ✗ ' + label);
  }
}
function eq(actual, expected, label) {
  ok(actual === expected, `${label} (expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)})`);
}
function show(label, v) {
  console.log(`  ${label}: ${typeof v === 'string' ? v : JSON.stringify(v)}`);
}
async function call(method, urlPath, { cookie, body } = {}) {
  const headers = { Accept: 'application/json' };
  if (cookie) headers.Cookie = cookie;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const res = await fetch(BASE + urlPath, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  let json = null;
  const text = await res.text();
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = { raw: text.slice(0, 200) };
  }
  return { status: res.status, body: json, setCookies: res.headers.getSetCookie ? res.headers.getSetCookie() : [] };
}
async function login(loginId, password) {
  const r = await call('POST', '/api/auth/login', { body: { loginId, password } });
  const sc = r.setCookies.find((c) => c.startsWith('ruc_session=')) || '';
  const cookie = sc.split(';')[0];
  return { ...r, cookie };
}

async function main() {
  console.log('== health / public ==');
  let r = await call('GET', '/api/health');
  eq(r.status, 200, 'GET /api/health 200');
  eq(r.body?.ok, true, 'health.ok');

  r = await call('GET', '/api/auth/me');
  eq(r.status, 401, '未登录 /api/auth/me → 401');

  r = await call('GET', '/api/meta');
  eq(r.status, 200, 'GET /api/meta 200');
  eq(r.body?.categories?.length, 8, 'meta.categories=8');
  eq(Object.keys(r.body?.pointRules || {}).length > 0, true, 'meta.pointRules 存在');
  eq(Object.keys(r.body?.pickupSpots || {}).length, 4, 'meta.pickupSpots 四校区');

  r = await call('GET', '/api/home');
  eq(r.status, 200, 'GET /api/home 200');
  show('home', {
    announcements: r.body?.announcements?.length, categories: r.body?.categories?.length, featured: r.body?.featured?.length,
    latest: r.body?.latest?.length, graduation: r.body?.graduation?.length, wanted: r.body?.wanted?.length, stats: r.body?.stats,
  });
  eq(r.body?.announcements?.length, 3, 'home.announcements=3');
  eq(r.body?.featured?.length, 4, 'home.featured=4');
  eq(r.body?.latest?.length, 8, 'home.latest=8');
  eq(r.body?.graduation?.length, 6, 'home.graduation=6');
  eq(r.body?.wanted?.length, 3, 'home.wanted=3');
  eq(r.body?.stats?.activeListings, 23, 'home.stats.activeListings=23');
  eq(r.body?.stats?.completedOrders, 3, 'home.stats.completedOrders=3');
  eq(r.body?.stats?.campuses, 4, 'home.stats.campuses=4');
  ok(r.body?.featured?.every((l) => l.status === 'active'), 'featured 全部 active');
  ok(r.body?.graduation?.every((l) => (l.tags || []).includes('毕业季')), 'graduation 全部带「毕业季」标签');
  ok(r.body?.latest?.every((l) => l.images?.length >= 1 && l.images[0].startsWith('/images/items/')), 'latest 全部带本地图片');

  r = await call('GET', '/api/listings?pageSize=48');
  eq(r.status, 200, 'GET /api/listings 200');
  eq(r.body?.total, 23, 'listings.total=23');
  ok(r.body?.items?.every((l) => l.status === 'active' && l.category && l.seller && Array.isArray(l.images)), '列表项结构完整且只含 active');

  r = await call('GET', '/api/listings?category=books');
  eq(r.body?.total, 5, 'books 分类 active=5');
  r = await call('GET', '/api/listings?q=' + encodeURIComponent('吉他'));
  ok(r.body?.items?.some((l) => l.title.includes('吉他')), '搜索「吉他」命中');
  r = await call('GET', '/api/listings?sort=popular');
  show('popular top3', (r.body?.items || []).slice(0, 3).map((l) => `${l.title}(${l.viewCount}+${l.favoriteCount}★)`));

  ok(typeof r.body?.items?.[0]?.id === 'number', '有列表数据');

  // listing detail: MX Keys
  r = await call('GET', '/api/listings?q=' + encodeURIComponent('MX Keys'));
  const mx = r.body?.items?.find((l) => l.title.includes('MX Keys'));
  ok(!!mx, '找到 MX Keys 商品');
  if (mx) {
    r = await call('GET', `/api/listings/${mx.id}`);
    eq(r.status, 200, 'GET /api/listings/:id 200');
    ok(r.body?.listing?.isSeller === false, '未登录详情 isSeller=false');
    ok(r.body?.listing?.offersCount >= 1, 'MX Keys 有 pending 报价（offersCount≥1）');
    show('mx detail', { offersCount: r.body?.listing?.offersCount, favoriteCount: r.body?.listing?.favoriteCount, images: r.body?.listing?.images });
    eq(r.body?.related?.length, 4, 'related=4');
  }
  // pending listing should 404 for anonymous
  r = await call('GET', '/api/admin/listings?status=pending');
  eq(r.status, 401, '未登录 admin → 401');

  r = await call('GET', '/api/wanted');
  eq(r.body?.total, 6, 'GET /api/wanted open=6');
  ok((r.body?.items || []).some((w) => w.title.includes('考研英语')), '求购含考研英语');
  eq(r.body?.items?.filter((w) => w.user && w.category).length, 6, 'wanted 均含 user/category');

  // 陈屿 public profile（用 MX Keys 的 sellerId，确保是陈屿而非其他卖家）
  if (mx) {
    r = await call('GET', `/api/users/${mx.sellerId}`);
    eq(r.status, 200, 'GET /api/users/:id 200');
    show('陈屿 profile stats', r.body?.stats);
    eq(r.body?.stats?.activeListings, 5, '陈屿 activeListings=5');
    eq(r.body?.stats?.completedAsSeller, 1, '陈屿 completedAsSeller=1');
    ok(r.body?.reviews?.length >= 1, '陈屿有评价');
    eq(r.body?.user?.nickname, '陈屿', '用户昵称 陈屿');
    eq(r.body?.listings?.length, 5, '陈屿主页 active 商品=5');
    eq(r.body?.stats?.followerCount, 6, '陈屿粉丝=6');
  }

  console.log('== 知夏（买家体验）==');
  let zx = await login('2023200123', 'ruc123456');
  eq(zx.status, 200, '知夏登录 200');
  ok(zx.cookie.startsWith('ruc_session='), '登录设置 ruc_session cookie');
  eq(zx.body?.user?.nickname, '知夏', '登录返回昵称知夏');
  eq(zx.body?.user?.points?.available, 1080, '知夏 available=1080');
  eq(zx.body?.user?.points?.frozen, 360, '知夏 frozen=360');
  eq(zx.body?.unreadMessages, 1, '知夏未读消息=1');
  eq(zx.body?.unreadNotifications, 3, '知夏未读通知=3');

  r = await call('GET', '/api/auth/me', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /auth/me 200');

  r = await call('GET', '/api/me/listings', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /me/listings 200');
  eq(r.body?.counts?.all, 2, '知夏商品总数=2（active1+draft1）');
  eq(r.body?.counts?.active, 1, '知夏 active=1');
  eq(r.body?.counts?.draft, 1, '知夏 draft=1');
  show('知夏 me/listings counts', r.body?.counts);

  r = await call('GET', '/api/me/favorites', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /me/favorites 200');
  eq(r.body?.items?.length, 8, '知夏收藏=8');
  ok(r.body?.items?.every((l) => l.isFavorite === true && l.favoritedAt), '收藏项带 isFavorite/favoritedAt');

  r = await call('GET', '/api/me/offers?box=received', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /me/offers?box=received 200');
  eq(r.body?.counts?.pending, 1, '知夏收到 1 条待回报价');
  ok(r.body?.items?.some((o) => o.status === 'pending' && o.buyer?.nickname === '青禾' && o.status === 'pending'), '待回报价来自青禾');

  r = await call('GET', '/api/me/offers?box=sent', { cookie: zx.cookie });
  eq(r.body?.counts?.accepted, 1, '知夏“我发出的”含 1 条 accepted');
  eq(r.body?.counts?.pending, 0, '知夏“我发出的”无 pending');

  r = await call('GET', '/api/orders?role=all', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /orders?role=all 200');
  eq(r.body?.counts?.all, 2, '知夏订单=2');
  eq(r.body?.counts?.completed, 1, '知夏订单 completed=1');
  eq(r.body?.counts?.pending_handover, 1, '知夏订单 pending_handover=1');
  const zxOrders = r.body?.items || [];
  const bose = zxOrders.find((o) => o.status === 'pending_handover');
  const xm4 = zxOrders.find((o) => o.status === 'completed');
  ok(!!bose && !!xm4, '知夏有 pending_handover 与 completed 订单');
  if (bose) {
    r = await call('GET', `/api/orders/${bose.id}`, { cookie: zx.cookie });
    eq(r.status, 200, '知夏查看待交接订单详情 200');
    eq(r.body?.order?.handoverCode, '382615', '待交接订单交接码 382615');
    eq(r.body?.order?.events?.length, 2, '待交接订单事件=2');
    eq(r.body?.order?.listing?.status, 'reserved', '待交接订单商品 reserved');
    eq(r.body?.order?.amountPoints, 360, '待交接订单金额 360');
    eq(r.body?.order?.seller?.nickname, '陈屿', '待交接订单卖家陈屿');
    ok(!r.body?.order?.dispute, '待交接订单无纠纷');
  }
  if (xm4) {
    r = await call('GET', `/api/orders/${xm4.id}`, { cookie: zx.cookie });
    eq(r.status, 200, '知夏查看已完成订单详情 200');
    eq(r.body?.order?.status, 'completed', '已完成订单状态 completed');
    eq(r.body?.order?.events?.length, 4, '已完成订单事件=4');
    eq(r.body?.order?.myReview?.rating, 5, '知夏对 XM4 已评 5 星');
    eq(r.body?.order?.otherReview?.rating, 5, '陈屿对 XM4 已评 5 星');
    eq(r.body?.order?.canReview, false, '知夏已完成订单 canReview=false');
    eq(r.body?.order?.listing?.status, 'sold', '已完成订单商品 sold');
    eq(r.body?.order?.feePoints, 12, '订单手续费 12');
    eq(r.body?.order?.sellerReceives, 588, '卖家所得 588');
  }

  r = await call('GET', '/api/points', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /points 200');
  eq(r.body?.available, 1080, 'points.available=1080');
  eq(r.body?.frozen, 360, 'points.frozen=360');
  eq(r.body?.checkin?.checkedInToday, false, '知夏今日未签到（按钮可点）');
  eq(r.body?.checkin?.streak, 3, '知夏连续签到=3');
  ok(r.body?.checkin?.recentDates?.length >= 3, '知夏 recentDates ≥3');
  ok(r.body?.ledger?.length >= 8, '知夏积分流水 ≥8');
  ok(r.body?.ledger?.[0]?.kind === 'freeze' && r.body?.ledger?.[0]?.frozenDelta === 360, '最新流水为 JBL 音箱冻结 360');
  show('知夏 checkin', r.body?.checkin);

  r = await call('GET', '/api/notifications', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /notifications 200');
  eq(r.body?.unreadCount, 3, '知夏未读通知=3');
  ok(r.body?.items?.length >= 8, '知夏通知列表 ≥8');
  ok(r.body?.items?.some((n) => n.type === 'offer' && n.title === '收到新报价'), '知夏有报价通知');
  ok(r.body?.items?.some((n) => n.type === 'message' && /嘉禾/.test(n.title)), '知夏有嘉禾消息通知');

  r = await call('GET', '/api/conversations', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /conversations 200');
  eq(r.body?.items?.length, 3, '知夏会话=3');
  const convs = r.body?.items || [];
  const cBose = convs.find((c) => c.listing?.title?.includes('JBL'));
  const cGuitar = convs.find((c) => c.listing?.title?.includes('吉他'));
  ok(!!cBose && !!cGuitar, '知夏有 JBL 与吉他会话');
  if (cBose) {
    eq(cBose.otherUser?.nickname, '陈屿', 'JBL 会话对方为陈屿');
    eq(cBose.lastMessage?.content, '好嘞，麻烦学长啦～', 'JBL 会话最后一条消息');
    eq(cBose.unreadCount, 0, 'JBL 会话对知夏 unread=0（最后一条是自己发的）');
    r = await call('GET', `/api/conversations/${cBose.id}`, { cookie: zx.cookie });
    eq(r.status, 200, '知夏读取 JBL 会话 200');
    eq(r.body?.conversation?.messages?.length, 9, 'JBL 会话消息=9');
  }
  if (cGuitar) {
    eq(cGuitar.unreadCount, 1, '吉他会话对知夏 unread=1');
    r = await call('GET', `/api/conversations/${cGuitar.id}`, { cookie: zx.cookie });
    eq(r.status, 200, '知夏读取吉他会话 200');
    eq(r.body?.conversation?.messages?.length, 4, '吉他会话消息=4');
    eq(r.body?.conversation?.unreadCount, 0, '读后 unread=0');
  }
  r = await call('GET', '/api/me/badges', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /me/badges 200');
  show('知夏 badges after reading c-guitar', r.body);

  r = await call('GET', '/api/admin/stats', { cookie: zx.cookie });
  eq(r.status, 403, '学生访问 admin → 403');
  r = await call('GET', '/api/me/wanted', { cookie: zx.cookie });
  eq(r.status, 200, '知夏 /me/wanted 200');

  console.log('== 陈屿（卖家体验）==');
  let cy = await login('2024100567', 'ruc123456');
  eq(cy.status, 200, '陈屿登录 200');
  eq(cy.body?.user?.points?.available, 2638, '陈屿 available=2638');
  eq(cy.body?.unreadMessages, 3, '陈屿未读消息=3');
  eq(cy.body?.unreadNotifications, 8, '陈屿未读通知=8');

  r = await call('GET', '/api/me/listings', { cookie: cy.cookie });
  eq(r.status, 200, '陈屿 /me/listings 200');
  eq(r.body?.counts?.active, 5, '陈屿 active=5');
  eq(r.body?.counts?.reserved, 2, '陈屿 reserved=2');
  eq(r.body?.counts?.sold, 1, '陈屿 sold=1');
  eq(r.body?.counts?.all, 8, '陈屿商品总数=8');
  show('陈屿 me/listings counts', r.body?.counts);

  r = await call('GET', '/api/me/offers?box=received', { cookie: cy.cookie });
  eq(r.status, 200, '陈屿 /me/offers?box=received 200');
  eq(r.body?.counts?.pending, 3, '陈屿收到待回报价=3');
  eq(r.body?.counts?.all, 8, '陈屿收到报价总数=8');
  show('陈屿 offer counts', r.body?.counts);
  const pendingOffers = (r.body?.items || []).filter((o) => o.status === 'pending');
  ok(pendingOffers.some((o) => o.buyer?.nickname === '予安' && o.amount === 250), '陈屿待回：周予安 250 MX Keys');
  ok(pendingOffers.some((o) => o.buyer?.nickname === '见山' && o.amount === 450), '陈屿待回：何见山 450 自行车');
  ok(pendingOffers.some((o) => o.buyer?.nickname === '星野' && o.amount === 80), '陈屿待回：许星野 80 手环');
  const acceptedOffer = (r.body?.items || []).find((o) => o.status === 'accepted');
  ok(!!acceptedOffer && acceptedOffer.orderId != null, 'accepted 报价关联了订单');
  ok((r.body?.items || []).some((o) => o.status === 'withdrawn'), '含 withdrawn 报价');
  ok((r.body?.items || []).some((o) => o.status === 'expired'), '含 expired 报价');

  r = await call('GET', '/api/orders?role=seller', { cookie: cy.cookie });
  eq(r.status, 200, '陈屿 /orders?role=seller 200');
  eq(r.body?.counts?.all, 3, '陈屿卖家订单=3');
  eq(r.body?.counts?.completed, 1, '陈屿 completed=1');
  eq(r.body?.counts?.disputed, 1, '陈屿 disputed=1');
  eq(r.body?.counts?.pending_handover, 1, '陈屿 pending_handover=1');

  r = await call('GET', '/api/conversations', { cookie: cy.cookie });
  eq(r.status, 200, '陈屿 /conversations 200');
  eq(r.body?.items?.length, 4, '陈屿会话=4');
  ok((r.body?.items || []).some((c) => c.unreadCount > 0), '陈屿有未读会话');

  r = await call('GET', '/api/me/favorites', { cookie: cy.cookie });
  eq(r.body?.items?.length, 4, '陈屿收藏=4');
  r = await call('GET', '/api/points', { cookie: cy.cookie });
  eq(r.body?.available, 2638, '陈屿 points.available=2638');
  eq(r.body?.frozen, 0, '陈屿 points.frozen=0');
  eq(r.body?.checkin?.checkedInToday, true, '陈屿今日已签到');
  eq(r.body?.checkin?.streak, 5, '陈屿连续签到=5');
  show('陈屿 checkin', r.body?.checkin);

  // 陈屿的 disputed order detail: handoverCode hidden for seller
  r = await call('GET', '/api/orders?role=seller&status=disputed', { cookie: cy.cookie });
  const disputedOrder = r.body?.items?.[0];
  if (disputedOrder) {
    r = await call('GET', `/api/orders/${disputedOrder.id}`, { cookie: cy.cookie });
    eq(r.status, 200, '陈屿查看纠纷订单 200');
    ok(r.body?.order?.dispute?.status === 'open', '纠纷为 open');
    ok(r.body?.order?.handoverCode == null, '卖家视角不展示交接码');
    eq(r.body?.order?.listing?.status, 'reserved', '纠纷订单商品 reserved');
  } else ok(false, '陈屿找到 disputed 订单');

  console.log('== 管理员 ==');
  const admin = await login('admin', 'admin123456');
  eq(admin.status, 200, 'admin 登录 200');
  eq(admin.body?.user?.role, 'admin', 'admin 角色 admin');
  eq(admin.body?.user?.loginId, 'admin', 'admin loginId');

  r = await call('GET', '/api/admin/stats', { cookie: admin.cookie });
  eq(r.status, 200, 'GET /api/admin/stats 200');
  const c = r.body?.counts || {};
  show('admin stats counts', c);
  eq(c.activeListings, 23, 'admin.activeListings=23');
  eq(c.pendingListings, 3, 'admin.pendingListings=3');
  eq(c.totalOrders, 10, 'admin.totalOrders=10');
  eq(c.completedOrders, 3, 'admin.completedOrders=3');
  eq(c.openDisputes, 1, 'admin.openDisputes=1');
  eq(c.pendingReports, 3, 'admin.pendingReports=3');
  eq(c.totalPointsIssued, 44560, 'admin.totalPointsIssued=44560');
  eq(c.totalPointsCirculating, 44547, 'admin.totalPointsCirculating=44547');
  eq(c.totalFees, 13, 'admin.totalFees=13');
  ok(c.users === 22 || c.users === 23, 'admin.users 为 22 或 23');
  ok(Array.isArray(r.body?.trend) && r.body.trend.length === 7, 'admin.trend=7 天');
  ok(Array.isArray(r.body?.categoryStats) && r.body.categoryStats.length >= 8, 'admin.categoryStats 覆盖 8 分类');
  ok(Array.isArray(r.body?.pendingQueue) && r.body.pendingQueue.length === 3, 'admin.pendingQueue=3');
  show('admin trend', r.body?.trend);

  r = await call('GET', '/api/admin/listings?status=pending', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/listings?status=pending 200');
  eq(r.body?.total, 3, 'admin pending listings=3');
  r = await call('GET', '/api/admin/listings?status=all&pageSize=50', { cookie: admin.cookie });
  eq(r.body?.total, 36, 'admin all listings=36');

  r = await call('GET', '/api/admin/disputes?status=all', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/disputes 200');
  eq(r.body?.total, 2, 'admin disputes total=2');
  eq(r.body?.counts?.open, 1, 'admin disputes open=1');
  eq(r.body?.counts?.resolved, 1, 'admin disputes resolved=1');

  r = await call('GET', '/api/admin/reports?status=pending', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/reports?status=pending 200');
  eq(r.body?.total, 3, 'admin pending reports=3');
  r = await call('GET', '/api/admin/reports?status=all', { cookie: admin.cookie });
  eq(r.body?.total, 5, 'admin reports all=5');

  r = await call('GET', '/api/admin/orders?pageSize=20', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/orders 200');
  eq(r.body?.total, 10, 'admin orders total=10');
  r = await call('GET', '/api/admin/users?pageSize=50', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/users 200');
  eq(r.body?.total, 23, 'admin users total=23');
  r = await call('GET', '/api/admin/audit-logs', { cookie: admin.cookie });
  eq(r.status, 200, 'admin/audit-logs 200');
  eq(r.body?.items?.length, 8, 'admin audit logs=8');
  r = await call('GET', '/api/admin/announcements', { cookie: admin.cookie });
  eq(r.body?.items?.length, 6, 'admin announcements=6');
  r = await call('GET', '/api/admin/categories', { cookie: admin.cookie });
  eq(r.body?.items?.length, 8, 'admin categories=8');

  // admin conversations? no

  console.log('\n' + '='.repeat(60));
  console.log(`SMOKE RESULT: ${pass} passed, ${fails.length} failed`);
  if (fails.length) {
    for (const f of fails) console.log('  - ' + f);
    process.exitCode = 1;
  }
}

main().catch((e) => {
  console.error('SMOKE ERROR', e);
  process.exitCode = 1;
});
