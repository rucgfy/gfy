import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { HttpError } from './http';

const here = path.dirname(fileURLToPath(import.meta.url));
const schemaPath = path.join(here, 'schema.sql');

let db: DatabaseSync | null = null;
let txDepth = 0;

export function nowIso(): string {
  return new Date().toISOString();
}

export function resolveDbPath(): string {
  return process.env.APP_DB_PATH || path.join(process.cwd(), 'data', 'app.db');
}

export function resolveDataDir(): string {
  return process.env.APP_DATA_DIR || path.join(process.cwd(), 'data');
}

export function resolveUploadDir(): string {
  return process.env.APP_UPLOAD_DIR || path.join(resolveDataDir(), 'uploads');
}

export function getDb(): DatabaseSync {
  if (db) return db;
  const dbPath = resolveDbPath();
  if (dbPath !== ':memory:') {
    fs.mkdirSync(path.dirname(dbPath), { recursive: true });
  }
  db = new DatabaseSync(dbPath);
  db.exec('PRAGMA foreign_keys = ON;');
  if (dbPath !== ':memory:') {
    try {
      db.exec('PRAGMA journal_mode = WAL;');
    } catch {
      // WAL is an optimisation; in-memory and some filesystems do not support it.
    }
  }
  const schema = fs.readFileSync(schemaPath, 'utf8');
  db.exec(schema);
  return db;
}

/** Close the current database handle (mainly for tests and seed scripts). */
export function closeDb(): void {
  if (db) {
    try {
      db.close();
    } catch {
      // ignore
    }
    db = null;
    txDepth = 0;
  }
}

/** Run a function inside a SQLite transaction. Nested calls use savepoints. */
export function transaction<T>(fn: () => T): T {
  const conn = getDb();
  const isOuter = txDepth === 0;
  const savepoint = `sp_${txDepth}`;
  if (isOuter) conn.exec('BEGIN IMMEDIATE');
  else conn.exec(`SAVEPOINT ${savepoint}`);
  txDepth += 1;
  try {
    const result = fn();
    if (isOuter) conn.exec('COMMIT');
    else conn.exec(`RELEASE SAVEPOINT ${savepoint}`);
    return result;
  } catch (err) {
    try {
      if (isOuter) conn.exec('ROLLBACK');
      else {
        conn.exec(`ROLLBACK TO SAVEPOINT ${savepoint}`);
        conn.exec(`RELEASE SAVEPOINT ${savepoint}`);
      }
    } catch {
      // Preserve the original error.
    }
    throw err;
  } finally {
    txDepth -= 1;
  }
}

/** Thin convenience wrappers around node:sqlite. */
export function all<T = any>(sql: string, ...params: any[]): T[] {
  return getDb().prepare(sql).all(...(params as any[])) as T[];
}

export function get<T = any>(sql: string, ...params: any[]): T | undefined {
  return getDb().prepare(sql).get(...(params as any[])) as T | undefined;
}

export function run(sql: string, ...params: any[]): { changes: number; lastInsertRowid: number } {
  const result = getDb().prepare(sql).run(...(params as any[])) as any;
  return {
    changes: Number(result?.changes ?? 0),
    lastInsertRowid: Number(result?.lastInsertRowid ?? 0),
  };
}

export function parseId(value: unknown, label = 'ID'): number {
  const n = Number(value);
  if (!Number.isInteger(n) || n <= 0) {
    throw new HttpError(400, `${label} 不合法`, 'BAD_REQUEST');
  }
  return n;
}

export function parseJsonArray(value: unknown): string[] {
  if (Array.isArray(value)) return value.filter((x): x is string => typeof x === 'string');
  if (typeof value !== 'string' || !value.trim()) return [];
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}
