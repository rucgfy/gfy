/**
 * 报价（Offers）服务：买家对在售商品出价，卖家接受后生成 pending_payment 订单。
 *
 * 规则（docs/CONTRACT.md §4）：
 *  - 只有 active 商品可报价；不能对自己的商品报价；1 ≤ amount ≤ 商品标价；
 *  - 同一 listing + buyer 同时只能有一条 pending 报价（另有部分唯一索引兜底）；
 *  - accept 在同一事务内：校验 seller / pending / listing active / 买家可用积分；
 *    创建 pending_payment 订单（offer_id 回填、15 分钟支付期限）、listing→reserved、
 *    其余 pending 报价→expired、报价→accepted、通知买家；
 *  - 买家积分不足时 400「买家当前积分不足，无法接受该报价」，整个事务回滚，不产生订单。
 */
import { all, get, nowIso, run, transaction } from '../db';
import { badRequest, conflict, forbidden, HttpError, notFound } from '../http';
import { LISTING_STATUS_LABELS, OFFER_STATUSES, OFFER_STATUS_LABELS, POINT_RULES } from '../../shared/constants';
import type { ListingStatus, OfferStatus } from '../../shared/constants';
import type { Offer } from '../../shared/types';
import { getPointBalances } from '../ledger';
import { getListingRow, getPublicUser, serializeListing } from '../presenters';
import { notify } from './helpers';
import {
  createPendingPaymentOrderTx,
  isUniqueConstraintError,
  ORDER_EVENT_TYPES,
  runOrderMaintenance,
} from './orders';

export interface OfferRow {
  id: number;
  listing_id: number;
  buyer_id: number;
  seller_id: number;
  amount: number;
  message: string;
  status: OfferStatus;
  order_id: number | null;
  created_at: string;
  updated_at: string;
  responded_at: string | null;
}

export function getOfferRowById(offerId: number): OfferRow | undefined {
  return get<OfferRow>('SELECT * FROM offers WHERE id = ?', offerId);
}

export function offerStatusLabel(status: OfferStatus): string {
  return OFFER_STATUS_LABELS[status] ?? status;
}

/** 用 presenters 的 serializeListing / getPublicUser 组装完整 Offer 契约形状。 */
export function serializeOffer(row: OfferRow, viewerId: number | null): Offer {
  const listingRow = getListingRow(Number(row.listing_id));
  if (!listingRow) throw new Error(`offer ${row.id} references a missing listing`);
  const buyer = getPublicUser(Number(row.buyer_id));
  const seller = getPublicUser(Number(row.seller_id));
  if (!buyer || !seller) throw new Error(`offer ${row.id} has a missing participant`);
  return {
    id: Number(row.id),
    listingId: Number(row.listing_id),
    listing: serializeListing(listingRow, viewerId),
    buyerId: Number(row.buyer_id),
    sellerId: Number(row.seller_id),
    buyer,
    seller,
    amount: Number(row.amount),
    message: String(row.message ?? ''),
    status: row.status,
    orderId: row.order_id == null ? null : Number(row.order_id),
    createdAt: String(row.created_at),
    updatedAt: String(row.updated_at),
    respondedAt: row.responded_at ?? null,
  };
}

export function getOfferById(offerId: number, viewerId: number | null): Offer | null {
  const row = getOfferRowById(offerId);
  return row ? serializeOffer(row, viewerId) : null;
}

// ---------------------------------------------------------------------------
// POST /listings/:id/offers
// ---------------------------------------------------------------------------

export function createOfferForBuyer(input: {
  listingId: number;
  buyerId: number;
  amount: number;
  message?: string | null;
}): number {
  const amount = Number(input.amount);
  if (!Number.isInteger(amount)) throw badRequest('报价金额必须是整数');
  const message = typeof input.message === 'string' ? input.message.trim() : '';
  if (message.length > 200) throw badRequest('留言不能超过 200 个字符');

  const listing = getListingRow(input.listingId);
  if (!listing) throw notFound('商品不存在');
  if (Number(listing.seller_id) === input.buyerId) throw badRequest('不能对自己的商品报价');
  if (listing.status !== 'active') {
    const st = LISTING_STATUS_LABELS[listing.status as ListingStatus] ?? listing.status;
    throw conflict(`商品当前状态为「${st}」，无法报价`);
  }
  const price = Number(listing.price_points);
  if (amount < 1) throw badRequest('报价金额不能低于 1 积分');
  if (amount > price) throw badRequest(`报价金额不能高于商品标价 ${price} 积分`);

  const duplicateMessage = '你已有一个待回复的报价';
  try {
    return transaction(() => {
      const fresh = getListingRow(input.listingId);
      if (!fresh) throw notFound('商品不存在');
      if (Number(fresh.seller_id) === input.buyerId) throw badRequest('不能对自己的商品报价');
      if (fresh.status !== 'active') {
        const st = LISTING_STATUS_LABELS[fresh.status as ListingStatus] ?? fresh.status;
        throw conflict(`商品当前状态为「${st}」，无法报价`);
      }
      const priceNow = Number(fresh.price_points);
      if (amount > priceNow) throw badRequest(`报价金额不能高于商品标价 ${priceNow} 积分`);
      const existing = get<{ id: number }>(
        "SELECT id FROM offers WHERE listing_id = ? AND buyer_id = ? AND status = 'pending' LIMIT 1",
        input.listingId,
        input.buyerId,
      );
      if (existing) throw conflict(duplicateMessage);

      const now = nowIso();
      const inserted = run(
        `INSERT INTO offers (listing_id, buyer_id, seller_id, amount, message, status, order_id, created_at, updated_at, responded_at)
         VALUES (?, ?, ?, ?, ?, 'pending', NULL, ?, ?, NULL)`,
        input.listingId,
        input.buyerId,
        Number(fresh.seller_id),
        amount,
        message,
        now,
        now,
      );
      const buyer = getPublicUser(input.buyerId);
      notify(
        Number(fresh.seller_id),
        'offer',
        '收到新的报价',
        `买家 ${buyer?.nickname ?? '同学'} 对「${fresh.title}」出价 ${amount} 积分${message ? `：${message}` : ''}，请及时回复。`,
        '/me/offers',
      );
      return inserted.lastInsertRowid;
    });
  } catch (err) {
    if (isUniqueConstraintError(err)) throw conflict(duplicateMessage);
    throw err;
  }
}

// ---------------------------------------------------------------------------
// GET /me/offers
// ---------------------------------------------------------------------------

export interface OfferListResult {
  items: Offer[];
  counts: Record<string, number> & { all: number };
}

export function listOffersForUser(input: {
  userId: number;
  box?: string | null;
  status?: string | null;
}): OfferListResult {
  const box = input.box || 'received';
  if (box !== 'received' && box !== 'sent') throw badRequest('box 参数不合法，应为 received 或 sent');
  const status = String(input.status ?? '').trim();
  if (status && !(OFFER_STATUSES as readonly string[]).includes(status)) throw badRequest('报价状态筛选不合法');

  const column = box === 'received' ? 'seller_id' : 'buyer_id';
  const counts: Record<string, number> & { all: number } = { all: 0 };
  for (const s of OFFER_STATUSES) counts[s] = 0;

  const countRows = all<{ status: OfferStatus; c: number }>(
    `SELECT status, COUNT(*) AS c FROM offers WHERE ${column} = ? GROUP BY status`,
    input.userId,
  );
  for (const row of countRows) {
    counts[row.status] = Number(row.c);
    counts.all += Number(row.c);
  }

  const rows = status
    ? all<OfferRow>(
        `SELECT * FROM offers WHERE ${column} = ? AND status = ? ORDER BY created_at DESC, id DESC LIMIT 200`,
        input.userId,
        status,
      )
    : all<OfferRow>(`SELECT * FROM offers WHERE ${column} = ? ORDER BY created_at DESC, id DESC LIMIT 200`, input.userId);

  return { items: rows.map((row) => serializeOffer(row, input.userId)), counts };
}

// ---------------------------------------------------------------------------
// POST /offers/:id/accept
// ---------------------------------------------------------------------------

/**
 * 卖家接受报价：事务内创建 pending_payment 订单并返回其 id。
 * 路由层随后用 getOrderDetail(orderId, sellerId) 展示（卖家视角 handoverCode 为空）。
 */
export function acceptOfferAsSeller(input: { offerId: number; sellerId: number }): number {
  runOrderMaintenance();
  try {
    return transaction(() => {
      const offer = getOfferRowById(input.offerId);
      if (!offer) throw notFound('报价不存在');
      if (offer.seller_id !== input.sellerId) throw forbidden('仅卖家可以处理报价');
      if (offer.status !== 'pending') {
        throw conflict(`当前报价状态为「${offerStatusLabel(offer.status)}」，无法接受`);
      }

      const listing = getListingRow(offer.listing_id);
      if (!listing) throw notFound('商品不存在');
      if (listing.status !== 'active') {
        const st = LISTING_STATUS_LABELS[listing.status as ListingStatus] ?? listing.status;
        throw conflict(`商品当前状态为「${st}」，无法接受该报价`);
      }
      const live = get<{ id: number }>(
        `SELECT id FROM orders
         WHERE listing_id = ? AND status IN ('pending_payment', 'pending_handover', 'pending_confirm', 'disputed')
         LIMIT 1`,
        listing.id,
      );
      if (live) throw conflict('该商品已有进行中的订单，暂时无法接受该报价');
      if (offer.buyer_id === offer.seller_id) throw badRequest('不能接受自己的报价');

      // 校验买家当前可用积分；不足时在事务内抛 400，订单/报价/商品全部回滚、不落任何变更。
      const buyer = getPublicUser(offer.buyer_id);
      if (!buyer) throw notFound('买家不存在');
      const balances = getPointBalances(offer.buyer_id);
      if (balances.available < offer.amount) {
        throw new HttpError(400, '买家当前积分不足，无法接受该报价', 'INSUFFICIENT_POINTS');
      }

      const created = createPendingPaymentOrderTx({
        listing,
        buyerId: offer.buyer_id,
        amount: offer.amount,
        offerId: offer.id,
        keepOfferId: offer.id,
        actorId: input.sellerId,
        eventType: ORDER_EVENT_TYPES.created,
        eventNote: '卖家接受报价，订单已创建，等待买家支付',
      });

      const now = nowIso();
      const accepted = run(
        "UPDATE offers SET status = 'accepted', order_id = ?, responded_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
        created.orderId,
        now,
        now,
        offer.id,
      );
      if (accepted.changes !== 1) throw conflict('报价状态已发生变化，请刷新后重试');

      notify(
        offer.buyer_id,
        'offer',
        '卖家接受了报价，请在 15 分钟内支付',
        `卖家接受了你对「${listing.title}」的 ${offer.amount} 积分报价，订单已创建（订单号 ${created.orderNo}），请在 ${POINT_RULES.payTimeoutMinutes} 分钟内完成支付，逾期订单将自动取消。`,
        `/me/orders/${created.orderId}`,
      );
      return created.orderId;
    });
  } catch (err) {
    if (isUniqueConstraintError(err)) {
      const message = err instanceof Error ? err.message : '';
      if (/offers/.test(message)) throw conflict('你已有一个待回复的报价');
      throw conflict('该商品已有进行中的订单，暂时无法接受该报价');
    }
    throw err;
  }
}

// ---------------------------------------------------------------------------
// POST /offers/:id/reject
// ---------------------------------------------------------------------------

export function rejectOfferAsSeller(input: { offerId: number; sellerId: number }): number {
  return transaction(() => {
    const offer = getOfferRowById(input.offerId);
    if (!offer) throw notFound('报价不存在');
    if (offer.seller_id !== input.sellerId) throw forbidden('仅卖家可以处理报价');
    if (offer.status !== 'pending') {
      throw conflict(`当前报价状态为「${offerStatusLabel(offer.status)}」，无法拒绝`);
    }
    const now = nowIso();
    const updated = run(
      "UPDATE offers SET status = 'rejected', responded_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
      now,
      now,
      offer.id,
    );
    if (updated.changes !== 1) throw conflict('报价状态已发生变化，请刷新后重试');

    const listing = getListingRow(offer.listing_id);
    notify(
      offer.buyer_id,
      'offer',
      '卖家拒绝了你的报价',
      `卖家暂未接受你对「${listing?.title ?? '该商品'}」的 ${offer.amount} 积分报价，你可以看看其他商品，或与卖家沟通后重新报价。`,
      '/me/offers',
    );
    return offer.id;
  });
}

// ---------------------------------------------------------------------------
// POST /offers/:id/withdraw
// ---------------------------------------------------------------------------

export function withdrawOfferAsBuyer(input: { offerId: number; buyerId: number }): number {
  return transaction(() => {
    const offer = getOfferRowById(input.offerId);
    if (!offer) throw notFound('报价不存在');
    if (offer.buyer_id !== input.buyerId) throw forbidden('仅买家可以撤回报价');
    if (offer.status !== 'pending') {
      throw conflict(`当前报价状态为「${offerStatusLabel(offer.status)}」，无法撤回`);
    }
    const now = nowIso();
    const updated = run(
      "UPDATE offers SET status = 'withdrawn', updated_at = ? WHERE id = ? AND status = 'pending'",
      now,
      offer.id,
    );
    if (updated.changes !== 1) throw conflict('报价状态已发生变化，请刷新后重试');
    return offer.id;
  });
}
