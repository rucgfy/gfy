/**
 * Dedicated, deterministic server for Playwright end-to-end tests.
 * Uses its own database + uploads under .e2e/ and always rebuilds seed data first.
 */
import path from 'node:path';
import fs from 'node:fs';

const root = process.cwd();
const e2eDir = path.join(root, '.e2e');
fs.mkdirSync(e2eDir, { recursive: true });
process.env.NODE_ENV = 'test';
process.env.APP_DB_PATH = path.join(e2eDir, 'e2e.db');
process.env.APP_DATA_DIR = e2eDir;
process.env.APP_UPLOAD_DIR = path.join(e2eDir, 'uploads');
process.env.PORT = process.env.E2E_PORT || '3100';

const { resetAndSeed } = await import('../server/seed');
const { createApp } = await import('../server/app');
const { startOrderMaintenance } = await import('../server/services/orders');

console.log('[e2e] rebuilding e2e seed database…');
resetAndSeed();
const app = createApp();
const port = Number(process.env.PORT);
const server = app.listen(port, '127.0.0.1', () => {
  console.log(`[e2e] server ready at http://127.0.0.1:${port}`);
});
const timer = startOrderMaintenance(15_000);

function shutdown() {
  clearInterval(timer);
  server.close(() => process.exit(0));
}
process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
