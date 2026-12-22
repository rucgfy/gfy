/**
 * 06 · 聊天（买家发起会话 → 卖家未读 → 回复 → 买家看到）与签到 / 积分流水
 */
import { expect, test } from './fixtures';
import {
  ApiActors,
  createListing,
  expectPageHeading,
  getPoints,
  loginStudentViaUi,
  readJson,
  uniqueTail,
  type TestStudent,
} from './helpers';
import type { ConversationDetail, ConversationSummary, Listing } from '../../shared/types';

let actors: ApiActors;
let seller: TestStudent;
let buyer: TestStudent;
let listing: Listing;
let checkinUser: TestStudent;

const MSG_BUYER = '同学你好，这本教材还在吗？今晚图书馆南门方便面交吗？';
const MSG_SELLER = '在的，今晚七点图书馆南门可以，我带上书和笔记～';

test.beforeAll(async () => {
  actors = new ApiActors();
  const adminApi = await actors.admin();
  seller = await actors.register('聊天卖家');
  buyer = await actors.register('聊天买家');
  checkinUser = await actors.register('签到同学');
  listing = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 聊天用·新闻采访与写作教材`,
    categorySlug: 'books',
    pricePoints: 88,
    originalPrice: 160,
    tags: ['教材', '可小刀'],
  });
});

test.afterAll(async () => {
  await actors.dispose();
});

test.describe('聊天', () => {
  test('买家从详情「聊一聊」发起会话并发送消息；卖家有未读→打开会话回复；买家看到回复', async ({
    page,
    browser,
    consoleGuard,
  }) => {
    await loginStudentViaUi(page, buyer);
    await page.goto(`/item/${listing.id}`);
    await expectPageHeading(page, listing.title);
    await page.getByRole('button', { name: '聊一聊' }).click();
    await page.waitForURL(/\/messages\/\d+$/, { timeout: 20_000 });
    const convId = Number(new URL(page.url()).pathname.split('/').pop());
    expect(convId).toBeGreaterThan(0);

    await expectPageHeading(page, '把话说开，把好物交接好');
    const input = page.getByRole('textbox', { name: '输入消息' });
    await expect(input).toBeVisible({ timeout: 15_000 });
    await input.fill(MSG_BUYER);
    await page.getByRole('button', { name: '发送消息' }).click();
    await expect(page.getByText(MSG_BUYER).first()).toBeVisible({ timeout: 10_000 });
    await expect(input).toHaveValue('');

    // Seller has unread messages and one conversation in their list.
    const badges = await readJson<{ messages: number; notifications: number }>(
      await seller.api.get('/api/me/badges'),
      200,
      '卖家读取未读角标',
    );
    expect(badges.messages, '卖家应有未读消息').toBeGreaterThanOrEqual(1);
    const sellerConvs = await readJson<{ items: ConversationSummary[] }>(
      await seller.api.get('/api/conversations'),
      200,
      '卖家读取会话列表',
    );
    const sellerConv = sellerConvs.items.find((item) => item.id === convId);
    expect(sellerConv, '卖家会话列表应包含新会话').toBeTruthy();
    expect(sellerConv!.unreadCount).toBeGreaterThanOrEqual(1);
    expect(sellerConv!.otherUser.id).toBe(buyer.id);
    expect(sellerConv!.lastMessage?.content).toBe(MSG_BUYER);

    // Seller logs in from another context, sees the unread conversation, replies.
    const sellerContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' });
    const sellerPage = await sellerContext.newPage();
    consoleGuard.attach(sellerPage);
    try {
      await loginStudentViaUi(sellerPage, seller);
      await sellerPage.goto('/messages');
      await expectPageHeading(sellerPage, '把话说开，把好物交接好');
      const convLink = sellerPage.locator(`a[href="/messages/${convId}"]`);
      await expect(convLink).toBeVisible({ timeout: 15_000 });
      await expect(convLink).toContainText(buyer.nickname);
      await expect(convLink).toContainText(listing.title);
      await expect(sellerPage.getByText(MSG_BUYER).first()).toBeVisible();
      await convLink.click();
      await sellerPage.waitForURL(new RegExp(`/messages/${convId}$`));
      await expect(sellerPage.getByText(MSG_BUYER).first()).toBeVisible({ timeout: 15_000 });

      const sellerInput = sellerPage.getByRole('textbox', { name: '输入消息' });
      await sellerInput.fill(MSG_SELLER);
      await sellerPage.getByRole('button', { name: '发送消息' }).click();
      await expect(sellerPage.getByText(MSG_SELLER).first()).toBeVisible({ timeout: 10_000 });

      // Buyer sees the reply (reload; the page also polls every few seconds).
      await page.reload();
      await expect(page.getByText(MSG_SELLER).first()).toBeVisible({ timeout: 15_000 });
      await expect(page.getByText(MSG_BUYER).first()).toBeVisible();
      await expect(page.getByRole('heading', { level: 2, name: '向卖家出示这 6 位交接码' })).toHaveCount(0);

      // Both messages persisted, and opening the conversation cleared the buyer's unread state.
      const detailBody = await readJson<{ conversation: ConversationDetail }>(
        await buyer.api.get(`/api/conversations/${convId}`),
        200,
        '买家读取会话详情',
      );
      const detail = detailBody.conversation;
      expect(detail.messages.map((m) => m.content)).toEqual(expect.arrayContaining([MSG_BUYER, MSG_SELLER]));
      expect(detail.messages.length).toBeGreaterThanOrEqual(2);
      expect(detail.unreadCount).toBe(0);
      const buyerBadges = await readJson<{ messages: number }>(
        await buyer.api.get('/api/me/badges'),
        200,
        '买家读取未读角标',
      );
      expect(buyerBadges.messages).toBe(0);
    } finally {
      await sellerContext.close();
    }
  });
});

test.describe('签到与积分', () => {
  test('新用户签到 +10：按钮变为已签到、余额与流水即时更新，刷新后仍保持', async ({ page }) => {
    await loginStudentViaUi(page, checkinUser);
    await page.goto('/me/points');
    await expectPageHeading(page, '每一分，都有来处', 1);

    const balanceCard = page.getByRole('region', { name: '可用积分' });
    await expect(balanceCard).toBeVisible({ timeout: 15_000 });
    await expect(balanceCard).toContainText('2,000');
    await expect(page.getByText('今日待签到')).toBeVisible();

    // Ledger already has the signup grant; today's check-in is not there yet.
    const ledgerSection = page.getByRole('region', { name: '积分流水' });
    await expect(ledgerSection).toBeVisible();
    await expect(ledgerSection.getByText('新用户礼').first()).toBeVisible();
    await expect(ledgerSection.getByText('每日签到')).toHaveCount(0);

    await page.getByRole('button', { name: /签到领取 \+10 积分/ }).click();
    const alreadyButton = page.getByRole('button', { name: '今日已签到，明天再来' });
    await expect(alreadyButton).toBeVisible({ timeout: 10_000 });
    await expect(alreadyButton).toBeDisabled();
    await expect(page.getByText('签到成功，+10 积分已到账')).toBeVisible({ timeout: 10_000 });
    await expect(balanceCard).toContainText('2,010');
    await expect(page.getByText('今日已签到').first()).toBeVisible();
    await expect(ledgerSection.getByText('每日签到').first()).toBeVisible({ timeout: 10_000 });
    await expect(page.locator('header a[href="/me/points"]')).toContainText('2,010');

    const points = await getPoints(page.request);
    expect(points.available).toBe(checkinUser.initialPoints + 10);
    expect(points.frozen).toBe(0);
    expect(points.checkin.checkedInToday).toBe(true);
    expect(points.checkin.streak).toBe(1);
    expect(points.checkin.recentDates.length).toBeGreaterThanOrEqual(1);
    expect(points.ledger.some((entry) => entry.kind === 'checkin' && entry.availableDelta === 10)).toBe(true);

    // Persisted across reload.
    await page.reload();
    await expectPageHeading(page, '每一分，都有来处', 1);
    await expect(page.getByRole('button', { name: '今日已签到，明天再来' })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole('button', { name: '今日已签到，明天再来' })).toBeDisabled();
    await expect(page.getByRole('region', { name: '可用积分' })).toContainText('2,010');
    await expect(page.getByRole('region', { name: '积分流水' }).getByText('每日签到').first()).toBeVisible();

    // The daily check-in API is also idempotent (second call awards 0).
    const again = await page.request.post('/api/points/checkin');
    expect(again.status()).toBe(200);
    const againBody = (await again.json()) as { awarded: number; alreadyCheckedIn: boolean };
    expect(againBody.awarded).toBe(0);
    expect(againBody.alreadyCheckedIn).toBe(true);
  });
});
