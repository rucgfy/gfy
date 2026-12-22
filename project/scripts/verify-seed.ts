/**
 * 深度校验种子数据（只读）。
 * 用法：npx tsx scripts/verify-seed.ts
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { all, closeDb, get, getDb } from '../server/db';
import { auditLedger } from '../server/ledger';
import { verifyPassword } from '../server/auth';
import { todayInShanghai, shiftDate } from '../server/services/helpers';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const failures: string[] = [];
let passed = 0;
function check(cond: unknown, label: string): void {
  if (cond) {
    passed += 1;
  } else {
    failures.push(label);
    console.log(`  ✗ ${label}`);
  }
}
function eq(actual: unknown, expected: unknown, label: string): void {
  check(actual === expected, `${label}（期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}）`);
}
function section(name: string): void {
  console.log(`\n── ${name}`);
}
const nowMs = Date.now();
const num = (sql: string, ...p: any[]): number => Number((get<{ c: number }>(sql, ...p)?.c ?? 0));

function main(): void {
  getDb();

  // ── 用户 ────────────────────────────────────────────────────────────────
  section('用户与账号');
  eq(num('SELECT COUNT(*) AS c FROM users'), 23, '用户总数=23（≥16）');
  eq(num("SELECT COUNT(*) AS c FROM users WHERE role='admin'"), 1, '管理员=1');
  eq(num("SELECT COUNT(*) AS c FROM users WHERE role='student'"), 22, '学生=22');
  const accounts: [string, string, string, string, string, string][] = [
    ['2023200123', '林知夏', '知夏', '新闻学院', '本科生', '2023级'],
    ['2024100567', '陈屿', '陈屿', '信息学院', '硕士研究生', '2024级'],
  ];
  for (const [login, name, nick, school, degree, grade] of accounts) {
    const u = get<any>('SELECT * FROM users WHERE login_id = ? AND student_no = ?', login, login);
    check(!!u, `演示学生 ${login} 存在且 login_id = student_no`);
    if (u) {
      eq(u.name, name, `${login} 姓名`);
      eq(u.nickname, nick, `${login} 昵称`);
      eq(u.school, school, `${login} 学院`);
      eq(u.degree, degree, `${login} 学历`);
      eq(u.grade, grade, `${login} 年级`);
      eq(u.campus, '中关村校区', `${login} 校区`);
      eq(u.role, 'student', `${login} 角色`);
      eq(u.status, 'active', `${login} 状态`);
      check(verifyPassword('ruc123456', u.password_hash), `${login} 密码 ruc123456 可验证`);
      check(!verifyPassword('wrong-password', u.password_hash), `${login} 错误密码不可验证`);
    }
  }
  const admin = get<any>("SELECT * FROM users WHERE login_id='admin'");
  check(!!admin, '管理员 admin 存在');
  if (admin) {
    eq(admin.role, 'admin', 'admin 角色');
    eq(admin.nickname, '拾集小管家', 'admin 昵称');
    check(verifyPassword('admin123456', admin.password_hash), 'admin 密码 admin123456 可验证');
    eq(admin.student_no, null, 'admin student_no 为 NULL');
  }
  const students = all<any>("SELECT * FROM users WHERE role='student'");
  check(students.every((u) => u.login_id === u.student_no), '所有学生 login_id = student_no');
  check(students.every((u) => verifyPassword('ruc123456', u.password_hash)), '所有学生密码 ruc123456 可验证');
  check(new Set(students.map((u) => u.student_no)).size === students.length, '学号唯一');
  check(new Set(students.map((u) => u.nickname)).size === students.length, '昵称唯一');
  eq(new Set(students.map((u) => u.campus)).size, 4, '学生覆盖四个校区');
  check(['留学生', '交换生', '博士研究生', '硕士研究生', '本科生'].every((d) => students.some((u) => u.degree === d)), '学历覆盖本科/硕士/博士/留学生/交换生');
  check(new Set(students.map((u) => u.school)).size >= 10, '学院覆盖 ≥10 个');

  // ── 分类 ────────────────────────────────────────────────────────────────
  section('分类');
  eq(num('SELECT COUNT(*) AS c FROM categories'), 8, '分类=8');
  const expectedCats: Record<string, [string, string]> = {
    books: ['教材书籍', 'BookOpen'], digital: ['数码电子', 'Laptop'], transport: ['出行工具', 'Bike'], dorm: ['宿舍日用', 'Lamp'],
    fashion: ['服饰鞋包', 'Shirt'], sports: ['运动户外', 'Dumbbell'], hobbies: ['兴趣好物', 'Music'], other: ['其他闲置', 'Package'],
  };
  for (const [slug, [name, icon]] of Object.entries(expectedCats)) {
    const c = get<any>('SELECT * FROM categories WHERE slug = ?', slug);
    check(!!c, `分类 ${slug} 存在`);
    if (c) {
      eq(c.name, name, `分类 ${slug} 名称`);
      eq(c.icon, icon, `分类 ${slug} 图标`);
      check(String(c.description).length >= 8, `分类 ${slug} 描述非空`);
    }
  }

  // ── 商品 ────────────────────────────────────────────────────────────────
  section('商品与图片');
  const listings = all<any>('SELECT * FROM listings');
  eq(listings.length, 36, '商品数=36（≥26）');
  const byStatus: Record<string, number> = {};
  for (const l of listings) byStatus[l.status] = (byStatus[l.status] ?? 0) + 1;
  console.log('  状态分布:', JSON.stringify(byStatus));
  check((byStatus.active ?? 0) >= 20, 'active ≥20');
  check((byStatus.pending ?? 0) >= 2, 'pending ≥2');
  check((byStatus.rejected ?? 0) >= 1, 'rejected ≥1');
  check((byStatus.draft ?? 0) >= 1, 'draft ≥1');
  check((byStatus.sold ?? 0) >= 2, 'sold ≥2');
  check((byStatus.reserved ?? 0) >= 1, 'reserved ≥1');
  check((byStatus.off_shelf ?? 0) >= 1, 'off_shelf ≥1');
  eq(new Set(listings.map((l) => l.category_id)).size, 8, '商品覆盖 8 个分类');
  eq(new Set(listings.map((l) => l.campus)).size, 4, '商品覆盖四个校区');
  eq(new Set(listings.map((l) => l.condition)).size, 4, '商品覆盖四种成色');
  eq(new Set(listings.map((l) => l.trade_method)).size, 3, '商品覆盖三种交易方式');
  for (const l of listings) {
    const tags: string[] = JSON.parse(l.tags);
    const imgs = all<{ url: string }>('SELECT url FROM listing_images WHERE listing_id = ?', l.id);
    // 用静默 check 避免刷屏：统一汇总
    if (l.title.length < 2 || l.title.length > 40) failures.push(`标题长度异常: #${l.id}`);
    if (l.description.length < 40 || l.description.length > 200) failures.push(`描述长度异常: #${l.id}`);
    if (tags.length < 3 || tags.length > 10 || tags.some((t) => !t || t.length > 12)) failures.push(`标签异常: #${l.id}`);
    if (imgs.length < 1) failures.push(`无图: #${l.id}`);
    if (l.status === 'pending' || l.status === 'draft' || l.status === 'rejected') {
      if (l.published_at !== null) failures.push(`#${l.id} 未上架却有 published_at`);
    } else if (!l.published_at) failures.push(`#${l.id} 已发布但 published_at 为空`);
    if (l.status === 'sold' && !l.sold_at) failures.push(`#${l.id} sold 但 sold_at 为空`);
    if (l.status === 'rejected' && !l.reject_reason) failures.push(`#${l.id} rejected 但无 reject_reason`);
    if (l.status === 'active' && l.reject_reason) failures.push(`#${l.id} active 却留有 reject_reason`);
  }
  const itemFiles = fs.readdirSync(path.join(ROOT, 'public', 'images', 'items')).filter((f) => f.endsWith('.jpg'));
  eq(itemFiles.length, 36, 'public/images/items 下 36 张 jpg');
  const usedImages = new Set(all<{ url: string }>('SELECT url FROM listing_images').map((r) => r.url));
  eq(usedImages.size, 36, '36 个商品图 URL 全部被引用且唯一');
  for (const f of itemFiles) check(usedImages.has(`/images/items/${f}`), `图片 ${f} 被商品引用`);
  for (const f of ['hero-1.jpg', 'hero-2.jpg', 'hero-3.jpg', 'campus-1.jpg', 'books-1.jpg']) {
    const p = path.join(ROOT, 'public', 'images', 'editorial', f);
    check(fs.existsSync(p) && fs.statSync(p).size > 20_000, `editorial/${f} 存在且可读`);
  }
  const gradActive = listings.filter((l) => l.status === 'active' && JSON.parse(l.tags).includes('毕业季'));
  check(gradActive.length >= 4, `active 商品含「毕业季」标签 ≥4（实际 ${gradActive.length}）`);
  const cy = get<any>("SELECT id FROM users WHERE login_id='2024100567'")!.id;
  const zx = get<any>("SELECT id FROM users WHERE login_id='2023200123'")!.id;
  const cyActive = listings.filter((l) => l.seller_id === cy && l.status === 'active');
  const zxActive = listings.filter((l) => l.seller_id === zx && l.status === 'active');
  check(cyActive.length >= 5 && cyActive.length <= 8, `陈屿 active 商品 5–8（实际 ${cyActive.length}）`);
  check(zxActive.length >= 1 && zxActive.length <= 2, `知夏 active 商品 1–2（实际 ${zxActive.length}）`);
  eq(num('SELECT COUNT(*) AS c FROM listings WHERE seller_id = ?', cy), 8, '陈屿共 8 件商品（含 sold/reserved）');

  // favorite_count 与 favorites 表一致；无自收藏
  const favMismatch = all<any>(
    `SELECT l.id, l.favorite_count, (SELECT COUNT(*) FROM favorites f WHERE f.listing_id = l.id) AS real_count
     FROM listings l WHERE l.favorite_count <> (SELECT COUNT(*) FROM favorites f WHERE f.listing_id = l.id)`,
  );
  eq(favMismatch.length, 0, 'favorite_count 与 favorites 行数一致');
  eq(num('SELECT COUNT(*) AS c FROM favorites f JOIN listings l ON l.id=f.listing_id WHERE f.user_id = l.seller_id'), 0, '无自己收藏自己的商品');
  eq(num('SELECT COUNT(*) AS c FROM follows WHERE follower_id = following_id'), 0, '无自关注');

  // ── 订单 ────────────────────────────────────────────────────────────────
  section('订单 / 报价 / 评价 / 纠纷');
  const orders = all<any>('SELECT * FROM orders ORDER BY id');
  eq(orders.length, 10, '订单=10（≥8）');
  const oStatus: Record<string, number> = {};
  for (const o of orders) oStatus[o.status] = (oStatus[o.status] ?? 0) + 1;
  console.log('  订单状态:', JSON.stringify(oStatus));
  for (const s of ['completed', 'pending_payment', 'pending_handover', 'pending_confirm', 'disputed', 'cancelled', 'refunded']) {
    check((oStatus[s] ?? 0) >= 1, `订单状态 ${s} 存在`);
  }
  check((oStatus.completed ?? 0) >= 3, 'completed ≥3');
  const nowIso = new Date(nowMs).toISOString();
  for (const o of orders) {
    const listing = get<any>('SELECT * FROM listings WHERE id = ?', o.listing_id);
    const label = `订单 ${o.order_no}`;
    eq(o.fee_points, Math.floor(o.amount_points * 0.02), `${label} 手续费=floor(2%)`);
    eq(o.seller_receives, o.amount_points - o.fee_points, `${label} 卖家所得=amount-fee`);
    const expectedListing = o.status === 'completed' ? 'sold' : ['pending_payment', 'pending_handover', 'pending_confirm', 'disputed'].includes(o.status) ? 'reserved' : 'active';
    eq(listing.status, expectedListing, `${label} 对应商品状态=${expectedListing}`);
    if (o.status === 'completed') {
      check(!!o.confirmed_at && !!o.paid_at && !!o.handed_over_at, `${label} completed 时间线完整`);
      eq(o.auto_confirm_at, null, `${label} completed auto_confirm_at=NULL`);
      eq(o.expires_at, null, `${label} completed expires_at=NULL`);
      eq(listing.sold_at, o.confirmed_at, `${label} listing.sold_at=confirmed_at`);
    }
    if (o.status === 'pending_handover') {
      check(!!o.paid_at && o.handed_over_at == null && o.confirmed_at == null, `${label} pending_handover 时间线`);
      check(!!o.handover_code && /^\d{6}$/.test(o.handover_code), `${label} 6 位交接码`);
      eq(o.expires_at, null, `${label} pending_handover expires_at=NULL`);
      eq(o.auto_confirm_at, null, `${label} pending_handover auto_confirm_at=NULL`);
    }
    if (o.status === 'pending_confirm') {
      check(!!o.handover_code && !!o.paid_at && !!o.handed_over_at, `${label} pending_confirm 时间线`);
      check(!!o.auto_confirm_at && o.auto_confirm_at > nowIso, `${label} auto_confirm_at 在未来`);
      const expectedAuto = new Date(new Date(o.handed_over_at).getTime() + 72 * 3600_000).toISOString();
      eq(o.auto_confirm_at, expectedAuto, `${label} auto_confirm_at=handed_over+72h`);
      eq(o.expires_at, null, `${label} pending_confirm expires_at=NULL`);
    }
    if (o.status === 'pending_payment') {
      check(!!o.expires_at && o.expires_at > nowIso, `${label} pending_payment expires_at 在未来`);
      const remainMin = (new Date(o.expires_at).getTime() - nowMs) / 60000;
      check(remainMin >= 30, `${label} 剩余支付时间 ≥30 分钟（实际 ${remainMin.toFixed(1)}）`);
      check(o.paid_at == null && o.handover_code == null, `${label} 未支付无 paid_at/交接码`);
    }
    if (o.status === 'disputed') {
      check(!!o.paid_at && !!o.handover_code, `${label} disputed 已支付`);
      eq(o.auto_confirm_at, null, `${label} disputed auto_confirm_at=NULL`);
      const d = get<any>('SELECT * FROM disputes WHERE order_id = ?', o.id);
      check(!!d && d.status === 'open', `${label} 存在 open 纠纷`);
    }
    if (o.status === 'cancelled' || o.status === 'refunded') {
      check(!!o.cancelled_at, `${label} cancelled_at 存在`);
      eq(o.expires_at, null, `${label} expires_at=NULL`);
      eq(o.auto_confirm_at, null, `${label} auto_confirm_at=NULL`);
      if (o.paid_at) check(!!o.handover_code, `${label} 已支付留交接码`);
    }
    // 事件时间线
    const events = all<any>('SELECT * FROM order_events WHERE order_id = ? ORDER BY id', o.id);
    check(o.status === 'pending_payment' ? events.length >= 1 : events.length >= 2, `${label} 订单事件数量符合状态`);
    check(events.every((e) => e.created_at <= nowIso), `${label} 事件时间不在未来`);
    const types = events.map((e) => e.type);
    check(types[0] === 'created', `${label} 首个事件 created`);
    for (let i = 1; i < events.length; i++) {
      check(events[i].created_at >= events[i - 1].created_at, `${label} 事件时间递增 (#${i})`);
    }
    // 金额与报价
    if (o.offer_id) {
      const offer = get<any>('SELECT * FROM offers WHERE id = ?', o.offer_id);
      eq(offer.amount, o.amount_points, `${label} 成交额=报价金额`);
      eq(offer.order_id, o.id, `${label} 报价 order_id 双向一致`);
      eq(offer.status, 'accepted', `${label} 关联报价 accepted`);
    } else {
      eq(o.amount_points, listing.price_points, `${label} 无报价订单金额=商品标价`);
    }
    // 订单号格式
    check(/^SJ\d{8}-[0-9A-F]{6}$/.test(o.order_no), `${label} 订单号格式`);
  }
  // 唯一进行中订单
  eq(num("SELECT COUNT(*) AS c FROM (SELECT listing_id FROM orders WHERE status IN ('pending_payment','pending_handover','pending_confirm','disputed') GROUP BY listing_id HAVING COUNT(*) > 1)"), 0, '同一商品无多个进行中订单');
  // 知夏 / 陈屿 演示路径
  const zxOrders = all<any>('SELECT * FROM orders WHERE buyer_id = ? OR seller_id = ?', zx, zx);
  check(zxOrders.some((o) => o.buyer_id === zx && o.status === 'completed'), '知夏有已完成订单（买家）');
  check(zxOrders.some((o) => o.buyer_id === zx && ['pending_handover', 'pending_confirm'].includes(o.status)), '知夏有 1 个待交接/待确认订单（买家）');
  const cyOrders = all<any>('SELECT * FROM orders WHERE buyer_id = ? OR seller_id = ?', cy, cy);
  check(cyOrders.some((o) => o.seller_id === cy && o.status === 'pending_handover'), '陈屿有待交接订单（卖家）');
  check(cyOrders.some((o) => o.seller_id === cy && o.status === 'completed'), '陈屿有已完成订单（卖家）');
  eq(num("SELECT COUNT(*) AS c FROM offers WHERE seller_id = ? AND status = 'pending'", cy), 3, '陈屿收到 3 条待回复报价（≥2）');
  eq(num("SELECT COUNT(*) AS c FROM offers WHERE seller_id = ? AND status = 'pending'", zx), 1, '知夏收到 1 条待回复报价');
  // 报价状态齐全
  for (const s of ['pending', 'accepted', 'rejected', 'withdrawn', 'expired']) {
    check(num('SELECT COUNT(*) AS c FROM offers WHERE status = ?', s) >= 1, `报价状态 ${s} 存在`);
  }
  check(num('SELECT COUNT(*) AS c FROM offers') >= 5, '报价 ≥5');
  eq(num('SELECT COUNT(*) AS c FROM offers WHERE order_id IS NOT NULL AND status <> \'accepted\''), 0, '只有 accepted 报价关联订单');
  // 评价
  eq(num('SELECT COUNT(*) AS c FROM reviews'), 5, '评价=5');
  const dualReviews = all<{ order_id: number; c: number }>(
    'SELECT order_id, COUNT(*) AS c FROM reviews GROUP BY order_id HAVING c = 2',
  );
  check(dualReviews.length >= 2, '至少 2 单双评');
  const completedIds = orders.filter((o) => o.status === 'completed').map((o) => o.id);
  check(all<any>('SELECT * FROM reviews').every((r: any) => completedIds.includes(r.order_id)), '评价只属于 completed 订单');
  check(num('SELECT COUNT(*) AS c FROM reviews WHERE rating = 4 AND length(content) >= 20') >= 1, '至少一条 4 星带建设性意见');
  check(num('SELECT COUNT(*) AS c FROM reviews WHERE rating IN (4,5)') === num('SELECT COUNT(*) AS c FROM reviews'), '评分均为 4–5 星');
  check(all<any>('SELECT * FROM reviews').every((r: any) => JSON.parse(r.tags).length > 0), '评价均带标签');
  const o1 = orders.find((o) => o.status === 'completed' && o.amount_points === 600)!;
  eq(num('SELECT COUNT(*) AS c FROM reviews WHERE order_id = ?', o1.id), 2, '知夏的已完成订单已双评');
  // 纠纷
  eq(num('SELECT COUNT(*) AS c FROM disputes'), 2, '纠纷=2（open + resolved_refund）');
  eq(num("SELECT COUNT(*) AS c FROM disputes WHERE status='open'"), 1, 'open 纠纷=1');
  eq(num("SELECT COUNT(*) AS c FROM disputes WHERE status='resolved_refund'"), 1, 'resolved_refund 纠纷=1');
  check(all<any>('SELECT * FROM disputes').every((d: any) => !!d.description && !!d.reason), '纠纷有原因与说明');
  check(all<any>('SELECT * FROM disputes WHERE status <> \'open\'').every((d: any) => !!d.resolution_note && !!d.resolved_by && !!d.resolved_at), '已处理纠纷字段完整');

  // ── 互动 ────────────────────────────────────────────────────────────────
  section('互动：收藏 / 关注 / 求购 / 会话 / 举报 / 通知 / 公告 / 审计 / 签到');
  check(num('SELECT COUNT(*) AS c FROM favorites') >= 18, '收藏 ≥18');
  check(num('SELECT COUNT(*) AS c FROM favorites WHERE user_id = ?', zx) >= 5, '知夏收藏 ≥5');
  check(num('SELECT COUNT(*) AS c FROM favorites WHERE listing_id IN (SELECT id FROM listings WHERE seller_id = ?)', cy) >= 1, '陈屿收到收藏');
  check(num('SELECT COUNT(*) AS c FROM follows') >= 5, '关注 ≥5');
  check(num("SELECT COUNT(*) AS c FROM wanted_posts WHERE status='open'") >= 4, '求购 open ≥4');
  check(num('SELECT COUNT(*) AS c FROM wanted_posts') >= 5, '求购 ≥5');
  check(num("SELECT COUNT(*) AS c FROM wanted_posts WHERE title LIKE '%考研英语%'") >= 1, '含「求购考研英语真题」');
  check(num('SELECT COUNT(*) AS c FROM wanted_posts WHERE title LIKE \'%考研%\'').toString() !== '0', '考研类求购存在');
  check(num('SELECT COUNT(*) AS c FROM conversations') >= 4, '会话 ≥4');
  const convPair = get<{ c: number }>(
    `SELECT COUNT(*) AS c FROM messages m JOIN conversations c ON c.id=m.conversation_id
     WHERE c.buyer_id=? AND c.seller_id=?`, zx, cy,
  )!;
  check(Number(convPair.c) >= 6, '知夏↔陈屿消息 ≥6');
  check(all<any>('SELECT * FROM messages').every((m: any) => m.content.length >= 1 && m.content.length <= 1000), '消息长度合规');
  // 会话时间递进
  for (const c of all<any>('SELECT * FROM conversations')) {
    const ms = all<any>('SELECT * FROM messages WHERE conversation_id = ? ORDER BY id', c.id);
    check(ms.length >= 1, `会话 #${c.id} 有消息`);
    for (let i = 1; i < ms.length; i++) check(ms[i].created_at >= ms[i - 1].created_at, `会话 #${c.id} 消息时间递增 (#${i})`);
    eq(ms[ms.length - 1].created_at, c.updated_at, `会话 #${c.id} updated_at=最后消息时间`);
  }
  const unreadMsg = (uid: number): number =>
    num('SELECT COUNT(*) AS c FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE (c.buyer_id=? OR c.seller_id=?) AND m.sender_id<>? AND m.read_at IS NULL', uid, uid, uid);
  check(unreadMsg(cy) >= 1, `陈屿有未读消息（${unreadMsg(cy)}）`);
  check(unreadMsg(zx) >= 1, `知夏有未读消息（${unreadMsg(zx)}）`);
  // 举报
  eq(num('SELECT COUNT(*) AS c FROM reports'), 5, '举报=5');
  check(num("SELECT COUNT(*) AS c FROM reports WHERE status='pending'") >= 2, 'pending 举报 ≥2');
  eq(num("SELECT COUNT(*) AS c FROM reports WHERE status='resolved'"), 1, 'resolved 举报=1');
  eq(num("SELECT COUNT(*) AS c FROM reports WHERE status='dismissed'"), 1, 'dismissed 举报=1');
  check(num("SELECT COUNT(*) AS c FROM reports WHERE target_type='user'") >= 1, '含 user 目标举报');
  check(num("SELECT COUNT(*) AS c FROM reports WHERE target_type='listing'") >= 3, '含 listing 目标举报');
  check(all<any>("SELECT * FROM reports WHERE status <> 'pending'").every((r: any) => !!r.resolution_note && !!r.handled_by && !!r.handled_at), '已处理举报字段完整');
  check(all<any>("SELECT * FROM reports WHERE status = 'pending'").every((r: any) => r.handled_by == null && r.handled_at == null), '待处理举报无处理人');
  // 通知
  check(num('SELECT COUNT(*) AS c FROM notifications') >= 30, '通知 ≥30');
  check(num('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NULL', zx) >= 2, '知夏未读通知 ≥2');
  check(num('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NULL', cy) >= 2, '陈屿未读通知 ≥2');
  check(num('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NOT NULL', zx) >= 2, '知夏已读通知 ≥2');
  check(num('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NOT NULL', cy) >= 2, '陈屿已读通知 ≥2');
  check(num('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NULL', admin.id) >= 2, '管理员未读通知 ≥2');
  check(all<any>('SELECT * FROM notifications WHERE read_at IS NOT NULL').every((n: any) => n.read_at >= n.created_at), '通知 read_at >= created_at');
  eq(num('SELECT COUNT(*) AS c FROM notifications WHERE read_at IS NULL AND created_at > ?', nowIso), 0, '通知时间不在未来');
  // 通知链接必须命中前端已有路由（src/App.tsx）：/user/:id、/item/:id、/me/*、/messages/:id、/admin/*
  const allowedLink = /^(?:\/|\/me\/listings|\/me\/offers|\/me\/orders\/\d+|\/messages\/\d+|\/admin\/(?:listings|disputes|reports)|\/user\/\d+|\/item\/\d+)$/;
  const badLinks = all<any>('SELECT id, link FROM notifications WHERE link IS NOT NULL').filter((n: any) => !allowedLink.test(String(n.link)));
  eq(badLinks.length, 0, `通知 link 全部命中前端路由（异常 ${badLinks.length} 条${badLinks.length ? ': ' + badLinks.slice(0, 3).map((n: any) => n.link).join(', ') : ''}）`);
  // 公告
  check(num('SELECT COUNT(*) AS c FROM announcements WHERE active = 1') >= 3, 'active 公告 ≥3');
  check(num('SELECT COUNT(*) AS c FROM announcements') >= 4, '公告 ≥4（含未启用）');
  check(all<any>('SELECT * FROM announcements').every((a: any) => a.title.length > 2 && a.content.length > 10), '公告内容非空');
  // 审计
  check(num('SELECT COUNT(*) AS c FROM audit_logs') >= 3, '审计日志 ≥3');
  check(num("SELECT COUNT(DISTINCT action) AS c FROM audit_logs") >= 4, '审计动作 ≥4 种');
  check(all<any>('SELECT * FROM audit_logs').every((a: any) => a.admin_id === admin.id && !!a.detail), '审计日志 admin 与 detail 有效');
  // 签到
  check(num('SELECT COUNT(*) AS c FROM checkins') >= 20, '签到记录 ≥20');
  const today = todayInShanghai(new Date(nowMs));
  const d1 = shiftDate(today, -1);
  const d2 = shiftDate(today, -2);
  const d3 = shiftDate(today, -3);
  const zxDates = all<{ date: string }>('SELECT date FROM checkins WHERE user_id = ?', zx).map((r) => r.date);
  check(!zxDates.includes(today), '知夏今天未签到（签到按钮可点）');
  check(zxDates.includes(d1) && zxDates.includes(d2) && zxDates.includes(d3), '知夏昨天/前天/大前天已签（连续 3 天）');
  const todaySigned = num('SELECT COUNT(*) AS c FROM checkins WHERE date = ?', today);
  check(todaySigned >= 1, '另有用户今天已签到');
  check(num("SELECT COUNT(*) AS c FROM checkins WHERE user_id = ? AND date = ?", cy, today) === 1, '陈屿今天已签到');
  check(num("SELECT COUNT(*) AS c FROM checkins WHERE points <> 10") === 0, '每次签到 10 积分');
  // 时间范围
  section('时间范围（最近 2 周）');
  const earliest = new Date(nowMs - 14 * 86_400_000).toISOString();
  const tablesWithCreated: [string, string][] = [
    ['users', 'created_at'], ['listings', 'created_at'], ['orders', 'created_at'], ['messages', 'created_at'],
    ['offers', 'created_at'], ['notifications', 'created_at'], ['reviews', 'created_at'], ['checkins', 'created_at'],
    ['announcements', 'created_at'], ['audit_logs', 'created_at'], ['wanted_posts', 'created_at'], ['reports', 'created_at'],
    ['follows', 'created_at'], ['favorites', 'created_at'], ['conversations', 'created_at'], ['disputes', 'created_at'],
    ['order_events', 'created_at'], ['point_transfers', 'created_at'], ['point_ledger', 'created_at'],
  ];
  for (const [t, col] of tablesWithCreated) {
    const min = get<any>(`SELECT MIN(${col}) AS m FROM ${t}`)?.m;
    check(!!min && min >= earliest, `${t}.${col} 不早于 14 天前（${min}）`);
  }
  // 未来时间只允许 pending_payment.expires_at 与 pending_confirm.auto_confirm_at
  const futureOrderCols = ['paid_at', 'handed_over_at', 'confirmed_at', 'cancelled_at', 'created_at', 'updated_at'];
  for (const col of futureOrderCols) {
    check(num(`SELECT COUNT(*) AS c FROM orders WHERE ${col} > ?`, nowIso) === 0, `orders.${col} 不在未来`);
  }
  eq(num('SELECT COUNT(*) AS c FROM orders WHERE expires_at IS NOT NULL AND expires_at > ?', nowIso), 1, '仅 1 个未来 expires_at（pending_payment）');
  eq(num('SELECT COUNT(*) AS c FROM orders WHERE auto_confirm_at IS NOT NULL AND auto_confirm_at > ?', nowIso), 1, '仅 1 个未来 auto_confirm_at（pending_confirm）');
  check(num('SELECT COUNT(*) AS c FROM users WHERE created_at > ?', nowIso) === 0, '用户注册时间不在未来');

  // ── 账本 ────────────────────────────────────────────────────────────────
  section('积分账本');
  const audit = auditLedger();
  check(audit.balanced === true, `auditLedger().balanced === true`);
  console.log('  audit:', JSON.stringify(audit));
  eq(audit.imbalanceTransfers.length, 0, '无不平衡 transfer');
  check(audit.totalUserAvailable >= 0 && audit.totalUserFrozen >= 0, '用户可用/冻结总额非负');
  eq(audit.totalUserAvailable + audit.totalUserFrozen + audit.mintBalance + audit.feeBalance, 0, 'sum(available+frozen)+mint+fee=0');
  eq(num('SELECT COUNT(*) AS c FROM point_accounts WHERE available < 0 OR frozen < 0'), 0, '无负余额账户');
  eq(num('SELECT COUNT(*) AS c FROM users WHERE role = \'student\' AND id NOT IN (SELECT user_id FROM point_accounts)'), 0, '每个学生都有积分账户');
  eq(audit.feeBalance, num("SELECT COALESCE(SUM(delta),0) AS c FROM point_ledger WHERE bucket='fee'"), 'fee 余额 = fee 流水合计');
  eq(audit.mintBalance, num("SELECT COALESCE(SUM(delta),0) AS c FROM point_ledger WHERE bucket='mint'"), 'mint 余额 = mint 流水合计');
  eq(audit.totalUserFrozen, num("SELECT COALESCE(SUM(delta),0) AS c FROM point_ledger WHERE bucket='frozen'"), 'frozen 总额 = frozen 流水合计');
  eq(audit.totalUserAvailable, num("SELECT COALESCE(SUM(delta),0) AS c FROM point_ledger WHERE bucket='available'"), 'available 总额 = available 流水合计');
  // 每笔 transfer 借贷平衡
  eq(num('SELECT COUNT(*) AS c FROM (SELECT transfer_id FROM point_ledger GROUP BY transfer_id HAVING SUM(delta) <> 0)'), 0, '每个 transfer 分录 sum=0');
  // balance_after 与账户余额一致
  let balanceAfterOk = true;
  for (const acc of all<any>('SELECT * FROM point_accounts')) {
    for (const bucket of ['available', 'frozen']) {
      const last = get<any>('SELECT balance_after, delta FROM point_ledger WHERE user_id = ? AND bucket = ? ORDER BY id DESC LIMIT 1', acc.user_id, bucket);
      const expect = last ? last.balance_after : 0;
      if (Number(acc[bucket]) !== Number(expect)) { balanceAfterOk = false; failures.push(`user ${acc.user_id} ${bucket} 账户=${acc[bucket]} 但最后流水 balance_after=${expect}`); }
    }
  }
  check(balanceAfterOk, 'point_accounts 余额 = 最后一条流水的 balance_after');
  // 冻结总额 = 进行中已支付订单金额之和
  const frozenExpected = all<any>("SELECT amount_points FROM orders WHERE status IN ('pending_handover','pending_confirm','disputed')").reduce((s, o) => s + Number(o.amount_points), 0);
  eq(audit.totalUserFrozen, frozenExpected, '冻结总额 = pending_handover+pending_confirm+disputed 金额之和');
  // 每个订单流水核对
  for (const o of orders) {
    const ts = all<any>('SELECT * FROM point_transfers WHERE order_id = ? ORDER BY created_at, id', o.id);
    const kinds = ts.map((t) => t.kind);
    const label = `订单 ${o.order_no} 流水`;
    if (o.status === 'completed') {
      eq(kinds.join(','), 'freeze,release', `${label} kinds`);
      const release = ts.find((t) => t.kind === 'release')!;
      const lines = all<any>("SELECT bucket, user_id, delta FROM point_ledger WHERE transfer_id = ? ORDER BY bucket, user_id", release.id);
      const buyerFrozen = lines.find((l) => l.bucket === 'frozen' && l.user_id === o.buyer_id);
      const sellerAvail = lines.find((l) => l.bucket === 'available' && l.user_id === o.seller_id);
      const feeLine = lines.find((l) => l.bucket === 'fee');
      eq(Number(buyerFrozen?.delta), -o.amount_points, `${label} release buyer frozen -amount`);
      eq(Number(sellerAvail?.delta), o.seller_receives, `${label} release seller available +sellerReceives`);
      eq(Number(feeLine?.delta ?? 0), o.fee_points, `${label} release system fee +fee（正数）`);
    } else if (o.status === 'refunded' || (o.status === 'cancelled' && o.paid_at)) {
      eq(kinds.join(','), 'freeze,refund', `${label} kinds`);
      const refund = ts.find((t) => t.kind === 'refund')!;
      const lines = all<any>('SELECT bucket, user_id, delta FROM point_ledger WHERE transfer_id = ?', refund.id);
      const f = lines.find((l) => l.bucket === 'frozen');
      const a = lines.find((l) => l.bucket === 'available');
      eq(Number(f?.delta), -o.amount_points, `${label} refund frozen -amount`);
      eq(Number(a?.delta), o.amount_points, `${label} refund available +amount`);
    } else if (o.status === 'cancelled' || o.status === 'pending_payment') {
      eq(kinds.length, 0, `${label} 未支付无流水`);
    } else {
      eq(kinds.join(','), 'freeze', `${label} kinds（冻结）`);
      const freeze = ts.find((t) => t.kind === 'freeze')!;
      const lines = all<any>('SELECT bucket, user_id, delta FROM point_ledger WHERE transfer_id = ?', freeze.id);
      const av = lines.find((l) => l.bucket === 'available');
      const fr = lines.find((l) => l.bucket === 'frozen');
      eq(Number(av?.delta), -o.amount_points, `${label} freeze available -amount`);
      eq(Number(fr?.delta), o.amount_points, `${label} freeze frozen +amount`);
    }
  }
  // 注册礼：每个学生恰好 2000（grant）
  eq(num("SELECT COUNT(*) AS c FROM point_transfers WHERE kind='grant'"), 22, '注册礼 grant 22 笔（每学生 1 笔）');
  eq(num("SELECT COUNT(*) AS c FROM point_ledger WHERE bucket='available' AND user_id IN (SELECT id FROM users WHERE role='student') AND delta = 2000 AND transfer_id IN (SELECT id FROM point_transfers WHERE kind='grant')"), 22, '每个学生获得 2000 注册积分');
  eq(num("SELECT COUNT(*) AS c FROM point_transfers WHERE kind='grant' AND memo='新用户注册礼'"), 22, '注册礼 memo 正确');
  eq(num("SELECT COUNT(*) AS c FROM point_ledger l JOIN point_transfers t ON t.id=l.transfer_id WHERE t.kind='grant' AND l.bucket='mint' AND l.delta=-2000"), 22, '注册礼 mint 分录 -2000');
  // 签到流水
  eq(num("SELECT COUNT(*) AS c FROM point_transfers WHERE kind='checkin'"), num('SELECT COUNT(*) AS c FROM checkins'), '每个签到对应一笔 checkin 流水');
  eq(num("SELECT COALESCE(SUM(l.delta),0) AS c FROM point_ledger l JOIN point_transfers t ON t.id=l.transfer_id WHERE t.kind='checkin' AND l.bucket='mint'"), -10 * num('SELECT COUNT(*) AS c FROM checkins'), '签到 mint 合计 = -10 × 签到数');
  // 用户余额精确值
  const bal = (uid: number): { available: number; frozen: number } => get<any>('SELECT available, frozen FROM point_accounts WHERE user_id = ?', uid) ?? { available: 0, frozen: 0 };
  console.log('  演示余额:', JSON.stringify({ zhixia: bal(zx), chenyu: bal(cy), admin: bal(admin.id) }));
  eq(bal(zx).available, 1080, '知夏可用 1080');
  eq(bal(zx).frozen, 360, '知夏冻结 360');
  eq(bal(cy).available, 2638, '陈屿可用 2638');
  eq(bal(cy).frozen, 0, '陈屿冻结 0');
  eq(admin.id, 1, 'admin id=1');
  // 系统账户
  eq(get<any>("SELECT balance FROM point_system_accounts WHERE bucket='fee'").balance, 13, '系统 fee 余额 = 13（12+1）');

  // ── 汇总 ────────────────────────────────────────────────────────────────
  console.log('\n' + '═'.repeat(64));
  if (failures.length === 0) {
    console.log(`✓ 全部通过：${passed} 项显式断言 + 逐项汇总检查，种子数据一致。`);
  } else {
    console.log(`✗ 失败 ${failures.length} 项：`);
    for (const f of failures) console.log('   -', f);
  }
  console.log('═'.repeat(64));
  closeDb();
  if (failures.length > 0) process.exitCode = 1;
}

main();
