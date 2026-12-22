import type { Request } from 'express';

export class HttpError extends Error {
  status: number;
  code?: string;
  details?: unknown;

  constructor(status: number, message: string, code?: string, details?: unknown) {
    super(message);
    this.name = 'HttpError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const badRequest = (message: string, details?: unknown) => new HttpError(400, message, 'BAD_REQUEST', details);
export const unauthorized = (message = '请先登录') => new HttpError(401, message, 'UNAUTHORIZED');
export const forbidden = (message = '暂无权限执行此操作') => new HttpError(403, message, 'FORBIDDEN');
export const notFound = (message = '内容不存在') => new HttpError(404, message, 'NOT_FOUND');
export const conflict = (message: string, details?: unknown) => new HttpError(409, message, 'CONFLICT', details);

export function requireInt(value: unknown, label: string, opts: { min?: number; max?: number } = {}): number {
  const n = typeof value === 'string' && value.trim() !== '' ? Number(value) : value;
  if (typeof n !== 'number' || !Number.isInteger(n)) {
    throw badRequest(`${label} 必须是整数`);
  }
  if (opts.min !== undefined && n < opts.min) throw badRequest(`${label} 不能小于 ${opts.min}`);
  if (opts.max !== undefined && n > opts.max) throw badRequest(`${label} 不能大于 ${opts.max}`);
  return n;
}

export function optionalInt(value: unknown, label: string, opts: { min?: number; max?: number } = {}): number | undefined {
  if (value === undefined || value === null || value === '') return undefined;
  return requireInt(value, label, opts);
}

export function queryInt(value: unknown, fallback: number, opts: { min?: number; max?: number } = {}): number {
  if (value === undefined || value === null || value === '') return fallback;
  const n = Number(Array.isArray(value) ? value[0] : value);
  if (!Number.isFinite(n)) return fallback;
  const rounded = Math.trunc(n);
  if (opts.min !== undefined && rounded < opts.min) return opts.min;
  if (opts.max !== undefined && rounded > opts.max) return opts.max;
  return rounded;
}

export function queryStr(value: unknown): string {
  if (Array.isArray(value)) return String(value[0] ?? '').trim();
  if (value === undefined || value === null) return '';
  return String(value).trim();
}

export function pagination(req: Request, defaultPageSize = 12, maxPageSize = 50): { page: number; pageSize: number; offset: number } {
  const page = queryInt(req.query.page, 1, { min: 1, max: 100000 });
  const pageSize = queryInt(req.query.pageSize, defaultPageSize, { min: 1, max: maxPageSize });
  return { page, pageSize, offset: (page - 1) * pageSize };
}

/** Standard JSON error body shape. */
export function errorBody(message: string, code?: string, details?: unknown) {
  return { error: message, ...(code ? { code } : {}), ...(details !== undefined ? { details } : {}) };
}
