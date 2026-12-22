/**
 * Canonical response serializers. Routes should use these helpers so that every
 * endpoint returns the exact shapes declared in shared/types.ts.
 */
import { all, get, parseJsonArray } from './db';
import { getPointBalances } from './ledger';
import type {
  Category,
  Dispute,
  Listing,
  ListingDetail,
  MeUser,
  OrderDetail,
  OrderEvent,
  OrderSummary,
  PublicUser,
  Review,
} from '../shared/types';

export function serializeCategory(row: any): Category {
  return {
    id: Number(row.id),
    slug: String(row.slug),
    name: String(row.name),
    icon: String(row.icon || 'Package'),
    description: String(row.description || ''),
    ...(row.sort_order !== undefined ? { sortOrder: Number(row.sort_order) } : {}),
    ...(row.listing_count !== undefined ? { listingCount: Number(row.listing_count) } : {}),
  };
}

export function getCategoryById(id: number): Category | null {
  const row = get('SELECT * FROM categories WHERE id = ?', id);
  return row ? serializeCategory(row) : null;
}

export function getCategoriesWithCounts(): Category[] {
  const rows = all(
    `SELECT c.*, (SELECT COUNT(*) FROM listings l WHERE l.category_id = c.id AND l.status = 'active') AS listing_count
     FROM categories c ORDER BY c.sort_order ASC, c.id ASC`,
  );
  return rows.map(serializeCategory);
}

/** Public profile: never exposes student number, real name or login id. */
export function getPublicUser(id: number): PublicUser | null {
  const row = get<any>(
    `SELECT u.*,
       (SELECT COALESCE(AVG(r.rating), 0) FROM reviews r WHERE r.reviewee_id = u.id) AS rating_avg,
       (SELECT COUNT(*) FROM reviews r WHERE r.reviewee_id = u.id) AS rating_count,
       (SELECT COUNT(*) FROM orders o WHERE (o.buyer_id = u.id OR o.seller_id = u.id) AND o.status = 'completed') AS completed_deals,
       (SELECT COUNT(*) FROM follows f WHERE f.following_id = u.id) AS follower_count,
       (SELECT COUNT(*) FROM follows f WHERE f.follower_id = u.id) AS following_count
     FROM users u WHERE u.id = ?`,
    id,
  );
  if (!row) return null;
  return {
    id: Number(row.id),
    nickname: String(row.nickname),
    avatarColor: String(row.avatar_color || '#9b1c2c'),
    school: String(row.school || ''),
    degree: String(row.degree || ''),
    grade: String(row.grade || ''),
    campus: String(row.campus || ''),
    bio: String(row.bio || ''),
    verified: row.role === 'student' && Boolean(row.student_no),
    createdAt: String(row.created_at),
    ratingAvg: Math.round(Number(row.rating_avg || 0) * 10) / 10,
    ratingCount: Number(row.rating_count || 0),
    completedDeals: Number(row.completed_deals || 0),
    followerCount: Number(row.follower_count || 0),
    followingCount: Number(row.following_count || 0),
  };
}

export function getPublicUsers(ids: number[]): Map<number, PublicUser> {
  const map = new Map<number, PublicUser>();
  for (const id of new Set(ids)) {
    const user = getPublicUser(id);
    if (user) map.set(id, user);
  }
  return map;
}

export function getMeUser(id: number): MeUser | null {
  const row = get<any>('SELECT * FROM users WHERE id = ?', id);
  if (!row) return null;
  const pub = getPublicUser(id);
  if (!pub) return null;
  const points = getPointBalances(id);
  return {
    ...pub,
    studentNo: String(row.student_no || ''),
    name: String(row.name),
    loginId: String(row.login_id),
    role: row.role === 'admin' ? 'admin' : 'student',
    status: row.status === 'disabled' ? 'disabled' : 'active',
    points,
  };
}

export function getListingRow(id: number): any | null {
  return get('SELECT * FROM listings WHERE id = ?', id) ?? null;
}

/** Turn a raw `listings` row into the full Listing contract shape. */
export function serializeListing(row: any, viewerId: number | null = null): Listing {
  const images = all<{ url: string }>('SELECT url FROM listing_images WHERE listing_id = ? ORDER BY sort_order ASC, id ASC', row.id).map(
    (r) => r.url,
  );
  const category =
    getCategoryById(Number(row.category_id)) ??
    ({ id: Number(row.category_id), slug: 'other', name: '其他', icon: 'Package', description: '' } as Category);
  const seller = getPublicUser(Number(row.seller_id));
  if (!seller) throw new Error(`listing ${row.id} has missing seller ${row.seller_id}`);
  let isFavorite = false;
  let favoritedAt: string | null = null;
  if (viewerId) {
    const fav = get<{ created_at: string }>('SELECT created_at FROM favorites WHERE user_id = ? AND listing_id = ?', viewerId, row.id);
    if (fav) {
      isFavorite = true;
      favoritedAt = fav.created_at;
    }
  }
  return {
    id: Number(row.id),
    sellerId: Number(row.seller_id),
    title: String(row.title),
    description: String(row.description),
    categoryId: Number(row.category_id),
    category,
    condition: row.condition,
    pricePoints: Number(row.price_points),
    originalPrice: row.original_price == null ? null : Number(row.original_price),
    campus: row.campus,
    tradeMethod: row.trade_method,
    pickupLocation: String(row.pickup_location || ''),
    negotiable: Boolean(row.negotiable),
    tags: parseJsonArray(row.tags),
    status: row.status,
    rejectReason: row.reject_reason ?? null,
    viewCount: Number(row.view_count || 0),
    favoriteCount: Number(row.favorite_count || 0),
    createdAt: String(row.created_at),
    updatedAt: String(row.updated_at),
    publishedAt: row.published_at ?? null,
    soldAt: row.sold_at ?? null,
    images,
    seller,
    isFavorite,
    favoritedAt,
  };
}

export function serializeListingRows(rows: any[], viewerId: number | null = null): Listing[] {
  return rows.map((row) => serializeListing(row, viewerId));
}

export function getListingDetail(listingId: number, viewerId: number | null = null): ListingDetail | null {
  const row = getListingRow(listingId);
  if (!row) return null;
  const base = serializeListing(row, viewerId);
  let isFollowingSeller = false;
  if (viewerId && viewerId !== base.sellerId) {
    isFollowingSeller = Boolean(
      get('SELECT 1 AS ok FROM follows WHERE follower_id = ? AND following_id = ?', viewerId, base.sellerId),
    );
  }
  const offersCount = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM offers WHERE listing_id = ? AND status = 'pending'", listingId)?.c ?? 0,
  );
  return {
    ...base,
    isSeller: viewerId === base.sellerId,
    isFollowingSeller,
    offersCount,
  };
}

// ---------------------------------------------------------------------------
// Reviews & disputes
// ---------------------------------------------------------------------------

export function serializeReview(row: any, withReviewer = true): Review {
  return {
    id: Number(row.id),
    orderId: Number(row.order_id),
    reviewerId: Number(row.reviewer_id),
    revieweeId: Number(row.reviewee_id),
    role: row.role,
    rating: Number(row.rating),
    content: String(row.content || ''),
    tags: parseJsonArray(row.tags),
    createdAt: String(row.created_at),
    ...(row.listing_title ? { listingTitle: String(row.listing_title) } : {}),
    ...(withReviewer ? { reviewer: getPublicUser(Number(row.reviewer_id)) ?? undefined } : {}),
  };
}

export function findReview(orderId: number, reviewerId: number): Review | null {
  const row = get<any>(
    `SELECT r.*, l.title AS listing_title
     FROM reviews r
     JOIN orders o ON o.id = r.order_id
     JOIN listings l ON l.id = o.listing_id
     WHERE r.order_id = ? AND r.reviewer_id = ?`,
    orderId,
    reviewerId,
  );
  return row ? serializeReview(row) : null;
}

export function getReviewsForUser(revieweeId: number, limit = 30): Review[] {
  const rows = all<any>(
    `SELECT r.*, l.title AS listing_title
     FROM reviews r
     JOIN orders o ON o.id = r.order_id
     JOIN listings l ON l.id = o.listing_id
     WHERE r.reviewee_id = ?
     ORDER BY r.created_at DESC, r.id DESC
     LIMIT ?`,
    revieweeId,
    limit,
  );
  return rows.map((row) => serializeReview(row));
}

export function serializeDispute(row: any): Dispute {
  return {
    id: Number(row.id),
    orderId: Number(row.order_id),
    applicantId: Number(row.applicant_id),
    applicantName: row.applicant_name ?? undefined,
    reason: String(row.reason),
    description: String(row.description || ''),
    status: row.status,
    resolutionNote: row.resolution_note ?? null,
    resolvedBy: row.resolved_by == null ? null : Number(row.resolved_by),
    createdAt: String(row.created_at),
    resolvedAt: row.resolved_at ?? null,
  };
}

export function getDisputeByOrderId(orderId: number): Dispute | null {
  const row = get<any>(
    `SELECT d.*, u.nickname AS applicant_name
     FROM disputes d LEFT JOIN users u ON u.id = d.applicant_id
     WHERE d.order_id = ?`,
    orderId,
  );
  return row ? serializeDispute(row) : null;
}

// ---------------------------------------------------------------------------
// Orders
// ---------------------------------------------------------------------------

export function serializeOrderSummary(order: any, viewerId: number | null): OrderSummary {
  const listingRow = getListingRow(Number(order.listing_id));
  if (!listingRow) throw new Error(`order ${order.id} references a missing listing`);
  const listing = serializeListing(listingRow, viewerId);
  const buyer = getPublicUser(Number(order.buyer_id));
  const seller = getPublicUser(Number(order.seller_id));
  if (!buyer || !seller) throw new Error(`order ${order.id} has a missing participant`);
  const myReview = viewerId ? findReview(Number(order.id), viewerId) : null;
  const isParticipant = viewerId != null && (viewerId === Number(order.buyer_id) || viewerId === Number(order.seller_id));
  return {
    id: Number(order.id),
    orderNo: String(order.order_no),
    status: order.status,
    listing,
    buyer,
    seller,
    amountPoints: Number(order.amount_points),
    feePoints: Number(order.fee_points),
    sellerReceives: Number(order.seller_receives),
    offerId: order.offer_id == null ? null : Number(order.offer_id),
    createdAt: String(order.created_at),
    updatedAt: String(order.updated_at),
    paidAt: order.paid_at ?? null,
    handedOverAt: order.handed_over_at ?? null,
    confirmedAt: order.confirmed_at ?? null,
    cancelledAt: order.cancelled_at ?? null,
    expiresAt: order.expires_at ?? null,
    autoConfirmAt: order.auto_confirm_at ?? null,
    role: viewerId != null && viewerId === Number(order.buyer_id) ? 'buyer' : 'seller',
    myReview,
    canReview: order.status === 'completed' && isParticipant && !myReview,
  };
}

export function getOrderSummaryById(orderId: number, viewerId: number | null): OrderSummary | null {
  const row = get('SELECT * FROM orders WHERE id = ?', orderId);
  return row ? serializeOrderSummary(row, viewerId) : null;
}

export function serializeOrderSummaries(rows: any[], viewerId: number | null): OrderSummary[] {
  return rows.map((row) => serializeOrderSummary(row, viewerId));
}

export function getOrderDetail(orderId: number, viewerId: number | null): OrderDetail | null {
  const order = get<any>('SELECT * FROM orders WHERE id = ?', orderId);
  if (!order) return null;
  const summary = serializeOrderSummary(order, viewerId);
  const eventsRows = all<any>(
    `SELECT e.*, u.nickname AS actor_name
     FROM order_events e LEFT JOIN users u ON u.id = e.actor_id
     WHERE e.order_id = ? ORDER BY e.id ASC`,
    orderId,
  );
  const events: OrderEvent[] = eventsRows.map((e) => ({
    id: Number(e.id),
    orderId: Number(e.order_id),
    actorId: e.actor_id == null ? null : Number(e.actor_id),
    actorName: e.actor_name ?? null,
    type: String(e.type),
    note: String(e.note),
    createdAt: String(e.created_at),
  }));
  const dispute = getDisputeByOrderId(orderId);
  let otherReview: Review | null = null;
  if (viewerId === Number(order.buyer_id)) {
    const row = get<any>(
      `SELECT r.*, l.title AS listing_title FROM reviews r
       JOIN orders o ON o.id = r.order_id JOIN listings l ON l.id = o.listing_id
       WHERE r.order_id = ? AND r.reviewer_id = ?`,
      orderId,
      order.seller_id,
    );
    otherReview = row ? serializeReview(row) : null;
  } else if (viewerId === Number(order.seller_id)) {
    const row = get<any>(
      `SELECT r.*, l.title AS listing_title FROM reviews r
       JOIN orders o ON o.id = r.order_id JOIN listings l ON l.id = o.listing_id
       WHERE r.order_id = ? AND r.reviewer_id = ?`,
      orderId,
      order.buyer_id,
    );
    otherReview = row ? serializeReview(row) : null;
  }
  return {
    ...summary,
    handoverCode: viewerId != null && viewerId === Number(order.buyer_id) ? order.handover_code ?? null : null,
    handoverLocation: String(order.handover_location || ''),
    cancelReason: order.cancel_reason ?? null,
    events,
    dispute,
    otherReview,
  };
}
