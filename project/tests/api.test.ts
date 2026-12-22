/**
 * 拾集 RUC · 后端集成测试
 * - 独立临时数据库 + 完整种子数据
 * - 覆盖认证、商品、发布审核、订单状态机、积分账本、报价、纠纷、举报、聊天、管理后台
 * - 运行：npm test
 */
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import path from 'node:path';
import fs from 'node:fs';
import supertest from 'supertest';

const dataDir = path.resolve('.vitest-data');
fs.rmSync(dataDir, { recursive: true, force: true });
fs.mkdirSync(dataDir, { recursive: true });
process.env.NODE_ENV = 'test';
process.env.APP_DB_PATH = path.join(dataDir, 'api.db');
process.env.APP_DATA_DIR = dataDir;
process.env.APP_UPLOAD_DIR = path.join(dataDir, 'uploads');

let app: any;
let anon: any;
let admin: any;
let adminUser: any;
let categoryId = 1;

let seq = 0;
function uniqueNo(): string {
  seq += 1;
  return `9${String(Date.now()).slice(-7)}${String(seq).padStart(3, '0')}`;
}

function uniqueTitle(prefix: string): string {
  seq += 1;
  return `${prefix}·测试 ${String(Date.now()).slice(-5)}-${seq}`;
}

async function registerStudent(tag = '同学', overrides: Record<string, unknown> = {}) {
  const studentNo = uniqueNo();
  const agent = supertest.agent(app);
  const res = await agent.post('/api/auth/register').send({
    studentNo,
    name: `测试${tag}`,
    nickname: `测${tag}`,
    password: 'test123456',
    school: '信息学院',
    degree: '本科生',
    grade: '2024级',
    campus: '中关村校区',
    ...overrides,
  });
  expect(res.status, JSON.stringify(res.body)).toBe(201);
  return { agent, user: res.body.user, studentNo };
}

async function loginAgent(loginId: string, password = 'ruc123456') {
  const agent = supertest.agent(app);
  const res = await agent.post('/api/auth/login').send({ loginId, password });
  expect(res.status, JSON.stringify(res.body)).toBe(200);
  return agent;
}

function listingPayload(overrides: Record<string, unknown> = {}) {
  return {
    title: uniqueTitle('测试闲置'),
    description: '这是一条用于自动化测试的闲置商品描述，内容完整、成色良好，支持校内公共区域面交，欢迎咨询。',
    categoryId,
    condition: '几乎全新',
    pricePoints: 100,
    originalPrice: 180,
    campus: '中关村校区',
    tradeMethod: 'meetup',
    pickupLocation: '图书馆南门',
    negotiable: true,
    tags: ['测试', '可面交'],
    images: ['/images/placeholder.svg'],
    action: 'submit',
    ...overrides,
  };
}

async function createAndApproveListing(seller: any, overrides: Record<string, unknown> = {}) {
  const res = await seller.post('/api/listings').send(listingPayload(overrides));
  expect(res.status, JSON.stringify(res.body)).toBe(201);
  const listing = res.body.listing;
  const approve = await admin.post(`/api/admin/listings/${listing.id}/review`).send({ decision: 'approve' });
  expect(approve.status, JSON.stringify(approve.body)).toBe(200);
  expect(approve.body.listing.status).toBe('active');
  return approve.body.listing;
}

async function points(agent: any) {
  const res = await agent.get('/api/points');
  expect(res.status).toBe(200);
  return res.body;
}

async function createOrderAndPay(buyer: any, listingId: number) {
  const created = await buyer.post('/api/orders').send({ listingId });
  expect(created.status, JSON.stringify(created.body)).toBe(201);
  const order = created.body.order;
  const paid = await buyer.post(`/api/orders/${order.id}/pay`);
  expect(paid.status, JSON.stringify(paid.body)).toBe(200);
  return paid.body.order;
}

let seller: any;
let buyer: any;
let buyer2: any;

beforeAll(async () => {
  const seed = await import('../server/seed');
  seed.resetAndSeed();
  const { createApp } = await import('../server/app');
  app = createApp();
  anon = supertest(app);
  admin = supertest.agent(app);
  const meta = await anon.get('/api/meta');
  expect(meta.status).toBe(200);
  categoryId = meta.body.categories[0].id;
  const login = await admin.post('/api/auth/login').send({ loginId: 'admin', password: 'admin123456' });
  expect(login.status, JSON.stringify(login.body)).toBe(200);
  adminUser = login.body.user;
  expect(adminUser.role).toBe('admin');
  seller = await registerStudent('卖家甲', { campus: '通州校区', school: '商学院', degree: '硕士研究生', grade: '2024级' });
  buyer = await registerStudent('买家乙', { campus: '中关村校区', school: '新闻学院', degree: '本科生', grade: '2023级' });
  buyer2 = await registerStudent('买家丙', { campus: '苏州校区', school: '法学院', degree: '本科生', grade: '2022级' });
});

afterAll(async () => {
  const { closeDb } = await import('../server/db');
  closeDb();
});

describe('种子数据与基础接口', () => {
  it('首页、元数据与演示账号可用', async () => {
    const meta = await anon.get('/api/meta');
    expect(meta.body.categories.length).toBe(8);
    expect(meta.body.campuses).toHaveLength(4);
    expect(meta.body.pointRules.signupBonus).toBe(2000);

    const home = await anon.get('/api/home');
    expect(home.status).toBe(200);
    expect(home.body.categories.length).toBe(8);
    expect(home.body.latest.length).toBeGreaterThanOrEqual(6);
    expect(home.body.graduation.length).toBeGreaterThan(0);
    expect(home.body.featured.length).toBeGreaterThan(0);
    expect(home.body.wanted.length).toBeGreaterThan(0);
    expect(home.body.stats.activeListings).toBeGreaterThanOrEqual(20);
    for (const l of home.body.latest.slice(0, 3)) {
      expect(l.images.length).toBeGreaterThan(0);
      const file = path.join(process.cwd(), 'public', l.images[0].replace(/^\//, ''));
      expect(fs.existsSync(file), `种子图片不存在: ${file}`).toBe(true);
    }

    const demoBuyer = await anon.post('/api/auth/login').send({ loginId: '2023200123', password: 'ruc123456' });
    expect(demoBuyer.status).toBe(200);
    expect(demoBuyer.body.user.nickname).toBe('知夏');
    const demoSeller = await anon.post('/api/auth/login').send({ loginId: '2024100567', password: 'ruc123456' });
    expect(demoSeller.status).toBe(200);
    expect(demoSeller.body.user.nickname).toBe('陈屿');
  });

  it('未登录与越权保护', async () => {
    expect((await anon.get('/api/auth/me')).status).toBe(401);
    expect((await anon.get('/api/orders')).status).toBe(401);
    expect((await anon.post('/api/listings').send({})).status).toBe(401);
    expect((await anon.get('/api/admin/stats')).status).toBe(401);
    expect((await buyer.agent.get('/api/admin/stats')).status).toBe(403);
    expect((await buyer.agent.get('/api/admin/users')).status).toBe(403);
    expect((await buyer.agent.post('/api/listings').send({})).status).toBe(400);
  });
});

describe('认证、资料与账号生命周期', () => {
  it('注册赠送 2000 积分，重复学号与弱密码被拒绝', async () => {
    const fresh = await registerStudent('新人', { campus: '张自忠路校区' });
    expect(fresh.user.role).toBe('student');
    expect(fresh.user.points.available).toBe(2000);
    expect(fresh.user.points.frozen).toBe(0);
    expect(fresh.user.verified).toBe(true);

    const dup = await anon.post('/api/auth/register').send({
      studentNo: fresh.studentNo,
      name: '重复同学',
      nickname: '重复',
      password: 'test123456',
      school: '法学院',
      degree: '本科生',
      grade: '2025级',
      campus: '中关村校区',
    });
    expect(dup.status).toBe(409);

    const weak = await anon.post('/api/auth/register').send({
      studentNo: uniqueNo(),
      name: '弱密码',
      nickname: '弱密码',
      password: '123',
      school: '法学院',
      degree: '本科生',
      grade: '2025级',
      campus: '中关村校区',
    });
    expect(weak.status).toBe(400);

    const me = await fresh.agent.get('/api/auth/me');
    expect(me.status).toBe(200);
    expect(me.body.user.studentNo).toBe(fresh.studentNo);
    expect(me.body.unreadMessages).toBe(0);
  });

  it('登录失败提示、资料修改与登出', async () => {
    const bad = await anon.post('/api/auth/login').send({ loginId: buyer.user.studentNo, password: 'wrong-password' });
    expect(bad.status).toBe(401);
    expect(bad.body.error).toContain('学号或密码');

    const patched = await buyer.agent.patch('/api/users/me').send({ nickname: '买家乙改', bio: '喜欢淘书和摄影。', campus: '通州校区' });
    expect(patched.status).toBe(200);
    expect(patched.body.user.nickname).toBe('买家乙改');
    expect(patched.body.user.bio).toContain('摄影');
    expect(patched.body.user.campus).toBe('通州校区');
    expect(patched.body.user.studentNo).toBe(buyer.user.studentNo);

    const temp = await registerStudent('登出');
    expect((await temp.agent.post('/api/auth/logout')).status).toBe(200);
    expect((await temp.agent.get('/api/auth/me')).status).toBe(401);
  });

  it('禁用账号后无法登录且现有会话失效', async () => {
    const victim = await registerStudent('待禁用');
    const res = await admin.post(`/api/admin/users/${victim.user.id}/status`).send({ status: 'disabled', reason: '自动化测试：临时禁用' });
    expect(res.status, JSON.stringify(res.body)).toBe(200);
    expect((await victim.agent.get('/api/auth/me')).status).toBe(401);
    const login = await anon.post('/api/auth/login').send({ loginId: victim.studentNo, password: 'test123456' });
    expect(login.status).toBe(403);
    const enabled = await admin.post(`/api/admin/users/${victim.user.id}/status`).send({ status: 'active', reason: '自动化测试：恢复' });
    expect(enabled.status).toBe(200);
    expect((await anon.post('/api/auth/login').send({ loginId: victim.studentNo, password: 'test123456' })).status).toBe(200);
  });
});

describe('商品、搜索、收藏与求购', () => {
  let listing: any;
  let uploadedUrl = '';

  it('上传、发布、审核、详情与浏览计数', async () => {
    const png = Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z1WQAAAAASUVORK5CYII=',
      'base64',
    );
    const upload = await seller.agent.post('/api/upload').attach('file', png, { filename: 'pixel.png', contentType: 'image/png' });
    expect(upload.status, JSON.stringify(upload.body)).toBe(201);
    expect(upload.body.url).toMatch(/^\/uploads\//);
    uploadedUrl = upload.body.url;
    expect((await anon.get(uploadedUrl)).status).toBe(200);

    const searchToken = `独特检索词${Date.now()}`;
    const payload = listingPayload({
      title: `信号与系统教材·${searchToken}`.slice(0, 38),
      pricePoints: 88,
      tags: ['毕业季', '教材'],
      images: [uploadedUrl, '/images/placeholder.svg'],
    });
    const created = await seller.agent.post('/api/listings').send(payload);
    expect(created.status, JSON.stringify(created.body)).toBe(201);
    listing = created.body.listing;
    expect(listing.status).toBe('pending');
    expect(listing.images).toEqual([uploadedUrl, '/images/placeholder.svg']);

    // Pending：匿名不可见、卖家可见
    expect((await anon.get(`/api/listings/${listing.id}`)).status).toBe(404);
    expect((await seller.agent.get(`/api/listings/${listing.id}`)).status).toBe(200);

    const pendingList = await admin.get('/api/admin/listings?status=pending');
    expect(pendingList.body.items.some((x: any) => x.id === listing.id)).toBe(true);

    const approved = await admin.post(`/api/admin/listings/${listing.id}/review`).send({ decision: 'approve' });
    expect(approved.status).toBe(200);
    expect(approved.body.listing.status).toBe('active');
    expect(approved.body.listing.publishedAt).toBeTruthy();

    const detail = await anon.get(`/api/listings/${listing.id}`);
    expect(detail.status).toBe(200);
    expect(detail.body.listing.title).toContain(searchToken);
    expect(detail.body.listing.viewCount).toBeGreaterThanOrEqual(1);
    expect(detail.body.related.length).toBeLessThanOrEqual(4);

    const byQ = await anon.get('/api/listings').query({ q: searchToken, pageSize: 10 });
    expect(byQ.status).toBe(200);
    expect(byQ.body.items.some((x: any) => x.id === listing.id)).toBe(true);
    const byTag = await anon.get('/api/listings').query({ tag: '毕业季', pageSize: 48 });
    expect(byTag.body.items.some((x: any) => x.id === listing.id)).toBe(true);
    const byPrice = await anon.get('/api/listings').query({ minPoints: 88, maxPoints: 88, category: 'books', sort: 'price_asc', pageSize: 48 });
    expect(byPrice.body.items.some((x: any) => x.id === listing.id)).toBe(true);
  });

  it('收藏、关注、权限与上下架', async () => {
    const fav = await buyer.agent.post(`/api/listings/${listing.id}/favorite`);
    expect(fav.status).toBe(200);
    expect(fav.body.isFavorite).toBe(true);
    expect(fav.body.favoriteCount).toBeGreaterThanOrEqual(1);
    const favs = await buyer.agent.get('/api/me/favorites');
    expect(favs.body.items.some((x: any) => x.id === listing.id)).toBe(true);
    const myDetail = await buyer.agent.get(`/api/listings/${listing.id}`);
    expect(myDetail.body.listing.isFavorite).toBe(true);

    // 非卖家不可编辑/下架
    expect((await buyer.agent.patch(`/api/listings/${listing.id}`).send({ title: '恶意修改标题' })).status).toBe(403);
    expect((await buyer.agent.post(`/api/listings/${listing.id}/off-shelf`)).status).toBe(403);

    // 卖家编辑在售商品 → 重新进入审核
    const edited = await seller.agent.patch(`/api/listings/${listing.id}`).send({ title: listing.title, description: listing.description + '（已核验）', pricePoints: 86 });
    expect(edited.status).toBe(200);
    expect(edited.body.listing.status).toBe('pending');
    expect(edited.body.listing.pricePoints).toBe(86);
    expect((await anon.get(`/api/listings/${listing.id}`)).status).toBe(404);
    await admin.post(`/api/admin/listings/${listing.id}/review`).send({ decision: 'approve' });

    const off = await seller.agent.post(`/api/listings/${listing.id}/off-shelf`);
    expect(off.body.listing.status).toBe('off_shelf');
    expect((await anon.get(`/api/listings/${listing.id}`)).status).toBe(404);
    const relist = await seller.agent.post(`/api/listings/${listing.id}/relist`);
    expect(relist.body.listing.status).toBe('pending');
    await admin.post(`/api/admin/listings/${listing.id}/review`).send({ decision: 'approve' });

    const follow = await buyer.agent.post(`/api/users/${seller.user.id}/follow`);
    expect(follow.status).toBe(200);
    expect(follow.body.following).toBe(true);
    const profile = await buyer.agent.get(`/api/users/${seller.user.id}`);
    expect(profile.status).toBe(200);
    expect(profile.body.isFollowing).toBe(true);
    expect(profile.body.stats.activeListings).toBeGreaterThanOrEqual(1);
    const unfollow = await buyer.agent.post(`/api/users/${seller.user.id}/follow`);
    expect(unfollow.body.following).toBe(false);
    expect((await seller.agent.post(`/api/users/${seller.user.id}/follow`)).status).toBe(400);

    // 取消收藏
    const unfav = await buyer.agent.post(`/api/listings/${listing.id}/favorite`);
    expect(unfav.body.isFavorite).toBe(false);
  });

  it('拒绝发布、重新提交、草稿与求购管理', async () => {
    const bad = await seller.agent.post('/api/listings').send(listingPayload({ action: 'submit', images: [], description: '太短' }));
    expect(bad.status).toBe(400);

    const rejectedDraft = await seller.agent.post('/api/listings').send(listingPayload({ title: '待驳回的测试商品', action: 'submit' }));
    const rejectedId = rejectedDraft.body.listing.id;
    const reject = await admin.post(`/api/admin/listings/${rejectedId}/review`).send({ decision: 'reject', reason: '图片与描述需要补充' });
    expect(reject.status).toBe(200);
    expect(reject.body.listing.status).toBe('rejected');
    expect(reject.body.listing.rejectReason).toBe('图片与描述需要补充');
    expect((await anon.get(`/api/listings/${rejectedId}`)).status).toBe(404);
    const resubmit = await seller.agent.patch(`/api/listings/${rejectedId}`).send({ title: '待驳回的测试商品（已补充）', action: 'submit' });
    expect(resubmit.status).toBe(200);
    expect(resubmit.body.listing.status).toBe('pending');

    const draft = await seller.agent.post('/api/listings').send(listingPayload({ action: 'draft', images: [] }));
    expect(draft.status).toBe(201);
    expect(draft.body.listing.status).toBe('draft');
    const my = await seller.agent.get('/api/me/listings');
    expect(my.body.counts.draft).toBeGreaterThanOrEqual(1);
    expect(my.body.items.some((x: any) => x.id === draft.body.listing.id)).toBe(true);
    expect((await seller.agent.delete(`/api/listings/${draft.body.listing.id}`)).status).toBe(200);

    const wantedRes = await buyer.agent.post('/api/wanted').send({
      title: '求购一本《传播学概论》',
      description: '希望是 2023 年以后版本，笔记少一点，可在图书馆面交。',
      categoryId,
      budgetMin: 20,
      budgetMax: 60,
      campus: '中关村校区',
    });
    expect(wantedRes.status, JSON.stringify(wantedRes.body)).toBe(201);
    const wanted = wantedRes.body.wanted;
    const list = await anon.get('/api/wanted');
    expect(list.status).toBe(200);
    expect(list.body.items.some((x: any) => x.id === wanted.id)).toBe(true);
    const patch = await buyer.agent.patch(`/api/wanted/${wanted.id}`).send({ status: 'fulfilled' });
    expect(patch.status).toBe(200);
    expect(patch.body.wanted.status).toBe('fulfilled');
    expect((await seller.agent.patch(`/api/wanted/${wanted.id}`).send({ status: 'closed' })).status).toBe(403);
    expect((await buyer.agent.delete(`/api/wanted/${wanted.id}`)).status).toBe(200);
  });
});

describe('订单状态机、积分账本与评价', () => {
  let orderId = 0;
  let listingId = 0;
  let orderDetail: any;

  it('完整成交链路：下单 → 冻结 → 交接码 → 确认 → 结算 → 双评', async () => {
    const created = await createAndApproveListing(seller.agent, { pricePoints: 300, title: uniqueTitle('九成新机械键盘') });
    listingId = created.id;
    const sellerBefore = await points(seller.agent);
    const buyerBefore = await points(buyer.agent);

    // 不能购买自己的商品
    const selfBuy = await seller.agent.post('/api/orders').send({ listingId });
    expect(selfBuy.status).toBe(400);

    const orderRes = await buyer.agent.post('/api/orders').send({ listingId });
    expect(orderRes.status, JSON.stringify(orderRes.body)).toBe(201);
    orderDetail = orderRes.body.order;
    orderId = orderDetail.id;
    expect(orderDetail.status).toBe('pending_payment');
    expect(orderDetail.amountPoints).toBe(300);
    expect(orderDetail.feePoints).toBe(6);
    expect(orderDetail.sellerReceives).toBe(294);
    expect(orderDetail.handoverCode).toBeNull();

    // 防超卖：第二人无法下单
    const other = await buyer2.agent.post('/api/orders').send({ listingId });
    expect(other.status).toBe(409);
    expect((await anon.get(`/api/listings/${listingId}`)).body.listing.status).toBe('reserved');

    // 未支付：积分不变
    expect((await points(buyer.agent)).available).toBe(buyerBefore.available);
    expect((await points(buyer.agent)).frozen).toBe(buyerBefore.frozen);

    const pay = await buyer.agent.post(`/api/orders/${orderId}/pay`);
    expect(pay.status, JSON.stringify(pay.body)).toBe(200);
    expect(pay.body.order.status).toBe('pending_handover');
    expect(pay.body.order.handoverCode).toMatch(/^\d{6}$/);
    const code = pay.body.order.handoverCode;
    const afterPay = await points(buyer.agent);
    expect(afterPay.available).toBe(buyerBefore.available - 300);
    expect(afterPay.frozen).toBe(buyerBefore.frozen + 300);

    // 重复支付不会二次冻结
    expect((await buyer.agent.post(`/api/orders/${orderId}/pay`)).status).toBe(409);
    expect((await points(buyer.agent)).frozen).toBe(buyerBefore.frozen + 300);

    // 卖家视角不泄露交接码
    const sellerView = await seller.agent.get(`/api/orders/${orderId}`);
    expect(sellerView.status).toBe(200);
    expect(sellerView.body.order.handoverCode).toBeNull();
    expect(sellerView.body.order.events.length).toBeGreaterThanOrEqual(2);

    // 错误交接码被拒绝
    const badCode = await seller.agent.post(`/api/orders/${orderId}/handover`).send({ code: '000000' });
    expect(badCode.status).toBe(400);
    expect((await seller.agent.get(`/api/orders/${orderId}`)).body.order.status).toBe('pending_handover');

    const handover = await seller.agent.post(`/api/orders/${orderId}/handover`).send({ code });
    expect(handover.status, JSON.stringify(handover.body)).toBe(200);
    expect(handover.body.order.status).toBe('pending_confirm');
    expect(handover.body.order.autoConfirmAt).toBeTruthy();

    // 买卖双方在待确认阶段都不可再取消
    expect((await buyer.agent.post(`/api/orders/${orderId}/cancel`).send({ reason: '测试取消' })).status).toBe(409);

    const confirm = await buyer.agent.post(`/api/orders/${orderId}/confirm`);
    expect(confirm.status, JSON.stringify(confirm.body)).toBe(200);
    expect(confirm.body.order.status).toBe('completed');
    expect(confirm.body.order.confirmedAt).toBeTruthy();
    expect((await anon.get(`/api/listings/${listingId}`)).body.listing.status).toBe('sold');

    const afterConfirm = await points(buyer.agent);
    const sellerAfter = await points(seller.agent);
    expect(afterConfirm.available).toBe(buyerBefore.available - 300);
    expect(afterConfirm.frozen).toBe(buyerBefore.frozen);
    expect(sellerAfter.available).toBe(sellerBefore.available + 294);
    expect(sellerAfter.frozen).toBe(sellerBefore.frozen);

    // 幂等：重复 confirm 不重复结算
    expect((await buyer.agent.post(`/api/orders/${orderId}/confirm`)).status).toBe(200);
    expect((await points(seller.agent)).available).toBe(sellerAfter.available);

    const buyerOrders = await buyer.agent.get('/api/orders?role=buyer');
    expect(buyerOrders.status).toBe(200);
    expect(buyerOrders.body.counts.completed).toBeGreaterThanOrEqual(1);
    expect(buyerOrders.body.items.some((x: any) => x.id === orderId)).toBe(true);
    const sellerOrders = await seller.agent.get('/api/orders?role=seller');
    expect(sellerOrders.body.items.some((x: any) => x.id === orderId)).toBe(true);

    // 评价：每方一次，重复 409
    const review = await buyer.agent.post(`/api/orders/${orderId}/reviews`).send({ rating: 5, content: '键盘和描述一致，交易顺利。', tags: ['描述相符', '准时守约'] });
    expect(review.status, JSON.stringify(review.body)).toBe(201);
    expect(review.body.review.role).toBe('buyer_to_seller');
    expect((await buyer.agent.post(`/api/orders/${orderId}/reviews`).send({ rating: 4, content: '重复' })).status).toBe(409);
    const sellerReview = await seller.agent.post(`/api/orders/${orderId}/reviews`).send({ rating: 5, content: '买家准时，沟通愉快。', tags: ['准时守约'] });
    expect(sellerReview.status).toBe(201);
    const orderAfterReview = await buyer.agent.get(`/api/orders/${orderId}`);
    expect(orderAfterReview.body.order.myReview).toBeTruthy();
    expect(orderAfterReview.body.order.otherReview).toBeTruthy();
    expect(orderAfterReview.body.order.canReview).toBe(false);
    const sellerProfile = await anon.get(`/api/users/${seller.user.id}`);
    expect(sellerProfile.body.stats.ratingCount).toBeGreaterThanOrEqual(1);
    expect(sellerProfile.body.stats.ratingAvg).toBeGreaterThanOrEqual(1);

    // 待支付过期/非待支付状态不可再支付
    expect((await buyer.agent.post(`/api/orders/${orderId}/pay`)).status).toBe(409);
  });

  it('支付后取消全额退回积分，商品重新上架', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 120, title: uniqueTitle('校园自行车') });
    const before = await points(buyer.agent);
    const paid = await createOrderAndPay(buyer.agent, l.id);
    expect(paid.status).toBe('pending_handover');
    const mid = await points(buyer.agent);
    expect(mid.available).toBe(before.available - 120);
    expect(mid.frozen).toBe(before.frozen + 120);

    const cancel = await buyer.agent.post(`/api/orders/${paid.id}/cancel`).send({ reason: '行程有变，不买了' });
    expect(cancel.status, JSON.stringify(cancel.body)).toBe(200);
    expect(cancel.body.order.status).toBe('cancelled');
    expect(cancel.body.order.cancelReason).toContain('行程有变');
    const after = await points(buyer.agent);
    expect(after.available).toBe(before.available);
    expect(after.frozen).toBe(before.frozen);
    expect((await anon.get(`/api/listings/${l.id}`)).body.listing.status).toBe('active');

    // 重新上架后可被其他人下单
    const again = await buyer2.agent.post('/api/orders').send({ listingId: l.id });
    expect(again.status).toBe(201);
    expect(again.body.order.status).toBe('pending_payment');
  });

  it('报价 → 接受 → 待支付订单 → 成交', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 220, title: uniqueTitle('宿舍护眼台灯') });
    const offer = await buyer.agent.post(`/api/listings/${l.id}/offers`).send({ amount: 180, message: '180 积分可以吗？今晚可以自取。' });
    expect(offer.status, JSON.stringify(offer.body)).toBe(201);
    expect(offer.body.offer.status).toBe('pending');
    expect(offer.body.offer.amount).toBe(180);

    // 同一买家不可重复 pending 报价
    expect((await buyer.agent.post(`/api/listings/${l.id}/offers`).send({ amount: 170 })).status).toBe(409);
    const received = await seller.agent.get('/api/me/offers?box=received');
    expect(received.status).toBe(200);
    expect(received.body.items.some((x: any) => x.id === offer.body.offer.id)).toBe(true);
    expect(received.body.counts.pending).toBeGreaterThanOrEqual(1);

    const accepted = await seller.agent.post(`/api/offers/${offer.body.offer.id}/accept`);
    expect(accepted.status, JSON.stringify(accepted.body)).toBe(201);
    const order = accepted.body.order;
    expect(order.status).toBe('pending_payment');
    expect(order.amountPoints).toBe(180);
    expect(order.offerId).toBe(offer.body.offer.id);
    expect((await anon.get(`/api/listings/${l.id}`)).body.listing.status).toBe('reserved');

    const paid = await buyer.agent.post(`/api/orders/${order.id}/pay`);
    expect(paid.status).toBe(200);
    const sellerOrder = await seller.agent.get(`/api/orders/${order.id}`);
    expect(sellerOrder.body.order.handoverCode).toBeNull();
    const code = paid.body.order.handoverCode;
    await seller.agent.post(`/api/orders/${order.id}/handover`).send({ code });
    const done = await buyer.agent.post(`/api/orders/${order.id}/confirm`);
    expect(done.body.order.status).toBe('completed');

    const sent = await buyer.agent.get('/api/me/offers?box=sent');
    const acceptedOffer = sent.body.items.find((x: any) => x.id === offer.body.offer.id);
    expect(acceptedOffer.status).toBe('accepted');
    expect(acceptedOffer.orderId).toBe(order.id);
  });

  it('报价拒绝与撤回', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 150, title: uniqueTitle('旧款 Kindle') });
    const o1 = await buyer.agent.post(`/api/listings/${l.id}/offers`).send({ amount: 80 });
    expect(o1.status).toBe(201);
    const rejected = await seller.agent.post(`/api/offers/${o1.body.offer.id}/reject`);
    expect(rejected.status).toBe(200);
    expect(rejected.body.offer.status).toBe('rejected');

    const o2 = await buyer2.agent.post(`/api/listings/${l.id}/offers`).send({ amount: 90 });
    expect(o2.status).toBe(201);
    const withdrawn = await buyer2.agent.post(`/api/offers/${o2.body.offer.id}/withdraw`);
    expect(withdrawn.status).toBe(200);
    expect(withdrawn.body.offer.status).toBe('withdrawn');
  });

  it('纠纷退款：冻结积分退回、商品重新上架', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 160, title: uniqueTitle('蓝牙音箱') });
    const before = await points(buyer.agent);
    const paid = await createOrderAndPay(buyer.agent, l.id);
    const dispute = await buyer.agent.post(`/api/orders/${paid.id}/dispute`).send({ reason: '商品与描述不符', description: '实际外壳有明显划痕，与「几乎全新」不符。' });
    expect(dispute.status, JSON.stringify(dispute.body)).toBe(200);
    expect(dispute.body.order.status).toBe('disputed');
    expect(dispute.body.order.dispute?.status).toBe('open');
    expect((await buyer.agent.post(`/api/orders/${paid.id}/dispute`).send({ reason: '重复申请' })).status).toBe(409);

    // 纠纷期间不可确认收货/取消
    expect((await buyer.agent.post(`/api/orders/${paid.id}/confirm`)).status).toBe(409);
    expect((await buyer.agent.post(`/api/orders/${paid.id}/cancel`)).status).toBe(409);

    const adminList = await admin.get('/api/admin/disputes?status=open');
    expect(adminList.status).toBe(200);
    const d = adminList.body.items.find((x: any) => x.order.id === paid.id);
    expect(d).toBeTruthy();
    expect(adminList.body.counts.open).toBeGreaterThanOrEqual(1);

    const resolved = await admin.post(`/api/admin/disputes/${d.id}/resolve`).send({ resolution: 'refund', note: '经核对聊天记录与描述，支持退款。' });
    expect(resolved.status, JSON.stringify(resolved.body)).toBe(200);
    const after = await buyer.agent.get(`/api/orders/${paid.id}`);
    expect(after.body.order.status).toBe('refunded');
    expect(after.body.order.dispute.status).toBe('resolved_refund');
    expect(after.body.order.dispute.resolutionNote).toContain('支持退款');
    expect((await anon.get(`/api/listings/${l.id}`)).body.listing.status).toBe('active');
    const bal = await points(buyer.agent);
    expect(bal.available).toBe(before.available);
    expect(bal.frozen).toBe(before.frozen);
    expect((await admin.post(`/api/admin/disputes/${d.id}/resolve`).send({ resolution: 'refund', note: '重复处理' })).status).toBe(409);
  });

  it('纠纷放款：按正常结算给卖家、商品售出', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 100, title: uniqueTitle('毕业季收纳箱') });
    const sellerBefore = await points(seller.agent);
    const paid = await createOrderAndPay(buyer.agent, l.id);
    const dispute = await buyer.agent.post(`/api/orders/${paid.id}/dispute`).send({ reason: '其他', description: '需要管理员协助核实。' });
    expect(dispute.status).toBe(200);
    const adminList = await admin.get('/api/admin/disputes?status=open');
    const d = adminList.body.items.find((x: any) => x.order.id === paid.id);
    const resolved = await admin.post(`/api/admin/disputes/${d.id}/resolve`).send({ resolution: 'release', note: '双方已当面核验，按约放款。' });
    expect(resolved.status, JSON.stringify(resolved.body)).toBe(200);
    const after = await buyer.agent.get(`/api/orders/${paid.id}`);
    expect(after.body.order.status).toBe('completed');
    expect(after.body.order.dispute.status).toBe('resolved_release');
    expect((await anon.get(`/api/listings/${l.id}`)).body.listing.status).toBe('sold');
    const sellerAfter = await points(seller.agent);
    expect(sellerAfter.available).toBe(sellerBefore.available + 98);
  });

  it('并发下单只有一人成功；超时订单自动释放', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 66, title: uniqueTitle('羽毛球拍') });
    const a = await registerStudent('并发甲');
    const b = await registerStudent('并发乙');
    const results = await Promise.all([
      a.agent.post('/api/orders').send({ listingId: l.id }),
      b.agent.post('/api/orders').send({ listingId: l.id }),
    ]);
    const created = results.filter((r) => r.status === 201);
    const conflicts = results.filter((r) => r.status === 409);
    expect(created).toHaveLength(1);
    expect(conflicts).toHaveLength(1);
    const winnerIsA = created[0].body.order.buyer.id === a.user.id;
    const winner = winnerIsA ? a.agent : b.agent;
    const orderId = created[0].body.order.id;
    // 未支付前 cancel，再测试超时
    const cancel = await winner.post(`/api/orders/${orderId}/cancel`).send({});
    expect(cancel.status).toBe(200);

    const l2 = await createAndApproveListing(seller.agent, { pricePoints: 66, title: uniqueTitle('超时测试商品') });
    const order = await a.agent.post('/api/orders').send({ listingId: l2.id });
    expect(order.status).toBe(201);
    const { run } = await import('../server/db');
    const { runOrderMaintenance } = await import('../server/services/orders');
    run('UPDATE orders SET expires_at = ? WHERE id = ?', new Date(Date.now() - 60_000).toISOString(), order.body.order.id);
    const maint = runOrderMaintenance();
    expect(maint.expired).toBeGreaterThanOrEqual(1);
    const after = await a.agent.get(`/api/orders/${order.body.order.id}`);
    expect(after.body.order.status).toBe('cancelled');
    expect(after.body.order.cancelReason).toContain('超时');
    expect((await anon.get(`/api/listings/${l2.id}`)).body.listing.status).toBe('active');
    const pay = await a.agent.post(`/api/orders/${order.body.order.id}/pay`);
    expect(pay.status).toBe(409);
  });

  it('交接后超时自动确认并结算', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 50, title: uniqueTitle('自动确认测试') });
    const sellerBefore = await points(seller.agent);
    const paid = await createOrderAndPay(buyer2.agent, l.id);
    const hand = await seller.agent.post(`/api/orders/${paid.id}/handover`).send({ code: paid.handoverCode });
    expect(hand.status).toBe(200);
    const { run } = await import('../server/db');
    const { runOrderMaintenance } = await import('../server/services/orders');
    run('UPDATE orders SET auto_confirm_at = ? WHERE id = ?', new Date(Date.now() - 60_000).toISOString(), paid.id);
    const maint = runOrderMaintenance();
    expect(maint.autoCompleted).toBeGreaterThanOrEqual(1);
    const after = await buyer2.agent.get(`/api/orders/${paid.id}`);
    expect(after.body.order.status).toBe('completed');
    expect((await anon.get(`/api/listings/${l.id}`)).body.listing.status).toBe('sold');
    const sellerAfter = await points(seller.agent);
    expect(sellerAfter.available).toBe(sellerBefore.available + 49);
  });
});

describe('签到、聊天、通知与举报', () => {
  it('每日签到幂等并记录积分流水', async () => {
    const fresh = await registerStudent('签到');
    const before = await points(fresh.agent);
    expect(before.checkin.checkedInToday).toBe(false);
    const first = await fresh.agent.post('/api/points/checkin');
    expect(first.status, JSON.stringify(first.body)).toBe(200);
    expect(first.body.awarded).toBe(10);
    expect(first.body.alreadyCheckedIn).toBe(false);
    const second = await fresh.agent.post('/api/points/checkin');
    expect(second.status).toBe(200);
    expect(second.body.awarded).toBe(0);
    expect(second.body.alreadyCheckedIn).toBe(true);
    const after = await points(fresh.agent);
    expect(after.available).toBe(2010);
    expect(after.checkin.checkedInToday).toBe(true);
    expect(after.ledger.some((x: any) => x.kind === 'checkin')).toBe(true);
    expect(after.checkin.streak).toBeGreaterThanOrEqual(1);
  });

  it('聊天：创建会话、未读、已读与通知徽标', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 40, title: uniqueTitle('聊天测试教材') });
    const conv = await buyer.agent.post('/api/conversations').send({ listingId: l.id });
    expect([200, 201]).toContain(conv.status);
    const cid = conv.body.conversation.id;
    expect(cid).toBeGreaterThan(0);

    const msg = await buyer.agent.post(`/api/conversations/${cid}/messages`).send({ content: '同学你好，这本书还在吗？' });
    expect(msg.status, JSON.stringify(msg.body)).toBe(201);
    expect(msg.body.message.isMine).toBe(true);

    const sellerConvs = await seller.agent.get('/api/conversations');
    expect(sellerConvs.status).toBe(200);
    const sellerConv = sellerConvs.body.items.find((x: any) => x.id === cid);
    expect(sellerConv).toBeTruthy();
    expect(sellerConv.unreadCount).toBeGreaterThanOrEqual(1);
    expect(sellerConv.lastMessage.content).toContain('还在吗');

    const sellerBadges = await seller.agent.get('/api/me/badges');
    expect(sellerBadges.body.messages).toBeGreaterThanOrEqual(1);
    const detail = await seller.agent.get(`/api/conversations/${cid}`);
    expect(detail.status).toBe(200);
    expect(detail.body.conversation.messages.length).toBeGreaterThanOrEqual(1);
    const afterRead = (await seller.agent.get('/api/conversations')).body.items.find((x: any) => x.id === cid);
    expect(afterRead.unreadCount).toBe(0);

    const reply = await seller.agent.post(`/api/conversations/${cid}/messages`).send({ content: '还在的，可以图书馆南门面交！' });
    expect(reply.status).toBe(201);
    const buyerBadges = await buyer.agent.get('/api/me/badges');
    expect(buyerBadges.body.messages).toBeGreaterThanOrEqual(1);

    // 不能访问别人的会话
    expect((await buyer2.agent.get(`/api/conversations/${cid}`)).status).toBe(404);
  });

  it('卖家可通过订单 buyerId 联系买家；通知已读', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 42, title: uniqueTitle('卖家主动联系测试') });
    const created = await buyer.agent.post('/api/orders').send({ listingId: l.id });
    expect(created.status).toBe(201);
    const order = created.body.order;
    const conv = await seller.agent.post('/api/conversations').send({ listingId: l.id, buyerId: buyer.user.id });
    expect([200, 201]).toContain(conv.status);
    expect(conv.body.conversation.id).toBeGreaterThan(0);

    const badges = await buyer.agent.get('/api/me/badges');
    const notifications = await buyer.agent.get('/api/notifications');
    expect(notifications.status).toBe(200);
    expect(notifications.body.items.length).toBeGreaterThan(0);
    const unread = notifications.body.items.find((x: any) => !x.readAt);
    expect(unread).toBeTruthy();
    const read = await buyer.agent.post(`/api/notifications/${unread.id}/read`);
    expect(read.status).toBe(200);
    const readAll = await buyer.agent.post('/api/notifications/read-all');
    expect(readAll.status).toBe(200);
    expect((await buyer.agent.get('/api/notifications')).body.unreadCount).toBe(0);
    expect(badges.body.notifications).toBeGreaterThanOrEqual(1);

    // 取消未支付订单，避免影响后续
    await buyer.agent.post(`/api/orders/${order.id}/cancel`).send({});
  });

  it('举报、后台处理与下架；非管理员不可访问后台', async () => {
    const l = await createAndApproveListing(seller.agent, { pricePoints: 55, title: uniqueTitle('举报测试商品') });
    const report = await buyer.agent.post('/api/reports').send({ targetType: 'listing', targetId: l.id, reason: '虚假描述 / 图文不符', description: '图片与实物差别很大。' });
    expect(report.status, JSON.stringify(report.body)).toBe(201);
    expect(report.body.report.status).toBe('pending');
    expect((await buyer.agent.post('/api/reports').send({ targetType: 'listing', targetId: l.id, reason: '虚假描述 / 图文不符' })).status).toBe(409);

    const reports = await admin.get('/api/admin/reports?status=pending');
    expect(reports.status).toBe(200);
    expect(reports.body.items.some((x: any) => x.id === report.body.report.id)).toBe(true);
    const resolved = await admin.post(`/api/admin/reports/${report.body.report.id}/resolve`).send({ action: 'resolve', note: '核查后下架处理', takedown: true });
    expect(resolved.status, JSON.stringify(resolved.body)).toBe(200);
    expect((await seller.agent.get(`/api/listings/${l.id}`)).body.listing.status).toBe('off_shelf');

    const logs = await admin.get('/api/admin/audit-logs?limit=50');
    expect(logs.status).toBe(200);
    expect(logs.body.items.some((x: any) => x.action.includes('report'))).toBe(true);
  });
});

describe('管理后台与积分账本', () => {
  it('统计概览结构完整且 7 日趋势有数据', async () => {
    const stats = await admin.get('/api/admin/stats');
    expect(stats.status).toBe(200);
    const s = stats.body;
    expect(s.counts.users).toBeGreaterThanOrEqual(16);
    expect(s.counts.activeListings).toBeGreaterThan(0);
    expect(s.counts.totalOrders).toBeGreaterThan(0);
    expect(s.counts.completedOrders).toBeGreaterThan(0);
    expect(s.trend).toHaveLength(7);
    expect(s.trend.every((d: any) => /^\d{2}-\d{2}$/.test(d.date))).toBe(true);
    expect(s.categoryStats.length).toBeGreaterThan(0);
    expect(s.campusStats.length).toBeGreaterThan(0);
    expect(Array.isArray(s.recentOrders)).toBe(true);
    expect(Array.isArray(s.pendingQueue)).toBe(true);
    expect(s.counts.totalFees).toBeGreaterThan(0);
    expect(s.counts.totalPointsIssued).toBeGreaterThan(0);
    expect(s.counts.totalPointsCirculating + s.counts.totalFees).toBe(s.counts.totalPointsIssued);
  });

  it('管理员调整积分：正向、负向与流水', async () => {
    const u = await registerStudent('调分');
    const before = await points(u.agent);
    const add = await admin.post(`/api/admin/users/${u.user.id}/points`).send({ amount: 50, reason: '参与校园循环活动奖励' });
    expect(add.status, JSON.stringify(add.body)).toBe(200);
    expect(add.body.available).toBe(before.available + 50);
    const cut = await admin.post(`/api/admin/users/${u.user.id}/points`).send({ amount: -20, reason: '更正重复发放' });
    expect(cut.status).toBe(200);
    expect(cut.body.available).toBe(before.available + 30);
    const after = await points(u.agent);
    expect(after.ledger.filter((x: any) => x.kind === 'admin_adjust').length).toBeGreaterThanOrEqual(2);
    const tooMuch = await admin.post(`/api/admin/users/${u.user.id}/points`).send({ amount: -999999, reason: '超额扣减测试' });
    expect(tooMuch.status).toBe(400);
    expect((await admin.post(`/api/admin/users/${u.user.id}/points`).send({ amount: 10, reason: '' })).status).toBe(400);
  });

  it('后台用户与订单列表、分类公告运营配置', async () => {
    const users = await admin.get('/api/admin/users').query({ q: seller.user.studentNo });
    expect(users.status).toBe(200);
    expect(users.body.items.some((x: any) => x.id === seller.user.id)).toBe(true);
    const orders = await admin.get('/api/admin/orders?pageSize=5');
    expect(orders.status).toBe(200);
    expect(orders.body.items.length).toBeGreaterThan(0);
    expect(orders.body.total).toBeGreaterThan(0);

    const ann = await admin.post('/api/admin/announcements').send({ title: '自动化测试公告', content: '这是一条来自测试的公告内容。', tag: '测试', active: true });
    expect(ann.status, JSON.stringify(ann.body)).toBe(201);
    const aid = ann.body.announcement.id;
    const home = await anon.get('/api/home');
    expect(home.body.announcements.some((x: any) => x.id === aid)).toBe(true);
    const patchedAnn = await admin.patch(`/api/admin/announcements/${aid}`).send({ active: false, title: '已停用的测试公告' });
    expect(patchedAnn.status).toBe(200);
    expect(patchedAnn.body.announcement.active).toBe(false);
    expect((await admin.delete(`/api/admin/announcements/${aid}`)).status).toBe(200);

    const cat = await admin.post('/api/admin/categories').send({ name: '自动化测试分类', slug: `test-${Date.now()}`, icon: 'Gift', description: '临时分类', sortOrder: 99 });
    expect(cat.status, JSON.stringify(cat.body)).toBe(201);
    const cid = cat.body.category.id;
    const patchedCat = await admin.patch(`/api/admin/categories/${cid}`).send({ name: '自动化测试分类（改）', description: '更新说明' });
    expect(patchedCat.status).toBe(200);
    expect(patchedCat.body.category.name).toContain('改');
    expect((await admin.delete(`/api/admin/categories/${cid}`)).status).toBe(200);

    const logs = await admin.get('/api/admin/audit-logs?limit=100');
    expect(logs.body.items.length).toBeGreaterThanOrEqual(3);
    expect(logs.body.items.some((x: any) => x.action.includes('announcement'))).toBe(true);
  });

  it('账本始终平衡且无负余额', async () => {
    const { auditLedger } = await import('../server/ledger');
    const audit = auditLedger();
    expect(audit.imbalanceTransfers).toEqual([]);
    expect(audit.balanced).toBe(true);
    const { all } = await import('../server/db');
    const bad = all('SELECT user_id, available, frozen FROM point_accounts WHERE available < 0 OR frozen < 0');
    expect(bad).toEqual([]);
    const stats = (await admin.get('/api/admin/stats')).body.counts;
    expect(stats.totalPointsCirculating + stats.totalFees).toBe(stats.totalPointsIssued);
  });
});
