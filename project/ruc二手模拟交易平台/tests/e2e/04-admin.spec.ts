/**
 * 04 · 管理后台：权限、商品审核（通过/驳回）、纠纷仲裁、举报处理、用户积分调整、审计日志
 *
 * Every subject is created through the API ahead of time. Admin actions are
 * performed through the real /admin console UI, then verified via the API
 * (order/points/listing/audit state) and, where useful, through the buyer/seller
 * accounts' own sessions.
 */
import { expect, test } from './fixtures';
import {
  ADMIN_LOGIN,
  ApiActors,
  createDisputedOrder,
  createListing,
  expectPageHeading,
  getListing,
  getOrder,
  getPoints,
  loginViaUi,
  readJson,
  uniqueTail,
  type TestStudent,
} from './helpers';
import type { AdminDisputeListResponse, AdminReportListResponse, AuditLog, Listing } from '../../shared/types';

let actors: ApiActors;
let adminApi: Awaited<ReturnType<ApiActors['admin']>>;

let plainStudent: TestStudent;

let approveSeller: TestStudent;
let rejectSeller: TestStudent;
let pendingApprove: Listing;
let pendingReject: Listing;

let disputeBuyer: TestStudent;
let disputeSeller: TestStudent;
let disputeListing: Listing;
let disputeOrderId: number;
let disputeId: number;

let reportReporter: TestStudent;
let reportSeller: TestStudent;
let reportListing: Listing;
let reportId: number;

let pointsTarget: TestStudent;

const REJECT_REASON = '商品图片与描述不符，请补充实物细节图后重新提交审核。';
const DISPUTE_NOTE = '经核实商品存在明显划痕，与描述不符；裁定退款给买家，商品重新上架。';
const REPORT_NOTE = '经核实商品描述与实物不符，已下架商品并提醒卖家规范发布。';
const POINTS_REASON = '端到端验收：校园活动志愿服务奖励';

async function loginAdminViaUi(page: import('@playwright/test').Page): Promise<void> {
  await loginViaUi(page, ADMIN_LOGIN.loginId, ADMIN_LOGIN.password);
  await page.waitForURL((url) => url.pathname === '/admin', { timeout: 20_000 });
  await expect(page.getByRole('heading', { level: 1, name: /，拾集小管家$/ })).toBeVisible({ timeout: 15_000 });
}

test.beforeAll(async () => {
  actors = new ApiActors();
  adminApi = await actors.admin();

  plainStudent = await actors.register('普通同学');

  approveSeller = await actors.register('审核卖家甲');
  rejectSeller = await actors.register('审核卖家乙');
  pendingApprove = await createListing(approveSeller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 待审核·线性代数教材`,
    categorySlug: 'books',
    pricePoints: 150,
    action: 'submit',
    approve: false,
  });
  pendingReject = await createListing(rejectSeller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 待审核·描述不符商品`,
    categorySlug: 'digital',
    pricePoints: 260,
    action: 'submit',
    approve: false,
  });

  disputeBuyer = await actors.register('仲裁买家');
  disputeSeller = await actors.register('仲裁卖家');
  disputeListing = await createListing(disputeSeller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 仲裁用·头戴式蓝牙耳机`,
    categorySlug: 'digital',
    pricePoints: 500,
    originalPrice: 899,
    tags: ['数码', '可小刀'],
  });
  const disputed = await createDisputedOrder(disputeBuyer, disputeSeller, disputeListing.id, {
    reason: '商品与描述不符',
    description: '端到端验收：收到的耳机有明显划痕，与页面描述不符，申请平台核实退款。',
  });
  disputeOrderId = disputed.id;
  disputeId = disputed.dispute!.id;

  reportReporter = await actors.register('举报同学');
  reportSeller = await actors.register('被举报卖家');
  reportListing = await createListing(reportSeller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 被举报·九成新台灯`,
    categorySlug: 'dorm',
    pricePoints: 120,
    tags: ['宿舍', '可小刀'],
  });
  const reportBody = await readJson<{ report: { id: number } }>(
    await reportReporter.api.post('/api/reports', {
      data: {
        targetType: 'listing',
        targetId: reportListing.id,
        reason: '虚假描述 / 图文不符',
        description: '端到端验收：商品描述与实物严重不符，申请管理员核实处理。',
      },
    }),
    201,
    '提交举报',
  );
  reportId = reportBody.report.id;

  pointsTarget = await actors.register('调分同学');
});

test.afterAll(async () => {
  await actors.dispose();
});

test.describe('后台权限', () => {
  test('普通学生访问 /admin 被重定向回首页，管理 API 返回 403', async ({ page }) => {
    await loginViaUi(page, plainStudent.loginId, plainStudent.password);
    await page.waitForURL((url) => url.pathname === '/');
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);

    await page.goto('/admin');
    await page.waitForURL((url) => url.pathname === '/', { timeout: 15_000 });
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);
    await expect(page.getByRole('heading', { name: /，拾集小管家$/ })).toHaveCount(0);
    await expect(page.getByRole('navigation', { name: '管理后台导航' })).toHaveCount(0);

    await page.goto('/admin/users');
    await page.waitForURL((url) => url.pathname === '/', { timeout: 15_000 });
    await expect(page).toHaveURL(/\/$/);

    // Even if the route guard were bypassed, the API rejects the student.
    const stats = await plainStudent.api.get('/api/admin/stats');
    expect(stats.status(), '普通学生调用管理统计接口应返回 403').toBe(403);
    const users = await plainStudent.api.get('/api/admin/users');
    expect(users.status(), '普通学生调用管理用户接口应返回 403').toBe(403);
  });
});

test.describe('管理后台核心操作', () => {
  test('管理员登录 → 运营总览 → 商品审核：通过一件、驳回一件（必填原因）', async ({ page, browser, consoleGuard }) => {
    await loginAdminViaUi(page);

    // Dashboard: real stats + charts + pending queue are rendered.
    await expect(page.getByRole('heading', { name: '近 7 日流转趋势' })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole('heading', { name: '待审核队列' })).toBeVisible();
    await expect(page.getByRole('heading', { name: '在售商品 · 分类分布' })).toBeVisible();
    await expect(page.getByText('待处理纠纷').first()).toBeVisible();

    // Navigate via the admin sidebar.
    await page.getByRole('navigation', { name: '管理后台导航' }).getByRole('link', { name: /商品审核/ }).click();
    await page.waitForURL((url) => url.pathname === '/admin/listings', { timeout: 15_000 });
    await expectPageHeading(page, '商品审核');

    const search = page.getByRole('textbox', { name: '搜索商品标题或卖家昵称' });

    // ---- Approve ----
    await search.fill(pendingApprove.title);
    await search.press('Enter');
    const approveButton = page.getByRole('button', { name: `通过商品「${pendingApprove.title}」的审核` });
    await expect(approveButton).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('待审核').first()).toBeVisible();
    await approveButton.click();
    await expect(page.getByText(`已通过审核，「${pendingApprove.title}」现已上架`)).toBeVisible({ timeout: 10_000 });
    await expect(approveButton).toHaveCount(0, { timeout: 15_000 });

    const approvedApi = await readJson<{ items: Listing[]; total: number }>(
      await adminApi.get(`/api/admin/listings?q=${encodeURIComponent(pendingApprove.title)}`),
      200,
      '管理员查询已通过商品',
    );
    expect(approvedApi.total).toBe(1);
    expect(approvedApi.items[0].id).toBe(pendingApprove.id);
    expect(approvedApi.items[0].status).toBe('active');
    expect(approvedApi.items[0].publishedAt).toBeTruthy();

    // ---- Reject (reason required) ----
    await search.fill(pendingReject.title);
    await search.press('Enter');
    const rejectButton = page.getByRole('button', { name: `驳回商品「${pendingReject.title}」` });
    await expect(rejectButton).toBeVisible({ timeout: 15_000 });
    await rejectButton.click();

    const rejectDialog = page.getByRole('dialog', { name: '驳回商品审核' });
    await expect(rejectDialog).toBeVisible();
    await expect(rejectDialog.getByText(pendingReject.title).first()).toBeVisible();

    // Empty reason is rejected client-side with an inline message.
    await rejectDialog.getByRole('button', { name: '确认驳回' }).click();
    await expect(rejectDialog.getByText(/请填写至少 2 个字的驳回原因/)).toBeVisible();
    await expect(rejectDialog).toBeVisible();

    await page.locator('#listing-reject-reason').fill(REJECT_REASON);
    await rejectDialog.getByRole('button', { name: '确认驳回' }).click();
    await expect(rejectDialog).toHaveCount(0, { timeout: 15_000 });
    await expect(page.getByText(`已驳回「${pendingReject.title}」，并通知卖家修改后重新提交`)).toBeVisible();

    const rejectedApi = await readJson<{ items: Listing[]; total: number }>(
      await adminApi.get(`/api/admin/listings?q=${encodeURIComponent(pendingReject.title)}`),
      200,
      '管理员查询已驳回商品',
    );
    expect(rejectedApi.total).toBe(1);
    expect(rejectedApi.items[0].status).toBe('rejected');
    expect(rejectedApi.items[0].rejectReason).toBe(REJECT_REASON);

    // Seller can see the rejection reason in their own listings UI (separate context: no admin cookie).
    const sellerContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' });
    const sellerPage = await sellerContext.newPage();
    consoleGuard.attach(sellerPage);
    await sellerPage.goto('/login');
    await sellerPage.locator('#loginId').fill(rejectSeller.loginId);
    await sellerPage.locator('#password').fill(rejectSeller.password);
    await sellerPage.getByRole('button', { name: '登录拾集', exact: true }).click();
    await sellerPage.waitForURL((url) => url.pathname === '/', { timeout: 20_000 });
    await sellerPage.goto('/me/listings?status=rejected');
    await expectPageHeading(sellerPage, '我的发布', 2);
    await expect(sellerPage.getByText(pendingReject.title).first()).toBeVisible({ timeout: 15_000 });
    await expect(sellerPage.getByText(new RegExp(REJECT_REASON.slice(0, 10))).first()).toBeVisible();
    await sellerContext.close();
  });

  test('管理员仲裁纠纷：查看待处理纠纷 → 退款给买家（两步确认）→ 订单退款、积分解冻、商品重新上架', async ({ page }) => {
    await loginAdminViaUi(page);
    await page.goto('/admin/disputes');
    await expectPageHeading(page, '纠纷处理');

    const openButton = page.getByRole('button', { name: `查看并处理纠纷 #${disputeId}` });
    await expect(openButton).toBeVisible({ timeout: 15_000 });
    await openButton.click();

    const dialog = page.getByRole('dialog', { name: '纠纷处理' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText('商品与描述不符').first()).toBeVisible();
    await expect(dialog.getByRole('radiogroup', { name: '裁决结果' })).toBeVisible();

    // Choose refund + note, then go through the confirmation step.
    const refundRadio = dialog.getByRole('radio', { name: /退款给买家/ });
    await refundRadio.click();
    await expect(refundRadio).toHaveAttribute('aria-checked', 'true');
    await page.locator('#dispute-resolution-note').fill(DISPUTE_NOTE);

    // Validation guard: confirm step must not be reachable without a note.
    await dialog.getByRole('button', { name: '下一步：确认裁决' }).click();
    const confirmButton = dialog.getByRole('button', { name: '确认退款给买家' });
    await expect(confirmButton).toBeVisible();
    await expect(dialog.getByRole('heading', { name: '退款给买家' })).toBeVisible();
    await expect(dialog.getByText(DISPUTE_NOTE)).toBeVisible();
    await expect(dialog.getByText('此操作不可撤销')).toBeVisible();
    await confirmButton.click();
    await expect(dialog).toHaveCount(0, { timeout: 15_000 });
    await expect(page.getByText('已裁定退款给买家，订单已退款')).toBeVisible({ timeout: 10_000 });

    // Order refunded, buyer's frozen points returned, listing active again.
    const refundedOrder = await getOrder(adminApi, disputeOrderId);
    expect(refundedOrder.status).toBe('refunded');
    expect(refundedOrder.dispute?.status).toBe('resolved_refund');
    expect(refundedOrder.dispute?.resolutionNote).toBe(DISPUTE_NOTE);
    expect(refundedOrder.dispute?.resolvedBy).toBeTruthy();

    const buyerPoints = await getPoints(disputeBuyer.api);
    expect(buyerPoints.available, '退款后买家可用积分应恢复为数注册礼 2000').toBe(disputeBuyer.initialPoints);
    expect(buyerPoints.frozen).toBe(0);
    const buyerLedger = buyerPoints.ledger.find((entry) => entry.kind === 'refund');
    expect(buyerLedger, '买家积分流水应包含退款').toBeTruthy();

    const listingAfterRefund = await getListing(adminApi, disputeListing.id);
    expect(listingAfterRefund.status, '退款后商品应重新上架').toBe('active');

    // The resolved dispute now shows up under the 已处理 tab with its resolution.
    const resolvedList = await readJson<AdminDisputeListResponse>(
      await adminApi.get('/api/admin/disputes?status=resolved'),
      200,
      '查询已处理纠纷',
    );
    const resolvedDispute = resolvedList.items.find((item) => item.id === disputeId);
    expect(resolvedDispute, '纠纷应出现在已处理列表').toBeTruthy();
    expect(resolvedDispute!.status).toBe('resolved_refund');
    await page.getByRole('button', { name: /^已处理/ }).click();
    await page.waitForURL((url) => url.searchParams.get('status') === 'resolved');
    await expect(page.getByText('裁决结果：退款给买家').first()).toBeVisible({ timeout: 15_000 });
  });

  test('管理员处理举报：填写说明并勾选「同时下架该商品」→ 举报已处理、商品已下架', async ({ page }) => {
    await loginAdminViaUi(page);
    await page.goto('/admin/reports');
    await expectPageHeading(page, '举报中心');

    const handleButton = page.getByRole('button', { name: `处理举报 #${reportId}` });
    await expect(handleButton).toBeVisible({ timeout: 15_000 });
    await handleButton.click();

    const dialog = page.getByRole('dialog', { name: '处理举报' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText(reportListing.title).first()).toBeVisible();
    await expect(dialog.getByText('虚假描述 / 图文不符').first()).toBeVisible();

    // Resolve with takedown enabled.
    const checkbox = dialog.getByRole('checkbox');
    await expect(checkbox).toBeEnabled();
    await expect(checkbox).not.toBeChecked();
    await checkbox.check();
    await expect(checkbox).toBeChecked();
    await page.locator('#report-resolution-note').fill(REPORT_NOTE);
    await dialog.getByRole('button', { name: '确认处理' }).click();
    await expect(dialog).toHaveCount(0, { timeout: 15_000 });
    await expect(page.getByText('举报已处理，相关商品已下架并通知卖家')).toBeVisible({ timeout: 10_000 });
    await expect(handleButton).toHaveCount(0, { timeout: 15_000 });

    // Report is resolved; the listing has been taken down.
    const resolvedReports = await readJson<AdminReportListResponse>(
      await adminApi.get('/api/admin/reports?status=resolved'),
      200,
      '查询已处理举报',
    );
    const resolvedReport = resolvedReports.items.find((item) => item.id === reportId);
    expect(resolvedReport, '举报应出现在已处理列表').toBeTruthy();
    expect(resolvedReport!.status).toBe('resolved');
    expect(resolvedReport!.resolutionNote).toBe(REPORT_NOTE);

    const listingAfterReport = await getListing(adminApi, reportListing.id);
    expect(listingAfterReport.status, '勾选同时下架后商品应变为已下架').toBe('off_shelf');

    // The reporter is notified about the outcome.
    const reporterNotifs = await readJson<{ items: Array<{ type: string; title: string; content: string }> }>(
      await reportReporter.api.get('/api/notifications'),
      200,
      '查询举报人通知',
    );
    expect(reporterNotifs.items.some((n) => n.type === 'report' && n.content.includes('已处理'))).toBe(true);
  });

  test('管理员调整用户积分：+50 并必填原因 → 余额与流水即时更新', async ({ page }) => {
    await loginAdminViaUi(page);
    await page.goto('/admin/users');
    await expectPageHeading(page, '用户管理');

    const search = page.getByRole('textbox', { name: '搜索用户昵称、姓名、学号、登录账号或学院' });
    await search.fill(pointsTarget.nickname);
    await search.press('Enter');

    const adjustButton = page.getByRole('button', { name: `调整用户「${pointsTarget.nickname}」的积分` });
    await expect(adjustButton).toBeVisible({ timeout: 15_000 });
    await adjustButton.click();

    const dialog = page.getByRole('dialog', { name: '调整用户积分' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText(pointsTarget.nickname).first()).toBeVisible();

    // Empty submit must be blocked (client-side validation).
    await dialog.getByRole('button', { name: '确认调整' }).click();
    await expect(dialog.getByText('请输入非零整数，例如 100 或 -50')).toBeVisible();
    await expect(dialog.getByText('请填写至少 2 个字的调整原因')).toBeVisible();

    await page.locator('#user-points-amount').fill('50');
    await page.locator('#user-points-reason').fill(POINTS_REASON);
    // Live preview of the balance after adjustment.
    await expect(dialog.getByText('2,050').first()).toBeVisible();
    await dialog.getByRole('button', { name: '确认调整' }).click();
    await expect(dialog).toHaveCount(0, { timeout: 15_000 });
    await expect(page.getByText(`已为「${pointsTarget.nickname}」发放 50 积分`)).toBeVisible({ timeout: 10_000 });

    // Balance updated via the user's own points API + ledger entry with the reason.
    const pointsAfter = await getPoints(pointsTarget.api);
    expect(pointsAfter.available).toBe(pointsTarget.initialPoints + 50);
    expect(pointsAfter.frozen).toBe(0);
    const adjustEntry = pointsAfter.ledger.find((entry) => entry.kind === 'admin_adjust');
    expect(adjustEntry, '积分流水应包含管理员调整').toBeTruthy();
    expect(adjustEntry!.availableDelta).toBe(50);
    expect(adjustEntry!.memo).toContain(POINTS_REASON);

    // Admin list reflects the new balance.
    const usersApi = await readJson<{ items: Array<{ id: number; available: number }> }>(
      await adminApi.get(`/api/admin/users?q=${encodeURIComponent(pointsTarget.nickname)}`),
      200,
      '管理员查询调分后用户',
    );
    const targetRow = usersApi.items.find((item) => item.id === pointsTarget.id);
    expect(targetRow?.available).toBe(pointsTarget.initialPoints + 50);

    // The user got a notification about the adjustment.
    const notifs = await readJson<{ items: Array<{ type: string; title: string; content: string }> }>(
      await pointsTarget.api.get('/api/notifications'),
      200,
      '查询调分用户通知',
    );
    expect(notifs.items.some((n) => n.type === 'points' && n.content.includes('50'))).toBe(true);
  });

  test('审计日志：审核、纠纷、举报、积分操作均写入并可在后台查看', async ({ page }) => {
    // Verify the audit trail through the API first (exact action codes).
    const auditApi = await readJson<{ items: AuditLog[] }>(
      await adminApi.get('/api/admin/audit-logs?limit=200'),
      200,
      '查询审计日志',
    );
    const actions = new Set(auditApi.items.map((item) => item.action));
    for (const expected of ['listing.approve', 'listing.reject', 'dispute.refund', 'report.takedown', 'points.adjust']) {
      expect(actions.has(expected), `审计日志应包含 ${expected}`).toBe(true);
    }
    const disputeLog = auditApi.items.find((item) => item.action === 'dispute.refund');
    expect(disputeLog?.detail).toContain(DISPUTE_NOTE);
    const pointsLog = auditApi.items.find((item) => item.action === 'points.adjust');
    expect(pointsLog?.detail).toContain(pointsTarget.nickname);

    // And through the admin audit page UI.
    await loginAdminViaUi(page);
    await page.goto('/admin/audit');
    await expectPageHeading(page, '审计日志');
    await expect(page.getByText('通过商品审核').first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('纠纷裁决 · 退款给买家').first()).toBeVisible();
    await expect(page.getByText('处理举报并下架商品').first()).toBeVisible();
    await expect(page.getByText('调整用户积分').first()).toBeVisible();

    // The page lists 12 rows per page; search narrows it to the rejected listing log.
    const auditSearch = page.getByRole('textbox', { name: '搜索管理员、动作、对象或详情关键字' });
    await auditSearch.fill(pendingReject.title);
    await auditSearch.press('Enter');
    await expect(page.getByText('驳回商品审核').first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(pendingReject.title).first()).toBeVisible();
    await expect(page.getByText(REJECT_REASON).first()).toBeVisible();
  });
});
