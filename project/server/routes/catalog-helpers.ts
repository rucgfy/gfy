/**
 * Shared validation helpers and small serializers used by the catalog + auth
 * routes (`server/routes/auth.ts`, `server/routes/catalog.ts`).
 *
 * Keeping them here (instead of touching lead-owned modules) makes it easy to
 * keep all user-facing validation messages consistent and in Chinese.
 */
import { all, get, parseId } from '../db';
import { badRequest, requireInt } from '../http';
import { getCategoryById, getPublicUser, getPublicUsers, serializeCategory } from '../presenters';
import { POINT_RULES } from '../../shared/constants';
import type { Announcement, Category, WantedPost } from '../../shared/types';

export type Body = Record<string, any>;

/** Normalise an Express request body to a plain object (or {} when empty). */
export function bodyObject(raw: unknown): Body {
  if (raw === undefined || raw === null) return {};
  if (typeof raw !== 'object' || Array.isArray(raw)) throw badRequest('请求参数格式不正确');
  return raw as Body;
}

export function hasOwn(body: Body, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(body, key);
}

/**
 * `parseId` from db.ts throws a plain Error with `status = 400`, which the
 * central error handler would turn into a 500. Re-wrap it as an HttpError.
 */
export function routeId(raw: unknown, label = 'ID'): number {
  let id: number;
  try {
    id = parseId(raw, label);
  } catch (err: any) {
    throw badRequest(err?.message || `${label} 不合法`);
  }
  if (!Number.isSafeInteger(id)) throw badRequest(`${label} 不合法`);
  return id;
}

/** Required, trimmed text with a character-length window. */
export function requiredText(value: unknown, label: string, min: number, max: number): string {
  if (value === undefined || value === null) throw badRequest(`请填写${label}`);
  if (typeof value !== 'string') throw badRequest(`${label}必须是文本`);
  const text = value.trim();
  if (!text) throw badRequest(`请填写${label}`);
  if (text.length < min) throw badRequest(`${label}至少需要 ${min} 个字`);
  if (text.length > max) throw badRequest(`${label}不能超过 ${max} 个字`);
  return text;
}

/** Optional trimmed text; missing/null becomes `fallback` (default ''). */
export function optionalText(value: unknown, label: string, max: number, fallback = ''): string {
  if (value === undefined || value === null) return fallback;
  if (typeof value !== 'string') throw badRequest(`${label}必须是文本`);
  const text = value.trim();
  if (text.length > max) throw badRequest(`${label}不能超过 ${max} 个字`);
  return text;
}

/** Validate a string against a shared constant tuple / whitelist. */
export function enumValue<T extends string>(value: unknown, label: string, allowed: readonly T[]): T {
  const text = typeof value === 'string' ? value.trim() : value;
  if (typeof text !== 'string' || !(allowed as readonly string[]).includes(text)) {
    throw badRequest(`${label}不在可选范围内`);
  }
  return text as T;
}

/** Boolean body value. When `fallback` is provided, `undefined` uses it. */
export function boolValue(value: unknown, label: string, fallback?: boolean): boolean {
  if (value === undefined) {
    if (fallback !== undefined) return fallback;
    throw badRequest(`${label}必须为布尔值`);
  }
  if (typeof value !== 'boolean') throw badRequest(`${label}必须为布尔值`);
  return value;
}

/** Nullable integer in [min, max]; `undefined`, `null` and `''` mean null. */
export function nullableIntInRange(value: unknown, label: string, min: number, max: number): number | null {
  if (value === undefined || value === null || value === '') return null;
  return requireInt(value, label, { min, max });
}

export const MAX_TAGS = 5;
export const MAX_TAG_LENGTH = 12;
export const MAX_IMAGES = POINT_RULES.maxImages;

/** Normalise tags: array of ≤5 strings, each ≤12 chars, trimmed + de-duplicated. */
export function parseTagsInput(value: unknown): string[] {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value)) throw badRequest('标签必须是数组');
  if (value.length > MAX_TAGS) throw badRequest(`最多添加 ${MAX_TAGS} 个标签`);
  const out: string[] = [];
  const seen = new Set<string>();
  for (const raw of value) {
    if (typeof raw !== 'string') throw badRequest('标签必须是文本');
    const tag = raw.trim();
    if (!tag) continue;
    if (tag.length > MAX_TAG_LENGTH) throw badRequest(`每个标签不能超过 ${MAX_TAG_LENGTH} 个字`);
    if (!seen.has(tag)) {
      seen.add(tag);
      out.push(tag);
    }
  }
  return out;
}

/**
 * Normalise listing image URLs: ≤9 entries, each must be an in-site path
 * (`/images/...` or `/uploads/...`). Empty entries are rejected.
 */
export function parseImagesInput(value: unknown): string[] {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value)) throw badRequest('图片必须是数组');
  if (value.length > MAX_IMAGES) throw badRequest(`最多上传 ${MAX_IMAGES} 张图片`);
  const out: string[] = [];
  for (const raw of value) {
    if (typeof raw !== 'string') throw badRequest('图片地址必须是文本');
    const url = raw.trim();
    if (!url) throw badRequest('图片地址不能为空');
    if (!url.startsWith('/images/') && !url.startsWith('/uploads/')) {
      throw badRequest('图片地址不合法，仅支持本站 /images/ 或 /uploads/ 图片');
    }
    // Keep the caller's order/duplicates as-is: only tags are de-duplicated per contract.
    out.push(url);
  }
  return out;
}

/** Validate `action` for listing create/update. */
export function parseListingAction(value: unknown): 'draft' | 'submit' | undefined {
  if (value === undefined || value === null || value === '') return undefined;
  if (value === 'draft' || value === 'submit') return value;
  throw badRequest('操作类型不合法，仅支持 draft 或 submit');
}

/** Escape `%`, `_` and the escape char for a SQLite `LIKE ? ESCAPE '!'` clause. */
export function escapeLike(input: string): string {
  return input.replace(/[!%_]/g, (ch) => `!${ch}`);
}

// ---------------------------------------------------------------------------
// Serializers not covered by lead's presenters.ts
// ---------------------------------------------------------------------------

export function serializeAnnouncement(row: any): Announcement {
  return {
    id: Number(row.id),
    title: String(row.title),
    content: String(row.content),
    tag: String(row.tag ?? '公告'),
    active: Boolean(row.active),
    createdAt: String(row.created_at),
  };
}

function categoryForRow(categoryId: number, cache: Map<number, Category>): Category {
  const cached = cache.get(categoryId);
  if (cached) return cached;
  const fromDb = getCategoryById(categoryId);
  if (fromDb) {
    cache.set(categoryId, fromDb);
    return fromDb;
  }
  const fallback: Category = { id: categoryId, slug: 'other', name: '其他', icon: 'Package', description: '' };
  cache.set(categoryId, fallback);
  return fallback;
}

/** Serialize wanted_posts rows to the WantedPost contract shape (with user + category). */
export function serializeWantedRows(rows: any[]): WantedPost[] {
  if (rows.length === 0) return [];
  const users = getPublicUsers(rows.map((row) => Number(row.user_id)));
  const categories = new Map<number, Category>();
  for (const row of all<any>('SELECT * FROM categories')) {
    categories.set(Number(row.id), serializeCategory(row));
  }
  return rows.map((row) => {
    const userId = Number(row.user_id);
    const categoryId = Number(row.category_id);
    const user = users.get(userId) ?? getPublicUser(userId);
    if (!user) throw new Error(`wanted post ${row.id} references missing user ${userId}`);
    return {
      id: Number(row.id),
      userId,
      user,
      title: String(row.title),
      description: String(row.description ?? ''),
      categoryId,
      category: categoryForRow(categoryId, categories),
      budgetMin: row.budget_min == null ? null : Number(row.budget_min),
      budgetMax: row.budget_max == null ? null : Number(row.budget_max),
      campus: row.campus == null || row.campus === '' ? null : row.campus,
      status: row.status,
      createdAt: String(row.created_at),
      updatedAt: String(row.updated_at),
    };
  });
}

/** Look up a category id by slug (used by list filters). */
export function getCategoryIdBySlug(slug: string): number | null {
  const row = get<{ id: number }>('SELECT id FROM categories WHERE slug = ?', slug);
  return row ? Number(row.id) : null;
}
