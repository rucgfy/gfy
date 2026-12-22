/**
 * 验证：api-trade 的自动维护任务不会立刻改变种子订单。
 * 用法：npx tsx scripts/check-maintenance.ts
 */
import { all, closeDb, getDb } from '../server/db';
import { runOrderMaintenance } from '../server/services/orders';
import { auditLedger } from '../server/ledger';

getDb();
const ordersBefore = JSON.stringify(all('SELECT id, status, updated_at, expires_at, auto_confirm_at FROM orders ORDER BY id'));
const listingsBefore = JSON.stringify(all('SELECT id, status, updated_at, sold_at FROM listings ORDER BY id'));
const ledgerBefore = JSON.stringify(auditLedger());

const result = runOrderMaintenance();

const ordersAfter = JSON.stringify(all('SELECT id, status, updated_at, expires_at, auto_confirm_at FROM orders ORDER BY id'));
const listingsAfter = JSON.stringify(all('SELECT id, status, updated_at, sold_at FROM listings ORDER BY id'));
const ledgerAfter = JSON.stringify(auditLedger());

const unchanged = ordersBefore === ordersAfter && listingsBefore === listingsAfter && ledgerBefore === ledgerAfter;
console.log('runOrderMaintenance() ->', JSON.stringify(result));
console.log('orders/listings/ledger unchanged:', unchanged);
const pending = all<any>("SELECT order_no, status, expires_at, auto_confirm_at FROM orders WHERE status IN ('pending_payment','pending_confirm')");
console.log(JSON.stringify(pending, null, 2));
console.log('auditLedger balanced:', auditLedger().balanced);
closeDb();
if (!unchanged || result.expired !== 0 || result.autoCompleted !== 0) {
  console.error('✗ 维护任务改变了种子数据，请检查 seed 的时间设置！');
  process.exitCode = 1;
} else {
  console.log('✓ 维护任务未改变种子订单（pending_payment 还有 30+ 分钟，pending_confirm auto_confirm_at 在未来）');
}
