/**
 * Admin console, moderation and operations routes (backend-admin).
 *
 * Mounted by server/app.ts under /api:
 *   POST /api/reports                    (any signed-in user)
 *   /api/admin/*                         (admin only; see docs/CONTRACT.md §5)
 *
 * Every admin mutation writes an audit log in the same transaction as the
 * mutation itself. Point changes always go through the double-entry ledger.
 */
import express, { type Request } from 'express';
import { all, get, nowIso, run, transaction } from '../db';
import { badRequest, conflict, notFound, pagination, queryInt, queryStr, requireInt } from '../http';
import { destroyAllSessions, getAuthUser, requireAdmin, requireAuth } from '../auth';
import {
  getCategoriesWithCounts,
  getListingRow,
  getOrderSummaryById,
  getPublicUser,
  serializeCategory,
  serializeDispute,
  serializeListing,
  serializeListingRows,
  serializeOrderSummaries,
} from '../presenters';
import { getPointBalances, getSystemBalances, postTransfer } from '../ledger';
import { logAudit, notify, notifyAdmins, shiftDate, todayInShanghai } from '../services/helpers';
import { resolveDisputeAsAdmin, runOrderMaintenance } from '../services/orders';
import { CAMPUSES, LISTING_STATUSES, ORDER_STATUSES, REPORT_STATUSES, type ReportStatus } from '../../shared/constants';
import type {
  AdminAuditResponse,
  AdminDispute,
  AdminDisputeListResponse,
  AdminListingListResponse,
  AdminOrderListResponse,
  AdminReport,
  AdminReportListResponse,
  AdminStats,
  AdminUser,
  AdminUserListResponse,
  Announcement,
  AuditLog,
  Category,
  Listing,
  PublicUser,
  Report,
} from '../../shared/types';

const router = express.Router();

// ---------------------------------------------------------------------------
// Local validation / serialization helpers
// ---------------------------------------------------------------------------

/** SQL fragment for literal LIKE matching. Produces: ESCAPE '\' */
const LIKE_ESCAPE = "ESCAPE '\\'";
const MAX_SQLITE_INT = 2147483647;

function bodyOf(req: Request): Record<string, any> {
  const raw = req.body;
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, any>) : {};
}

function idParam(req: Request, label: string): number {
  return requireInt(req.params.id, label, { min: 1, max: MAX_SQLITE_INT });
}

/** Trimmed, required text with optional length bounds (default min = 1). */
function requiredText(value: unknown, label: string, opts: { min?: number; max?: number } = {}): string {
  if (typeof value !== 'string') throw badRequest(`${label}必须为文本`);
  const text = value.trim();
  const min = opts.min ?? 1;
  if (text.length < min) {
    throw badRequest(min <= 1 ? `${label}不能为空` : `${label}至少需要 ${min} 个字符`);
  }
  if (opts.max !== undefined && text.length > opts.max) {
    throw badRequest(`${label}不能超过 ${opts.max} 个字符`);
  }
  return text;
}

/** Optional trimmed text. `fallback` is returned for undefined/null/empty values. */
function optionalText(value: unknown, label: string, opts: { max?: number; fallback?: string } = {}): string | undefined {
  if (value === undefined || value === null) return opts.fallback;
  if (typeof value !== 'string') throw badRequest(`${label}必须为文本`);
  const text = value.trim();
  if (opts.max !== undefined && text.length > opts.max) {
    throw badRequest(`${label}不能超过 ${opts.max} 个字符`);
  }
  if (!text && opts.fallback !== undefined) return opts.fallback;
  return text;
}

function boolValue(value: unknown, label: string): boolean {
  if (typeof value === 'boolean') return value;
  if (value === 1 || value === 0) return value === 1;
  if (value === 'true' || value === 'false') return value === 'true';
  if (value === '1' || value === '0') return value === '1';
  throw badRequest(`${label}必须为布尔值`);
}

function optionalBool(value: unknown, label: string, fallback: boolean): boolean {
  if (value === undefined || value === null) return fallback;
  return boolValue(value, label);
}

/** Validate a query-string enum. Empty / absent falls back to `fallback`. */
function enumQuery(value: unknown, allowed: readonly string[], label: string, fallback: string): string {
  const raw = queryStr(value);
  if (!raw) return fallback;
  if (!allowed.includes(raw)) throw badRequest(`${label}不合法`);
  return raw;
}

/** Escape %, _ and \\ so user search terms are matched literally. */
function likePattern(q: string): string {
  return `%${q.replace(/[\\%_]/g, (ch) => `\\${ch}`)}%`;
}

function countRows(sql: string, ...params: any[]): number {
  return Number(get<{ c: number }>(sql, ...params)?.c ?? 0);
}

function hasMorePages(total: number, page: number, pageSize: number): boolean {
  return page * pageSize < total;
}

function serializeReportRow(row: any): Report {
  return {
    id: Number(row.id),
    reporterId: Number(row.reporter_id),
    targetType: row.target_type === 'user' ? 'user' : 'listing',
    targetId: Number(row.target_id),
    reason: String(row.reason),
    description: String(row.description || ''),
    status: row.status as ReportStatus,
    resolutionNote: row.resolution_note ?? null,
    handledBy: row.handled_by == null ? null : Number(row.handled_by),
    createdAt: String(row.created_at),
    handledAt: row.handled_at ?? null,
  };
}

function serializeAnnouncement(row: any): Announcement {
  return {
    id: Number(row.id),
    title: String(row.title),
    content: String(row.content),
    tag: String(row.tag ?? '公告'),
    active: Boolean(row.active),
    createdAt: String(row.created_at),
  };
}

const ADMIN_USER_COLUMNS = `
  u.*,
  COALESCE(pa.available, 0) AS available,
  COALESCE(pa.frozen, 0) AS frozen,
  (SELECT COUNT(*) FROM listings l WHERE l.seller_id = u.id) AS listings_count,
  (SELECT COUNT(*) FROM orders o WHERE o.buyer_id = u.id OR o.seller_id = u.id) AS orders_count
`;
const ADMIN_USER_FROM = `
  FROM users u
  LEFT JOIN point_accounts pa ON pa.user_id = u.id
`;

function serializeAdminUser(row: any): AdminUser {
  return {
    id: Number(row.id),
    loginId: String(row.login_id),
    studentNo: row.student_no == null ? null : String(row.student_no),
    name: String(row.name),
    nickname: String(row.nickname),
    role: row.role === 'admin' ? 'admin' : 'student',
    school: String(row.school || ''),
    degree: String(row.degree || ''),
    grade: String(row.grade || ''),
    campus: String(row.campus || ''),
    status: row.status === 'disabled' ? 'disabled' : 'active',
    createdAt: String(row.created_at),
    available: Number(row.available ?? 0),
    frozen: Number(row.frozen ?? 0),
    listingsCount: Number(row.listings_count ?? 0),
    ordersCount: Number(row.orders_count ?? 0),
  };
}

function loadAdminUser(id: number): AdminUser | null {
  const row = get<any>(`SELECT ${ADMIN_USER_COLUMNS} ${ADMIN_USER_FROM} WHERE u.id = ?`, id);
  return row ? serializeAdminUser(row) : null;
}

function getAdminCategory(id: number): Category | null {
  const row = get<any>(
    `SELECT c.*,
       (SELECT COUNT(*) FROM listings l WHERE l.category_id = c.id AND l.status = 'active') AS listing_count
     FROM categories c WHERE c.id = ?`,
    id,
  );
  return row ? serializeCategory(row) : null;
}

function parseCategorySlug(value: unknown): string {
  const slug = requiredText(value, '分类标识', { min: 1, max: 40 });
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/.test(slug)) {
    throw badRequest('分类标识仅可包含字母、数字、连字符和下划线，且需以字母或数字开头');
  }
  return slug;
}

// ---------------------------------------------------------------------------
// Public report submission (any signed-in user — deliberately NOT under
// the /admin guard below).
// ---------------------------------------------------------------------------

router.post('/reports', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const b = bodyOf(req);

  if (b.targetType !== 'listing' && b.targetType !== 'user') {
    throw badRequest('举报对象类型必须为 listing 或 user');
  }
  const targetType: 'listing' | 'user' = b.targetType;
  const targetId = requireInt(b.targetId, '举报对象 ID', { min: 1, max: MAX_SQLITE_INT });
  const reason = requiredText(b.reason, '举报原因', { min: 1, max: 100 });
  let description = '';
  if (b.description !== undefined && b.description !== null) {
    if (typeof b.description !== 'string') throw badRequest('补充说明必须为文本');
    description = b.description.trim();
    if (description.length > 500) throw badRequest('补充说明不能超过 500 个字符');
  }

  let targetLabel: string;
  let targetName: string;
  if (targetType === 'listing') {
    const listing = get<any>('SELECT * FROM listings WHERE id = ?', targetId);
    if (!listing) throw notFound('举报的商品不存在');
    if (Number(listing.seller_id) === user.id) throw badRequest('不能举报自己的商品');
    targetLabel = '商品';
    targetName = String(listing.title);
  } else {
    const target = get<any>('SELECT * FROM users WHERE id = ?', targetId);
    if (!target) throw notFound('举报的用户不存在');
    if (Number(target.id) === user.id) throw badRequest('不能举报自己');
    targetLabel = '用户';
    targetName = String(target.nickname);
  }

  const report = transaction(() => {
    const duplicate = get<{ id: number }>(
      "SELECT id FROM reports WHERE reporter_id = ? AND target_type = ? AND target_id = ? AND status = 'pending'",
      user.id,
      targetType,
      targetId,
    );
    if (duplicate) throw conflict('你已举报过该对象，请等待管理员处理');

    const inserted = run(
      `INSERT INTO reports (reporter_id, target_type, target_id, reason, description, status, resolution_note, handled_by, created_at, handled_at)
       VALUES (?, ?, ?, ?, ?, 'pending', NULL, NULL, ?, NULL)`,
      user.id,
      targetType,
      targetId,
      reason,
      description,
      nowIso(),
    );
    notifyAdmins(
      'report',
      '收到新的举报待处理',
      `用户「${user.nickname}」举报了${targetLabel}「${targetName}」：${reason}`,
      '/admin/reports',
    );
    const row = get<any>('SELECT * FROM reports WHERE id = ?', inserted.lastInsertRowid);
    return serializeReportRow(row);
  });

  res.status(201).json({ report });
});

// ---------------------------------------------------------------------------
// Everything below /admin requires an active administrator session.
// ---------------------------------------------------------------------------

router.use('/admin', requireAdmin);

// ---------------------------------------------------------------------------
// Dashboard statistics
// ---------------------------------------------------------------------------

router.get('/admin/stats', (req, res) => {
  const admin = getAuthUser(req);
  // Make sure expired orders / due auto-confirmations are reflected first.
  runOrderMaintenance();

  const system = getSystemBalances();
  const circulating = get<{ total: number }>(
    'SELECT COALESCE(SUM(available + frozen), 0) AS total FROM point_accounts',
  );

  // "users" counts all student accounts (admins excluded), including disabled.
  const counts: AdminStats['counts'] = {
    users: countRows("SELECT COUNT(*) AS c FROM users WHERE role = 'student'"),
    activeListings: countRows("SELECT COUNT(*) AS c FROM listings WHERE status = 'active'"),
    pendingListings: countRows("SELECT COUNT(*) AS c FROM listings WHERE status = 'pending'"),
    totalOrders: countRows('SELECT COUNT(*) AS c FROM orders'),
    completedOrders: countRows("SELECT COUNT(*) AS c FROM orders WHERE status = 'completed'"),
    openDisputes: countRows("SELECT COUNT(*) AS c FROM disputes WHERE status = 'open'"),
    pendingReports: countRows("SELECT COUNT(*) AS c FROM reports WHERE status = 'pending'"),
    totalPointsIssued: -system.mint,
    totalPointsCirculating: Number(circulating?.total ?? 0),
    // Contract revision: system:fee is a positive revenue account (release posts +fee).
    totalFees: system.fee,
  };

  // Last 7 days including today, in Asia/Shanghai calendar days. Always 7 rows.
  const today = todayInShanghai();
  const trend: AdminStats['trend'] = [];
  for (let offset = -6; offset <= 0; offset += 1) {
    const day = shiftDate(today, offset);
    const start = new Date(`${day}T00:00:00+08:00`).toISOString();
    const end = new Date(`${shiftDate(day, 1)}T00:00:00+08:00`).toISOString();
    trend.push({
      date: day.slice(5),
      listings: countRows('SELECT COUNT(*) AS c FROM listings WHERE created_at >= ? AND created_at < ?', start, end),
      orders: countRows('SELECT COUNT(*) AS c FROM orders WHERE created_at >= ? AND created_at < ?', start, end),
      completed: countRows(
        "SELECT COUNT(*) AS c FROM orders WHERE status = 'completed' AND confirmed_at >= ? AND confirmed_at < ?",
        start,
        end,
      ),
    });
  }

  const categoryStats = getCategoriesWithCounts().map((c) => ({ name: c.name, count: Number(c.listingCount ?? 0) }));
  const campusRows = all<{ campus: string; c: number }>(
    "SELECT campus, COUNT(*) AS c FROM listings WHERE status = 'active' GROUP BY campus",
  );
  const campusMap = new Map(campusRows.map((r) => [String(r.campus), Number(r.c)]));
  const campusStats: { name: string; count: number }[] = CAMPUSES.map((name) => ({
    name,
    count: campusMap.get(name) ?? 0,
  }));

  const recentOrders = serializeOrderSummaries(
    all<any>('SELECT * FROM orders ORDER BY created_at DESC, id DESC LIMIT 6'),
    admin.id,
  );
  const pendingQueue = serializeListingRows(
    all<any>("SELECT * FROM listings WHERE status = 'pending' ORDER BY created_at DESC, id DESC LIMIT 5"),
    admin.id,
  );

  const response: AdminStats = { counts, trend, categoryStats, campusStats, recentOrders, pendingQueue };
  res.json(response);
});

// ---------------------------------------------------------------------------
// Listing moderation
// ---------------------------------------------------------------------------

router.get('/admin/listings', (req, res) => {
  const admin = getAuthUser(req);
  const { page, pageSize, offset } = pagination(req, 10, 50);
  const status = enumQuery(req.query.status, ['all', ...LISTING_STATUSES], '商品状态筛选', 'all');
  const q = queryStr(req.query.q);

  const where: string[] = [];
  const params: any[] = [];
  if (status !== 'all') {
    where.push('l.status = ?');
    params.push(status);
  }
  if (q) {
    const pattern = likePattern(q);
    where.push(`(l.title LIKE ? ${LIKE_ESCAPE} OR u.nickname LIKE ? ${LIKE_ESCAPE})`);
    params.push(pattern, pattern);
  }
  const whereSql = where.length ? `WHERE ${where.join(' AND ')}` : '';
  const fromSql = 'FROM listings l JOIN users u ON u.id = l.seller_id';

  const total = countRows(`SELECT COUNT(*) AS c ${fromSql} ${whereSql}`, ...params);
  const rows = all<any>(
    `SELECT l.* ${fromSql} ${whereSql} ORDER BY l.created_at DESC, l.id DESC LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );
  const response: AdminListingListResponse = {
    items: serializeListingRows(rows, admin.id),
    total,
    page,
    pageSize,
    hasMore: hasMorePages(total, page, pageSize),
  };
  res.json(response);
});

router.post('/admin/listings/:id/review', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '商品 ID');
  const b = bodyOf(req);
  const decision = b.decision;
  if (decision !== 'approve' && decision !== 'reject') {
    throw badRequest('审核决定必须为 approve 或 reject');
  }

  let reason = '';
  if (decision === 'reject') {
    reason = requiredText(b.reason, '驳回原因', { min: 2, max: 200 });
  }

  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (row.status !== 'pending') throw conflict('仅待审核的商品可以进行审核');

  const listing = transaction(() => {
    const now = nowIso();
    const updated =
      decision === 'approve'
        ? run(
            "UPDATE listings SET status = 'active', published_at = ?, reject_reason = NULL, updated_at = ? WHERE id = ? AND status = 'pending'",
            now,
            now,
            id,
          )
        : run(
            "UPDATE listings SET status = 'rejected', reject_reason = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
            reason,
            now,
            id,
          );
    if (updated.changes === 0) throw conflict('商品状态已发生变化，请刷新后重试');

    const sellerId = Number(row.seller_id);
    if (decision === 'approve') {
      notify(
        sellerId,
        'listing',
        '商品审核通过',
        `你发布的「${row.title}」已通过审核并上架，快去看看吧。`,
        '/me/listings',
      );
      logAudit(admin.id, 'listing.approve', 'listing', id, `通过商品审核「${row.title}」`);
    } else {
      notify(
        sellerId,
        'listing',
        '商品审核未通过',
        `你发布的「${row.title}」未通过审核。原因：${reason}。请修改后重新提交审核。`,
        '/me/listings',
      );
      logAudit(admin.id, 'listing.reject', 'listing', id, `驳回商品审核「${row.title}」：${reason}`);
    }

    const fresh = getListingRow(id);
    if (!fresh) throw notFound('商品不存在');
    return serializeListing(fresh, admin.id);
  });

  res.json({ listing });
});

// ---------------------------------------------------------------------------
// User management
// ---------------------------------------------------------------------------

router.get('/admin/users', (req, res) => {
  const { page, pageSize, offset } = pagination(req, 10, 50);
  const q = queryStr(req.query.q);

  const statusRaw = queryStr(req.query.status);
  let statusFilter: string | null = null;
  if (statusRaw && statusRaw !== 'all') {
    if (statusRaw !== 'active' && statusRaw !== 'disabled') throw badRequest('用户状态筛选不合法');
    statusFilter = statusRaw;
  }
  const roleRaw = queryStr(req.query.role);
  let roleFilter: string | null = null;
  if (roleRaw && roleRaw !== 'all') {
    if (roleRaw !== 'student' && roleRaw !== 'admin') throw badRequest('用户角色筛选不合法');
    roleFilter = roleRaw;
  }

  const where: string[] = [];
  const params: any[] = [];
  if (q) {
    const pattern = likePattern(q);
    where.push(
      `(u.login_id LIKE ? ${LIKE_ESCAPE} OR u.student_no LIKE ? ${LIKE_ESCAPE} OR u.name LIKE ? ${LIKE_ESCAPE} OR u.nickname LIKE ? ${LIKE_ESCAPE} OR u.school LIKE ? ${LIKE_ESCAPE})`,
    );
    params.push(pattern, pattern, pattern, pattern, pattern);
  }
  if (statusFilter) {
    where.push('u.status = ?');
    params.push(statusFilter);
  }
  if (roleFilter) {
    where.push('u.role = ?');
    params.push(roleFilter);
  }
  const whereSql = where.length ? `WHERE ${where.join(' AND ')}` : '';

  const total = countRows(`SELECT COUNT(*) AS c FROM users u ${whereSql}`, ...params);
  const rows = all<any>(
    `SELECT ${ADMIN_USER_COLUMNS} ${ADMIN_USER_FROM} ${whereSql} ORDER BY u.created_at DESC, u.id DESC LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );
  const response: AdminUserListResponse = {
    items: rows.map(serializeAdminUser),
    total,
    page,
    pageSize,
    hasMore: hasMorePages(total, page, pageSize),
  };
  res.json(response);
});

router.post('/admin/users/:id/status', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '用户 ID');
  if (id === admin.id) throw badRequest('不能修改自己的账号状态');

  const b = bodyOf(req);
  const nextStatus = b.status;
  if (nextStatus !== 'active' && nextStatus !== 'disabled') {
    throw badRequest('用户状态必须为 active 或 disabled');
  }
  const reason = optionalText(b.reason, '操作原因', { max: 200, fallback: '' }) ?? '';

  const target = get<any>('SELECT * FROM users WHERE id = ?', id);
  if (!target) throw notFound('用户不存在');

  const user = transaction(() => {
    const now = nowIso();
    if (nextStatus === 'disabled') {
      run("UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?", now, id);
      destroyAllSessions(id);
      // Active and pending listings are taken down; reserved/sold listings are left untouched.
      const offShelf = run(
        "UPDATE listings SET status = 'off_shelf', updated_at = ? WHERE seller_id = ? AND status IN ('active', 'pending')",
        now,
        id,
      );
      notify(
        id,
        'system',
        '账号已被禁用',
        `你的账号已被管理员禁用${reason ? `，原因：${reason}` : ''}。如有疑问请联系管理员。`,
        null,
      );
      logAudit(
        admin.id,
        'user.disable',
        'user',
        id,
        `禁用用户「${target.nickname}」（${target.login_id}）${reason ? `，原因：${reason}` : ''}，下架商品 ${offShelf.changes} 件`,
      );
    } else {
      run("UPDATE users SET status = 'active', updated_at = ? WHERE id = ?", now, id);
      notify(
        id,
        'system',
        '账号已恢复',
        `你的账号已恢复正常使用${reason ? `。说明：${reason}` : ''}。`,
        null,
      );
      logAudit(
        admin.id,
        'user.enable',
        'user',
        id,
        `恢复用户「${target.nickname}」（${target.login_id}）的账号${reason ? `，说明：${reason}` : ''}`,
      );
    }
    const fresh = loadAdminUser(id);
    if (!fresh) throw notFound('用户不存在');
    return fresh;
  });

  res.json({ user });
});

router.post('/admin/users/:id/points', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '用户 ID');
  const b = bodyOf(req);

  const amount = requireInt(b.amount, '调整积分');
  if (!Number.isSafeInteger(amount)) throw badRequest('调整积分超出允许范围');
  if (amount === 0) throw badRequest('调整积分不能为 0');
  const reason = requiredText(b.reason, '调整原因', { min: 2, max: 100 });

  const target = get<any>('SELECT * FROM users WHERE id = ?', id);
  if (!target) throw notFound('用户不存在');
  if (target.role === 'admin') throw badRequest('不能给管理员调整积分');

  const balances = transaction(() => {
    // Re-check inside the transaction so the ledger write and the audit/notification are atomic.
    const fresh = get<any>('SELECT * FROM users WHERE id = ?', id);
    if (!fresh) throw notFound('用户不存在');
    if (fresh.role === 'admin') throw badRequest('不能给管理员调整积分');

    postTransfer({
      kind: 'admin_adjust',
      memo: `管理员调整：${reason}`,
      entries: [
        { userId: id, bucket: 'available', delta: amount },
        { bucket: 'mint', delta: -amount },
      ],
    });
    const after = getPointBalances(id);
    notify(
      id,
      'points',
      '积分调整通知',
      `管理员${amount > 0 ? '发放' : '扣除'}了 ${Math.abs(amount)} 积分，原因：${reason}。当前可用积分 ${after.available}。`,
      '/me/points',
    );
    logAudit(
      admin.id,
      'points.adjust',
      'user',
      id,
      `调整用户「${fresh.nickname}」积分 ${amount > 0 ? '+' : ''}${amount}：${reason}`,
    );
    return after;
  });

  res.json({ available: balances.available, frozen: balances.frozen });
});

// ---------------------------------------------------------------------------
// Orders & dispute arbitration
// ---------------------------------------------------------------------------

router.get('/admin/orders', (req, res) => {
  const admin = getAuthUser(req);
  const { page, pageSize, offset } = pagination(req, 10, 50);
  const status = enumQuery(req.query.status, ['all', ...ORDER_STATUSES], '订单状态筛选', 'all');
  const q = queryStr(req.query.q);

  runOrderMaintenance();

  const where: string[] = [];
  const params: any[] = [];
  if (status !== 'all') {
    where.push('o.status = ?');
    params.push(status);
  }
  if (q) {
    const pattern = likePattern(q);
    where.push(
      `(o.order_no LIKE ? ${LIKE_ESCAPE} OR b.nickname LIKE ? ${LIKE_ESCAPE} OR s.nickname LIKE ? ${LIKE_ESCAPE} OR l.title LIKE ? ${LIKE_ESCAPE})`,
    );
    params.push(pattern, pattern, pattern, pattern);
  }
  const whereSql = where.length ? `WHERE ${where.join(' AND ')}` : '';
  const fromSql = `FROM orders o
    JOIN listings l ON l.id = o.listing_id
    JOIN users b ON b.id = o.buyer_id
    JOIN users s ON s.id = o.seller_id`;

  const total = countRows(`SELECT COUNT(*) AS c ${fromSql} ${whereSql}`, ...params);
  const rows = all<any>(
    `SELECT o.* ${fromSql} ${whereSql} ORDER BY o.created_at DESC, o.id DESC LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );
  const response: AdminOrderListResponse = {
    items: serializeOrderSummaries(rows, admin.id),
    total,
    page,
    pageSize,
    hasMore: hasMorePages(total, page, pageSize),
  };
  res.json(response);
});

router.get('/admin/disputes', (req, res) => {
  const admin = getAuthUser(req);
  const status = enumQuery(req.query.status, ['all', 'open', 'resolved'], '纠纷状态筛选', 'all');

  runOrderMaintenance();

  const counts = {
    open: countRows("SELECT COUNT(*) AS c FROM disputes WHERE status = 'open'"),
    resolved: countRows("SELECT COUNT(*) AS c FROM disputes WHERE status IN ('resolved_refund', 'resolved_release')"),
  };

  let whereSql = '';
  if (status === 'open') whereSql = "WHERE d.status = 'open'";
  else if (status === 'resolved') whereSql = "WHERE d.status IN ('resolved_refund', 'resolved_release')";

  const rows = all<any>(
    `SELECT d.*, u.nickname AS applicant_name
     FROM disputes d LEFT JOIN users u ON u.id = d.applicant_id
     ${whereSql}
     ORDER BY CASE WHEN d.status = 'open' THEN 0 ELSE 1 END ASC, d.created_at DESC, d.id DESC`,
  );

  const items: AdminDispute[] = [];
  for (const row of rows) {
    const base = serializeDispute(row);
    const order = getOrderSummaryById(Number(row.order_id), admin.id);
    const applicant = getPublicUser(Number(row.applicant_id));
    if (!order || !applicant) continue;
    items.push({ ...base, order, applicant });
  }

  const response: AdminDisputeListResponse = { items, total: items.length, counts };
  res.json(response);
});

router.post('/admin/disputes/:id/resolve', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '纠纷 ID');
  const b = bodyOf(req);
  if (b.resolution !== 'refund' && b.resolution !== 'release') {
    throw badRequest('仲裁结果必须为 refund 或 release');
  }
  const resolution: 'refund' | 'release' = b.resolution;
  const note = requiredText(b.note, '处理说明', { min: 1, max: 500 });

  const dispute = get<any>(
    `SELECT d.*, o.order_no AS order_no, o.status AS order_status
     FROM disputes d LEFT JOIN orders o ON o.id = d.order_id WHERE d.id = ?`,
    id,
  );
  if (!dispute) throw notFound('纠纷记录不存在');
  if (dispute.status !== 'open') throw conflict('该纠纷已处理，请勿重复操作');
  if (dispute.order_status !== 'disputed') throw conflict('订单当前状态不是纠纷处理中，无法裁决');

  // The trade service owns the money movement, order/listing transitions and
  // participant notifications. We wrap its transaction with the audit record so
  // the admin trail can never disagree with the actual resolution.
  const result = transaction(() => {
    const resolved = resolveDisputeAsAdmin({
      disputeId: id,
      resolution,
      note,
      adminId: admin.id,
    });
    const action = resolution === 'refund' ? 'dispute.refund' : 'dispute.release';
    const outcome = resolution === 'refund' ? '退款给买家' : '放款给卖家';
    logAudit(admin.id, action, 'dispute', id, `处理纠纷 #${id}（订单 ${dispute.order_no}）：${outcome}；说明：${note}`);
    return resolved;
  });

  res.json({ ok: true, ...result });
});

// ---------------------------------------------------------------------------
// Reports (admin side)
// ---------------------------------------------------------------------------

router.get('/admin/reports', (req, res) => {
  const admin = getAuthUser(req);
  const { page, pageSize, offset } = pagination(req, 10, 50);
  const status = enumQuery(req.query.status, ['all', ...REPORT_STATUSES], '举报状态筛选', 'pending');

  const params: any[] = [];
  let whereSql = '';
  if (status !== 'all') {
    whereSql = 'WHERE status = ?';
    params.push(status);
  }

  const total = countRows(`SELECT COUNT(*) AS c FROM reports ${whereSql}`, ...params);
  const rows = all<any>(
    `SELECT * FROM reports ${whereSql} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );

  const items: AdminReport[] = [];
  for (const row of rows) {
    const reporter = getPublicUser(Number(row.reporter_id));
    if (!reporter) continue;
    const base = serializeReportRow(row);
    let targetListing: Listing | null = null;
    let targetUser: PublicUser | null = null;
    if (base.targetType === 'listing') {
      const listingRow = getListingRow(base.targetId);
      targetListing = listingRow ? serializeListing(listingRow, admin.id) : null;
    } else {
      targetUser = getPublicUser(base.targetId);
    }
    items.push({ ...base, reporter, targetListing, targetUser });
  }

  const response: AdminReportListResponse = {
    items,
    total,
    page,
    pageSize,
    hasMore: hasMorePages(total, page, pageSize),
  };
  res.json(response);
});

router.post('/admin/reports/:id/resolve', (req, res) => {
  const admin = getAuthUser(req);
  const reportId = idParam(req, '举报 ID');
  const b = bodyOf(req);
  const action = b.action;
  if (action !== 'resolve' && action !== 'dismiss') {
    throw badRequest('处理动作必须为 resolve 或 dismiss');
  }

  let note = '';
  if (b.note !== undefined && b.note !== null) {
    if (typeof b.note !== 'string') throw badRequest('处理说明必须为文本');
    note = b.note.trim();
    if (note.length > 500) throw badRequest('处理说明不能超过 500 个字符');
  }
  // takedown is only meaningful for resolve; for dismiss it is ignored.
  const takedownRequested = action === 'resolve' ? optionalBool(b.takedown, '是否下架', false) : false;

  const report = get<any>('SELECT * FROM reports WHERE id = ?', reportId);
  if (!report) throw notFound('举报不存在');
  if (report.status !== 'pending') throw conflict('该举报已处理，不能重复操作');

  const targetType: 'listing' | 'user' = report.target_type === 'user' ? 'user' : 'listing';
  const targetId = Number(report.target_id);
  let targetLabel = targetType === 'listing' ? `商品 #${targetId}` : `用户 #${targetId}`;
  if (targetType === 'listing') {
    const listing = get<any>('SELECT title FROM listings WHERE id = ?', targetId);
    if (listing) targetLabel = `商品「${listing.title}」`;
  } else {
    const targetUserRow = get<any>('SELECT nickname FROM users WHERE id = ?', targetId);
    if (targetUserRow) targetLabel = `用户「${targetUserRow.nickname}」`;
  }

  const resolutionNote = note || (action === 'dismiss' ? '经核实举报不成立，已驳回' : '经核实已处理');

  transaction(() => {
    const now = nowIso();
    const updated = run(
      `UPDATE reports SET status = ?, resolution_note = ?, handled_by = ?, handled_at = ?
       WHERE id = ? AND status = 'pending'`,
      action === 'resolve' ? 'resolved' : 'dismissed',
      resolutionNote,
      admin.id,
      now,
      reportId,
    );
    if (updated.changes === 0) throw conflict('该举报已处理，不能重复操作');

    // Takedown only applies to listings that are currently on sale / awaiting review.
    // User targets are never auto-disabled by a report.
    let tookDown = false;
    if (action === 'resolve' && takedownRequested && targetType === 'listing') {
      const listing = get<any>('SELECT * FROM listings WHERE id = ?', targetId);
      if (listing && (listing.status === 'active' || listing.status === 'pending')) {
        const changed = run(
          "UPDATE listings SET status = 'off_shelf', updated_at = ? WHERE id = ? AND status IN ('active', 'pending')",
          now,
          targetId,
        );
        if (changed.changes > 0) {
          tookDown = true;
          notify(
            Number(listing.seller_id),
            'listing',
            '商品已被下架',
            `你发布的「${listing.title}」因被举报并核实违规，已被管理员下架。处理说明：${resolutionNote}`,
            '/me/listings',
          );
        }
      }
    }

    if (action === 'dismiss') {
      notify(
        Number(report.reporter_id),
        'report',
        '举报处理结果：已驳回',
        `你提交的关于${targetLabel}的举报经核实不成立，已驳回。处理说明：${resolutionNote}`,
        null,
      );
    } else {
      notify(
        Number(report.reporter_id),
        'report',
        '举报处理结果：已处理',
        `你提交的关于${targetLabel}的举报已处理${tookDown ? '，相关商品已下架' : ''}。处理说明：${resolutionNote}`,
        null,
      );
    }

    const auditAction = action === 'dismiss' ? 'report.dismiss' : tookDown ? 'report.takedown' : 'report.resolve';
    const detail =
      action === 'dismiss'
        ? `驳回举报 #${reportId}（${targetLabel}）：${resolutionNote}`
        : `处理举报 #${reportId}（${targetLabel}）${tookDown ? '，已下架相关商品' : ''}：${resolutionNote}`;
    logAudit(admin.id, auditAction, 'report', reportId, detail);
  });

  res.json({ ok: true });
});

// ---------------------------------------------------------------------------
// Audit logs
// ---------------------------------------------------------------------------

router.get('/admin/audit-logs', (req, res) => {
  const limit = queryInt(req.query.limit, 100, { min: 1, max: 500 });
  const rows = all<any>(
    `SELECT a.*, u.nickname AS admin_name
     FROM audit_logs a LEFT JOIN users u ON u.id = a.admin_id
     ORDER BY a.id DESC LIMIT ?`,
    limit,
  );
  const items: AuditLog[] = rows.map((row) => ({
    id: Number(row.id),
    adminId: Number(row.admin_id),
    adminName: String(row.admin_name || '管理员'),
    action: String(row.action),
    targetType: String(row.target_type),
    targetId: row.target_id == null ? null : Number(row.target_id),
    detail: String(row.detail || ''),
    createdAt: String(row.created_at),
  }));
  const response: AdminAuditResponse = { items };
  res.json(response);
});

// ---------------------------------------------------------------------------
// Operations configuration: categories
// ---------------------------------------------------------------------------

router.get('/admin/categories', (_req, res) => {
  const items: Category[] = getCategoriesWithCounts();
  res.json({ items });
});

router.post('/admin/categories', (req, res) => {
  const admin = getAuthUser(req);
  const b = bodyOf(req);
  const name = requiredText(b.name, '分类名称', { min: 1, max: 30 });
  const slug = parseCategorySlug(b.slug);
  const icon = optionalText(b.icon, '分类图标', { max: 40, fallback: 'Package' }) ?? 'Package';
  const description = optionalText(b.description, '分类描述', { max: 300, fallback: '' }) ?? '';
  let sortOrder: number | undefined;
  if (b.sortOrder !== undefined && b.sortOrder !== null && b.sortOrder !== '') {
    sortOrder = requireInt(b.sortOrder, '排序值', { min: 0, max: 9999 });
  }

  const category = transaction(() => {
    if (get('SELECT 1 AS ok FROM categories WHERE slug = ?', slug)) {
      throw conflict('分类标识已存在，请更换');
    }
    const nextSort =
      sortOrder ??
      Number(get<{ m: number }>('SELECT COALESCE(MAX(sort_order), 0) AS m FROM categories')?.m ?? 0) + 1;
    const inserted = run(
      'INSERT INTO categories (slug, name, icon, description, sort_order) VALUES (?, ?, ?, ?, ?)',
      slug,
      name,
      icon,
      description,
      nextSort,
    );
    logAudit(admin.id, 'category.create', 'category', inserted.lastInsertRowid, `新增分类「${name}」（${slug}）`);
    const fresh = getAdminCategory(inserted.lastInsertRowid);
    if (!fresh) throw notFound('分类不存在');
    return fresh;
  });

  res.status(201).json({ category });
});

router.patch('/admin/categories/:id', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '分类 ID');
  const b = bodyOf(req);
  const before = get<any>('SELECT * FROM categories WHERE id = ?', id);
  if (!before) throw notFound('分类不存在');

  const sets: string[] = [];
  const params: any[] = [];
  const changes: string[] = [];
  let nextSlug: string | null = null;
  let touched = false;

  if (b.name !== undefined) {
    touched = true;
    const name = requiredText(b.name, '分类名称', { min: 1, max: 30 });
    if (name !== before.name) {
      sets.push('name = ?');
      params.push(name);
      changes.push(`名称改为「${name}」`);
    }
  }
  if (b.slug !== undefined) {
    touched = true;
    const slug = parseCategorySlug(b.slug);
    if (slug !== before.slug) {
      nextSlug = slug;
      sets.push('slug = ?');
      params.push(slug);
      changes.push(`标识改为「${slug}」`);
    }
  }
  if (b.icon !== undefined && b.icon !== null) {
    touched = true;
    const icon = requiredText(b.icon, '分类图标', { min: 1, max: 40 });
    if (icon !== before.icon) {
      sets.push('icon = ?');
      params.push(icon);
      changes.push(`图标改为「${icon}」`);
    }
  }
  if (b.description !== undefined) {
    touched = true;
    const description = optionalText(b.description, '分类描述', { max: 300, fallback: '' }) ?? '';
    if (description !== before.description) {
      sets.push('description = ?');
      params.push(description);
      changes.push('更新描述');
    }
  }
  if (b.sortOrder !== undefined && b.sortOrder !== null && b.sortOrder !== '') {
    touched = true;
    const sortOrder = requireInt(b.sortOrder, '排序值', { min: 0, max: 9999 });
    if (sortOrder !== before.sort_order) {
      sets.push('sort_order = ?');
      params.push(sortOrder);
      changes.push(`排序改为 ${sortOrder}`);
    }
  }
  if (!touched) throw badRequest('请提供需要修改的分类内容');

  const category = transaction(() => {
    if (nextSlug !== null) {
      const duplicate = get('SELECT 1 AS ok FROM categories WHERE slug = ? AND id <> ?', nextSlug, id);
      if (duplicate) throw conflict('分类标识已存在，请更换');
    }
    if (sets.length) {
      run(`UPDATE categories SET ${sets.join(', ')} WHERE id = ?`, ...params, id);
    }
    logAudit(
      admin.id,
      'category.update',
      'category',
      id,
      `修改分类「${before.name}」${changes.length ? `：${changes.join('，')}` : '（无字段变更）'}`,
    );
    const fresh = getAdminCategory(id);
    if (!fresh) throw notFound('分类不存在');
    return fresh;
  });

  res.json({ category });
});

router.delete('/admin/categories/:id', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '分类 ID');

  transaction(() => {
    const category = get<any>('SELECT * FROM categories WHERE id = ?', id);
    if (!category) throw notFound('分类不存在');

    const listingCount = countRows('SELECT COUNT(*) AS c FROM listings WHERE category_id = ?', id);
    if (listingCount > 0) throw conflict(`该分类下仍有 ${listingCount} 件商品，请先迁移或删除后再试`);
    const wantedCount = countRows('SELECT COUNT(*) AS c FROM wanted_posts WHERE category_id = ?', id);
    if (wantedCount > 0) throw conflict(`该分类下仍有 ${wantedCount} 条求购帖，无法删除`);

    run('DELETE FROM categories WHERE id = ?', id);
    logAudit(admin.id, 'category.delete', 'category', id, `删除分类「${category.name}」（${category.slug}）`);
  });

  res.json({ ok: true });
});

// ---------------------------------------------------------------------------
// Operations configuration: announcements
// ---------------------------------------------------------------------------

router.get('/admin/announcements', (_req, res) => {
  const rows = all<any>('SELECT * FROM announcements ORDER BY created_at DESC, id DESC');
  res.json({ items: rows.map(serializeAnnouncement) });
});

router.post('/admin/announcements', (req, res) => {
  const admin = getAuthUser(req);
  const b = bodyOf(req);
  const title = requiredText(b.title, '公告标题', { min: 1, max: 80 });
  const content = requiredText(b.content, '公告内容', { min: 1, max: 2000 });
  const tag = optionalText(b.tag, '公告标签', { max: 20, fallback: '公告' }) ?? '公告';
  const active = optionalBool(b.active, '启用状态', true);

  const announcement = transaction(() => {
    const now = nowIso();
    const inserted = run(
      'INSERT INTO announcements (title, content, tag, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
      title,
      content,
      tag,
      active ? 1 : 0,
      now,
      now,
    );
    logAudit(
      admin.id,
      'announcement.create',
      'announcement',
      inserted.lastInsertRowid,
      `发布公告「${title}」${active ? '' : '（暂未启用）'}`,
    );
    const row = get<any>('SELECT * FROM announcements WHERE id = ?', inserted.lastInsertRowid);
    return serializeAnnouncement(row);
  });

  res.status(201).json({ announcement });
});

router.patch('/admin/announcements/:id', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '公告 ID');
  const b = bodyOf(req);
  const before = get<any>('SELECT * FROM announcements WHERE id = ?', id);
  if (!before) throw notFound('公告不存在');

  const sets: string[] = [];
  const params: any[] = [];
  const changes: string[] = [];
  let touched = false;
  let nextTitle = String(before.title);
  let nextActive = Boolean(before.active);

  if (b.title !== undefined) {
    touched = true;
    nextTitle = requiredText(b.title, '公告标题', { min: 1, max: 80 });
    if (nextTitle !== before.title) {
      sets.push('title = ?');
      params.push(nextTitle);
      changes.push(`标题改为「${nextTitle}」`);
    }
  }
  if (b.content !== undefined) {
    touched = true;
    const content = requiredText(b.content, '公告内容', { min: 1, max: 2000 });
    if (content !== before.content) {
      sets.push('content = ?');
      params.push(content);
      changes.push('更新内容');
    }
  }
  if (b.tag !== undefined) {
    touched = true;
    const tag = optionalText(b.tag, '公告标签', { max: 20, fallback: '公告' }) ?? '公告';
    if (tag !== before.tag) {
      sets.push('tag = ?');
      params.push(tag);
      changes.push(`标签改为「${tag}」`);
    }
  }
  if (b.active !== undefined && b.active !== null) {
    touched = true;
    nextActive = boolValue(b.active, '启用状态');
    if (nextActive !== Boolean(before.active)) {
      sets.push('active = ?');
      params.push(nextActive ? 1 : 0);
      changes.push(nextActive ? '启用公告' : '停用公告');
    }
  }
  if (!touched) throw badRequest('请提供需要修改的公告内容');

  const announcement = transaction(() => {
    sets.push('updated_at = ?');
    params.push(nowIso());
    run(`UPDATE announcements SET ${sets.join(', ')} WHERE id = ?`, ...params, id);
    logAudit(
      admin.id,
      'announcement.update',
      'announcement',
      id,
      `修改公告「${nextTitle}」${changes.length ? `：${changes.join('，')}` : '（无字段变更）'}，当前${nextActive ? '已启用' : '已停用'}`,
    );
    const fresh = get<any>('SELECT * FROM announcements WHERE id = ?', id);
    if (!fresh) throw notFound('公告不存在');
    return serializeAnnouncement(fresh);
  });

  res.json({ announcement });
});

router.delete('/admin/announcements/:id', (req, res) => {
  const admin = getAuthUser(req);
  const id = idParam(req, '公告 ID');

  transaction(() => {
    const announcement = get<any>('SELECT * FROM announcements WHERE id = ?', id);
    if (!announcement) throw notFound('公告不存在');
    run('DELETE FROM announcements WHERE id = ?', id);
    logAudit(admin.id, 'announcement.delete', 'announcement', id, `删除公告「${announcement.title}」`);
  });

  res.json({ ok: true });
});

export default router;
