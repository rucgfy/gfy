/**
 * 03 · 完整交易主线（重点用例）
 *
 * Independently created accounts + listing (no seeded order dependency):
 *   buyer UI login → detail → 立即兑换 → 确认支付 → order detail (待交接 + 6 位交接码)
 *   → seller (separate browser context) UI login → wrong code rejected → correct code → 待确认
 *   → buyer 确认收货 → 已完成 → 评价卖家
 *   → seller 评价买家 → buyer sees 卖家给我的评价
 *   → verify balances, ledger, order state, listing sold / absent from browse.
 */
import { expect, test } from './fixtures';
import {
  ApiActors,
  createListing,
  expectPageHeading,
  getOrder,
  getPoints,
  loginStudentViaUi,
  uniqueTail,
  wrongHandoverCode,
  type TestStudent,
} from './helpers';
import type { Listing } from '../../shared/types';

const PRICE = 300;
const FEE = 6; // 2% of 300
const SELLER_RECEIVES = PRICE - FEE;
const BUYER_REVIEW = '教材保存得很好，重点笔记很实用；卖家准时在图书馆南门交接，沟通顺畅。';
const SELLER_REVIEW = '买家很爽快，按约定时间到图书馆南门，验货后很快确认收货，沟通顺利。';

let actors: ApiActors;
let buyer: TestStudent;
let seller: TestStudent;
let listing: Listing;
let keyword: string;

test.beforeAll(async () => {
  actors = new ApiActors();
  buyer = await actors.register('主线买家');
  seller = await actors.register('主线卖家');
  const adminApi = await actors.admin();
  keyword = uniqueTail(6);
  listing = await createListing(seller, adminApi, {
    title: `【E2E】${keyword} 考研英语真题套装`,
    pricePoints: PRICE,
    originalPrice: 480,
    categorySlug: 'books',
    condition: '几乎全新',
    campus: '中关村校区',
    tradeMethod: 'meetup',
    pickupLocation: '图书馆南门',
    tags: ['毕业季', '高性价比', '可小刀', '考研'],
  });
});

test.afterAll(async () => {
  await actors.dispose();
});

test('买家下单支付 → 卖家交接码 → 买家确认收货 → 双向评价 → 积分与状态一致', async ({
  page,
  browser,
  consoleGuard,
}) => {
  test.setTimeout(180_000);
  // One deliberate 400 for a wrong handover code is part of this flow.
  consoleGuard.allow(/\/api\/orders\/\d+\/handover/);

  // ---------------------------------------------------------------------
  // 1. Buyer logs in through the UI and opens the freshly approved listing.
  // ---------------------------------------------------------------------
  await loginStudentViaUi(page, buyer);
  await page.goto(`/item/${listing.id}`);
  await expectPageHeading(page, listing.title);
  await expect(page.getByRole('button', { name: '立即兑换' })).toBeVisible();

  await page.getByRole('button', { name: '立即兑换' }).click();
  const buyDialog = page.getByRole('dialog', { name: '确认兑换这件好物' });
  await expect(buyDialog).toBeVisible();
  await expect(buyDialog.getByText('积分先托管，确认收货再到账')).toBeVisible();
  await expect(buyDialog.getByRole('button', { name: /确认支付\s*300\s*积分/ })).toBeVisible();

  // Confirm payment → creates order + pays (freezes 300) → navigates to order detail.
  await buyDialog.getByRole('button', { name: /确认支付\s*300\s*积分/ }).click();
  await page.waitForURL(/\/me\/orders\/\d+$/, { timeout: 25_000 });
  const orderId = Number(new URL(page.url()).pathname.split('/').pop());
  expect(orderId).toBeGreaterThan(0);

  // ---------------------------------------------------------------------
  // 2. Buyer order detail: 待交接 status, 6-digit handover code, escrow copy.
  // ---------------------------------------------------------------------
  await expectPageHeading(page, '积分已托管，等待当面交接');
  await expect(page.getByText('待交接').first()).toBeVisible();
  await expect(page.getByRole('heading', { level: 2, name: '向卖家出示这 6 位交接码' })).toBeVisible();
  await expect(page.getByText('交接码只对你可见，请不要提前告诉对方或发给其他人。')).toBeVisible();
  await expect(page.getByRole('button', { name: '确认收货', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '申请售后' }).first()).toBeVisible();
  await expect(page.getByRole('button', { name: '联系卖家' })).toBeVisible();
  await expect(page.getByRole('heading', { level: 2, name: '一路走来的每一步' })).toBeVisible();

  const buyerOrderAfterPay = await getOrder(page.request, orderId);
  expect(buyerOrderAfterPay.status).toBe('pending_handover');
  expect(buyerOrderAfterPay.role).toBe('buyer');
  expect(buyerOrderAfterPay.buyer.id).toBe(buyer.id);
  expect(buyerOrderAfterPay.seller.id).toBe(seller.id);
  expect(buyerOrderAfterPay.amountPoints).toBe(PRICE);
  expect(buyerOrderAfterPay.feePoints).toBe(FEE);
  expect(buyerOrderAfterPay.sellerReceives).toBe(SELLER_RECEIVES);
  expect(buyerOrderAfterPay.listing.id).toBe(listing.id);
  const handoverCode = buyerOrderAfterPay.handoverCode;
  expect(handoverCode, '待交接订单必须给买家展示 6 位交接码').toMatch(/^\d{6}$/);

  // The handover code is rendered as six digit cells with an accessible label.
  const codeGroup = page.getByRole('group', { name: `交接码 ${handoverCode!.split('').join(' ')}` });
  await expect(codeGroup).toBeVisible();
  await expect(codeGroup).toContainText(handoverCode!);

  // Buyer's points: 300 moved from available → frozen (escrow).
  const buyerPointsAfterPay = await getPoints(page.request);
  expect(buyerPointsAfterPay.available).toBe(buyer.initialPoints - PRICE);
  expect(buyerPointsAfterPay.frozen).toBe(PRICE);
  expect(buyerPointsAfterPay.ledger.some((e) => e.kind === 'freeze' && e.availableDelta === -PRICE)).toBe(true);
  await expect(page.locator('header a[href="/me/points"]')).toContainText((buyer.initialPoints - PRICE).toLocaleString('en-US'));

  // ---------------------------------------------------------------------
  // 3. Seller switches to a separate browser context, logs in, enters code.
  // ---------------------------------------------------------------------
  const sellerContext = await browser.newContext({
    viewport: { width: 1440, height: 960 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  });
  const sellerPage = await sellerContext.newPage();
  consoleGuard.attach(sellerPage);
  try {
    await loginStudentViaUi(sellerPage, seller);
    await sellerPage.goto(`/me/orders/${orderId}`);
    await expectPageHeading(sellerPage, '买家已付款，等待当面交接');
    await expect(sellerPage.getByText('待交接').first()).toBeVisible();
    await expect(sellerPage.getByRole('button', { name: '输入交接码确认交付' })).toBeVisible();
    // The handover code is buyer-only: the seller must never see the six digits.
    await expect(sellerPage.getByRole('group', { name: /^交接码 / })).toHaveCount(0);
    await expect(sellerPage.getByRole('heading', { level: 2, name: '向卖家出示这 6 位交接码' })).toHaveCount(0);

    // 3a. Wrong code → inline error, order stays 待交接, dialog stays open.
    await sellerPage.getByRole('button', { name: '输入交接码确认交付' }).click();
    const handoverDialog = sellerPage.getByRole('dialog', { name: '输入交接码，确认交付' });
    await expect(handoverDialog).toBeVisible();
    const wrongCode = wrongHandoverCode(handoverCode!);
    await sellerPage.locator('#handover-code').fill(wrongCode);
    await expect(handoverDialog.getByRole('button', { name: '确认已交付' })).toBeEnabled();
    await handoverDialog.getByRole('button', { name: '确认已交付' }).click();
    // NOTE: the shared Alert component is a plain styled div (no role=alert), so assert on its text.
    await expect(handoverDialog.getByText('交接码不正确，请与买家核对')).toBeVisible();
    await expect(handoverDialog).toBeVisible();
    expect((await getOrder(seller.api, orderId)).status).toBe('pending_handover');

    // 3b. Correct code → 待确认, auto-confirm countdown appears.
    await sellerPage.locator('#handover-code').fill(handoverCode!);
    await handoverDialog.getByRole('button', { name: '确认已交付' }).click();
    await expect(handoverDialog).toHaveCount(0);
    await expectPageHeading(sellerPage, '已确认交接，等待买家确认收货', 1);
    await expect(sellerPage.getByText('待确认').first()).toBeVisible();
    await expect(sellerPage.getByText(/自动确认/).first()).toBeVisible();

    const afterHandover = await getOrder(seller.api, orderId);
    expect(afterHandover.status).toBe('pending_confirm');
    expect(afterHandover.handedOverAt).toBeTruthy();
    expect(afterHandover.autoConfirmAt).toBeTruthy();

    // ---------------------------------------------------------------------
    // 4. Buyer reloads → 确认收货 → 已完成 → settlement summary.
    // ---------------------------------------------------------------------
    await page.reload();
    await expectPageHeading(page, '卖家已确认交接，请确认收货');
    await expect(page.getByText('待确认').first()).toBeVisible();
    await page.getByRole('button', { name: '确认收货', exact: true }).first().click();
    const confirmDialog = page.getByRole('dialog', { name: '确认收货' });
    await expect(confirmDialog).toBeVisible();
    await expect(confirmDialog.getByText('结算预览')).toBeVisible();
    await expect(confirmDialog.getByText('平台服务费（2%，由卖家承担）')).toBeVisible();
    await expect(confirmDialog.getByRole('button', { name: '确认收货并结算' })).toBeVisible();
    await confirmDialog.getByRole('button', { name: '确认收货并结算' }).click();
    await expect(confirmDialog).toHaveCount(0);
    await expectPageHeading(page, '交易已完成，积分已结算', 1);
    await expect(page.getByText('已完成').first()).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: '交易完成，积分已结算' })).toBeVisible();

    const completed = await getOrder(page.request, orderId);
    expect(completed.status).toBe('completed');
    expect(completed.confirmedAt).toBeTruthy();
    expect(completed.canReview).toBe(true);
    expect(completed.myReview).toBeNull();

    // Points: buyer's escrow is fully released; seller receives amount − 2% fee.
    const buyerPointsCompleted = await getPoints(page.request);
    expect(buyerPointsCompleted.available).toBe(buyer.initialPoints - PRICE);
    expect(buyerPointsCompleted.frozen).toBe(0);

    const sellerPoints = await getPoints(seller.api);
    expect(sellerPoints.available, '卖家应收到 300 − 6 = 294 积分').toBe(seller.initialPoints + SELLER_RECEIVES);
    expect(sellerPoints.frozen).toBe(0);
    const sellerRelease = sellerPoints.ledger.find((e) => e.kind === 'release');
    expect(sellerRelease, '卖家流水应包含交易结算').toBeTruthy();
    expect(sellerRelease!.availableDelta).toBe(SELLER_RECEIVES);

    // Listing: sold in API, removed from public browse results.
    const soldListing = await (await page.request.get(`/api/listings/${listing.id}`)).json();
    expect(soldListing.listing.status).toBe('sold');
    expect(soldListing.listing.soldAt).toBeTruthy();
    const browseAfterSold = await (await page.request.get(`/api/listings?q=${encodeURIComponent(keyword)}`)).json();
    expect(browseAfterSold.total, '已售出的商品不应再出现在逛闲置列表').toBe(0);

    // ---------------------------------------------------------------------
    // 5. Buyer reviews seller (5 stars + tag + content).
    // ---------------------------------------------------------------------
    await page.getByRole('button', { name: '评价卖家', exact: true }).first().click();
    const buyerReviewDialog = page.getByRole('dialog', { name: '评价卖家' });
    await expect(buyerReviewDialog).toBeVisible();
    // Submitting with no stars shows a validation hint.
    await expect(buyerReviewDialog.getByRole('button', { name: '提交评价' })).toBeDisabled();
    await buyerReviewDialog.getByRole('button', { name: '5 星', exact: true }).click();
    await buyerReviewDialog.getByRole('button', { name: '描述相符', exact: true }).click();
    await buyerReviewDialog.getByRole('button', { name: '沟通顺畅', exact: true }).click();
    await page.locator('#review-content').fill(BUYER_REVIEW);
    await buyerReviewDialog.getByRole('button', { name: '提交评价' }).click();
    await expect(buyerReviewDialog).toHaveCount(0);
    await expect(page.getByText('我的评价').first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(BUYER_REVIEW)).toBeVisible();
    await expect(page.getByRole('button', { name: '评价卖家', exact: true })).toHaveCount(0);

    const afterBuyerReview = await getOrder(page.request, orderId);
    expect(afterBuyerReview.myReview?.rating).toBe(5);
    expect(afterBuyerReview.myReview?.content).toBe(BUYER_REVIEW);
    expect(afterBuyerReview.myReview?.tags).toEqual(expect.arrayContaining(['描述相符', '沟通顺畅']));
    expect(afterBuyerReview.canReview).toBe(false);

    // ---------------------------------------------------------------------
    // 6. Seller reviews buyer (双向评价) → buyer sees the seller's review.
    // ---------------------------------------------------------------------
    await sellerPage.reload();
    await expectPageHeading(sellerPage, '交易已完成，积分已到账', 1);
    await expect(sellerPage.getByText('交易已完成，积分已到账').first()).toBeVisible();
    await sellerPage.getByRole('button', { name: '评价买家', exact: true }).first().click();
    const sellerReviewDialog = sellerPage.getByRole('dialog', { name: '评价买家' });
    await expect(sellerReviewDialog).toBeVisible();
    await sellerReviewDialog.getByRole('button', { name: '5 星', exact: true }).click();
    await sellerReviewDialog.getByRole('button', { name: '准时守约', exact: true }).click();
    await sellerReviewDialog.getByRole('button', { name: '爽快交易', exact: true }).click();
    await sellerPage.locator('#review-content').fill(SELLER_REVIEW);
    await sellerReviewDialog.getByRole('button', { name: '提交评价' }).click();
    await expect(sellerReviewDialog).toHaveCount(0);
    await expect(sellerPage.getByText('我的评价').first()).toBeVisible({ timeout: 15_000 });
    await expect(sellerPage.getByText(SELLER_REVIEW)).toBeVisible();

    const afterSellerReview = await getOrder(seller.api, orderId);
    expect(afterSellerReview.myReview?.rating).toBe(5);
    expect(afterSellerReview.myReview?.content).toBe(SELLER_REVIEW);
    expect(afterSellerReview.otherReview?.content).toBe(BUYER_REVIEW);

    await page.reload();
    await expectPageHeading(page, '交易已完成，积分已结算', 1);
    await expect(page.getByText('卖家给我的评价')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(SELLER_REVIEW)).toBeVisible();
    await expect(page.getByText(BUYER_REVIEW)).toBeVisible();
    const afterBothReviews = await getOrder(page.request, orderId);
    expect(afterBothReviews.otherReview?.rating).toBe(5);
    expect(afterBothReviews.otherReview?.content).toBe(SELLER_REVIEW);

    // ---------------------------------------------------------------------
    // 7. Order list shows 已完成; seller's 我的发布 lists the item as 已售出.
    // ---------------------------------------------------------------------
    await page.goto('/me/orders');
    await expectPageHeading(page, '每一笔流转，都有迹可循', 1);
    await expect(page.getByRole('link', { name: listing.title }).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('已完成').first()).toBeVisible();

    await sellerPage.goto('/me/listings?status=sold');
    await expectPageHeading(sellerPage, '我的发布', 2);
    await expect(sellerPage.getByText(listing.title).first()).toBeVisible({ timeout: 15_000 });
    await expect(sellerPage.getByText('已售出').first()).toBeVisible();

    // Public browse no longer lists it (sold), and its detail is flagged 已售出.
    await page.goto(`/browse?q=${encodeURIComponent(keyword)}`);
    await expect(page.getByRole('heading', { level: 3, name: /没有找到/ })).toBeVisible({ timeout: 15_000 });
    await page.goto(`/item/${listing.id}`);
    await expectPageHeading(page, listing.title);
    await expect(page.getByText('已售出').first()).toBeVisible();
    await expect(page.getByRole('button', { name: '已售出' })).toBeDisabled();

    // ---------------------------------------------------------------------
    // 8. Points page shows the new balance and the freeze/release ledger rows.
    // ---------------------------------------------------------------------
    await page.goto('/me/points');
    await expectPageHeading(page, '每一分，都有来处', 1);
    const availableCard = page.getByRole('region', { name: '可用积分' });
    await expect(availableCard).toBeVisible({ timeout: 15_000 });
    await expect(availableCard).toContainText('1,700');
    await expect(availableCard).toContainText('1,700');
    const ledgerSection = page.getByRole('region', { name: '积分流水' });
    await expect(ledgerSection).toBeVisible();
    await expect(ledgerSection.getByText('交易冻结').first()).toBeVisible();
    await expect(ledgerSection.getByText('交易结算').first()).toBeVisible();
    await expect(ledgerSection.getByText('新用户礼').first()).toBeVisible();
  } finally {
    await sellerContext.close();
  }
});
