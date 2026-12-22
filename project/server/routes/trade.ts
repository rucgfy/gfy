/**
 * 交易、积分、消息路由（backend-trade，挂载于 /api）。
 *
 * 覆盖 docs/CONTRACT.md §4：
 *  订单：POST /orders、GET /orders、GET /orders/:id、/pay、/cancel、/handover、
 *        /confirm、/dispute、/reviews
 *  报价：POST /listings/:id/offers、GET /me/offers、/offers/:id/{accept,reject,withdraw}
 *  积分：GET /points、POST /points/checkin
 *  消息：GET/POST /conversations、GET /conversations/:id、POST /conversations/:id/messages
 *  通知：GET /notifications、POST /notifications/:id/read、POST /notifications/read-all
 *  徽标：GET /me/badges
 *
 * 订单状态机与账本流转全部在 server/services/orders.ts；报价状态在
 * server/services/trade-offers.ts。本文件只做参数校验、鉴权与响应组装。
 */
import { Router, type Request } from 'express';
import { z } from 'zod';
import { all, get, nowIso, run, transaction } from '../db';
import { badRequest, conflict, notFound, requireInt } from '../http';
import { getAuthUser, requireAuth } from '../auth';
import { getUnreadCounts, notify, shiftDate, todayInShanghai } from '../services/helpers';
import { getPointBalances, getUserLedger, postTransfer } from '../ledger';
import { ORDER_STATUSES, POINT_RULES } from '../../shared/constants';
import type { OrderStatus } from '../../shared/constants';
import type {
  BadgesResponse,
  CheckinResponse,
  ConversationDetail,
  ConversationSummary,
  Message,
  Notification,
  NotificationListResponse,
  OrderDetailResponse,
  OrderListResponse,
  PointsResponse,
  Review,
} from '../../shared/types';
import {
  findReview,
  getListingRow,
  getOrderDetail,
  getPublicUser,
  serializeListing,
  serializeOrderSummaries,
} from '../presenters';
import {
  cancelOrder,
  confirmOrder,
  createOrderDispute,
  createOrderForBuyer,
  createOrderReview,
  getOrderRowById,
  handoverOrder,
  isUniqueConstraintError,
  payOrder,
  runOrderMaintenance,
} from '../services/orders';
import {
  acceptOfferAsSeller,
  createOfferForBuyer,
  getOfferById,
  listOffersForUser,
  rejectOfferAsSeller,
  withdrawOfferAsBuyer,
} from '../services/trade-offers';

const router = Router();

// ---------------------------------------------------------------------------
// 参数校验 helper
// ---------------------------------------------------------------------------

const intId = (label: string) =>
  z.coerce.number({ error: `${label}不合法` }).int(`${label}不合法`).positive(`${label}不合法`);

const createOrderSchema = z.object({ listingId: intId('商品 ID') });
const cancelOrderSchema = z.object({
  reason: z.string({ error: '取消原因格式不正确' }).trim().max(200, '取消原因不能超过 200 个字符').nullish(),
});
const disputeSchema = z.object({
  reason: z
    .string({ error: '请填写纠纷原因' })
    .trim()
    .min(2, '纠纷原因需为 2–50 个字符')
    .max(50, '纠纷原因需为 2–50 个字符'),
  description: z.string({ error: '纠纷说明格式不正确' }).trim().max(1000, '纠纷说明不能超过 1000 个字符').nullish(),
});
const reviewSchema = z.object({
  rating: z.coerce
    .number({ error: '评分需为 1–5 的整数' })
    .int('评分需为 1–5 的整数')
    .min(1, '评分需为 1–5 的整数')
    .max(5, '评分需为 1–5 的整数'),
  content: z.string({ error: '评价内容格式不正确' }).trim().max(500, '评价内容不能超过 500 个字符').nullish(),
  tags: z
    .array(z.string({ error: '评价标签格式不正确' }).trim(), { error: '评价标签格式不正确' })
    .max(5, '评价标签最多 5 个')
    .nullish(),
});
const offerSchema = z.object({
  amount: z.coerce.number({ error: '报价金额必须是整数' }).int('报价金额必须是整数'),
  message: z.string({ error: '留言格式不正确' }).trim().max(200, '留言不能超过 200 个字符').nullish(),
});
const conversationSchema = z.object({
  listingId: intId('商品 ID'),
  buyerId: intId('买家 ID').nullish(),
});
const messageSchema = z.object({
  content: z
    .string({ error: '消息内容不能为空' })
    .trim()
    .min(1, '消息内容不能为空')
    .max(1000, '消息内容不能超过 1000 个字符'),
});

/** 解析 JSON 请求体；缺失/空体按 {} 处理（供可选 body 的接口使用）。 */
function parseBody<T>(schema: z.ZodType<T>, req: Request): T {
  const raw = req.body === undefined || req.body === null ? {} : req.body;
  if (typeof raw !== 'object' || Array.isArray(raw)) throw badRequest('请求体格式不正确');
  const parsed = schema.safeParse(raw);
  if (!parsed.success) {
    const issue = parsed.error.issues[0];
    throw badRequest(issue?.message || '请求参数不合法', parsed.error.issues);
  }
  return parsed.data;
}

/** 路径参数 id（不直接用 db.parseId：它的 plain Error 会被全局错误处理当成 500）。 */
function paramId(req: Request, label: string): number {
  return requireInt(req.params.id, label, { min: 1 });
}

function truthyQuery(value: unknown): boolean {
  const s = String(Array.isArray(value) ? value[0] : value ?? '').trim().toLowerCase();
  return s === '1' || s === 'true';
}

// ---------------------------------------------------------------------------
// 订单
// ---------------------------------------------------------------------------

router.post('/orders', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const body = parseBody(createOrderSchema, req);
  const orderId = createOrderForBuyer({ buyerId: user.id, listingId: body.listingId });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.status(201).json(response);
});

router.get('/orders', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  runOrderMaintenance();

  const roleRaw = String(Array.isArray(req.query.role) ? req.query.role[0] : req.query.role ?? '').trim();
  const role = roleRaw || 'buyer';
  if (role !== 'buyer' && role !== 'seller' && role !== 'all') {
    throw badRequest('role 参数不合法，应为 buyer、seller 或 all');
  }
  const statusRaw = String(Array.isArray(req.query.status) ? req.query.status[0] : req.query.status ?? '').trim();
  const status = statusRaw && statusRaw !== 'all' ? statusRaw : '';
  if (status && !(ORDER_STATUSES as readonly string[]).includes(status)) {
    throw badRequest('订单状态筛选不合法');
  }

  const scopeSql = role === 'buyer' ? 'buyer_id = ?' : role === 'seller' ? 'seller_id = ?' : '(buyer_id = ? OR seller_id = ?)';
  const scopeParams: number[] = role === 'all' ? [user.id, user.id] : [user.id];

  const counts: Record<string, number> & { all: number } = { all: 0 };
  for (const s of ORDER_STATUSES) counts[s] = 0;
  const countRows = all<{ status: OrderStatus; c: number }>(
    `SELECT status, COUNT(*) AS c FROM orders WHERE ${scopeSql} GROUP BY status`,
    ...scopeParams,
  );
  for (const row of countRows) {
    if (counts[row.status] !== undefined) counts[row.status] = Number(row.c);
    counts.all += Number(row.c);
  }

  let rows: any[];
  if (status) {
    rows = all(
      `SELECT * FROM orders WHERE ${scopeSql} AND status = ? ORDER BY created_at DESC, id DESC LIMIT 100`,
      ...scopeParams,
      status,
    );
  } else {
    rows = all(`SELECT * FROM orders WHERE ${scopeSql} ORDER BY created_at DESC, id DESC LIMIT 100`, ...scopeParams);
  }

  const response: OrderListResponse = {
    items: serializeOrderSummaries(rows, user.id),
    counts,
  };
  res.json(response);
});

router.get('/orders/:id', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  runOrderMaintenance();
  const orderId = paramId(req, '订单 ID');
  const row = getOrderRowById(orderId);
  if (!row) throw notFound('订单不存在');
  const isParticipant = row.buyer_id === user.id || row.seller_id === user.id;
  if (!isParticipant && user.role !== 'admin') throw notFound('订单不存在');
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/pay', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  payOrder({ orderId, buyerId: user.id });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/cancel', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  const body = parseBody(cancelOrderSchema, req);
  cancelOrder({ orderId, actorId: user.id, reason: body.reason ?? null });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/handover', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  const raw = req.body && typeof req.body === 'object' && !Array.isArray(req.body) ? (req.body as Record<string, unknown>) : {};
  const rawCode = raw.code;
  const code = typeof rawCode === 'string' ? rawCode.trim() : typeof rawCode === 'number' ? String(rawCode) : '';
  handoverOrder({ orderId, sellerId: user.id, code });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/confirm', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  confirmOrder({ orderId, buyerId: user.id });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/dispute', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  const body = parseBody(disputeSchema, req);
  createOrderDispute({ orderId, applicantId: user.id, reason: body.reason, description: body.description ?? null });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.json(response);
});

router.post('/orders/:id/reviews', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const orderId = paramId(req, '订单 ID');
  const body = parseBody(reviewSchema, req);
  createOrderReview({
    orderId,
    reviewerId: user.id,
    rating: body.rating,
    content: body.content ?? null,
    tags: body.tags ?? null,
  });
  const review = findReview(orderId, user.id);
  if (!review) throw new Error('评价写入后未能读取');
  const response: { review: Review } = { review };
  res.status(201).json(response);
});

// ---------------------------------------------------------------------------
// 报价 Offers
// ---------------------------------------------------------------------------

router.post('/listings/:id/offers', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const listingId = paramId(req, '商品 ID');
  const body = parseBody(offerSchema, req);
  const offerId = createOfferForBuyer({
    listingId,
    buyerId: user.id,
    amount: body.amount,
    message: body.message ?? null,
  });
  const offer = getOfferById(offerId, user.id);
  res.status(201).json({ offer: offer! });
});

router.get('/me/offers', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const box = String(Array.isArray(req.query.box) ? req.query.box[0] : req.query.box ?? '').trim() || 'received';
  const statusRaw = String(Array.isArray(req.query.status) ? req.query.status[0] : req.query.status ?? '').trim();
  const status = statusRaw && statusRaw !== 'all' ? statusRaw : '';
  const result = listOffersForUser({ userId: user.id, box, status: status || null });
  res.json(result);
});

router.post('/offers/:id/accept', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const offerId = paramId(req, '报价 ID');
  const orderId = acceptOfferAsSeller({ offerId, sellerId: user.id });
  const order = getOrderDetail(orderId, user.id);
  const response: OrderDetailResponse = { order: order! };
  res.status(201).json(response);
});

router.post('/offers/:id/reject', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const offerId = paramId(req, '报价 ID');
  rejectOfferAsSeller({ offerId, sellerId: user.id });
  const offer = getOfferById(offerId, user.id);
  res.json({ offer: offer! });
});

router.post('/offers/:id/withdraw', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const offerId = paramId(req, '报价 ID');
  withdrawOfferAsBuyer({ offerId, buyerId: user.id });
  const offer = getOfferById(offerId, user.id);
  res.json({ offer: offer! });
});

// ---------------------------------------------------------------------------
// 积分 & 签到
// ---------------------------------------------------------------------------

interface CheckinInfo {
  checkedInToday: boolean;
  streak: number;
  todayReward: number;
  recentDates: string[];
}

/**
 * 连续签到天数：从今天（若今天已签）或昨天起往前数连续已签日期；
 * recentDates 为近 7 天（含今天）已签日期，升序。
 */
function getCheckinInfo(userId: number): CheckinInfo {
  const today = todayInShanghai();
  const rows = all<{ date: string }>('SELECT date FROM checkins WHERE user_id = ? ORDER BY date DESC', userId);
  const dates = new Set(rows.map((r) => String(r.date)));
  const checkedInToday = dates.has(today);
  let cursor = checkedInToday ? today : shiftDate(today, -1);
  let streak = 0;
  while (dates.has(cursor)) {
    streak += 1;
    cursor = shiftDate(cursor, -1);
  }
  const recentDates: string[] = [];
  for (let i = 6; i >= 0; i -= 1) {
    const d = shiftDate(today, -i);
    if (dates.has(d)) recentDates.push(d);
  }
  return { checkedInToday, streak, todayReward: POINT_RULES.checkinPoints, recentDates };
}

router.get('/points', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const balances = getPointBalances(user.id);
  const totals = get<{ earned: number | null; spent: number | null }>(
    `SELECT COALESCE(SUM(CASE WHEN delta > 0 THEN delta ELSE 0 END), 0) AS earned,
            COALESCE(SUM(CASE WHEN delta < 0 THEN -delta ELSE 0 END), 0) AS spent
     FROM point_ledger
     WHERE user_id = ? AND bucket = 'available'`,
    user.id,
  );
  const response: PointsResponse = {
    available: balances.available,
    frozen: balances.frozen,
    totalEarned: Number(totals?.earned ?? 0),
    totalSpent: Number(totals?.spent ?? 0),
    checkin: getCheckinInfo(user.id),
    ledger: getUserLedger(user.id, 100),
    rules: POINT_RULES,
  };
  res.json(response);
});

router.post('/points/checkin', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const today = todayInShanghai();
  const reward = POINT_RULES.checkinPoints;
  let response: CheckinResponse;
  try {
    response = transaction(() => {
      const existing = get<{ date: string }>('SELECT date FROM checkins WHERE user_id = ? AND date = ?', user.id, today);
      if (existing) {
        return {
          awarded: 0,
          alreadyCheckedIn: true,
          available: getPointBalances(user.id).available,
          streak: getCheckinInfo(user.id).streak,
        };
      }
      run('INSERT INTO checkins (user_id, date, points, created_at) VALUES (?, ?, ?, ?)', user.id, today, reward, nowIso());
      // 每日签到：系统发行 10 积分给用户（user available +reward / system mint -reward）。
      postTransfer({
        kind: 'checkin',
        memo: '每日签到',
        entries: [
          { userId: user.id, bucket: 'available', delta: reward },
          { bucket: 'mint', delta: -reward },
        ],
      });
      return {
        awarded: reward,
        alreadyCheckedIn: false,
        available: getPointBalances(user.id).available,
        streak: getCheckinInfo(user.id).streak,
      };
    });
  } catch (err) {
    // 并发下 PK(user_id,date) 兜底：另一请求已签到则按「今日已签」返回。
    if (isUniqueConstraintError(err)) {
      response = {
        awarded: 0,
        alreadyCheckedIn: true,
        available: getPointBalances(user.id).available,
        streak: getCheckinInfo(user.id).streak,
      };
    } else {
      throw err;
    }
  }
  res.json(response);
});

// ---------------------------------------------------------------------------
// 聊天会话
// ---------------------------------------------------------------------------

interface ConversationRow {
  id: number;
  listing_id: number;
  buyer_id: number;
  seller_id: number;
  created_at: string;
  updated_at: string;
}

interface MessageRow {
  id: number;
  conversation_id: number;
  sender_id: number;
  content: string;
  kind: 'text' | 'system';
  read_at: string | null;
  created_at: string;
}

function getConversationRow(conversationId: number): ConversationRow | undefined {
  return get<ConversationRow>('SELECT * FROM conversations WHERE id = ?', conversationId);
}

function isConversationParticipant(row: ConversationRow, userId: number): boolean {
  return row.buyer_id === userId || row.seller_id === userId;
}

function otherParticipantId(row: ConversationRow, userId: number): number {
  return row.buyer_id === userId ? row.seller_id : row.buyer_id;
}

function serializeMessage(row: MessageRow, viewerId: number | null): Message {
  return {
    id: Number(row.id),
    conversationId: Number(row.conversation_id),
    senderId: Number(row.sender_id),
    content: String(row.content ?? ''),
    kind: row.kind === 'system' ? 'system' : 'text',
    readAt: row.read_at ?? null,
    createdAt: String(row.created_at),
    ...(viewerId != null ? { isMine: Number(row.sender_id) === viewerId } : {}),
  };
}

function serializeConversationSummary(row: ConversationRow, viewerId: number): ConversationSummary {
  const listingRow = getListingRow(row.listing_id);
  if (!listingRow) throw new Error(`conversation ${row.id} references a missing listing`);
  const otherUser = getPublicUser(otherParticipantId(row, viewerId));
  if (!otherUser) throw new Error(`conversation ${row.id} has a missing participant`);
  const lastRow = get<MessageRow>('SELECT * FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 1', row.id);
  const unreadCount = Number(
    get<{ c: number }>(
      'SELECT COUNT(*) AS c FROM messages WHERE conversation_id = ? AND sender_id <> ? AND read_at IS NULL',
      row.id,
      viewerId,
    )?.c ?? 0,
  );
  return {
    id: Number(row.id),
    listing: serializeListing(listingRow, viewerId),
    otherUser,
    lastMessage: lastRow ? serializeMessage(lastRow, viewerId) : null,
    unreadCount,
    createdAt: String(row.created_at),
    updatedAt: String(row.updated_at),
  };
}

function serializeConversationDetail(row: ConversationRow, viewerId: number): ConversationDetail {
  const listingRow = getListingRow(row.listing_id);
  if (!listingRow) throw new Error(`conversation ${row.id} references a missing listing`);
  const otherUser = getPublicUser(otherParticipantId(row, viewerId));
  if (!otherUser) throw new Error(`conversation ${row.id} has a missing participant`);
  const messageRows = all<MessageRow>('SELECT * FROM messages WHERE conversation_id = ? ORDER BY id ASC', row.id);
  return {
    id: Number(row.id),
    listing: serializeListing(listingRow, viewerId),
    otherUser,
    messages: messageRows.map((m) => serializeMessage(m, viewerId)),
    unreadCount: 0,
  };
}

router.get('/conversations', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const rows = all<ConversationRow>(
    'SELECT * FROM conversations WHERE buyer_id = ? OR seller_id = ? ORDER BY updated_at DESC, id DESC',
    user.id,
    user.id,
  );
  res.json({ items: rows.map((row) => serializeConversationSummary(row, user.id)) });
});

router.post('/conversations', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const body = parseBody(conversationSchema, req);
  const listing = getListingRow(body.listingId);
  if (!listing) throw notFound('商品不存在');
  const sellerId = Number(listing.seller_id);

  // 卖家发起（订单详情「联系买家」）：body 可带 buyerId。
  // 必须该 buyerId 与当前 listing 之间存在订单（任意状态）；未带 buyerId 时，
  // 仅当该 listing 下只有一个历史会话才返回它，否则 400「请提供买家信息」。
  if (sellerId === user.id) {
    const buyerId = body.buyerId ?? null;
    if (buyerId == null) {
      const rows = all<{ id: number }>(
        'SELECT id FROM conversations WHERE listing_id = ? AND seller_id = ? ORDER BY updated_at DESC, id DESC',
        body.listingId,
        user.id,
      );
      if (rows.length === 1) {
        res.json({ conversation: { id: Number(rows[0].id) } });
        return;
      }
      throw badRequest('请提供买家信息');
    }

    const relatedOrder = get<{ id: number }>(
      'SELECT id FROM orders WHERE listing_id = ? AND buyer_id = ? AND seller_id = ? ORDER BY id DESC LIMIT 1',
      body.listingId,
      buyerId,
      user.id,
    );
    if (!relatedOrder) throw badRequest('该买家与当前商品没有订单关系，无法发起会话');

    const existingForBuyer = get<{ id: number }>(
      'SELECT id FROM conversations WHERE listing_id = ? AND buyer_id = ?',
      body.listingId,
      buyerId,
    );
    if (existingForBuyer) {
      res.json({ conversation: { id: Number(existingForBuyer.id) } });
      return;
    }
    try {
      const now = nowIso();
      const inserted = run(
        'INSERT INTO conversations (listing_id, buyer_id, seller_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
        body.listingId,
        buyerId,
        user.id,
        now,
        now,
      );
      res.json({ conversation: { id: inserted.lastInsertRowid } });
    } catch (err) {
      if (isUniqueConstraintError(err)) {
        const again = get<{ id: number }>('SELECT id FROM conversations WHERE listing_id = ? AND buyer_id = ?', body.listingId, buyerId);
        if (again) {
          res.json({ conversation: { id: Number(again.id) } });
          return;
        }
      }
      throw err;
    }
    return;
  }

  // 买家发起（原逻辑）：当前用户即买家；不能对自己的商品发起会话（已在上面卖家分支）。
  const existing = get<{ id: number }>('SELECT id FROM conversations WHERE listing_id = ? AND buyer_id = ?', body.listingId, user.id);
  if (existing) {
    res.json({ conversation: { id: Number(existing.id) } });
    return;
  }
  // 新会话只允许对在售/交易中的商品发起；已售出商品仅在已有会话时可继续聊。
  if (listing.status !== 'active' && listing.status !== 'reserved') {
    throw conflict('该商品已不在售，暂无法发起会话');
  }
  try {
    const now = nowIso();
    const inserted = run(
      'INSERT INTO conversations (listing_id, buyer_id, seller_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
      body.listingId,
      user.id,
      sellerId,
      now,
      now,
    );
    res.json({ conversation: { id: inserted.lastInsertRowid } });
  } catch (err) {
    if (isUniqueConstraintError(err)) {
      const again = get<{ id: number }>('SELECT id FROM conversations WHERE listing_id = ? AND buyer_id = ?', body.listingId, user.id);
      if (again) {
        res.json({ conversation: { id: Number(again.id) } });
        return;
      }
    }
    throw err;
  }
});

router.get('/conversations/:id', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const conversationId = paramId(req, '会话 ID');
  const row = getConversationRow(conversationId);
  if (!row || !isConversationParticipant(row, user.id)) throw notFound('会话不存在');

  const detail = transaction(() => {
    // 把「对方发给我的未读消息」置为已读，再读取（返回的 readAt 即为最新状态）。
    run(
      'UPDATE messages SET read_at = ? WHERE conversation_id = ? AND sender_id <> ? AND read_at IS NULL',
      nowIso(),
      conversationId,
      user.id,
    );
    return serializeConversationDetail(row, user.id);
  });
  res.json({ conversation: detail });
});

function messagePreview(content: string): string {
  const flat = content.replace(/\s+/g, ' ').trim();
  return flat.length > 60 ? `${flat.slice(0, 60)}…` : flat;
}

router.post('/conversations/:id/messages', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const conversationId = paramId(req, '会话 ID');
  const row = getConversationRow(conversationId);
  if (!row || !isConversationParticipant(row, user.id)) throw notFound('会话不存在');
  const body = parseBody(messageSchema, req);
  const otherId = otherParticipantId(row, user.id);

  const messageId = transaction(() => {
    const now = nowIso();
    const inserted = run(
      "INSERT INTO messages (conversation_id, sender_id, content, kind, read_at, created_at) VALUES (?, ?, ?, 'text', NULL, ?)",
      conversationId,
      user.id,
      body.content,
      now,
    );
    // 触发器 trg_messages_touch_conversation 会同步更新 conversations.updated_at。
    run('UPDATE conversations SET updated_at = ? WHERE id = ?', now, conversationId);
    // 通知对方：标题固定「来自 {nickname} 的新消息」，内容截断约 60 字，link 指向会话。
    notify(otherId, 'message', `来自 ${user.nickname} 的新消息`, messagePreview(body.content), `/messages/${conversationId}`);
    return inserted.lastInsertRowid;
  });

  const messageRow = get<MessageRow>('SELECT * FROM messages WHERE id = ?', messageId);
  if (!messageRow) throw new Error('消息写入后未能读取');
  res.status(201).json({ message: serializeMessage(messageRow, user.id) });
});

// ---------------------------------------------------------------------------
// 通知 & 徽标
// ---------------------------------------------------------------------------

interface NotificationRow {
  id: number;
  user_id: number;
  type: string;
  title: string;
  content: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
}

function serializeNotification(row: NotificationRow): Notification {
  return {
    id: Number(row.id),
    userId: Number(row.user_id),
    type: String(row.type),
    title: String(row.title),
    content: String(row.content ?? ''),
    link: row.link ?? null,
    readAt: row.read_at ?? null,
    createdAt: String(row.created_at),
  };
}

router.get('/notifications', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const onlyUnread = truthyQuery(req.query.unread);
  const rows = onlyUnread
    ? all<NotificationRow>(
        'SELECT * FROM notifications WHERE user_id = ? AND read_at IS NULL ORDER BY created_at DESC, id DESC LIMIT 100',
        user.id,
      )
    : all<NotificationRow>('SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 100', user.id);
  const response: NotificationListResponse = {
    items: rows.map(serializeNotification),
    unreadCount: getUnreadCounts(user.id).unreadNotifications,
  };
  res.json(response);
});

// 注意：/notifications/read-all 必须先于 /notifications/:id/read 注册，否则会被 :id 匹配。
router.post('/notifications/read-all', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  run('UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL', nowIso(), user.id);
  res.json({ ok: true, unreadCount: 0 });
});

router.post('/notifications/:id/read', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const notificationId = paramId(req, '通知 ID');
  const row = get<{ id: number; user_id: number }>('SELECT id, user_id FROM notifications WHERE id = ?', notificationId);
  if (!row || row.user_id !== user.id) throw notFound('通知不存在');
  run('UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ? AND user_id = ?', nowIso(), notificationId, user.id);
  res.json({ ok: true, unreadCount: getUnreadCounts(user.id).unreadNotifications });
});

router.get('/me/badges', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  const counts = getUnreadCounts(user.id);
  const response: BadgesResponse = { messages: counts.unreadMessages, notifications: counts.unreadNotifications };
  res.json(response);
});

export default router;
