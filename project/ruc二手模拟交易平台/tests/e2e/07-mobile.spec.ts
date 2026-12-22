/**
 * 07 · 移动端响应式 (390×844)：核心页面无横向溢出、内容与关键操作可见可点。
 * Covers login → home → browse (filter sheet) → detail (purchase dialog) → order detail (handover code)
 * → points → me → messages, plus admin dashboard/listings/disputes/users/reports.
 */
import { expect, test } from './fixtures';
import {
  ADMIN_LOGIN,
  ApiActors,
  createListing,
  createPaidOrder,
  expectNoHorizontalOverflow,
  expectPageHeading,
  loginStudentViaUi,
  uniqueTail,
  type TestStudent,
} from './helpers';
import type { Listing } from '../../shared/types';

test.use({ viewport: { width: 390, height: 844 } });

let actors: ApiActors;
let buyer: TestStudent;
let seller: TestStudent;
let listing: Listing;
let listingActive: Listing;
let orderId: number;

test.beforeAll(async () => {
  actors = new ApiActors();
  const adminApi = await actors.admin();
  buyer = await actors.register('移动买家');
  seller = await actors.register('移动卖家');
  listing = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 移动端·宿舍护眼台灯`,
    categorySlug: 'dorm',
    pricePoints: 120,
    originalPrice: 219,
    tags: ['宿舍', '毕业季', '可小刀'],
  });
  const paid = await createPaidOrder(buyer, listing.id);
  orderId = paid.id;
  // The listing above becomes reserved by the paid order, so a separate active
  // listing is used to exercise the mobile detail page purchase dialog.
  listingActive = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 移动端·图书馆帆布托特包`,
    categorySlug: 'fashion',
    pricePoints: 120,
    originalPrice: 199,
    tags: ['毕业季', '可小刀'],
  });
});

test.afterAll(async () => {
  await actors.dispose();
});

test('移动端学生主链路：登录→首页→逛闲置→详情→订单→积分→个人中心→消息 均无横向溢出', async ({ page }) => {
  // ---- login ----
  await page.goto('/login');
  await expectPageHeading(page, /回到拾集/);
  await expect(page.getByRole('button', { name: '登录拾集', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '一键体验买家体验账号' })).toBeVisible();
  await expectNoHorizontalOverflow(page, '移动端登录页');
  await page.locator('#loginId').fill(buyer.loginId);
  await page.locator('#password').fill(buyer.password);
  await page.getByRole('button', { name: '登录拾集', exact: true }).click();
  await page.waitForURL((url) => url.pathname === '/', { timeout: 20_000 });
  await expect(page.locator('header button[aria-haspopup="menu"]')).toBeVisible({ timeout: 15_000 });

  // ---- home ----
  await expectPageHeading(page, /让好物，在校园里\s*再走一程/);
  await expect(page.getByRole('navigation', { name: '移动端导航' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '搜索闲置好物' })).toBeVisible();
  await expect(page.getByRole('link', { name: '首页', exact: true }).last()).toBeVisible();
  await expectNoHorizontalOverflow(page, '移动端首页');

  // ---- browse + mobile filter sheet ----
  await page.goto('/browse');
  await expectPageHeading(page, '逛闲置。');
  await expect(page.locator('#browse-results article').first()).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端逛闲置');

  await page.getByRole('button', { name: '筛选', exact: true }).click();
  const filterDialog = page.getByRole('dialog', { name: '筛选好物' });
  await expect(filterDialog).toBeVisible();
  await filterDialog.getByRole('button', { name: '中关村', exact: true }).click();
  await page.waitForURL((url) => url.searchParams.get('campus') === '中关村校区');
  await filterDialog.getByRole('button', { name: /查看 \d+ 件好物/ }).click();
  await expect(filterDialog).toHaveCount(0);
  await expect(page.getByText(/已按 1 个条件筛选/)).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端逛闲置（筛选后）');

  // ---- listing detail + purchase dialog (open, inspect, close) ----
  await page.goto(`/item/${listingActive.id}`);
  await expectPageHeading(page, listingActive.title);
  const buyButton = page.getByRole('button', { name: '立即兑换' }).first();
  await buyButton.scrollIntoViewIfNeeded();
  await expect(buyButton).toBeVisible();
  await expect(page.getByRole('button', { name: '聊一聊' }).first()).toBeVisible();
  await expectNoHorizontalOverflow(page, '移动端商品详情');
  await buyButton.click();
  const buyDialog = page.getByRole('dialog', { name: '确认兑换这件好物' });
  await expect(buyDialog).toBeVisible();
  await buyDialog.getByRole('button', { name: '再想想' }).click();
  await expect(buyDialog).toHaveCount(0);

  // ---- order detail (buyer, pending_handover with code) ----
  await page.goto(`/me/orders/${orderId}`);
  await expectPageHeading(page, '积分已托管，等待当面交接', 1);
  await expect(page.getByRole('group', { name: /^交接码 / })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('button', { name: '确认收货', exact: true }).first()).toBeVisible();
  await expectNoHorizontalOverflow(page, '移动端订单详情');

  // ---- points ----
  await page.goto('/me/points');
  await expectPageHeading(page, '每一分，都有来处', 1);
  await expect(page.getByRole('region', { name: '可用积分' })).toContainText('1,880');
  await expect(page.getByRole('button', { name: /签到领取 \+10 积分/ })).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端积分明细');

  // ---- me center ----
  await page.goto('/me');
  await expectPageHeading(page, '个人中心', 1);
  await expect(page.getByRole('navigation', { name: '个人中心导航' }).first()).toBeVisible();
  await expectNoHorizontalOverflow(page, '移动端个人中心');

  // ---- messages ----
  await page.goto('/messages');
  await expectPageHeading(page, '把话说开，把好物交接好', 1);
  await expectNoHorizontalOverflow(page, '移动端消息');
});

test('移动端管理后台：总览 / 商品审核 / 纠纷 / 用户 / 举报 无横向溢出、标题与关键操作可见', async ({ page }) => {
  const login = await page.context().request.post('/api/auth/login', { data: ADMIN_LOGIN });
  expect(login.status()).toBe(200);

  await page.goto('/admin');
  await expect(page.getByRole('heading', { level: 1, name: /，拾集小管家$/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('heading', { name: '近 7 日流转趋势' })).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端后台总览');

  await page.goto('/admin/listings');
  await expectPageHeading(page, '商品审核');
  // Newest listings may be reserved; switch to the 待审核 tab so pending cards are shown.
  await page.getByRole('button', { name: /^待审核/ }).click();
  await page.waitForURL((url) => url.searchParams.get('status') === 'pending');
  const adminSearch = page.getByRole('textbox', { name: '搜索商品标题或卖家昵称' });
  await expect(adminSearch).toBeVisible({ timeout: 15_000 });
  // A key moderation action is rendered and clickable on mobile (mobile cards).
  const approveBtn = page.getByRole('button', { name: /^通过商品「.+」的审核$/ }).first();
  await expect(approveBtn).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端后台商品审核');

  await page.goto('/admin/disputes');
  await expectPageHeading(page, '纠纷处理');
  await expect(page.getByRole('button', { name: /^查看(并处理)?纠纷 #/ }).first()).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端后台纠纷处理');

  await page.goto('/admin/users');
  await expectPageHeading(page, '用户管理');
  await expect(page.getByRole('textbox', { name: '搜索用户昵称、姓名、学号、登录账号或学院' })).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端后台用户管理');

  await page.goto('/admin/reports');
  await expectPageHeading(page, '举报中心');
  await expect(page.getByRole('button', { name: /^处理举报 #/ }).first()).toBeVisible({ timeout: 15_000 });
  await expectNoHorizontalOverflow(page, '移动端后台举报中心');
});
