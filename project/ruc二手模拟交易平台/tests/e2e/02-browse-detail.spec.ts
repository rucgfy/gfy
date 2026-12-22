/**
 * 02 · 逛闲置 → 商品详情 → 收藏 → 出价
 *
 * Uses a fresh seller + two freshly approved listings (one of them carries a
 * unique keyword so search/filter assertions are deterministic regardless of
 * the seeded catalogue).
 */
import {
  ApiActors,
  assertImagesLoaded,
  createListing,
  expectNoHorizontalOverflow,
  expectPageHeading,
  loginStudentViaUi,
  primeLazyImages,
  uniqueTail,
  type TestStudent,
} from './helpers';
import { expect, test } from './fixtures';
import type { Listing } from '../../shared/types';

let actors: ApiActors;
let seller: TestStudent;
let buyer: TestStudent;
let listingA: Listing;
let listingB: Listing;
let keyword: string;

test.beforeAll(async () => {
  actors = new ApiActors();
  seller = await actors.register('闲置卖家');
  buyer = await actors.register('闲置买家');
  const adminApi = await actors.admin();
  keyword = uniqueTail(7);

  listingA = await createListing(seller, adminApi, {
    title: `【E2E】${keyword} 信号与系统教材（含笔记）`,
    pricePoints: 300,
    originalPrice: 480,
    categorySlug: 'books',
    condition: '几乎全新',
    campus: '中关村校区',
    tradeMethod: 'meetup',
    pickupLocation: '图书馆南门',
    tags: ['毕业季', '高性价比', '可小刀'],
  });
  listingB = await createListing(seller, adminApi, {
    title: `【E2E】${keyword.slice(0, 4)} 头戴式无线降噪耳机`,
    pricePoints: 680,
    originalPrice: 1299,
    categorySlug: 'digital',
    condition: '轻微使用',
    campus: '通州校区',
    tradeMethod: 'both',
    pickupLocation: '通州校区图书馆大厅',
    tags: ['数码', '可小刀'],
  });
});

test.afterAll(async () => {
  await actors.dispose();
});

test.describe('逛闲置列表', () => {
  test('列表加载、分页、关键字搜索、组合筛选、排序与空状态', async ({ page }) => {
    await page.goto('/browse');
    await expectPageHeading(page, '逛闲置。');
    await expect(page.getByRole('textbox', { name: '搜索好物' })).toBeVisible();
    await expect(page.locator('#browse-sort')).toBeVisible();

    // First page: 12 cards + pagination (seed has 20+ active listings, plus ours).
    const cards = page.locator('#browse-results article');
    await expect(cards.first()).toBeVisible({ timeout: 15_000 });
    await expect.poll(async () => cards.count(), { timeout: 15_000 }).toBe(12);
    await expect(page.locator('#browse-results').getByText(/共\s*\d+\s*件好物/)).toBeVisible();

    const totalText = await page.locator('#browse-results').getByText(/共\s*\d+\s*件好物/).innerText();
    const total = Number(totalText.match(/共\s*(\d+)\s*件好物/)?.[1] ?? '0');
    expect(total).toBeGreaterThanOrEqual(22);

    const pagination = page.getByRole('navigation', { name: '分页导航' });
    await expect(pagination).toBeVisible();
    await pagination.getByRole('button', { name: '下一页' }).click();
    await page.waitForURL((url) => url.searchParams.get('page') === '2');
    await expect(page.getByRole('button', { name: '第 2 页' })).toHaveAttribute('aria-current', 'page');
    await expect(cards.first()).toBeVisible({ timeout: 15_000 });
    const page2Titles = await page.locator('#browse-results article h3').allTextContents();
    expect(page2Titles.length).toBeGreaterThan(0);
    await expect(page.getByRole('button', { name: '第 1 页' })).toBeVisible();

    await page.getByRole('button', { name: '第 1 页' }).click();
    await page.waitForURL((url) => !url.searchParams.has('page'));
    await expect.poll(async () => cards.count(), { timeout: 15_000 }).toBe(12);

    // Keyword search via the browse form (Enter submits).
    const search = page.getByRole('textbox', { name: '搜索好物' });
    await search.fill(keyword);
    await search.press('Enter');
    await page.waitForURL((url) => url.searchParams.get('q') === keyword);
    await expect(page.getByRole('link', { name: listingA.title }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.locator('#browse-results').getByText(/共\s*1\s*件好物/)).toBeVisible();
    await expect(page.getByRole('button', { name: `移除筛选条件：关键词「${keyword}」` })).toBeVisible();
    await expect(page.getByText(/已按 1 个条件筛选/)).toBeVisible();
    // A different listing that does not match the keyword must not be shown.
    await expect(page.getByRole('link', { name: listingB.title })).toHaveCount(0);

    // Clear the keyword with the inline clear button.
    await page.getByRole('button', { name: '清空搜索词' }).click();
    await page.waitForURL((url) => !url.searchParams.has('q'));
    await expect(search).toHaveValue('');
    await expect.poll(async () => cards.count(), { timeout: 15_000 }).toBe(12);

    // Combined filters: category chip + desktop filter panel (campus, condition, trade method).
    await page.getByRole('button', { name: /^教材书籍\s*\d*$/ }).click();
    await page.waitForURL((url) => url.searchParams.get('category') === 'books');
    await expect(page.getByRole('button', { name: /^教材书籍\s*\d*$/ })).toHaveAttribute('aria-pressed', 'true');

    const panel = page.locator('#browse-results aside');
    await panel.getByRole('button', { name: '中关村', exact: true }).click();
    await page.waitForURL((url) => url.searchParams.get('campus') === '中关村校区');
    await panel.getByRole('button', { name: '几乎全新', exact: true }).click();
    await page.waitForURL((url) => url.searchParams.get('condition') === '几乎全新');
    await panel.getByRole('button', { name: '仅面交', exact: true }).click();
    await page.waitForURL((url) => url.searchParams.get('tradeMethod') === 'meetup');

    await expect(page.getByText(/已按 4 个条件筛选/)).toBeVisible();
    await expect(page.getByRole('button', { name: '移除筛选条件：分类 · 教材书籍' })).toBeVisible();
    await expect(page.getByRole('button', { name: '移除筛选条件：校区 · 中关村校区' })).toBeVisible();
    await expect(page.getByRole('button', { name: '移除筛选条件：成色 · 几乎全新' })).toBeVisible();
    await expect(page.getByRole('button', { name: '移除筛选条件：交易方式 · 仅面交' })).toBeVisible();

    // Every visible card must satisfy the selected filters; our matching listing must be present.
    await expect(page.getByRole('link', { name: listingA.title }).first()).toBeVisible({ timeout: 15_000 });
    const filteredCards = page.locator('#browse-results article');
    const filteredCount = await filteredCards.count();
    expect(filteredCount).toBeGreaterThanOrEqual(1);
    for (let i = 0; i < Math.min(filteredCount, 6); i += 1) {
      const text = await filteredCards.nth(i).innerText();
      expect(text, `筛选结果第 ${i + 1} 张卡片应属于教材书籍`).toContain('教材书籍');
      expect(text, `筛选结果第 ${i + 1} 张卡片应为中关村校区`).toContain('中关村校区');
      expect(text, `筛选结果第 ${i + 1} 张卡片应为几乎全新`).toContain('几乎全新');
      expect(text, `筛选结果第 ${i + 1} 张卡片应支持仅面交`).not.toContain('仅快递');
    }

    // "清除全部" resets all conditions.
    await page.getByRole('button', { name: '清除全部' }).click();
    await page.waitForURL((url) => url.pathname === '/browse' && url.search === '');
    await expect.poll(async () => cards.count(), { timeout: 15_000 }).toBe(12);
    await expect(page.getByText(/已按 \d+ 个条件筛选/)).toHaveCount(0);

    // Sorting: UI order must match the server's price_asc order.
    await page.locator('#browse-sort').selectOption('price_asc');
    await page.waitForURL((url) => url.searchParams.get('sort') === 'price_asc');
    const apiSort = await page.request.get('/api/listings?sort=price_asc&page=1&pageSize=12');
    expect(apiSort.status()).toBe(200);
    const sortedApi = (await apiSort.json()) as { items: Array<{ title: string; pricePoints: number }> };
    const expectedTitles = sortedApi.items.map((item) => item.title);
    await expect
      .poll(async () => page.locator('#browse-results article h3').allTextContents(), { timeout: 15_000 })
      .toEqual(expectedTitles);
    for (let i = 1; i < sortedApi.items.length; i += 1) {
      expect(sortedApi.items[i].pricePoints).toBeGreaterThanOrEqual(sortedApi.items[i - 1].pricePoints);
    }

    // Empty state for a nonsense keyword, then recover with the reset CTA.
    const nonsense = `不存在的期末好物${uniqueTail(8)}`;
    await search.fill(nonsense);
    await search.press('Enter');
    await page.waitForURL((url) => url.searchParams.get('q') === nonsense);
    await expect(page.getByRole('heading', { level: 3, name: /没有找到/ })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('NOTHING FOUND YET')).toBeVisible();
    await expect(page.getByRole('button', { name: '清空筛选条件' })).toBeVisible();
    // Note: "清空筛选条件" clears filters/keyword but keeps the chosen sort order.
    await page.getByRole('button', { name: '清空筛选条件' }).click();
    await page.waitForURL((url) => url.pathname === '/browse' && !url.searchParams.has('q'));
    await expect(search).toHaveValue('');
    await expect.poll(async () => cards.count(), { timeout: 15_000 }).toBe(12);

    // Images actually load; no horizontal overflow on desktop.
    await primeLazyImages(page);
    const loaded = await assertImagesLoaded(page, '逛闲置列表');
    expect(loaded).toBeGreaterThanOrEqual(8);
    await expectNoHorizontalOverflow(page, '逛闲置列表（桌面）');
  });
});

test.describe('商品详情与收藏/出价', () => {
  test('未登录点「立即兑换」被引导登录，登录后回跳详情并展示购买确认弹窗（不支付）', async ({ page }) => {
    await page.goto(`/item/${listingA.id}`);
    await expectPageHeading(page, listingA.title);
    await expect(page.getByText('关于这件好物')).toBeVisible();
    await expect(page.getByRole('button', { name: '立即兑换' })).toBeVisible();

    await page.getByRole('button', { name: '立即兑换' }).click();
    await page.waitForURL((url) => url.pathname === '/login' && url.searchParams.get('redirect') === `/item/${listingA.id}`);
    await expectPageHeading(page, /回到拾集/);

    // Sign in on the login page: must land back on the listing detail.
    await page.locator('#loginId').fill(buyer.loginId);
    await page.locator('#password').fill(buyer.password);
    await page.getByRole('button', { name: '登录拾集', exact: true }).click();
    await page.waitForURL((url) => url.pathname === `/item/${listingA.id}`, { timeout: 20_000 });
    await expectPageHeading(page, listingA.title);
    await expect(page.locator('header button[aria-haspopup="menu"]')).toBeVisible({ timeout: 15_000 });

    // Open the purchase confirmation dialog and inspect escrow/balance copy.
    await page.getByRole('button', { name: '立即兑换' }).click();
    const dialog = page.getByRole('dialog', { name: '确认兑换这件好物' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText('积分先托管，确认收货再到账')).toBeVisible();
    await expect(dialog.getByText('当前可用积分')).toBeVisible();
    await expect(dialog.getByText('2,000', { exact: true }).first()).toBeVisible();
    await expect(dialog.getByText('本单支付（进入平台托管）')).toBeVisible();
    await expect(dialog.getByText('支付后可用余额')).toBeVisible();
    await expect(dialog.getByRole('button', { name: /确认支付\s*300\s*积分/ })).toBeVisible();
    await expect(dialog.getByText(/支付后，300 积分会从你的可用余额转入冻结余额/)).toBeVisible();

    // Cancel: dialog closes, no order is created and no points move.
    await dialog.getByRole('button', { name: '再想想' }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page).toHaveURL(new RegExp(`/item/${listingA.id}$`));
    const orders = await page.request.get('/api/orders?role=buyer');
    const ordersBody = (await orders.json()) as { items: unknown[] };
    expect(ordersBody.items.length, '取消确认弹窗后不应创建订单').toBe(0);
    const points = (await (await page.request.get('/api/points')).json()) as { available: number; frozen: number };
    expect(points.available).toBe(buyer.initialPoints);
    expect(points.frozen).toBe(0);
  });

  test('详情页信息完整；收藏后出现在「我的收藏」；出价校验、提交成功并跳转「我发出的」', async ({ page }) => {
    await loginStudentViaUi(page, buyer);
    await page.goto(`/item/${listingA.id}`);
    await expectPageHeading(page, listingA.title);

    // Detail content: condition, campus, price, description, seller, trust copy and related.
    await expect(page.getByText('几乎全新').first()).toBeVisible();
    await expect(page.getByText('中关村校区').first()).toBeVisible();
    await expect(page.getByText('300', { exact: true }).first()).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: '关于这件好物' })).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: '交易信息' })).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: '面交安全提示' })).toBeVisible();
    await expect(page.getByRole('link', { name: `查看 ${seller.nickname} 的主页` }).first()).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: '同类好物，也值得看看' })).toBeVisible();
    await expect(page.getByText('确认收货前，积分由平台托管')).toBeVisible();
    await expect(page.getByRole('button', { name: '聊一聊' })).toBeVisible();
    await expect(page.getByRole('button', { name: '出价' })).toBeVisible();
    await expect(page.getByRole('button', { name: '举报商品' })).toBeVisible();
    // Scroll through the page so lazy images (gallery + related) start loading first.
    await primeLazyImages(page);
    const galleryImages = await assertImagesLoaded(page, '商品详情图库及相关推荐');
    expect(galleryImages).toBeGreaterThanOrEqual(1);
    await expectNoHorizontalOverflow(page, '商品详情（桌面）');

    // ---- Favorite ----
    const favoriteButton = page.getByRole('button', { name: '收藏这件好物' });
    await favoriteButton.scrollIntoViewIfNeeded();
    await favoriteButton.click();
    await expect(page.getByRole('button', { name: '取消收藏' })).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText('已收藏', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('已收藏，可在「我的收藏」找到它')).toBeVisible();

    const favApi = await page.request.get('/api/me/favorites');
    expect(favApi.status()).toBe(200);
    const favBody = (await favApi.json()) as { items: Array<{ id: number }> };
    expect(favBody.items.map((item) => item.id)).toContain(listingA.id);

    await page.goto('/me/favorites');
    // MeLayout owns the page-level h1 (个人中心); each section renders its own heading as h2.
    await expectPageHeading(page, '我的收藏', 2);
    await expect(page.getByRole('link', { name: listingA.title }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/共\s*1\s*件/)).toBeVisible();

    // Favorite persisted on the detail page.
    await page.goto(`/item/${listingA.id}`);
    await expect(page.getByRole('button', { name: '取消收藏' })).toBeVisible({ timeout: 15_000 });

    // ---- Offer ----
    await page.getByRole('button', { name: '出价', exact: true }).click();
    const offerDialog = page.getByRole('dialog', { name: '向卖家出个价' });
    await expect(offerDialog).toBeVisible();

    // Client-side validation: cannot bid above the list price.
    await page.locator('#offer-amount').fill('999');
    await offerDialog.getByRole('button', { name: '发送报价' }).click();
    await expect(offerDialog.getByRole('alert')).toContainText('出价不能高于商品标价 300 积分');
    const offersBefore = (await (await page.request.get('/api/me/offers?box=sent')).json()) as { items: unknown[] };
    expect(offersBefore.items.length, '校验失败不应提交报价').toBe(0);

    // Use a quick discount chip (80% → 240), add a message, submit.
    await offerDialog.getByRole('button', { name: /八折\s*·\s*240/ }).click();
    await expect(page.locator('#offer-amount')).toHaveValue('240');
    await page.locator('#offer-message').fill('同学你好，240 积分可以的话，今晚图书馆南门面交～');
    await offerDialog.getByRole('button', { name: '发送报价' }).click();
    // The dialog title (and therefore its accessible name) changes to 报价已送达 after a successful submit.
    const successDialog = page.getByRole('dialog', { name: '报价已送达' });
    await expect(successDialog).toBeVisible({ timeout: 10_000 });
    await expect(successDialog.getByRole('heading', { name: '报价已送达' })).toBeVisible();
    await expect(successDialog.getByText('报价已发送给卖家')).toBeVisible();

    const sentApi = await page.request.get('/api/me/offers?box=sent');
    expect(sentApi.status()).toBe(200);
    const sentBody = (await sentApi.json()) as {
      items: Array<{ id: number; amount: number; message: string; status: string; listingId: number; listing: { title: string } }>;
    };
    const createdOffer = sentBody.items.find((item) => item.listingId === listingA.id);
    expect(createdOffer, '我的发出报价中应出现刚提交的报价').toBeTruthy();
    expect(createdOffer!.amount).toBe(240);
    expect(createdOffer!.status).toBe('pending');
    expect(createdOffer!.message).toContain('图书馆南门面交');

    // The success CTA must take the buyer to the *sent* box (regression: used to land on received).
    await successDialog.getByRole('button', { name: '查看我的报价' }).click();
    await page.waitForURL((url) => url.pathname === '/me/offers' && url.searchParams.get('box') === 'sent', { timeout: 15_000 });
    await expectPageHeading(page, '诚意出价，皆有回音');
    await expect(page.getByRole('button', { name: '我发出的' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('link', { name: listingA.title }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('240', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('等待回复').first()).toBeVisible();
    await expect(page.getByRole('button', { name: '撤回报价' })).toBeVisible();
    await expect(page.getByText('同学你好，240 积分可以的话，今晚图书馆南门面交～')).toBeVisible();

    // The received box is empty for this buyer (they have not received any offers).
    await page.getByRole('button', { name: '收到的报价' }).click();
    await page.waitForURL((url) => url.pathname === '/me/offers' && url.searchParams.get('box') !== 'sent');
    await expect(page.getByText('还没有收到报价')).toBeVisible({ timeout: 15_000 });
  });
});
