/**
 * 订单状态机（backend-trade 核心服务）。
 *
 * 状态流转（与 docs/CONTRACT.md §4 一致）：
 *   pending_payment ──pay(冻结积分)──▶ pending_handover
 *   pending_payment ──cancel / 超时──▶ cancelled（积分未动，商品回到 active）
 *   pending_handover ──seller 交接码──▶ pending_confirm
 *   pending_handover ──buyer/seller cancel──▶ cancelled（退款：冻结→买家可用；商品 active）
 *   pending_handover ──buyer confirm──▶ completed（冻结→卖家可用 + 平台手续费；商品 sold）
 *   pending_confirm ──buyer confirm / 72h 自动──▶ completed
 *   pending_handover | pending_confirm ──dispute──▶ disputed
 *   disputed ──admin refund──▶ refunded（冻结→买家可用；商品 active）
 *   disputed ──admin release──▶ completed（正常结算；商品 sold）
 *
 * 金额：fee = floor(amount * 2%)，sellerReceives = amount - fee。
 * 结算（release）复式分录：buyer frozen -amount，seller available +sellerReceives，
 * system fee +fee（fee > 0 时）。系统 fee 桶是正数收入账户，故三者之和为 0；
 * 不得写成 -fee（否则 sum = -2fee，postTransfer 会抛「积分复式记账不平衡」）。
 *
 * 所有余额变动只经 postTransfer；状态检查、订单/商品更新、流水、事件、通知均在
 * 同一个 transaction 内完成。订单表的部分唯一索引 idx_orders_one_active 是并发兜底。
 */
import { all, get, nowIso, run, transaction } from '../db';
import { badRequest, conflict, forbidden, HttpError, notFound } from '../http';
import { LISTING_STATUS_LABELS, ORDER_STATUS_LABELS, POINT_RULES } from '../../shared/constants';
import type { ListingStatus, OrderStatus } from '../../shared/constants';
import { getPointBalances, postTransfer } from '../ledger';
import type { LedgerEntryInput } from '../ledger';
import { getListingRow, getPublicUser } from '../presenters';
import { addOrderEvent, generateHandoverCode, generateOrderNo, notify, notifyAdmins } from './helpers';

export interface OrderRow {
  id: number;
  order_no: string;
  listing_id: number;
  buyer_id: number;
  seller_id: number;
  offer_id: number | null;
  amount_points: number;
  fee_points: number;
  seller_receives: number;
  status: OrderStatus;
  handover_code: string | null;
  handover_location: string;
  cancel_reason: string | null;
  paid_at: string | null;
  handed_over_at: string | null;
  confirmed_at: string | null;
  cancelled_at: string | null;
  expires_at: string | null;
  auto_confirm_at: string | null;
  created_at: string;
  updated_at: string;
}

/** 进行中的订单状态（与 idx_orders_one_active 的 WHERE 子句保持一致）。 */
export const LIVE_ORDER_STATUSES: readonly OrderStatus[] = [
  'pending_payment',
  'pending_handover',
  'pending_confirm',
  'disputed',
];

/**
 * order_events.type 取值约定（前端时间线按 note 展示）：
 * created / paid / cancelled / expired / handed_over / completed / auto_completed /
 * disputed / dispute_refunded / dispute_released
 */
export const ORDER_EVENT_TYPES = {
  created: 'created',
  paid: 'paid',
  cancelled: 'cancelled',
  expired: 'expired',
  handedOver: 'handed_over',
  completed: 'completed',
  autoCompleted: 'auto_completed',
  disputed: 'disputed',
  disputeRefunded: 'dispute_refunded',
  disputeReleased: 'dispute_released',
} as const;

// ---------------------------------------------------------------------------
// 基础 helper
// ---------------------------------------------------------------------------

export function getOrderRowById(orderId: number): OrderRow | undefined {
  return get<OrderRow>('SELECT * FROM orders WHERE id = ?', orderId);
}

export function calcOrderAmounts(amount: number): { feePoints: number; sellerReceives: number } {
  const feePoints = Math.floor(amount * POINT_RULES.feeRate);
  return { feePoints, sellerReceives: amount - feePoints };
}

function statusLabel(status: OrderStatus): string {
  return ORDER_STATUS_LABELS[status] ?? status;
}

export function isUniqueConstraintError(err: unknown): boolean {
  const message = err instanceof Error ? err.message : String(err ?? '');
  return /UNIQUE constraint failed/i.test(message);
}

/** 该 listing 上是否已有未结束的订单（正常路径下 listing.status='reserved' 已能挡住）。 */
function hasLiveOrderForListing(listingId: number): boolean {
  return Boolean(
    get<{ id: number }>(
      `SELECT id FROM orders
       WHERE listing_id = ? AND status IN ('pending_payment', 'pending_handover', 'pending_confirm', 'disputed')
       LIMIT 1`,
      listingId,
    ),
  );
}

function listingTitleOf(order: OrderRow): string {
  return String(getListingRow(order.listing_id)?.title ?? `订单 ${order.order_no}`);
}

function addOrderEventSafe(orderId: number, actorId: number | null, type: string, note: string): void {
  addOrderEvent(orderId, actorId, type, note);
}

// ---------------------------------------------------------------------------
// 账本分录（仅通过 postTransfer 落账）
// ---------------------------------------------------------------------------

/** 冻结：买家 available → frozen。必须在事务内调用。 */
function postFreezeTransferTx(order: OrderRow): void {
  postTransfer({
    kind: 'freeze',
    orderId: order.id,
    memo: `订单 ${order.order_no} 支付冻结 ${order.amount_points} 积分`,
    entries: [
      { userId: order.buyer_id, bucket: 'available', delta: -order.amount_points },
      { userId: order.buyer_id, bucket: 'frozen', delta: order.amount_points },
    ],
  });
}

/** 退款：买家 frozen → available。用于取消已支付订单、纠纷仲裁退款。必须在事务内调用。 */
function postRefundTransferTx(order: OrderRow, memo: string): void {
  postTransfer({
    kind: 'refund',
    orderId: order.id,
    memo,
    entries: [
      { userId: order.buyer_id, bucket: 'frozen', delta: -order.amount_points },
      { userId: order.buyer_id, bucket: 'available', delta: order.amount_points },
    ],
  });
}

/**
 * 结算：buyer frozen -amount，seller available +sellerReceives，system fee +fee。
 * fee 为 0 时省略 fee 分录。三者和恒为 0。必须在事务内调用。
 */
function postReleaseTransferTx(order: OrderRow): void {
  const amount = order.amount_points;
  const fee = order.fee_points;
  const sellerReceives = order.seller_receives;
  if (sellerReceives + fee !== amount) {
    throw new Error(`订单 ${order.order_no} 金额数据不一致：seller_receives(${sellerReceives}) + fee(${fee}) != amount(${amount})`);
  }
  const entries: LedgerEntryInput[] = [
    { userId: order.buyer_id, bucket: 'frozen', delta: -amount },
    { userId: order.seller_id, bucket: 'available', delta: sellerReceives },
  ];
  if (fee > 0) {
    // 系统手续费桶为正数收入账户；+fee 才能让整笔流水借贷相等。
    entries.push({ bucket: 'fee', delta: fee });
  }
  postTransfer({
    kind: 'release',
    orderId: order.id,
    memo: `订单 ${order.order_no} 交易结算：卖家到账 ${sellerReceives} 积分，平台手续费 ${fee} 积分`,
    entries,
  });
}

// ---------------------------------------------------------------------------
// 订单创建（POST /orders 与接受报价共用）
// ---------------------------------------------------------------------------

export interface PendingPaymentOrderInput {
  /** listings 表的原始行；调用方已校验可售。 */
  listing: any;
  buyerId: number;
  amount: number;
  offerId?: number | null;
  /** 接受报价时保留该报价为 pending，由调用方随后改为 accepted（不参与过期批量更新）。 */
  keepOfferId?: number | null;
  /** 写 order_event 的 actor。 */
  actorId: number | null;
  eventType: string;
  eventNote: string;
}

export interface PendingPaymentOrderResult {
  orderId: number;
  orderNo: string;
  expiresAt: string;
  feePoints: number;
  sellerReceives: number;
}

/**
 * 创建 pending_payment 订单 + 锁定 listing + 过期其他 pending 报价 + 写订单事件。
 * 必须在 transaction 内调用（嵌套 savepoint 亦可）。不负责发送通知。
 */
export function createPendingPaymentOrderTx(input: PendingPaymentOrderInput): PendingPaymentOrderResult {
  const listing = input.listing;
  const amount = Number(input.amount);
  if (!Number.isInteger(amount) || amount <= 0) throw badRequest('订单金额不合法');
  const now = nowIso();
  const { feePoints, sellerReceives } = calcOrderAmounts(amount);
  const orderNo = generateOrderNo();
  const expiresAt = new Date(Date.now() + POINT_RULES.payTimeoutMinutes * 60_000).toISOString();

  const inserted = run(
    `INSERT INTO orders
       (order_no, listing_id, buyer_id, seller_id, offer_id, amount_points, fee_points, seller_receives,
        status, handover_code, handover_location, created_at, updated_at, expires_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_payment', NULL, ?, ?, ?, ?)`,
    orderNo,
    Number(listing.id),
    input.buyerId,
    Number(listing.seller_id),
    input.offerId ?? null,
    amount,
    feePoints,
    sellerReceives,
    String(listing.pickup_location ?? ''),
    now,
    now,
    expiresAt,
  );
  const orderId = inserted.lastInsertRowid;

  // 用条件更新锁定 listing：只有仍为 active 才允许被本订单占用。
  const locked = run("UPDATE listings SET status = 'reserved', updated_at = ? WHERE id = ? AND status = 'active'", now, Number(listing.id));
  if (locked.changes !== 1) throw conflict('商品已被其他订单锁定或已下架，请刷新后重试');

  // 下单后，该 listing 其他待回复报价全部失效（接受报价时保留被接受的那一条）。
  if (input.keepOfferId != null) {
    run("UPDATE offers SET status = 'expired', updated_at = ? WHERE listing_id = ? AND status = 'pending' AND id <> ?", now, Number(listing.id), input.keepOfferId);
  } else {
    run("UPDATE offers SET status = 'expired', updated_at = ? WHERE listing_id = ? AND status = 'pending'", now, Number(listing.id));
  }

  // 下单成功即建立 (listing, buyer, seller) 空会话，卖家可在订单详情/消息列表直接联系买家。
  // 已有会话（可能已有消息）时 INSERT OR IGNORE 保留原记录，不重置时间与已读状态。
  run(
    'INSERT OR IGNORE INTO conversations (listing_id, buyer_id, seller_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
    Number(listing.id),
    input.buyerId,
    Number(listing.seller_id),
    now,
    now,
  );

  addOrderEvent(orderId, input.actorId, input.eventType, input.eventNote);
  return { orderId, orderNo, expiresAt, feePoints, sellerReceives };
}

// ---------------------------------------------------------------------------
// 生命周期：创建、支付、取消、交接、确认、纠纷、评价
// ---------------------------------------------------------------------------

/**
 * POST /orders：买家对 active 商品发起订单（pending_payment）。
 * 返回新订单 id；路由层再用 getOrderDetail(orderId, buyerId) 组装响应。
 */
export function createOrderForBuyer(input: { buyerId: number; listingId: number }): number {
  runOrderMaintenance();
  try {
    return transaction(() => {
      const listing = getListingRow(input.listingId);
      if (!listing) throw conflict('商品不存在或已下架，无法购买');
      if (Number(listing.seller_id) === input.buyerId) throw badRequest('不能购买自己发布的商品');
      if (listing.status !== 'active') {
        const st = LISTING_STATUS_LABELS[listing.status as ListingStatus] ?? listing.status;
        throw conflict(`商品当前状态为「${st}」，无法购买`);
      }
      if (hasLiveOrderForListing(input.listingId)) throw conflict('该商品已有进行中的订单，暂时无法下单');

      const created = createPendingPaymentOrderTx({
        listing,
        buyerId: input.buyerId,
        amount: Number(listing.price_points),
        offerId: null,
        actorId: input.buyerId,
        eventType: ORDER_EVENT_TYPES.created,
        eventNote: '买家发起订单，等待支付',
      });

      const buyer = getPublicUser(input.buyerId);
      notify(
        Number(listing.seller_id),
        'order',
        '新订单待支付',
        `买家 ${buyer?.nickname ?? '同学'} 对你的商品「${listing.title}」发起了订单（订单号 ${created.orderNo}），等待买家支付，请留意后续交接通知。`,
        `/me/orders/${created.orderId}`,
      );
      return created.orderId;
    });
  } catch (err) {
    if (isUniqueConstraintError(err)) throw conflict('该商品已有进行中的订单，暂时无法下单');
    throw err;
  }
}

/**
 * POST /orders/:id/pay：买家支付，冻结积分，生成 6 位交接码。
 * 已过期：先走超时取消，再返回 409「订单已超时取消」。
 */
export function payOrder(input: { orderId: number; buyerId: number }): number {
  runOrderMaintenance();

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  if (pre.buyer_id !== input.buyerId) throw forbidden('仅买家可以支付该订单');
  if (pre.status === 'cancelled') {
    const expiredEvent = get<{ id: number }>("SELECT id FROM order_events WHERE order_id = ? AND type = 'expired' LIMIT 1", pre.id);
    if (expiredEvent) throw new HttpError(409, '订单已超时取消', 'ORDER_EXPIRED');
    throw conflict('订单已取消，无法支付');
  }
  if (pre.status !== 'pending_payment') {
    throw conflict(`当前订单状态为「${statusLabel(pre.status)}」，无法支付`);
  }
  // 极端情况：刚过 expires_at 但还没被维护任务扫到。
  if (pre.expires_at && pre.expires_at <= nowIso()) {
    runOrderMaintenance();
    const after = getOrderRowById(input.orderId);
    if (after?.status === 'cancelled') throw new HttpError(409, '订单已超时取消', 'ORDER_EXPIRED');
    if (after?.status !== 'pending_payment') throw conflict(`当前订单状态为「${statusLabel(after!.status)}」，无法支付`);
  }

  const outcome = transaction((): number => {
    const row = getOrderRowById(input.orderId);
    if (!row) throw notFound('订单不存在');
    if (row.buyer_id !== input.buyerId) throw forbidden('仅买家可以支付该订单');
    if (row.status !== 'pending_payment') {
      throw conflict(row.status === 'cancelled' ? '订单已超时取消' : `当前订单状态为「${statusLabel(row.status)}」，无法支付`);
    }
    if (row.expires_at && row.expires_at <= nowIso()) {
      // 在本事务内完成超时取消并提交；用哨兵值通知外层抛 409（事务内抛错会回滚取消结果）。
      expirePendingPaymentTx(row);
      return -1;
    }

    const balances = getPointBalances(input.buyerId);
    if (balances.available < row.amount_points) {
      const short = row.amount_points - balances.available;
      throw new HttpError(
        400,
        `可用积分不足，无法支付该订单（还差 ${short} 积分）。去每日签到或出售闲置赚取积分吧～`,
        'INSUFFICIENT_POINTS',
      );
    }

    postFreezeTransferTx(row);
    const now = nowIso();
    const handoverCode = generateHandoverCode();
    const updated = run(
      `UPDATE orders
       SET status = 'pending_handover', handover_code = ?, paid_at = ?, expires_at = NULL, updated_at = ?
       WHERE id = ? AND status = 'pending_payment'`,
      handoverCode,
      now,
      now,
      row.id,
    );
    if (updated.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');
    addOrderEventSafe(row.id, input.buyerId, ORDER_EVENT_TYPES.paid, '买家已支付，积分已冻结，等待卖家交接');

    const title = listingTitleOf(row);
    notify(
      row.seller_id,
      'order',
      '买家已支付，等待交接',
      `买家已支付订单 ${row.order_no}（${title}），${row.amount_points} 积分已冻结，等待你交接。请在约定地点与买家当面交付，并向买家索取 6 位交接码。交接地点：${row.handover_location || '双方另行约定'}。`,
      `/me/orders/${row.id}`,
    );
    return row.id;
  });

  if (outcome === -1) throw new HttpError(409, '订单已超时取消', 'ORDER_EXPIRED');
  return outcome;
}

/**
 * POST /orders/:id/cancel：买家或卖家取消 pending_payment / pending_handover 订单。
 * pending_handover 取消时把冻结积分退回买家；商品回到 active。
 */
export function cancelOrder(input: { orderId: number; actorId: number; reason?: string | null }): number {
  runOrderMaintenance();

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  if (pre.buyer_id !== input.actorId && pre.seller_id !== input.actorId) {
    throw forbidden('仅订单买卖双方可以取消订单');
  }
  const rawReason = typeof input.reason === 'string' ? input.reason.trim() : '';
  if (rawReason.length > 200) throw badRequest('取消原因不能超过 200 个字符');
  const who: 'buyer' | 'seller' = pre.buyer_id === input.actorId ? 'buyer' : 'seller';
  const actorLabel = who === 'buyer' ? '买家' : '卖家';
  const defaultReason = who === 'buyer' ? '买家取消' : '卖家取消';
  const cancelReason = rawReason || defaultReason;

  return transaction(() => {
    const row = getOrderRowById(input.orderId);
    if (!row) throw notFound('订单不存在');
    if (row.buyer_id !== input.actorId && row.seller_id !== input.actorId) throw forbidden('仅订单买卖双方可以取消订单');
    if (row.status !== 'pending_payment' && row.status !== 'pending_handover') {
      throw conflict(`当前订单状态为「${statusLabel(row.status)}」，无法取消`);
    }
    const now = nowIso();
    const wasPaid = row.status === 'pending_handover';

    if (wasPaid) postRefundTransferTx(row, `订单 ${row.order_no} 取消退款：退回买家 ${row.amount_points} 积分`);

    const updated = run(
      `UPDATE orders
       SET status = 'cancelled', cancel_reason = ?, cancelled_at = ?, expires_at = NULL,
           auto_confirm_at = NULL, updated_at = ?
       WHERE id = ? AND status IN ('pending_payment', 'pending_handover')`,
      cancelReason,
      now,
      now,
      row.id,
    );
    if (updated.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');

    // 商品回到在售状态（下单/接受报价时由本订单锁定为 reserved）。
    run("UPDATE listings SET status = 'active', updated_at = ? WHERE id = ?", now, row.listing_id);

    const customNote = rawReason && rawReason !== defaultReason ? `（原因：${rawReason}）` : '';
    const eventNote = wasPaid
      ? `${actorLabel}取消订单，已冻结的 ${row.amount_points} 积分已退回买家${customNote}`
      : `${actorLabel}取消订单${customNote}`;
    addOrderEventSafe(row.id, input.actorId, ORDER_EVENT_TYPES.cancelled, eventNote);

    const title = listingTitleOf(row);
    const otherId = who === 'buyer' ? row.seller_id : row.buyer_id;
    let content: string;
    if (wasPaid) {
      content =
        who === 'buyer'
          ? `订单 ${row.order_no}（${title}）已被买家取消，已冻结的 ${row.amount_points} 积分已退回买家，商品已重新上架。`
          : `订单 ${row.order_no}（${title}）已被卖家取消，已冻结的 ${row.amount_points} 积分已退回你的可用余额，商品已重新上架。`;
    } else {
      content = `订单 ${row.order_no}（${title}）已被${actorLabel}取消，商品已重新上架。`;
    }
    notify(otherId, 'order', `${actorLabel}取消了订单`, content, `/me/orders/${row.id}`);
    return row.id;
  });
}

/**
 * POST /orders/:id/handover：卖家输入买家持有的 6 位交接码，订单进入 pending_confirm。
 */
export function handoverOrder(input: { orderId: number; sellerId: number; code: string }): number {
  runOrderMaintenance();

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  if (pre.seller_id !== input.sellerId) throw forbidden('仅卖家可以确认交接');
  if (pre.status !== 'pending_handover') {
    throw conflict(`当前订单状态为「${statusLabel(pre.status)}」，无法确认交接`);
  }
  const code = String(input.code ?? '').trim();
  if (!code || code !== pre.handover_code) throw badRequest('交接码不正确，请与买家核对');

  return transaction(() => {
    const row = getOrderRowById(input.orderId);
    if (!row) throw notFound('订单不存在');
    if (row.seller_id !== input.sellerId) throw forbidden('仅卖家可以确认交接');
    if (row.status !== 'pending_handover') {
      throw conflict(`当前订单状态为「${statusLabel(row.status)}」，无法确认交接`);
    }
    if (!code || code !== row.handover_code) throw badRequest('交接码不正确，请与买家核对');

    const nowMs = Date.now();
    const now = new Date(nowMs).toISOString();
    const autoConfirmAt = new Date(nowMs + POINT_RULES.autoConfirmHours * 60 * 60 * 1000).toISOString();
    const updated = run(
      `UPDATE orders
       SET status = 'pending_confirm', handed_over_at = ?, auto_confirm_at = ?, updated_at = ?
       WHERE id = ? AND status = 'pending_handover'`,
      now,
      autoConfirmAt,
      now,
      row.id,
    );
    if (updated.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');
    addOrderEventSafe(row.id, input.sellerId, ORDER_EVENT_TYPES.handedOver, '卖家已确认交接');

    const title = listingTitleOf(row);
    notify(
      row.buyer_id,
      'order',
      '卖家已确认交接，请确认收货',
      `卖家已确认将「${title}」交接给你（订单 ${row.order_no}）。请检查物品无误后，在 ${POINT_RULES.autoConfirmHours} 小时内确认收货；逾期系统将自动确认。`,
      `/me/orders/${row.id}`,
    );
    return row.id;
  });
}

/**
 * 结算一个 pending_handover / pending_confirm 订单：release 流水、订单→completed、
 * listing→sold、订单事件、双方通知。必须在事务内调用。
 */
function settleOrderTx(row: OrderRow, actorId: number | null, auto: boolean): void {
  const now = nowIso();
  postReleaseTransferTx(row);
  const updated = run(
    `UPDATE orders
     SET status = 'completed', confirmed_at = ?, auto_confirm_at = NULL, expires_at = NULL, updated_at = ?
     WHERE id = ? AND status IN ('pending_handover', 'pending_confirm')`,
    now,
    now,
    row.id,
  );
  if (updated.changes !== 1) throw conflict('订单状态已发生变化，请重试');
  run("UPDATE listings SET status = 'sold', sold_at = ?, updated_at = ? WHERE id = ?", now, now, row.listing_id);

  const title = listingTitleOf(row);
  const feeText = row.fee_points > 0 ? `（已扣除平台手续费 ${row.fee_points} 积分）` : '';
  addOrderEventSafe(
    row.id,
    actorId,
    auto ? ORDER_EVENT_TYPES.autoCompleted : ORDER_EVENT_TYPES.completed,
    auto ? '买家超时未确认，系统自动确认收货，积分已结算给卖家' : '买家确认收货，订单完成，积分已结算给卖家',
  );

  notify(
    row.seller_id,
    'order',
    auto ? '订单已自动确认完成，积分已到账' : '订单已完成，积分已到账',
    `订单 ${row.order_no}（${title}）已完成，${row.seller_receives} 积分已结算到你的可用余额${feeText}。`,
    `/me/orders/${row.id}`,
  );
  notify(
    row.buyer_id,
    'order',
    auto ? '订单已自动确认完成' : '订单已完成，欢迎评价',
    auto
      ? `订单 ${row.order_no}（${title}）超过 ${POINT_RULES.autoConfirmHours} 小时未确认，系统已自动确认收货，积分已结算给卖家。感谢你的信任，欢迎评价。`
      : `订单 ${row.order_no}（${title}）已确认收货，交易完成。感谢你的信任，快来给卖家一个评价吧。`,
    `/me/orders/${row.id}`,
  );
}

/**
 * POST /orders/:id/confirm：买家确认收货并结算。
 * 幂等：订单已是 completed 时直接返回当前订单（不重复结算）；其余非允许状态 409。
 */
export function confirmOrder(input: { orderId: number; buyerId: number }): number {
  runOrderMaintenance();

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  if (pre.buyer_id !== input.buyerId) throw forbidden('仅买家可以确认收货');
  if (pre.status === 'completed') return pre.id;
  if (pre.status !== 'pending_handover' && pre.status !== 'pending_confirm') {
    throw conflict(`当前订单状态为「${statusLabel(pre.status)}」，无法确认收货`);
  }

  return transaction(() => {
    const row = getOrderRowById(input.orderId);
    if (!row) throw notFound('订单不存在');
    if (row.buyer_id !== input.buyerId) throw forbidden('仅买家可以确认收货');
    if (row.status === 'completed') return row.id; // 幂等：不重复 release
    if (row.status !== 'pending_handover' && row.status !== 'pending_confirm') {
      throw conflict(`当前订单状态为「${statusLabel(row.status)}」，无法确认收货`);
    }
    settleOrderTx(row, input.buyerId, false);
    return row.id;
  });
}

/**
 * POST /orders/:id/dispute：买家或卖家在 pending_handover / pending_confirm 发起售后纠纷。
 */
export function createOrderDispute(input: {
  orderId: number;
  applicantId: number;
  reason: string;
  description?: string | null;
}): number {
  runOrderMaintenance();

  const reason = String(input.reason ?? '').trim();
  const description = typeof input.description === 'string' ? input.description.trim() : '';
  if (reason.length < 2 || reason.length > 50) throw badRequest('纠纷原因需为 2–50 个字符');
  if (description.length > 1000) throw badRequest('纠纷说明不能超过 1000 个字符');

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  if (pre.buyer_id !== input.applicantId && pre.seller_id !== input.applicantId) {
    throw forbidden('仅订单买卖双方可以发起售后纠纷');
  }
  if (pre.status === 'disputed') throw conflict('该订单已有进行中的纠纷');
  if (pre.status !== 'pending_handover' && pre.status !== 'pending_confirm') {
    throw conflict(`当前订单状态为「${statusLabel(pre.status)}」，无法发起售后纠纷`);
  }

  return transaction(() => {
    const row = getOrderRowById(input.orderId);
    if (!row) throw notFound('订单不存在');
    if (row.buyer_id !== input.applicantId && row.seller_id !== input.applicantId) {
      throw forbidden('仅订单买卖双方可以发起售后纠纷');
    }
    if (row.status === 'disputed') throw conflict('该订单已有进行中的纠纷');
    if (row.status !== 'pending_handover' && row.status !== 'pending_confirm') {
      throw conflict(`当前订单状态为「${statusLabel(row.status)}」，无法发起售后纠纷`);
    }
    const existing = get<{ id: number }>('SELECT id FROM disputes WHERE order_id = ? LIMIT 1', row.id);
    if (existing) throw conflict('该订单已有进行中的纠纷');

    const now = nowIso();
    const inserted = run(
      "INSERT INTO disputes (order_id, applicant_id, reason, description, status, created_at) VALUES (?, ?, ?, ?, 'open', ?)",
      row.id,
      input.applicantId,
      reason,
      description,
      now,
    );
    // 进入纠纷后暂停自动确认计时，等待管理员裁决。
    const updated = run(
      "UPDATE orders SET status = 'disputed', auto_confirm_at = NULL, updated_at = ? WHERE id = ? AND status IN ('pending_handover', 'pending_confirm')",
      now,
      row.id,
    );
    if (updated.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');

    const isBuyer = row.buyer_id === input.applicantId;
    const roleLabel = isBuyer ? '买家' : '卖家';
    const otherId = isBuyer ? row.seller_id : row.buyer_id;
    const title = listingTitleOf(row);
    addOrderEventSafe(row.id, input.applicantId, ORDER_EVENT_TYPES.disputed, `${roleLabel}发起售后纠纷：${reason}`);
    notify(
      otherId,
      'dispute',
      `${roleLabel}发起了售后纠纷`,
      `订单 ${row.order_no}（${title}）的${roleLabel}发起了售后纠纷：${reason}。订单已进入纠纷处理，请等待管理员介入。`,
      `/me/orders/${row.id}`,
    );
    notifyAdmins(
      'dispute',
      '有新的售后纠纷待处理',
      `订单 ${row.order_no}（${title}）的${roleLabel}发起售后纠纷：${reason}${description ? `。补充说明：${description.slice(0, 120)}` : ''}。纠纷编号 #${inserted.lastInsertRowid}。`,
      '/admin/disputes',
    );
    return row.id;
  });
}

/**
 * POST /orders/:id/reviews：已完成订单的买卖双方互评（每人每单一次）。
 * 返回新评价 id；路由层用 findReview(orderId, reviewerId) 组装 Review 响应。
 */
export function createOrderReview(input: {
  orderId: number;
  reviewerId: number;
  rating: number;
  content?: string | null;
  tags?: string[] | null;
}): number {
  runOrderMaintenance();

  const rating = Number(input.rating);
  if (!Number.isInteger(rating) || rating < 1 || rating > 5) throw badRequest('评分需为 1–5 的整数');
  const content = typeof input.content === 'string' ? input.content.trim() : '';
  if (content.length > 500) throw badRequest('评价内容不能超过 500 个字符');
  let tags: string[] = [];
  if (input.tags !== undefined && input.tags !== null) {
    if (!Array.isArray(input.tags)) throw badRequest('评价标签格式不正确');
    if (input.tags.length > 5) throw badRequest('评价标签最多 5 个');
    tags = [...new Set(input.tags.map((t) => String(t ?? '').trim()).filter(Boolean))];
  }

  const pre = getOrderRowById(input.orderId);
  if (!pre) throw notFound('订单不存在');
  const isBuyer = pre.buyer_id === input.reviewerId;
  const isSeller = pre.seller_id === input.reviewerId;
  if (!isBuyer && !isSeller) throw forbidden('仅订单买卖双方可以评价');
  if (pre.status !== 'completed') throw conflict('订单完成后才能评价');
  const existingPre = get<{ id: number }>('SELECT id FROM reviews WHERE order_id = ? AND reviewer_id = ?', pre.id, input.reviewerId);
  if (existingPre) throw conflict('你已评价过该订单');

  try {
    return transaction(() => {
      const row = getOrderRowById(input.orderId);
      if (!row) throw notFound('订单不存在');
      if (row.status !== 'completed') throw conflict('订单完成后才能评价');
      const reviewerIsBuyer = row.buyer_id === input.reviewerId;
      const reviewerIsSeller = row.seller_id === input.reviewerId;
      if (!reviewerIsBuyer && !reviewerIsSeller) throw forbidden('仅订单买卖双方可以评价');
      const existing = get<{ id: number }>('SELECT id FROM reviews WHERE order_id = ? AND reviewer_id = ?', row.id, input.reviewerId);
      if (existing) throw conflict('你已评价过该订单');

      const revieweeId = reviewerIsBuyer ? row.seller_id : row.buyer_id;
      const role: 'buyer_to_seller' | 'seller_to_buyer' = reviewerIsBuyer ? 'buyer_to_seller' : 'seller_to_buyer';
      const now = nowIso();
      const inserted = run(
        `INSERT INTO reviews (order_id, reviewer_id, reviewee_id, role, rating, content, tags, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
        row.id,
        input.reviewerId,
        revieweeId,
        role,
        rating,
        content,
        JSON.stringify(tags),
        now,
      );

      const reviewer = getPublicUser(input.reviewerId);
      const preview = content ? `：${content.length > 60 ? `${content.slice(0, 60)}…` : content}` : '。';
      notify(
        revieweeId,
        'review',
        '收到新评价',
        `${reviewer?.nickname ?? '对方'} 在订单 ${row.order_no} 中给了你 ${rating} 星评价${preview}`,
        `/me/orders/${row.id}`,
      );
      return inserted.lastInsertRowid;
    });
  } catch (err) {
    if (isUniqueConstraintError(err)) throw conflict('你已评价过该订单');
    throw err;
  }
}

// ---------------------------------------------------------------------------
// 超时 / 自动确认维护
// ---------------------------------------------------------------------------

/** 超时未支付：订单→cancelled，listing→active，事件 + 通知双方。必须在事务内调用。 */
function expirePendingPaymentTx(row: OrderRow): void {
  const now = nowIso();
  const updated = run(
    `UPDATE orders
     SET status = 'cancelled', cancel_reason = ?, cancelled_at = ?, expires_at = NULL, updated_at = ?
     WHERE id = ? AND status = 'pending_payment'`,
    '超时未支付，系统自动取消',
    now,
    now,
    row.id,
  );
  if (updated.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');
  run("UPDATE listings SET status = 'active', updated_at = ? WHERE id = ?", now, row.listing_id);

  const title = listingTitleOf(row);
  addOrderEventSafe(row.id, null, ORDER_EVENT_TYPES.expired, '订单超时未支付，系统自动取消');
  notify(
    row.buyer_id,
    'order',
    '订单已超时取消',
    `订单 ${row.order_no}（${title}）超过 ${POINT_RULES.payTimeoutMinutes} 分钟未支付，已自动取消，积分未扣除。商品已重新上架，欢迎再次选购。`,
    `/me/orders/${row.id}`,
  );
  notify(
    row.seller_id,
    'order',
    '买家超时未支付，订单已自动取消',
    `订单 ${row.order_no}（${title}）因买家超时未支付已自动取消，商品已重新上架。`,
    `/me/orders/${row.id}`,
  );
}

/**
 * 维护任务：
 *  1) 自动取消已过 expires_at 的 pending_payment 订单（通知双方，listing 回到 active）；
 *  2) 自动完成已过 auto_confirm_at 的 pending_confirm 订单（正常结算 + 通知 + 事件）。
 * 每笔订单单独一个事务，并二次校验状态，重复调用/并发调用不会重复处理。
 */
export function runOrderMaintenance(): { expired: number; autoCompleted: number } {
  let expired = 0;
  let autoCompleted = 0;

  const expiredIds = all<{ id: number }>(
    "SELECT id FROM orders WHERE status = 'pending_payment' AND expires_at IS NOT NULL AND expires_at <= ? ORDER BY id ASC",
    nowIso(),
  );
  for (const { id } of expiredIds) {
    try {
      const did = transaction(() => {
        const row = getOrderRowById(id);
        if (!row || row.status !== 'pending_payment' || !row.expires_at || row.expires_at > nowIso()) return false;
        expirePendingPaymentTx(row);
        return true;
      });
      if (did) expired += 1;
    } catch (err) {
      console.error(`[orders] 自动取消超时订单 #${id} 失败`, err);
    }
  }

  const autoIds = all<{ id: number }>(
    "SELECT id FROM orders WHERE status = 'pending_confirm' AND auto_confirm_at IS NOT NULL AND auto_confirm_at <= ? ORDER BY id ASC",
    nowIso(),
  );
  for (const { id } of autoIds) {
    try {
      const did = transaction(() => {
        const row = getOrderRowById(id);
        if (!row || row.status !== 'pending_confirm' || !row.auto_confirm_at || row.auto_confirm_at > nowIso()) return false;
        settleOrderTx(row, null, true);
        return true;
      });
      if (did) autoCompleted += 1;
    } catch (err) {
      console.error(`[orders] 自动确认订单 #${id} 失败`, err);
    }
  }

  return { expired, autoCompleted };
}

/**
 * 启动自动维护定时器（默认每 20 秒）。返回 timer 并 unref，避免阻止进程退出。
 * 启动时先跑一次，随后按 intervalMs 周期执行；单次异常不会中断定时器。
 */
export function startOrderMaintenance(intervalMs = 20_000): NodeJS.Timeout {
  const safeRun = (): void => {
    try {
      runOrderMaintenance();
    } catch (err) {
      console.error('[orders] 订单自动维护执行失败', err);
    }
  };
  safeRun();
  const timer = setInterval(safeRun, intervalMs);
  timer.unref?.();
  return timer;
}

// ---------------------------------------------------------------------------
// 管理员纠纷仲裁（由 admin 路由调用；audit log 由 admin 路由写）
// ---------------------------------------------------------------------------

export interface ResolveDisputeArgs {
  disputeId: number;
  resolution: 'refund' | 'release';
  note: string;
  adminId: number;
}

/**
 * 管理员裁决纠纷（refund / release）：
 *  - 校验 dispute 为 open、order 为 disputed；
 *  - refund：refund 流水（冻结→买家可用）、订单→refunded、listing→active、dispute→resolved_refund；
 *  - release：release 流水（正常结算）、订单→completed、listing→sold、dispute→resolved_release；
 *  - 写 order_event，通知买卖双方；不写 audit_logs。
 */
export function resolveDisputeAsAdmin(args: ResolveDisputeArgs): { orderId: number; status: 'refunded' | 'completed' } {
  if (!args || (args.resolution !== 'refund' && args.resolution !== 'release')) {
    throw badRequest('仲裁结果不合法，应为 refund 或 release');
  }
  const resolution = args.resolution;
  const note = String(args.note ?? '').trim();
  if (!note) throw badRequest('处理说明不能为空');
  const disputeId = Number(args.disputeId);
  const adminId = Number(args.adminId);
  if (!Number.isInteger(disputeId) || disputeId <= 0) throw badRequest('纠纷 ID 不合法');
  if (!Number.isInteger(adminId) || adminId <= 0) throw badRequest('管理员 ID 不合法');

  return transaction(() => {
    const dispute = get<any>('SELECT * FROM disputes WHERE id = ?', disputeId);
    if (!dispute) throw notFound('纠纷记录不存在');
    if (dispute.status !== 'open') throw conflict('该纠纷已处理，请勿重复操作');

    const order = getOrderRowById(Number(dispute.order_id));
    if (!order) throw notFound('订单不存在');
    if (order.status !== 'disputed') throw conflict('订单当前状态不是纠纷处理中，无法裁决');

    const now = nowIso();
    const title = listingTitleOf(order);

    if (resolution === 'refund') {
      postRefundTransferTx(order, `订单 ${order.order_no} 纠纷仲裁退款：退回买家 ${order.amount_points} 积分`);
      const updatedOrder = run(
        `UPDATE orders
         SET status = 'refunded', cancelled_at = ?, cancel_reason = ?, auto_confirm_at = NULL, expires_at = NULL, updated_at = ?
         WHERE id = ? AND status = 'disputed'`,
        now,
        '纠纷仲裁退款',
        now,
        order.id,
      );
      if (updatedOrder.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');
      run("UPDATE listings SET status = 'active', updated_at = ? WHERE id = ?", now, order.listing_id);

      const updatedDispute = run(
        "UPDATE disputes SET status = 'resolved_refund', resolution_note = ?, resolved_by = ?, resolved_at = ? WHERE id = ? AND status = 'open'",
        note,
        adminId,
        now,
        disputeId,
      );
      if (updatedDispute.changes !== 1) throw conflict('该纠纷已处理，请勿重复操作');

      addOrderEventSafe(order.id, adminId, ORDER_EVENT_TYPES.disputeRefunded, `管理员仲裁退款：${note}`);
      notify(
        order.buyer_id,
        'dispute',
        '纠纷处理结果：已退款',
        `管理员已完成订单 ${order.order_no}（${title}）的纠纷处理：${note}。${order.amount_points} 积分已退回你的可用余额，商品已重新上架。`,
        `/me/orders/${order.id}`,
      );
      notify(
        order.seller_id,
        'dispute',
        '纠纷处理结果：已退款给买家',
        `管理员已完成订单 ${order.order_no}（${title}）的纠纷处理：${note}。订单款项 ${order.amount_points} 积分已退回买家，商品已重新上架。`,
        `/me/orders/${order.id}`,
      );
      return { orderId: order.id, status: 'refunded' as const };
    }

    // release：按正常流程结算（buyer frozen → seller available + system fee）。
    postReleaseTransferTx(order);
    const updatedOrder = run(
      `UPDATE orders
       SET status = 'completed', confirmed_at = ?, auto_confirm_at = NULL, expires_at = NULL, updated_at = ?
       WHERE id = ? AND status = 'disputed'`,
      now,
      now,
      order.id,
    );
    if (updatedOrder.changes !== 1) throw conflict('订单状态已发生变化，请刷新后重试');
    run("UPDATE listings SET status = 'sold', sold_at = ?, updated_at = ? WHERE id = ?", now, now, order.listing_id);

    const updatedDispute = run(
      "UPDATE disputes SET status = 'resolved_release', resolution_note = ?, resolved_by = ?, resolved_at = ? WHERE id = ? AND status = 'open'",
      note,
      adminId,
      now,
      disputeId,
    );
    if (updatedDispute.changes !== 1) throw conflict('该纠纷已处理，请勿重复操作');

    const feeText = order.fee_points > 0 ? `（已扣除平台手续费 ${order.fee_points} 积分）` : '';
    addOrderEventSafe(order.id, adminId, ORDER_EVENT_TYPES.disputeReleased, `管理员仲裁放款：${note}`);
    notify(
      order.buyer_id,
      'dispute',
      '纠纷处理结果：已放款给卖家',
      `管理员已完成订单 ${order.order_no}（${title}）的纠纷处理：${note}。订单款项已按正常流程结算给卖家。`,
      `/me/orders/${order.id}`,
    );
    notify(
      order.seller_id,
      'dispute',
      '纠纷处理结果：积分已到账',
      `管理员已完成订单 ${order.order_no}（${title}）的纠纷处理：${note}。${order.seller_receives} 积分已结算到你的可用余额${feeText}。`,
      `/me/orders/${order.id}`,
    );
    return { orderId: order.id, status: 'completed' as const };
  });
}
