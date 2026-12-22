import crypto from 'node:crypto';
import { all, get, nowIso, run, transaction } from './db';
import { HttpError } from './http';
import { POINT_KIND_LABELS } from '../shared/constants';
import type { PointsLedgerEntry } from '../shared/types';

export type TransferKind = 'grant' | 'checkin' | 'freeze' | 'release' | 'refund' | 'admin_adjust';
export type LedgerBucket = 'available' | 'frozen' | 'mint' | 'fee';

export interface LedgerEntryInput {
  userId?: number | null;
  bucket: LedgerBucket;
  delta: number;
}

export interface PostTransferInput {
  kind: TransferKind;
  orderId?: number | null;
  memo: string;
  entries: LedgerEntryInput[];
  transferId?: string;
}

/**
 * The single write path for point balances.
 *
 * Every call writes a `point_transfers` header plus balanced double-entry rows in
 * `point_ledger` and updates the relevant account. Total of all deltas must be 0:
 *   user available / frozen are positive assets;
 *   system:mint is a negative contra account (cumulative issuance);
 *   system:fee is a positive revenue account (cumulative fees collected).
 * The whole operation runs in a SQLite transaction (nested calls use savepoints).
 */
export function postTransfer(input: PostTransferInput): { transferId: string } {
  const entries = input.entries.filter((e) => e.delta !== 0);
  if (entries.length === 0) throw new HttpError(400, '积分流水不能为空');
  const sum = entries.reduce((acc, e) => acc + e.delta, 0);
  if (sum !== 0) throw new Error(`积分复式记账不平衡：${sum}`);

  return transaction(() => {
    const transferId = input.transferId || crypto.randomUUID();
    const createdAt = nowIso();
    run(
      'INSERT INTO point_transfers (id, kind, order_id, memo, created_at) VALUES (?, ?, ?, ?, ?)',
      transferId,
      input.kind,
      input.orderId ?? null,
      input.memo,
      createdAt,
    );

    for (const entry of entries) {
      if (!Number.isInteger(entry.delta)) throw new HttpError(400, '积分变动必须为整数');
      if (entry.bucket === 'mint' || entry.bucket === 'fee') {
        if (entry.userId != null) throw new Error('系统账户分录不应指定用户');
        const accountKey = `system:${entry.bucket}`;
        let row = get<{ balance: number }>('SELECT balance FROM point_system_accounts WHERE bucket = ?', entry.bucket);
        if (!row) {
          run('INSERT INTO point_system_accounts (bucket, balance, updated_at) VALUES (?, 0, ?)', entry.bucket, createdAt);
          row = { balance: 0 };
        }
        const next = row.balance + entry.delta;
        run('UPDATE point_system_accounts SET balance = ?, updated_at = ? WHERE bucket = ?', next, createdAt, entry.bucket);
        run(
          'INSERT INTO point_ledger (transfer_id, account_key, user_id, bucket, delta, balance_after, created_at) VALUES (?, ?, NULL, ?, ?, ?, ?)',
          transferId,
          accountKey,
          entry.bucket,
          entry.delta,
          next,
          createdAt,
        );
      } else {
        if (!entry.userId || !Number.isInteger(entry.userId)) throw new Error('用户积分分录缺少 userId');
        const userId = entry.userId;
        ensurePointAccount(userId);
        const account = get<{ available: number; frozen: number }>(
          'SELECT available, frozen FROM point_accounts WHERE user_id = ?',
          userId,
        )!;
        const nextAvailable = entry.bucket === 'available' ? account.available + entry.delta : account.available;
        const nextFrozen = entry.bucket === 'frozen' ? account.frozen + entry.delta : account.frozen;
        if (nextAvailable < 0) {
          throw new HttpError(400, '可用积分不足，无法完成本次操作', 'INSUFFICIENT_POINTS');
        }
        if (nextFrozen < 0) throw new Error('冻结积分不足，账本状态异常');
        run(
          'UPDATE point_accounts SET available = ?, frozen = ?, updated_at = ? WHERE user_id = ?',
          nextAvailable,
          nextFrozen,
          createdAt,
          userId,
        );
        const balanceAfter = entry.bucket === 'available' ? nextAvailable : nextFrozen;
        run(
          'INSERT INTO point_ledger (transfer_id, account_key, user_id, bucket, delta, balance_after, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
          transferId,
          `user:${userId}:${entry.bucket}`,
          userId,
          entry.bucket,
          entry.delta,
          balanceAfter,
          createdAt,
        );
      }
    }
    return { transferId };
  });
}

export function ensurePointAccount(userId: number, at = nowIso()): void {
  run('INSERT OR IGNORE INTO point_accounts (user_id, available, frozen, updated_at) VALUES (?, 0, 0, ?)', userId, at);
}

export function getPointBalances(userId: number): { available: number; frozen: number } {
  ensurePointAccount(userId);
  const row = get<{ available: number; frozen: number }>(
    'SELECT available, frozen FROM point_accounts WHERE user_id = ?',
    userId,
  );
  return { available: row?.available ?? 0, frozen: row?.frozen ?? 0 };
}

export function getSystemBalances(): { mint: number; fee: number } {
  const rows = all<{ bucket: 'mint' | 'fee'; balance: number }>('SELECT bucket, balance FROM point_system_accounts');
  const map = new Map(rows.map((r) => [r.bucket, r.balance]));
  return { mint: map.get('mint') ?? 0, fee: map.get('fee') ?? 0 };
}

/** Verify the double-entry invariant. Returns a report used by tests and admin health checks. */
export function auditLedger(): {
  balanced: boolean;
  totalUserAvailable: number;
  totalUserFrozen: number;
  mintBalance: number;
  feeBalance: number;
  imbalanceTransfers: { transferId: string; sum: number }[];
} {
  const userTotals = get<{ available: number; frozen: number }>(
    'SELECT COALESCE(SUM(available), 0) AS available, COALESCE(SUM(frozen), 0) AS frozen FROM point_accounts',
  )!;
  const system = getSystemBalances();
  const bad = all<{ transfer_id: string; total: number }>(
    'SELECT transfer_id, SUM(delta) AS total FROM point_ledger GROUP BY transfer_id HAVING SUM(delta) <> 0',
  );
  return {
    balanced: bad.length === 0 && userTotals.available + userTotals.frozen + system.mint + system.fee === 0,
    totalUserAvailable: userTotals.available,
    totalUserFrozen: userTotals.frozen,
    mintBalance: system.mint,
    feeBalance: system.fee,
    imbalanceTransfers: bad.map((r) => ({ transferId: r.transfer_id, sum: r.total })),
  };
}

interface LedgerRow {
  transfer_id: string;
  kind: string;
  order_id: number | null;
  memo: string;
  bucket: 'available' | 'frozen';
  delta: number;
  balance_after: number;
  ledger_id: number;
  order_no?: string | null;
  created_at: string;
}

/**
 * User-facing point statement: one row per transfer, with available/frozen deltas
 * aggregated from the double-entry lines.
 */
export function getUserLedger(userId: number, limit = 100): PointsLedgerEntry[] {
  const rows = all<LedgerRow>(
    `SELECT t.id AS transfer_id, t.kind, t.order_id, t.memo, t.created_at,
            l.bucket, l.delta, l.balance_after, l.id AS ledger_id, o.order_no
     FROM point_ledger l
     JOIN point_transfers t ON t.id = l.transfer_id
     LEFT JOIN orders o ON o.id = t.order_id
     WHERE l.user_id = ?
     ORDER BY l.id DESC
     LIMIT ?`,
    userId,
    Math.max(1, Math.min(limit, 500)),
  );

  const grouped = new Map<string, PointsLedgerEntry>();
  const order: string[] = [];
  for (const row of rows) {
    let entry = grouped.get(row.transfer_id);
    if (!entry) {
      entry = {
        transferId: row.transfer_id,
        kind: row.kind,
        kindLabel: (POINT_KIND_LABELS as Record<string, string>)[row.kind] || row.kind,
        orderId: row.order_id,
        orderNo: row.order_no ?? null,
        memo: row.memo,
        availableDelta: 0,
        frozenDelta: 0,
        availableAfter: null,
        frozenAfter: null,
        createdAt: row.created_at,
      };
      grouped.set(row.transfer_id, entry);
      order.push(row.transfer_id);
    }
    if (row.bucket === 'available') {
      entry.availableDelta += row.delta;
      entry.availableAfter = row.balance_after;
    } else if (row.bucket === 'frozen') {
      entry.frozenDelta += row.delta;
      entry.frozenAfter = row.balance_after;
    }
  }
  return order.map((id) => grouped.get(id)!);
}

export function getLedgerKindLabel(kind: string): string {
  return (POINT_KIND_LABELS as Record<string, string>)[kind] || kind;
}
