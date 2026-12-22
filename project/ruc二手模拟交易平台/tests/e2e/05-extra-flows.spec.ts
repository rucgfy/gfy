/**
 * 05 · 报价接受 → 支付；待支付取消（商品重新上架、积分不动）；买家申请售后（纠纷提交）
 */
import { expect, test } from './fixtures';
import {
  ApiActors,
  createListing,
  createOrderViaApi,
  createPaidOrder,
  expectPageHeading,
  getListing,
  getOrder,
  getPoints,
  handoverViaApi,
  loginStudentViaUi,
  logoutViaUi,
  readJson,
  uniqueTail,
  type TestStudent,
} from './helpers';
import type { Listing, Offer } from '../../shared/types';

let actors: ApiActors;
let seller: TestStudent;
let offerBuyer: TestStudent;
let cancelBuyer: TestStudent;
let disputeBuyer: TestStudent;
let listingOffer: Listing;
let listingCancel: Listing;
let listingDispute: Listing;
let offerId: number;
let cancelOrderId: number;
let disputeOrderId: number;

test.beforeAll(async () => {
  actors = new ApiActors();
  const adminApi = await actors.admin();
  seller = await actors.register('报价卖家');
  offerBuyer = await actors.register('报价买家');
  cancelBuyer = await actors.register('取消买家');
  disputeBuyer = await actors.register('售后买家');

  listingOffer = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 报价用·蓝牙机械键盘`,
    categorySlug: 'digital',
    pricePoints: 300,
    originalPrice: 499,
    tags: ['数码', '可小刀'],
  });
  const offerBody = await readJson<{ offer: Offer }>(
    await offerBuyer.api.post(`/api/listings/${listingOffer.id}/offers`, {
      data: { amount: 260, message: '诚心想要，今晚图书馆南门可以面交～' },
    }),
    201,
    '买家提交报价',
  );
  offerId = offerBody.offer.id;

  listingCancel = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 取消用·宿舍台灯`,
    categorySlug: 'dorm',
    pricePoints: 100,
    tags: ['宿舍', '可小刀'],
  });
  cancelOrderId = (await createOrderViaApi(cancelBuyer, listingCancel.id)).id;

  listingDispute = await createListing(seller, adminApi, {
    title: `【E2E】${uniqueTail(6)} 售后用·入门吉他`,
    categorySlug: 'hobbies',
    pricePoints: 150,
    tags: ['兴趣', '可小刀'],
  });
  const paid = await createPaidOrder(disputeBuyer, listingDispute.id);
  await handoverViaApi(seller, paid.id, paid.handoverCode!);
  disputeOrderId = paid.id;
});

test.afterAll(async () => {
  await actors.dispose();
});

test.describe('报价与取消与售后', () => {
  test('卖家在「收到的报价」接受报价 → 生成待支付订单 → 买家在订单详情支付', async ({ page }) => {
    await loginStudentViaUi(page, seller);
    await page.goto('/me/offers');
    await expectPageHeading(page, '诚意出价，皆有回音');
    await expect(page.getByRole('button', { name: '收到的报价' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByText(listingOffer.title).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText('260', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('诚心想要，今晚图书馆南门可以面交～')).toBeVisible();

    await page.getByRole('button', { name: '接受报价', exact: true }).click();
    const acceptDialog = page.getByRole('dialog', { name: '接受报价，生成订单' });
    await expect(acceptDialog).toBeVisible();
    await expect(acceptDialog.getByText(listingOffer.title).first()).toBeVisible();
    await acceptDialog.getByRole('button', { name: '接受报价并生成订单' }).click();

    await page.waitForURL(/\/me\/orders\/\d+$/, { timeout: 20_000 });
    const orderId = Number(new URL(page.url()).pathname.split('/').pop());
    expect(orderId).toBeGreaterThan(0);
    await expectPageHeading(page, '买家已下单，等待完成支付');
    await expect(page.getByText('待支付').first()).toBeVisible();

    const created = await getOrder(seller.api, orderId);
    expect(created.status).toBe('pending_payment');
    expect(created.amountPoints).toBe(260);
    expect(created.offerId).toBe(offerId);
    expect(created.listing.id).toBe(listingOffer.id);
    const received = await readJson<{ items: Offer[] }>(
      await seller.api.get('/api/me/offers?box=received'),
      200,
      '卖家查看收到的报价',
    );
    const accepted = received.items.find((item) => item.id === offerId);
    expect(accepted?.status).toBe('accepted');
    expect(accepted?.orderId).toBe(orderId);

    // Switch to the buyer on the same page: logout → login → pay on order detail.
    await logoutViaUi(page);
    await loginStudentViaUi(page, offerBuyer);
    await page.goto(`/me/orders/${orderId}`);
    await expectPageHeading(page, '还差最后一步，完成支付');
    await page.getByRole('button', { name: '支付积分', exact: true }).click();
    const payDialog = page.getByRole('dialog', { name: '确认支付积分' });
    await expect(payDialog).toBeVisible();
    await expect(payDialog.getByRole('button', { name: /确认支付\s*260\s*积分/ })).toBeVisible();
    await payDialog.getByRole('button', { name: /确认支付\s*260\s*积分/ }).click();
    await expectPageHeading(page, '积分已托管，等待当面交接', 1);
    await expect(page.getByText('待交接').first()).toBeVisible();

    const paidOrder = await getOrder(offerBuyer.api, orderId);
    expect(paidOrder.status).toBe('pending_handover');
    expect(paidOrder.handoverCode).toMatch(/^\d{6}$/);
    const buyerPoints = await getPoints(offerBuyer.api);
    expect(buyerPoints.available).toBe(offerBuyer.initialPoints - 260);
    expect(buyerPoints.frozen).toBe(260);
  });

  test('买家在待支付订单详情取消 → 订单已取消、商品重新上架、积分未动', async ({ page }) => {
    await loginStudentViaUi(page, cancelBuyer);
    await page.goto(`/me/orders/${cancelOrderId}`);
    await expectPageHeading(page, '还差最后一步，完成支付');
    await page.getByRole('button', { name: '取消订单', exact: true }).first().click();

    const cancelDialog = page.getByRole('dialog', { name: '取消订单' });
    await expect(cancelDialog).toBeVisible();
    await expect(cancelDialog.getByText(/订单关闭，商品重新上架/)).toBeVisible();
    await expect(cancelDialog.getByText(/不会扣除任何积分/)).toBeVisible();
    await cancelDialog.getByRole('button', { name: '确认取消订单' }).click();
    await expect(cancelDialog).toHaveCount(0, { timeout: 15_000 });
    await expectPageHeading(page, '订单已取消', 1);
    await expect(page.getByText('已取消').first()).toBeVisible();

    const cancelled = await getOrder(cancelBuyer.api, cancelOrderId);
    expect(cancelled.status).toBe('cancelled');
    expect(cancelled.cancelledAt).toBeTruthy();
    expect(cancelled.cancelReason).toBeTruthy();
    const points = await getPoints(cancelBuyer.api);
    expect(points.available, '未支付取消不应扣除积分').toBe(cancelBuyer.initialPoints);
    expect(points.frozen).toBe(0);
    const listing = await getListing(cancelBuyer.api, listingCancel.id);
    expect(listing.status, '取消后商品应重新上架').toBe('active');
  });

  test('买家在待确认订单申请售后 → 订单进入纠纷处理中并生成 open 纠纷', async ({ page }) => {
    await loginStudentViaUi(page, disputeBuyer);
    await page.goto(`/me/orders/${disputeOrderId}`);
    await expectPageHeading(page, '卖家已确认交接，请确认收货');
    await page.getByRole('button', { name: '申请售后', exact: true }).first().click();

    const disputeDialog = page.getByRole('dialog', { name: '申请售后' });
    await expect(disputeDialog).toBeVisible();
    await expect(disputeDialog.getByText('提交后，订单会立即进入「纠纷处理中」')).toBeVisible();
    await page.locator('#dispute-reason').selectOption({ index: 0 });
    await page.locator('#dispute-description').fill('端到端验收：收到的吉他琴颈有裂纹，与描述不符，申请平台介入处理。');
    await disputeDialog.getByRole('button', { name: '提交售后申请' }).click();
    await expect(disputeDialog).toHaveCount(0, { timeout: 15_000 });
    await expectPageHeading(page, '订单进入纠纷处理，等待平台仲裁', 1);
    await expect(page.getByText('纠纷处理中').first()).toBeVisible();

    const disputed = await getOrder(disputeBuyer.api, disputeOrderId);
    expect(disputed.status).toBe('disputed');
    expect(disputed.dispute?.status).toBe('open');
    expect(disputed.dispute?.reason).toBeTruthy();
    expect(disputed.dispute?.description).toContain('琴颈有裂纹');
    const points = await getPoints(disputeBuyer.api);
    expect(points.available).toBe(disputeBuyer.initialPoints - 150);
    expect(points.frozen, '纠纷期间托管积分保持冻结').toBe(150);
  });
});
