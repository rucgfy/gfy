import crypto from 'node:crypto';
import { all, get, nowIso, run } from '../db';

/** Insert an in-app notification for a user. */
export function notify(
  userId: number,
  type: string,
  title: string,
  content: string,
  link: string | null = null,
): void {
  run(
    'INSERT INTO notifications (user_id, type, title, content, link, read_at, created_at) VALUES (?, ?, ?, ?, ?, NULL, ?)',
    userId,
    type,
    title,
    content,
    link,
    nowIso(),
  );
}

/** Notify all active admins (used for new disputes, reports and listings waiting for review). */
export function notifyAdmins(type: string, title: string, content: string, link: string | null = null): void {
  const admins = all<{ id: number }>("SELECT id FROM users WHERE role = 'admin' AND status = 'active'");
  for (const admin of admins) notify(admin.id, type, title, content, link);
}

/** Add an entry to an order's audit trail. */
export function addOrderEvent(orderId: number, actorId: number | null, type: string, note: string): void {
  run(
    'INSERT INTO order_events (order_id, actor_id, type, note, created_at) VALUES (?, ?, ?, ?, ?)',
    orderId,
    actorId,
    type,
    note,
    nowIso(),
  );
}

/** Record an admin action in the immutable audit log. */
export function logAudit(
  adminId: number,
  action: string,
  targetType: string,
  targetId: number | null,
  detail: string,
): void {
  run(
    'INSERT INTO audit_logs (admin_id, action, target_type, target_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)',
    adminId,
    action,
    targetType,
    targetId,
    detail,
    nowIso(),
  );
}

/** Generate a friendly, unique order number like SJ20261221-8F3A2C. */
export function generateOrderNo(): string {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`;
  for (let i = 0; i < 20; i += 1) {
    const suffix = crypto.randomBytes(3).toString('hex').toUpperCase();
    const candidate = `SJ${ymd}-${suffix}`;
    if (!get('SELECT 1 AS ok FROM orders WHERE order_no = ?', candidate)) return candidate;
  }
  return `SJ${ymd}-${Date.now().toString(36).toUpperCase()}`;
}

/** Six-digit handover code shown to the buyer and entered by the seller at meetup. */
export function generateHandoverCode(): string {
  return String(crypto.randomInt(100000, 1000000));
}

export function clampString(value: unknown, max: number): string {
  return String(value ?? '').trim().slice(0, max);
}

/** Calendar date in Asia/Shanghai (used by check-in and day-based analytics). */
export function todayInShanghai(date: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(date);
  const getPart = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return `${getPart('year')}-${getPart('month')}-${getPart('day')}`;
}

export function shiftDate(dateStr: string, days: number): string {
  const d = new Date(`${dateStr}T00:00:00+08:00`);
  d.setUTCDate(d.getUTCDate() + days);
  return todayInShanghai(d);
}

/** Counts used by the header badges and GET /api/auth/me. */
export function getUnreadCounts(userId: number): { unreadMessages: number; unreadNotifications: number } {
  const unreadMessages = Number(
    get<{ c: number }>(
      `SELECT COUNT(*) AS c
       FROM messages m JOIN conversations c ON c.id = m.conversation_id
       WHERE (c.buyer_id = ? OR c.seller_id = ?) AND m.sender_id <> ? AND m.read_at IS NULL`,
      userId,
      userId,
      userId,
    )?.c ?? 0,
  );
  const unreadNotifications = Number(
    get<{ c: number }>('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NULL', userId)?.c ?? 0,
  );
  return { unreadMessages, unreadNotifications };
}
