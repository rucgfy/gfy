import crypto from 'node:crypto';
import type { NextFunction, Request, Response } from 'express';
import { get, nowIso, run } from './db';
import { forbidden, HttpError, unauthorized } from './http';

export const SESSION_COOKIE = 'ruc_session';
const SESSION_TTL_DAYS = 30;

export interface AuthUserRow {
  id: number;
  login_id: string;
  student_no: string | null;
  name: string;
  nickname: string;
  password_hash: string;
  role: 'student' | 'admin';
  school: string;
  degree: string;
  grade: string;
  campus: string;
  bio: string;
  avatar_color: string;
  status: 'active' | 'disabled';
  created_at: string;
  updated_at: string;
}

declare global {
  namespace Express {
    interface Request {
      user?: AuthUserRow;
      authTokenHash?: string;
    }
  }
}

export function hashPassword(password: string): string {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `scrypt$${salt}$${derived}`;
}

export function verifyPassword(password: string, stored: string): boolean {
  try {
    const [scheme, salt, expectedHex] = String(stored || '').split('$');
    if (scheme !== 'scrypt' || !salt || !expectedHex) return false;
    const actual = crypto.scryptSync(password, salt, 64);
    const expected = Buffer.from(expectedHex, 'hex');
    if (actual.length !== expected.length) return false;
    return crypto.timingSafeEqual(actual, expected);
  } catch {
    return false;
  }
}

export function hashToken(token: string): string {
  return crypto.createHash('sha256').update(token).digest('hex');
}

export function getUserRowById(id: number): AuthUserRow | undefined {
  return get<AuthUserRow>('SELECT * FROM users WHERE id = ?', id);
}

export function getUserRowByLogin(loginId: string): AuthUserRow | undefined {
  return get<AuthUserRow>('SELECT * FROM users WHERE login_id = ? OR student_no = ?', loginId, loginId);
}

export function createSession(userId: number): string {
  const token = crypto.randomBytes(32).toString('hex');
  const tokenHash = hashToken(token);
  const now = new Date();
  const expires = new Date(now.getTime() + SESSION_TTL_DAYS * 24 * 60 * 60 * 1000);
  run(
    'INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)',
    tokenHash,
    userId,
    expires.toISOString(),
    now.toISOString(),
  );
  return token;
}

export function destroySessionToken(token: string | undefined | null): void {
  if (!token) return;
  run('DELETE FROM sessions WHERE token_hash = ?', hashToken(token));
}

export function destroyAllSessions(userId: number): void {
  run('DELETE FROM sessions WHERE user_id = ?', userId);
}

export function purgeExpiredSessions(): void {
  run('DELETE FROM sessions WHERE expires_at < ?', nowIso());
}

function cookieOptions() {
  return {
    httpOnly: true,
    sameSite: 'lax' as const,
    secure: process.env.COOKIE_SECURE === 'true',
    path: '/',
  };
}

export function setSessionCookie(res: Response, token: string): void {
  res.cookie(SESSION_COOKIE, token, { ...cookieOptions(), maxAge: SESSION_TTL_DAYS * 24 * 60 * 60 * 1000 });
}

export function clearSessionCookie(res: Response): void {
  res.clearCookie(SESSION_COOKIE, cookieOptions());
}

export function extractToken(req: Request): string | null {
  const cookieToken = req.cookies?.[SESSION_COOKIE];
  if (typeof cookieToken === 'string' && cookieToken) return cookieToken;
  const auth = req.headers.authorization;
  if (typeof auth === 'string' && auth.startsWith('Bearer ')) return auth.slice(7).trim() || null;
  return null;
}

/** Resolve the session cookie to a user row. Returns null for invalid/expired sessions. */
export function resolveAuth(req: Request): { user: AuthUserRow; tokenHash: string } | null {
  const token = extractToken(req);
  if (!token) return null;
  const tokenHash = hashToken(token);
  const row = get<AuthUserRow & { expires_at: string }>(
    `SELECT u.*, s.expires_at AS expires_at
     FROM sessions s JOIN users u ON u.id = s.user_id
     WHERE s.token_hash = ?`,
    tokenHash,
  );
  if (!row) return null;
  if (row.expires_at < nowIso() || row.status !== 'active') {
    run('DELETE FROM sessions WHERE token_hash = ?', tokenHash);
    return null;
  }
  const { expires_at: _expiresAt, ...user } = row;
  return { user, tokenHash };
}

export function optionalAuth(req: Request, _res: Response, next: NextFunction): void {
  const ctx = resolveAuth(req);
  if (ctx) {
    req.user = ctx.user;
    req.authTokenHash = ctx.tokenHash;
  }
  next();
}

export function requireAuth(req: Request, _res: Response, next: NextFunction): void {
  const ctx = resolveAuth(req);
  if (!ctx) {
    next(unauthorized());
    return;
  }
  req.user = ctx.user;
  req.authTokenHash = ctx.tokenHash;
  next();
}

export function requireAdmin(req: Request, _res: Response, next: NextFunction): void {
  const ctx = resolveAuth(req);
  if (!ctx) {
    next(unauthorized());
    return;
  }
  if (ctx.user.role !== 'admin') {
    next(forbidden('需要管理员权限'));
    return;
  }
  req.user = ctx.user;
  req.authTokenHash = ctx.tokenHash;
  next();
}

export function getAuthUser(req: Request): AuthUserRow {
  if (!req.user) throw new HttpError(401, '请先登录', 'UNAUTHORIZED');
  return req.user;
}

/** Normalize a login identifier: trim, remove spaces and common full-width characters. */
export function normalizeLoginId(raw: unknown): string {
  return String(raw ?? '').trim().replace(/\s+/g, '');
}
