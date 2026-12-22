/**
 * 目录、商品、求购、用户主页与收藏路由（backend-catalog）
 *
 *   GET    /api/meta
 *   GET    /api/home
 *   POST   /api/upload
 *   GET    /api/listings
 *   GET    /api/listings/:id
 *   POST   /api/listings
 *   PATCH  /api/listings/:id
 *   POST   /api/listings/:id/off-shelf
 *   POST   /api/listings/:id/relist
 *   DELETE /api/listings/:id
 *   POST   /api/listings/:id/favorite
 *   GET    /api/me/listings
 *   GET    /api/me/favorites
 *   GET    /api/users/:id
 *   POST   /api/users/:id/follow
 *   GET    /api/wanted
 *   POST   /api/wanted
 *   PATCH  /api/wanted/:id
 *   DELETE /api/wanted/:id
 *   GET    /api/me/wanted
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { Router, type Request } from 'express';
import multer from 'multer';
import { getAuthUser, optionalAuth, requireAuth } from '../auth';
import { all, get, nowIso, parseJsonArray, resolveUploadDir, run, transaction } from '../db';
import { badRequest, conflict, forbidden, HttpError, notFound, pagination, queryStr } from '../http';
import {
  getCategoriesWithCounts,
  getCategoryById,
  getListingDetail,
  getListingRow,
  getPublicUser,
  getReviewsForUser,
  serializeListingRows,
} from '../presenters';
import { notifyAdmins } from '../services/helpers';
import {
  CAMPUSES,
  CONDITIONS,
  DEGREES,
  GRADES,
  GRADUATION_TAG,
  LISTING_STATUSES,
  PICKUP_SPOTS,
  POINT_RULES,
  SCHOOLS,
  SORT_OPTIONS,
  TRADE_METHODS,
  TRADE_METHOD_LABELS,
  WANTED_STATUSES,
  type Campus,
  type Condition,
  type TradeMethod,
} from '../../shared/constants';
import type {
  HomeResponse,
  ListingDetailResponse,
  ListingListResponse,
  MetaResponse,
  MyListingsResponse,
  UserProfileResponse,
  WantedPost,
} from '../../shared/types';
import {
  bodyObject,
  boolValue,
  enumValue,
  escapeLike,
  getCategoryIdBySlug,
  hasOwn,
  nullableIntInRange,
  optionalText,
  parseImagesInput,
  parseListingAction,
  parseTagsInput,
  requiredText,
  routeId,
  serializeAnnouncement,
  serializeWantedRows,
  type Body,
} from './catalog-helpers';

const router = Router();

const EDITABLE_LISTING_STATUSES = ['draft', 'rejected', 'off_shelf', 'active'] as const;
const PRIVATE_LISTING_STATUSES = new Set<string>(['draft', 'pending', 'rejected', 'off_shelf']);

const SORT_SQL: Record<string, string> = {
  latest: 'COALESCE(l.published_at, l.created_at) DESC, l.created_at DESC, l.id DESC',
  price_asc: 'l.price_points ASC, l.created_at DESC, l.id DESC',
  price_desc: 'l.price_points DESC, l.created_at DESC, l.id DESC',
  popular: '(l.view_count + l.favorite_count * 5) DESC, l.created_at DESC, l.id DESC',
};

/** Current viewer id from optionalAuth/requireAuth, or null for anonymous. */
function viewerId(req: Request): number | null {
  return req.user?.id ?? null;
}

/** Query-string integer filter: `null` when missing or not a finite number. */
function queryNumber(raw: string): number | null {
  if (raw === '') return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) return null;
  return Math.trunc(n);
}

function imageUrlsForListing(listingId: number): string[] {
  return all<{ url: string }>(
    'SELECT url FROM listing_images WHERE listing_id = ? ORDER BY sort_order ASC, id ASC',
    listingId,
  ).map((r) => r.url);
}

// ---------------------------------------------------------------------------
// Upload configuration (multer, memory storage → random name on disk)
// ---------------------------------------------------------------------------
const IMAGE_MIME_TO_EXT: Record<string, string> = {
  'image/jpeg': '.jpg',
  'image/png': '.png',
  'image/webp': '.webp',
  'image/gif': '.gif',
};
const IMAGE_EXT_TO_MIME: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
};

/**
 * Validate an uploaded file by MIME type AND by its (whitelisted) filename
 * extension. Returns the safe canonical extension to use on disk, or null.
 */
function safeImageExtension(file: Express.Multer.File): string | null {
  const mime = String(file.mimetype || '').split(';')[0].trim().toLowerCase();
  const canonical = IMAGE_MIME_TO_EXT[mime];
  if (!canonical) return null;
  const original = String(file.originalname || '');
  const dot = original.lastIndexOf('.');
  const extension = dot >= 0 ? original.slice(dot).toLowerCase() : '';
  const extensionMime = IMAGE_EXT_TO_MIME[extension];
  if (!extensionMime || extensionMime !== mime) return null;
  return canonical;
}

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: POINT_RULES.maxImageMb * 1024 * 1024, files: 1 },
  fileFilter: (_req, file, cb) => {
    if (safeImageExtension(file)) {
      cb(null, true);
    } else {
      cb(new HttpError(400, '仅支持 JPG、PNG、WebP 或 GIF 格式的图片', 'INVALID_FILE_TYPE'));
    }
  },
});

// ---------------------------------------------------------------------------
// GET /api/meta
// ---------------------------------------------------------------------------
router.get('/meta', (_req, res) => {
  const meta: MetaResponse = {
    campuses: [...CAMPUSES],
    schools: [...SCHOOLS],
    degrees: [...DEGREES],
    grades: [...GRADES],
    conditions: [...CONDITIONS],
    tradeMethodLabels: { ...TRADE_METHOD_LABELS } as Record<string, string>,
    sortOptions: SORT_OPTIONS.map((option) => ({ value: option.value, label: option.label })),
    categories: getCategoriesWithCounts(),
    pickupSpots: PICKUP_SPOTS as unknown as Record<string, string[]>,
    pointRules: POINT_RULES,
  };
  res.json(meta);
});

// ---------------------------------------------------------------------------
// GET /api/home
// ---------------------------------------------------------------------------
router.get('/home', optionalAuth, (req, res) => {
  const viewer = viewerId(req);

  const announcements = all<any>(
    'SELECT * FROM announcements WHERE active = 1 ORDER BY created_at DESC, id DESC LIMIT 3',
  ).map(serializeAnnouncement);
  const categories = getCategoriesWithCounts();

  const featuredRows = all<any>(
    `SELECT * FROM listings WHERE status = 'active'
     ORDER BY (favorite_count * 3 + view_count) DESC, created_at DESC, id DESC LIMIT 4`,
  );
  const latestRows = all<any>(
    "SELECT * FROM listings WHERE status = 'active' ORDER BY created_at DESC, id DESC LIMIT 8",
  );
  const graduationRows = all<any>(
    "SELECT * FROM listings WHERE status = 'active' AND tags LIKE ? ORDER BY created_at DESC, id DESC LIMIT 6",
    `%"${GRADUATION_TAG}"%`,
  );
  const wantedRows = all<any>(
    "SELECT * FROM wanted_posts WHERE status = 'open' ORDER BY created_at DESC, id DESC LIMIT 3",
  );

  const activeListings = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM listings WHERE status = 'active'")?.c ?? 0,
  );
  const completedOrders = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM orders WHERE status = 'completed'")?.c ?? 0,
  );
  // “活跃学生” = 状态正常的学生账号（不含管理员、不含已禁用账号）。
  const students = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM users WHERE role = 'student' AND status = 'active'")?.c ?? 0,
  );

  const home: HomeResponse = {
    announcements,
    categories,
    featured: serializeListingRows(featuredRows, viewer),
    latest: serializeListingRows(latestRows, viewer),
    graduation: serializeListingRows(graduationRows, viewer),
    wanted: serializeWantedRows(wantedRows),
    stats: {
      activeListings,
      completedOrders,
      students,
      campuses: CAMPUSES.length,
    },
  };
  res.json(home);
});

// ---------------------------------------------------------------------------
// POST /api/upload
// ---------------------------------------------------------------------------
router.post('/upload', requireAuth, upload.single('file'), (req, res) => {
  const file = req.file;
  if (!file) throw badRequest('请选择要上传的图片文件');
  const extension = safeImageExtension(file);
  if (!extension) throw badRequest('仅支持 JPG、PNG、WebP 或 GIF 格式的图片');

  const uploadDir = resolveUploadDir();
  fs.mkdirSync(uploadDir, { recursive: true });
  const filename = `${crypto.randomBytes(16).toString('hex')}${extension}`;
  fs.writeFileSync(path.join(uploadDir, filename), file.buffer);
  res.status(201).json({ url: `/uploads/${filename}` });
});

// ---------------------------------------------------------------------------
// GET /api/listings
// ---------------------------------------------------------------------------
router.get('/listings', optionalAuth, (req, res) => {
  const viewer = viewerId(req);
  const { page, pageSize, offset } = pagination(req, 12, 48);

  const q = queryStr(req.query.q);
  const categorySlug = queryStr(req.query.category);
  const campus = queryStr(req.query.campus);
  const condition = queryStr(req.query.condition);
  const tradeMethod = queryStr(req.query.tradeMethod);
  const tag = queryStr(req.query.tag);
  const sortKey = queryStr(req.query.sort) || 'latest';
  const sortSql = SORT_SQL[sortKey] ?? SORT_SQL.latest;

  const where: string[] = ["l.status = 'active'"];
  const params: any[] = [];

  if (categorySlug && categorySlug !== 'all') {
    const categoryId = getCategoryIdBySlug(categorySlug);
    if (categoryId === null) {
      const empty: ListingListResponse = { items: [], total: 0, page, pageSize, hasMore: false };
      res.json(empty);
      return;
    }
    where.push('l.category_id = ?');
    params.push(categoryId);
  }
  if (campus && campus !== 'all') {
    where.push('l.campus = ?');
    params.push(campus);
  }
  if (condition && condition !== 'all') {
    where.push('l.condition = ?');
    params.push(condition);
  }
  if (tradeMethod && tradeMethod !== 'all') {
    where.push('l.trade_method = ?');
    params.push(tradeMethod);
  }
  // Exact tag match against the JSON text, e.g. tag=毕业季 → tags LIKE '%"毕业季"%'.
  if (tag) {
    where.push("l.tags LIKE ? ESCAPE '!'");
    params.push(`%"${escapeLike(tag)}"%`);
  }
  const minPoints = queryNumber(queryStr(req.query.minPoints));
  if (minPoints !== null) {
    where.push('l.price_points >= ?');
    params.push(minPoints);
  }
  const maxPoints = queryNumber(queryStr(req.query.maxPoints));
  if (maxPoints !== null) {
    where.push('l.price_points <= ?');
    params.push(maxPoints);
  }
  // Fuzzy search: every whitespace-separated term must match title, description or tags (AND).
  const terms = q.split(/\s+/).filter(Boolean);
  for (const term of terms) {
    const like = `%${escapeLike(term)}%`;
    where.push("(l.title LIKE ? ESCAPE '!' OR l.description LIKE ? ESCAPE '!' OR l.tags LIKE ? ESCAPE '!')");
    params.push(like, like, like);
  }

  const whereSql = where.join(' AND ');
  const total = Number(
    get<{ c: number }>(`SELECT COUNT(*) AS c FROM listings l WHERE ${whereSql}`, ...params)?.c ?? 0,
  );
  const rows = all<any>(
    `SELECT l.* FROM listings l WHERE ${whereSql} ORDER BY ${sortSql} LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );

  const response: ListingListResponse = {
    items: serializeListingRows(rows, viewer),
    total,
    page,
    pageSize,
    hasMore: offset + rows.length < total,
  };
  res.json(response);
});

// ---------------------------------------------------------------------------
// GET /api/listings/:id
// ---------------------------------------------------------------------------
router.get('/listings/:id', optionalAuth, (req, res) => {
  const id = routeId(req.params.id, '商品 ID');
  const viewer = viewerId(req);
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在或已下架');

  if (PRIVATE_LISTING_STATUSES.has(String(row.status))) {
    const isOwner = viewer !== null && viewer === Number(row.seller_id);
    const isAdmin = req.user?.role === 'admin';
    if (!isOwner && !isAdmin) throw notFound('商品不存在或已下架');
  }

  // Public views by anyone other than the seller bump the view counter.
  if (viewer === null || viewer !== Number(row.seller_id)) {
    run('UPDATE listings SET view_count = view_count + 1 WHERE id = ?', id);
  }

  const listing = getListingDetail(id, viewer);
  if (!listing) throw notFound('商品不存在或已下架');

  const relatedRows = all<any>(
    `SELECT * FROM listings
     WHERE status = 'active' AND category_id = ? AND id <> ?
     ORDER BY COALESCE(published_at, created_at) DESC, created_at DESC, id DESC LIMIT 4`,
    row.category_id,
    id,
  );

  const response: ListingDetailResponse = {
    listing,
    related: serializeListingRows(relatedRows, viewer),
  };
  res.json(response);
});

// ---------------------------------------------------------------------------
// POST /api/listings
// ---------------------------------------------------------------------------
interface ListingValues {
  title: string;
  description: string;
  categoryId: number;
  condition: Condition;
  pricePoints: number;
  originalPrice: number | null;
  campus: Campus;
  tradeMethod: TradeMethod;
  pickupLocation: string;
  negotiable: boolean;
  tags: string[];
  images: string[];
}

function validateNewListing(body: Body): ListingValues & { action?: 'draft' | 'submit' } {
  const title = requiredText(body.title, '标题', 2, 40);
  const description = requiredText(body.description, '商品描述', 10, 2000);

  const categoryId = requiredIntField(body.categoryId, '商品分类', 1, 1_000_000);
  if (!getCategoryById(categoryId)) throw badRequest('所选商品分类不存在');

  const condition = enumValue(body.condition, '成色', CONDITIONS);
  const pricePoints = requiredIntField(body.pricePoints, '价格积分', POINT_RULES.priceMin, POINT_RULES.priceMax);
  const originalPrice = nullableIntInRange(body.originalPrice, '原价', 0, 9_999_999);
  const campus = enumValue(body.campus, '校区', CAMPUSES);
  const tradeMethod = enumValue(body.tradeMethod, '交易方式', TRADE_METHODS);
  const pickupLocation = optionalText(body.pickupLocation, '自提地点', 80, '');
  const negotiable = boolValue(body.negotiable, '是否可议价', true);
  const tags = parseTagsInput(body.tags);
  const images = parseImagesInput(body.images);
  const action = parseListingAction(body.action);

  return {
    title,
    description,
    categoryId,
    condition,
    pricePoints,
    originalPrice,
    campus,
    tradeMethod,
    pickupLocation,
    negotiable,
    tags,
    images,
    action,
  };
}

/** `requireInt` with a friendlier “missing value” message than “必须是整数”. */
function requiredIntField(value: unknown, label: string, min: number, max: number): number {
  if (value === undefined || value === null || value === '') throw badRequest(`请填写${label}`);
  if (typeof value !== 'number' && typeof value !== 'string') throw badRequest(`${label}必须是整数`);
  const n = typeof value === 'string' ? Number(value.trim()) : value;
  if (typeof n !== 'number' || !Number.isInteger(n)) throw badRequest(`${label}必须是整数`);
  if (n < min) throw badRequest(`${label}不能小于 ${min}`);
  if (n > max) throw badRequest(`${label}不能大于 ${max}`);
  return n;
}

router.post('/listings', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const body = bodyObject(req.body);
  const input = validateNewListing(body);
  const action = input.action ?? 'draft';
  const status = action === 'submit' ? 'pending' : 'draft';
  if (status === 'pending' && input.images.length === 0) {
    throw badRequest('提交审核至少需要上传 1 张商品图片');
  }

  const now = nowIso();
  const listingId = transaction(() => {
    const result = run(
      `INSERT INTO listings
         (seller_id, category_id, title, description, condition, price_points, original_price, campus, trade_method,
          pickup_location, negotiable, tags, status, reject_reason, view_count, favorite_count, created_at, updated_at,
          published_at, sold_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, ?, ?, NULL, NULL)`,
      authUser.id,
      input.categoryId,
      input.title,
      input.description,
      input.condition,
      input.pricePoints,
      input.originalPrice,
      input.campus,
      input.tradeMethod,
      input.pickupLocation,
      input.negotiable ? 1 : 0,
      JSON.stringify(input.tags),
      status,
      now,
      now,
    );
    const id = result.lastInsertRowid;
    input.images.forEach((url, index) => {
      run('INSERT INTO listing_images (listing_id, url, sort_order) VALUES (?, ?, ?)', id, url, index);
    });
    if (status === 'pending') {
      notifyAdmins('listing', '有新的闲置等待审核', input.title, '/admin/listings');
    }
    return id;
  });

  const listing = getListingDetail(listingId, authUser.id);
  if (!listing) throw notFound('商品不存在');
  res.status(201).json({ listing });
});

// ---------------------------------------------------------------------------
// PATCH /api/listings/:id
// ---------------------------------------------------------------------------
router.patch('/listings/:id', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '商品 ID');
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (Number(row.seller_id) !== authUser.id) throw forbidden('无权操作该商品');
  if (!(EDITABLE_LISTING_STATUSES as readonly string[]).includes(String(row.status))) {
    throw conflict('当前状态的商品不可编辑');
  }

  const body = bodyObject(req.body);

  let title = String(row.title);
  let description = String(row.description);
  let categoryId = Number(row.category_id);
  let condition = String(row.condition) as Condition;
  let pricePoints = Number(row.price_points);
  let originalPrice: number | null = row.original_price == null ? null : Number(row.original_price);
  let campus = String(row.campus) as Campus;
  let tradeMethod = String(row.trade_method) as TradeMethod;
  let pickupLocation = String(row.pickup_location ?? '');
  let negotiable = Boolean(row.negotiable);
  let tags = parseJsonArray(row.tags);
  let images: string[] = [];
  let imagesProvided = false;

  if (hasOwn(body, 'title')) title = requiredText(body.title, '标题', 2, 40);
  if (hasOwn(body, 'description')) description = requiredText(body.description, '商品描述', 10, 2000);
  if (hasOwn(body, 'categoryId')) {
    categoryId = requiredIntField(body.categoryId, '商品分类', 1, 1_000_000);
    if (!getCategoryById(categoryId)) throw badRequest('所选商品分类不存在');
  }
  if (hasOwn(body, 'condition')) condition = enumValue(body.condition, '成色', CONDITIONS);
  if (hasOwn(body, 'pricePoints')) {
    pricePoints = requiredIntField(body.pricePoints, '价格积分', POINT_RULES.priceMin, POINT_RULES.priceMax);
  }
  if (hasOwn(body, 'originalPrice')) originalPrice = nullableIntInRange(body.originalPrice, '原价', 0, 9_999_999);
  if (hasOwn(body, 'campus')) campus = enumValue(body.campus, '校区', CAMPUSES);
  if (hasOwn(body, 'tradeMethod')) tradeMethod = enumValue(body.tradeMethod, '交易方式', TRADE_METHODS);
  if (hasOwn(body, 'pickupLocation')) pickupLocation = optionalText(body.pickupLocation, '自提地点', 80, '');
  if (hasOwn(body, 'negotiable')) negotiable = boolValue(body.negotiable, '是否可议价');
  if (hasOwn(body, 'tags')) tags = parseTagsInput(body.tags);
  if (hasOwn(body, 'images')) {
    images = parseImagesInput(body.images);
    imagesProvided = true;
  }
  const action = parseListingAction(body.action);

  // Status transition rules for an edit:
  //   submit → pending (re-review); draft → draft only from draft/rejected;
  //   no action → editing an active listing sends it back to pending;
  //   anything else keeps the current status.
  // An edit to an active listing always needs re-review (also when action=draft).
  let nextStatus = String(row.status);
  let notifyReview = false;
  if (action === 'submit') {
    nextStatus = 'pending';
    notifyReview = true;
  } else if (action === 'draft') {
    if (row.status === 'draft' || row.status === 'rejected') nextStatus = 'draft';
    else if (row.status === 'active') {
      nextStatus = 'pending';
      notifyReview = true;
    }
  } else if (row.status === 'active') {
    nextStatus = 'pending';
    notifyReview = true;
  }

  if (nextStatus === 'pending') {
    // A listing entering (or staying in) review must be complete.
    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();
    if (trimmedTitle.length < 2 || trimmedTitle.length > 40) {
      throw badRequest('标题至少需要 2 个字且不能超过 40 个字');
    }
    if (trimmedDescription.length < 10 || trimmedDescription.length > 2000) {
      throw badRequest('商品描述至少需要 10 个字且不能超过 2000 个字');
    }
    const finalImages = imagesProvided ? images : imageUrlsForListing(id);
    if (finalImages.length === 0) throw badRequest('提交审核至少需要上传 1 张商品图片');
  }

  const now = nowIso();
  const rejectReason = nextStatus === 'pending' ? null : (row.reject_reason ?? null);

  transaction(() => {
    run(
      `UPDATE listings SET
         title = ?, description = ?, category_id = ?, condition = ?, price_points = ?, original_price = ?,
         campus = ?, trade_method = ?, pickup_location = ?, negotiable = ?, tags = ?, status = ?, reject_reason = ?,
         updated_at = ?
       WHERE id = ?`,
      title,
      description,
      categoryId,
      condition,
      pricePoints,
      originalPrice,
      campus,
      tradeMethod,
      pickupLocation,
      negotiable ? 1 : 0,
      JSON.stringify(tags),
      nextStatus,
      rejectReason,
      now,
      id,
    );
    if (imagesProvided) {
      run('DELETE FROM listing_images WHERE listing_id = ?', id);
      images.forEach((url, index) => {
        run('INSERT INTO listing_images (listing_id, url, sort_order) VALUES (?, ?, ?)', id, url, index);
      });
    }
    if (notifyReview) notifyAdmins('listing', '有新的闲置等待审核', title, '/admin/listings');
  });

  const listing = getListingDetail(id, authUser.id);
  if (!listing) throw notFound('商品不存在');
  res.json({ listing });
});

// ---------------------------------------------------------------------------
// POST /api/listings/:id/off-shelf
// ---------------------------------------------------------------------------
router.post('/listings/:id/off-shelf', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '商品 ID');
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (Number(row.seller_id) !== authUser.id) throw forbidden('无权操作该商品');
  if (row.status !== 'active' && row.status !== 'pending') {
    throw conflict('当前状态的商品不能下架');
  }

  const result = run(
    "UPDATE listings SET status = 'off_shelf', updated_at = ? WHERE id = ? AND status IN ('active', 'pending')",
    nowIso(),
    id,
  );
  if (result.changes === 0) throw conflict('当前状态的商品不能下架');
  res.json({ listing: getListingDetail(id, authUser.id) });
});

// ---------------------------------------------------------------------------
// POST /api/listings/:id/relist
// ---------------------------------------------------------------------------
router.post('/listings/:id/relist', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '商品 ID');
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (Number(row.seller_id) !== authUser.id) throw forbidden('无权操作该商品');
  if (row.status !== 'off_shelf' && row.status !== 'rejected') {
    throw conflict('当前状态的商品不能重新上架');
  }

  transaction(() => {
    const result = run(
      `UPDATE listings SET status = 'pending', reject_reason = NULL, updated_at = ?
       WHERE id = ? AND status IN ('off_shelf', 'rejected')`,
      nowIso(),
      id,
    );
    if (result.changes === 0) throw conflict('当前状态的商品不能重新上架');
    notifyAdmins('listing', '有新的闲置等待审核', String(row.title), '/admin/listings');
  });

  res.json({ listing: getListingDetail(id, authUser.id) });
});

// ---------------------------------------------------------------------------
// DELETE /api/listings/:id
// ---------------------------------------------------------------------------
router.delete('/listings/:id', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '商品 ID');
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (Number(row.seller_id) !== authUser.id) throw forbidden('无权操作该商品');
  if (!['draft', 'rejected', 'off_shelf'].includes(String(row.status))) {
    throw conflict('仅草稿、未通过或已下架的商品可以删除');
  }

  const orderCount = Number(
    get<{ c: number }>('SELECT COUNT(*) AS c FROM orders WHERE listing_id = ?', id)?.c ?? 0,
  );
  if (orderCount > 0) throw conflict('该商品已有订单记录，无法删除');

  transaction(() => {
    // listing_images / favorites / offers / conversations cascade on delete.
    const result = run('DELETE FROM listings WHERE id = ?', id);
    if (result.changes === 0) throw notFound('商品不存在');
  });
  res.json({ ok: true });
});

// ---------------------------------------------------------------------------
// POST /api/listings/:id/favorite  (toggle)
// ---------------------------------------------------------------------------
router.post('/listings/:id/favorite', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '商品 ID');
  const row = getListingRow(id);
  if (!row) throw notFound('商品不存在');
  if (row.status !== 'active') throw conflict('仅可收藏在售中的商品');
  if (Number(row.seller_id) === authUser.id) throw badRequest('不能收藏自己发布的商品');

  const result = transaction(() => {
    const existing = get('SELECT 1 AS ok FROM favorites WHERE user_id = ? AND listing_id = ?', authUser.id, id);
    let isFavorite: boolean;
    if (existing) {
      run('DELETE FROM favorites WHERE user_id = ? AND listing_id = ?', authUser.id, id);
      isFavorite = false;
    } else {
      run(
        'INSERT INTO favorites (user_id, listing_id, created_at) VALUES (?, ?, ?)',
        authUser.id,
        id,
        nowIso(),
      );
      isFavorite = true;
    }
    // favorite_count is maintained by DB triggers; read it back after the write.
    const countRow = get<{ favorite_count: number }>('SELECT favorite_count FROM listings WHERE id = ?', id);
    return { isFavorite, favoriteCount: Number(countRow?.favorite_count ?? 0) };
  });
  res.json(result);
});

// ---------------------------------------------------------------------------
// GET /api/me/listings
// ---------------------------------------------------------------------------
router.get('/me/listings', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const statusRaw = queryStr(req.query.status);
  let statusFilter: string | null = null;
  if (statusRaw && statusRaw !== 'all') {
    if (!(LISTING_STATUSES as readonly string[]).includes(statusRaw)) {
      throw badRequest('商品状态筛选不合法');
    }
    statusFilter = statusRaw;
  }

  const countRows = all<{ status: string; c: number }>(
    'SELECT status, COUNT(*) AS c FROM listings WHERE seller_id = ? GROUP BY status',
    authUser.id,
  );
  const counts: Record<string, number> = { all: 0 };
  for (const status of LISTING_STATUSES) counts[status] = 0;
  for (const row of countRows) {
    const c = Number(row.c);
    counts[row.status] = (counts[row.status] ?? 0) + c;
    counts.all += c;
  }

  const rows = statusFilter
    ? all<any>(
        'SELECT * FROM listings WHERE seller_id = ? AND status = ? ORDER BY updated_at DESC, id DESC',
        authUser.id,
        statusFilter,
      )
    : all<any>('SELECT * FROM listings WHERE seller_id = ? ORDER BY updated_at DESC, id DESC', authUser.id);

  const response: MyListingsResponse = {
    items: serializeListingRows(rows, authUser.id),
    counts,
  };
  res.json(response);
});

// ---------------------------------------------------------------------------
// GET /api/me/favorites
// ---------------------------------------------------------------------------
router.get('/me/favorites', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const rows = all<any>(
    `SELECT l.* FROM favorites f JOIN listings l ON l.id = f.listing_id
     WHERE f.user_id = ?
     ORDER BY f.created_at DESC, f.rowid DESC`,
    authUser.id,
  );
  res.json({ items: serializeListingRows(rows, authUser.id) });
});

// ---------------------------------------------------------------------------
// GET /api/users/:id
// ---------------------------------------------------------------------------
router.get('/users/:id', optionalAuth, (req, res) => {
  const id = routeId(req.params.id, '用户 ID');
  const viewer = viewerId(req);
  const publicUser = getPublicUser(id);
  if (!publicUser) throw notFound('用户不存在');

  const listingRows = all<any>(
    "SELECT * FROM listings WHERE seller_id = ? AND status = 'active' ORDER BY created_at DESC, id DESC LIMIT 24",
    id,
  );
  const listings = serializeListingRows(listingRows, viewer);
  const reviews = getReviewsForUser(id, 30);

  const completedAsSeller = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM orders WHERE seller_id = ? AND status = 'completed'", id)?.c ?? 0,
  );
  const completedAsBuyer = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM orders WHERE buyer_id = ? AND status = 'completed'", id)?.c ?? 0,
  );
  const activeListings = Number(
    get<{ c: number }>("SELECT COUNT(*) AS c FROM listings WHERE seller_id = ? AND status = 'active'", id)?.c ?? 0,
  );

  const isFollowing =
    viewer !== null &&
    viewer !== id &&
    Boolean(get('SELECT 1 AS ok FROM follows WHERE follower_id = ? AND following_id = ?', viewer, id));

  const response: UserProfileResponse = {
    user: publicUser,
    listings,
    reviews,
    stats: {
      completedAsSeller,
      completedAsBuyer,
      ratingAvg: publicUser.ratingAvg,
      ratingCount: publicUser.ratingCount,
      followerCount: publicUser.followerCount,
      followingCount: publicUser.followingCount ?? 0,
      activeListings,
    },
    isFollowing,
    isSelf: viewer === id,
  };
  res.json(response);
});

// ---------------------------------------------------------------------------
// POST /api/users/:id/follow  (toggle)
// ---------------------------------------------------------------------------
router.post('/users/:id/follow', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const targetId = routeId(req.params.id, '用户 ID');
  if (targetId === authUser.id) throw badRequest('不能关注自己');
  const target = getPublicUser(targetId);
  if (!target) throw notFound('用户不存在');

  const result = transaction(() => {
    const existing = get('SELECT 1 AS ok FROM follows WHERE follower_id = ? AND following_id = ?', authUser.id, targetId);
    let following: boolean;
    if (existing) {
      run('DELETE FROM follows WHERE follower_id = ? AND following_id = ?', authUser.id, targetId);
      following = false;
    } else {
      run(
        'INSERT INTO follows (follower_id, following_id, created_at) VALUES (?, ?, ?)',
        authUser.id,
        targetId,
        nowIso(),
      );
      following = true;
    }
    const followerCount = Number(
      get<{ c: number }>('SELECT COUNT(*) AS c FROM follows WHERE following_id = ?', targetId)?.c ?? 0,
    );
    return { following, followerCount };
  });
  res.json(result);
});

// ---------------------------------------------------------------------------
// GET /api/wanted
// ---------------------------------------------------------------------------
router.get('/wanted', (req, res) => {
  const { page, pageSize, offset } = pagination(req, 12, 50);

  const statusRaw = queryStr(req.query.status) || 'open';
  const where: string[] = [];
  const params: any[] = [];

  if (statusRaw !== 'all') {
    if (!(WANTED_STATUSES as readonly string[]).includes(statusRaw)) {
      throw badRequest('求购状态筛选不合法');
    }
    where.push('w.status = ?');
    params.push(statusRaw);
  }

  const categorySlug = queryStr(req.query.category);
  if (categorySlug && categorySlug !== 'all') {
    const categoryId = getCategoryIdBySlug(categorySlug);
    if (categoryId === null) {
      res.json({ items: [], total: 0, page, pageSize, hasMore: false });
      return;
    }
    where.push('w.category_id = ?');
    params.push(categoryId);
  }

  const campus = queryStr(req.query.campus);
  if (campus && campus !== 'all') {
    where.push('w.campus = ?');
    params.push(campus);
  }

  const whereSql = where.length > 0 ? `WHERE ${where.join(' AND ')}` : '';
  const total = Number(
    get<{ c: number }>(`SELECT COUNT(*) AS c FROM wanted_posts w ${whereSql}`, ...params)?.c ?? 0,
  );
  const rows = all<any>(
    `SELECT w.* FROM wanted_posts w ${whereSql} ORDER BY w.created_at DESC, w.id DESC LIMIT ? OFFSET ?`,
    ...params,
    pageSize,
    offset,
  );

  res.json({
    items: serializeWantedRows(rows),
    total,
    page,
    pageSize,
    hasMore: offset + rows.length < total,
  });
});

// ---------------------------------------------------------------------------
// POST /api/wanted
// ---------------------------------------------------------------------------
function parseWantedCampus(value: unknown): Campus | null {
  if (value === undefined || value === null) return null;
  if (typeof value === 'string' && value.trim() === '') return null;
  return enumValue(value, '校区', CAMPUSES);
}

router.post('/wanted', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const body = bodyObject(req.body);

  const title = requiredText(body.title, '求购标题', 2, 40);
  const description = optionalText(body.description, '求购描述', 500, '');
  const categoryId = requiredIntField(body.categoryId, '求购分类', 1, 1_000_000);
  if (!getCategoryById(categoryId)) throw badRequest('所选求购分类不存在');

  const budgetMin = nullableIntInRange(body.budgetMin, '最低预算', 0, 99_999);
  const budgetMax = nullableIntInRange(body.budgetMax, '最高预算', 0, 99_999);
  if (budgetMin !== null && budgetMax !== null && budgetMin > budgetMax) {
    throw badRequest('最低预算不能高于最高预算');
  }
  const campus = parseWantedCampus(body.campus);

  const now = nowIso();
  const result = run(
    `INSERT INTO wanted_posts
       (user_id, title, description, category_id, budget_min, budget_max, campus, status, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)`,
    authUser.id,
    title,
    description,
    categoryId,
    budgetMin,
    budgetMax,
    campus,
    now,
    now,
  );
  const row = get<any>('SELECT * FROM wanted_posts WHERE id = ?', result.lastInsertRowid);
  const wanted: WantedPost = serializeWantedRows([row])[0];
  res.status(201).json({ wanted });
});

// ---------------------------------------------------------------------------
// PATCH /api/wanted/:id
// ---------------------------------------------------------------------------
router.patch('/wanted/:id', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '求购 ID');
  const row = get<any>('SELECT * FROM wanted_posts WHERE id = ?', id);
  if (!row) throw notFound('求购信息不存在');
  if (Number(row.user_id) !== authUser.id) throw forbidden('无权修改该求购信息');

  const body = bodyObject(req.body);

  let title = String(row.title);
  let description = String(row.description ?? '');
  let categoryId = Number(row.category_id);
  let budgetMin: number | null = row.budget_min == null ? null : Number(row.budget_min);
  let budgetMax: number | null = row.budget_max == null ? null : Number(row.budget_max);
  let campus: Campus | null = row.campus == null || row.campus === '' ? null : (String(row.campus) as Campus);
  let status = String(row.status);

  if (hasOwn(body, 'title')) title = requiredText(body.title, '求购标题', 2, 40);
  if (hasOwn(body, 'description')) description = optionalText(body.description, '求购描述', 500, '');
  if (hasOwn(body, 'categoryId')) {
    categoryId = requiredIntField(body.categoryId, '求购分类', 1, 1_000_000);
    if (!getCategoryById(categoryId)) throw badRequest('所选求购分类不存在');
  }
  if (hasOwn(body, 'budgetMin')) budgetMin = nullableIntInRange(body.budgetMin, '最低预算', 0, 99_999);
  if (hasOwn(body, 'budgetMax')) budgetMax = nullableIntInRange(body.budgetMax, '最高预算', 0, 99_999);
  if (budgetMin !== null && budgetMax !== null && budgetMin > budgetMax) {
    throw badRequest('最低预算不能高于最高预算');
  }
  if (hasOwn(body, 'campus')) campus = parseWantedCampus(body.campus);
  if (hasOwn(body, 'status')) status = enumValue(body.status, '求购状态', WANTED_STATUSES);

  const now = nowIso();
  run(
    `UPDATE wanted_posts SET
       title = ?, description = ?, category_id = ?, budget_min = ?, budget_max = ?, campus = ?, status = ?, updated_at = ?
     WHERE id = ?`,
    title,
    description,
    categoryId,
    budgetMin,
    budgetMax,
    campus,
    status,
    now,
    id,
  );
  const updated = get<any>('SELECT * FROM wanted_posts WHERE id = ?', id);
  const wanted: WantedPost = serializeWantedRows([updated])[0];
  res.json({ wanted });
});

// ---------------------------------------------------------------------------
// DELETE /api/wanted/:id
// ---------------------------------------------------------------------------
router.delete('/wanted/:id', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const id = routeId(req.params.id, '求购 ID');
  const row = get<any>('SELECT * FROM wanted_posts WHERE id = ?', id);
  if (!row) throw notFound('求购信息不存在');
  if (Number(row.user_id) !== authUser.id) throw forbidden('无权删除该求购信息');

  const result = run('DELETE FROM wanted_posts WHERE id = ?', id);
  if (result.changes === 0) throw notFound('求购信息不存在');
  res.json({ ok: true });
});

// ---------------------------------------------------------------------------
// GET /api/me/wanted
// ---------------------------------------------------------------------------
router.get('/me/wanted', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const rows = all<any>(
    'SELECT * FROM wanted_posts WHERE user_id = ? ORDER BY created_at DESC, id DESC',
    authUser.id,
  );
  res.json({ items: serializeWantedRows(rows) });
});

export default router;
