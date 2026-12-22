import { createApp } from './app';
import { getDb } from './db';
import { seedIfEmpty } from './seed';
import { startOrderMaintenance } from './services/orders';

getDb();
seedIfEmpty();

const app = createApp();
const port = Number(process.env.PORT || 3000);
const server = app.listen(port, '127.0.0.1', () => {
  console.log('');
  console.log('  拾集 RUC · 校园二手交易平台');
  console.log(`  API:      http://127.0.0.1:${port}/api`);
  console.log(`  Web:      http://127.0.0.1:${port}  (开发模式请访问 Vite: http://127.0.0.1:5173)`);
  console.log('  演示账号: 2023200123 / ruc123456  ·  2024100567 / ruc123456  ·  admin / admin123456');
  console.log('');
});

const maintenanceTimer = startOrderMaintenance(20_000);

function shutdown() {
  clearInterval(maintenanceTimer);
  server.close(() => process.exit(0));
}

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
