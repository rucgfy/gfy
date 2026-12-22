/**
 * 认证与账号路由（backend-catalog）
 *   POST   /api/auth/login
 *   POST   /api/auth/register
 *   POST   /api/auth/logout
 *   GET    /api/auth/me
 *   PATCH  /api/users/me
 */
import crypto from 'node:crypto';
import { Router } from 'express';
import {
  clearSessionCookie,
  createSession,
  destroySessionToken,
  extractToken,
  getAuthUser,
  hashPassword,
  normalizeLoginId,
  requireAuth,
  setSessionCookie,
  verifyPassword,
} from '../auth';
import { get, nowIso, run, transaction } from '../db';
import { badRequest, conflict, HttpError, notFound } from '../http';
import { postTransfer } from '../ledger';
import { getMeUser } from '../presenters';
import { getUnreadCounts } from '../services/helpers';
import { AVATAR_COLORS, CAMPUSES, DEGREES, GRADES, POINT_RULES, SCHOOLS } from '../../shared/constants';
import type { AuthMeResponse } from '../../shared/types';
import { bodyObject, enumValue, hasOwn, optionalText, requiredText } from './catalog-helpers';

const router = Router();

/** Student number: 6–20 latin letters / digits. */
const STUDENT_NO_RE = /^[A-Za-z0-9]{6,20}$/;
const AVATAR_COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

function buildAuthMe(userId: number): AuthMeResponse {
  const user = getMeUser(userId);
  if (!user) throw notFound('用户不存在');
  const unread = getUnreadCounts(userId);
  return { user, unreadMessages: unread.unreadMessages, unreadNotifications: unread.unreadNotifications };
}

// ---------------------------------------------------------------------------
// POST /api/auth/login
// ---------------------------------------------------------------------------
router.post('/auth/login', (req, res) => {
  const body = bodyObject(req.body);
  const loginId = normalizeLoginId(body.loginId);
  const password = typeof body.password === 'string' ? body.password : '';
  if (!loginId || !password) throw badRequest('请输入学号和密码');

  // `login_id` and `student_no` are both accepted; prefer an exact login_id match.
  const row = get<any>(
    `SELECT * FROM users
     WHERE login_id = ? OR student_no = ?
     ORDER BY CASE WHEN login_id = ? THEN 0 ELSE 1 END, id ASC
     LIMIT 1`,
    loginId,
    loginId,
    loginId,
  );
  if (!row || !verifyPassword(password, String(row.password_hash || ''))) {
    throw new HttpError(401, '学号或密码不正确', 'INVALID_CREDENTIALS');
  }
  if (row.status === 'disabled') {
    throw new HttpError(403, '账号已被禁用，请联系管理员', 'ACCOUNT_DISABLED');
  }

  const token = createSession(Number(row.id));
  setSessionCookie(res, token);
  res.json(buildAuthMe(Number(row.id)));
});

// ---------------------------------------------------------------------------
// POST /api/auth/register
// ---------------------------------------------------------------------------
router.post('/auth/register', (req, res) => {
  const body = bodyObject(req.body);

  if (typeof body.studentNo !== 'string') throw badRequest('请填写学号');
  const studentNo = body.studentNo.trim();
  if (!STUDENT_NO_RE.test(studentNo)) throw badRequest('学号须为 6–20 位字母或数字');

  const name = requiredText(body.name, '姓名', 2, 20);
  const nickname = requiredText(body.nickname, '昵称', 2, 16);

  if (typeof body.password !== 'string') throw badRequest('请填写密码');
  const password = body.password;
  if (password.length < 6 || password.length > 64) throw badRequest('密码长度须为 6–64 位');

  const school = enumValue(body.school, '学院', SCHOOLS);
  const degree = enumValue(body.degree, '学历', DEGREES);
  const grade = enumValue(body.grade, '年级', GRADES);
  const campus = enumValue(body.campus, '校区', CAMPUSES);

  const userId = transaction(() => {
    // Case-insensitive duplicate check: student numbers also double as login ids.
    const duplicate = get<{ id: number }>(
      'SELECT id FROM users WHERE student_no COLLATE NOCASE = ? OR login_id COLLATE NOCASE = ? LIMIT 1',
      studentNo,
      studentNo,
    );
    if (duplicate) throw conflict('该学号已注册，请直接登录');

    const now = nowIso();
    const avatarColor = AVATAR_COLORS[crypto.randomInt(0, AVATAR_COLORS.length)];
    let newId: number;
    try {
      const result = run(
        `INSERT INTO users
           (login_id, student_no, name, nickname, password_hash, role, school, degree, grade, campus, bio, avatar_color, status, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, 'student', ?, ?, ?, ?, '', ?, 'active', ?, ?)`,
        studentNo,
        studentNo,
        name,
        nickname,
        hashPassword(password),
        school,
        degree,
        grade,
        campus,
        avatarColor,
        now,
        now,
      );
      newId = result.lastInsertRowid;
    } catch (err: any) {
      if (String(err?.message || '').includes('UNIQUE')) throw conflict('该学号已注册，请直接登录');
      throw err;
    }

    // Signup bonus must go through the double-entry ledger.
    postTransfer({
      kind: 'grant',
      memo: '新用户注册礼',
      entries: [
        { userId: newId, bucket: 'available', delta: POINT_RULES.signupBonus },
        { bucket: 'mint', delta: -POINT_RULES.signupBonus },
      ],
    });
    return newId;
  });

  const token = createSession(userId);
  setSessionCookie(res, token);
  res.status(201).json(buildAuthMe(userId));
});

// ---------------------------------------------------------------------------
// POST /api/auth/logout  (idempotent; works without a session too)
// ---------------------------------------------------------------------------
router.post('/auth/logout', (req, res) => {
  const token = extractToken(req);
  if (token) destroySessionToken(token);
  clearSessionCookie(res);
  res.json({ ok: true });
});

// ---------------------------------------------------------------------------
// GET /api/auth/me
// ---------------------------------------------------------------------------
router.get('/auth/me', requireAuth, (req, res) => {
  const user = getAuthUser(req);
  res.json(buildAuthMe(user.id));
});

// ---------------------------------------------------------------------------
// PATCH /api/users/me  (profile fields only; student number/name/role/points are immutable)
// ---------------------------------------------------------------------------
router.patch('/users/me', requireAuth, (req, res) => {
  const authUser = getAuthUser(req);
  const body = bodyObject(req.body);
  const sets: string[] = [];
  const params: any[] = [];

  if (hasOwn(body, 'nickname')) {
    sets.push('nickname = ?');
    params.push(requiredText(body.nickname, '昵称', 2, 16));
  }
  if (hasOwn(body, 'bio')) {
    sets.push('bio = ?');
    params.push(optionalText(body.bio, '个人简介', 200, ''));
  }
  if (hasOwn(body, 'school')) {
    sets.push('school = ?');
    params.push(enumValue(body.school, '学院', SCHOOLS));
  }
  if (hasOwn(body, 'degree')) {
    sets.push('degree = ?');
    params.push(enumValue(body.degree, '学历', DEGREES));
  }
  if (hasOwn(body, 'grade')) {
    sets.push('grade = ?');
    params.push(enumValue(body.grade, '年级', GRADES));
  }
  if (hasOwn(body, 'campus')) {
    sets.push('campus = ?');
    params.push(enumValue(body.campus, '校区', CAMPUSES));
  }
  if (hasOwn(body, 'avatarColor')) {
    const raw = body.avatarColor;
    if (typeof raw !== 'string' || !AVATAR_COLOR_RE.test(raw.trim())) {
      throw badRequest('头像颜色须为 #RRGGBB 格式的十六进制颜色');
    }
    sets.push('avatar_color = ?');
    params.push(raw.trim());
  }

  // Silently ignore anything else (studentNo, name, role, points, status, ...).
  if (sets.length > 0) {
    sets.push('updated_at = ?');
    params.push(nowIso());
    run(`UPDATE users SET ${sets.join(', ')} WHERE id = ?`, ...params, authUser.id);
  }

  const user = getMeUser(authUser.id);
  if (!user) throw notFound('用户不存在');
  res.json({ user });
});

export default router;
