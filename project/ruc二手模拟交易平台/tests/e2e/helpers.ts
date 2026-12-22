/**
 * Shared helpers for the 拾集 RUC Playwright end-to-end suite.
 *
 * Design notes
 * ------------
 * - All test data is created through the real HTTP API (Playwright `request`),
 *   using a fresh, unique student account per actor, so tests never depend on
 *   a particular seed order and are safe when the e2e server rebuilds its DB.
 * - `ApiActors` owns every APIRequestContext it creates (each with its own
 *   cookie jar) and disposes them in `afterAll`.
 * - UI helpers prefer accessible roles/labels over CSS classes.
 */
import {
  expect,
  request as playwrightRequest,
  type APIRequestContext,
  type APIResponse,
  type ConsoleMessage,
  type Page,
} from '@playwright/test';
import type { Listing, MeUser, OrderDetail, PointsResponse, Review } from '../../shared/types';

export const BASE_URL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:3100';
export const DEFAULT_PASSWORD = 'e2ePass123456';
export const ADMIN_LOGIN = { loginId: 'admin', password: 'admin123456' };
/** A real local image shipped with the project (used for test listings). */
export const DEFAULT_LISTING_IMAGE = '/images/items/books-algorithms.jpg';

let seq = 0;

/** Short unique suffix (alphanumeric lowercase) for nicknames and titles. */
export function uniqueTail(length = 4): string {
  seq += 1;
  const raw = `${Date.now().toString(36)}${seq.toString(36)}${Math.floor(Math.random() * 46656).toString(36)}`;
  return raw.slice(-Math.max(2, length));
}

/** Unique digits-only student number (6–20 alnum allowed by the API). */
export function uniqueStudentNo(): string {
  seq += 1;
  const stamp = String(Date.now()).slice(-8);
  const rand = String(Math.floor(Math.random() * 90) + 10);
  const n = String(seq % 100).padStart(2, '0');
  return `27${stamp}${n}${rand}`;
}

/** Parse a response body while asserting on the HTTP status with a useful message. */
export async function readJson<T = unknown>(res: APIResponse, expectedStatus: number, label: string): Promise<T> {
  const text = await res.text();
  expect(res.status(), `${label} 期望 HTTP ${expectedStatus}，实际 ${res.status()}：${text.slice(0, 500)}`).toBe(expectedStatus);
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(`${label} 的响应不是合法 JSON：${text.slice(0, 200)}`);
  }
}

export interface TestStudent {
  api: APIRequestContext;
  id: number;
  loginId: string;
  studentNo: string;
  password: string;
  nickname: string;
  name: string;
  /** Points right after registration (signup bonus). */
  initialPoints: number;
}

/**
 * A small pool of independent API sessions (one cookie jar each).
 * Actors created via `register()` are logged in as themselves; `admin()` logs
 * in with the seeded administrator account.
 */
export class ApiActors {
  private readonly contexts: APIRequestContext[] = [];
  private adminSession: APIRequestContext | null = null;

  async open(): Promise<APIRequestContext> {
    const ctx = await playwrightRequest.newContext({
      baseURL: BASE_URL,
      extraHTTPHeaders: { Accept: 'application/json' },
    });
    this.contexts.push(ctx);
    return ctx;
  }

  /** Register a brand-new student through the public API and keep its session. */
  async register(label: string): Promise<TestStudent> {
    const api = await this.open();
    const tail = uniqueTail(4);
    const studentNo = uniqueStudentNo();
    const nickname = `${label}${tail}`;
    const name = `测试${label}${tail}`;
    const payload = {
      studentNo,
      name,
      nickname,
      password: DEFAULT_PASSWORD,
      school: '信息学院',
      degree: '本科生',
      grade: '2024级',
      campus: '中关村校区',
    };
    const body = await readJson<{ user: MeUser }>(
      await api.post('/api/auth/register', { data: payload }),
      201,
      `注册 ${label} 账号`,
    );
    expect(body.user.role).toBe('student');
    return {
      api,
      id: body.user.id,
      loginId: studentNo,
      studentNo,
      password: DEFAULT_PASSWORD,
      nickname,
      name,
      initialPoints: body.user.points.available,
    };
  }

  /** Log in as the seeded administrator (idempotent, one session per pool). */
  async admin(): Promise<APIRequestContext> {
    if (this.adminSession) return this.adminSession;
    const api = await this.open();
    const body = await readJson<{ user: MeUser }>(
      await api.post('/api/auth/login', { data: ADMIN_LOGIN }),
      200,
      '管理员登录',
    );
    expect(body.user.role).toBe('admin');
    this.adminSession = api;
    return api;
  }

  async dispose(): Promise<void> {
    const contexts = this.contexts.splice(0);
    this.adminSession = null;
    await Promise.all(
      contexts.map(async (ctx) => {
        try {
          await ctx.dispose();
        } catch {
          /* best effort */
        }
      }),
    );
  }
}

/* -------------------------------------------------------------------------- */
/* API domain helpers                                                         */
/* -------------------------------------------------------------------------- */

export async function getCategoryId(api: APIRequestContext, slug = 'books'): Promise<number> {
  const body = await readJson<{ categories: Array<{ id: number; slug: string }> }>(
    await api.get('/api/meta'),
    200,
    '获取分类元数据',
  );
  const found = body.categories.find((cat) => cat.slug === slug);
  expect(found, `分类 ${slug} 应存在`).toBeTruthy();
  return found!.id;
}

export interface ListingOptions {
  title?: string;
  description?: string;
  categorySlug?: string;
  condition?: string;
  pricePoints?: number;
  originalPrice?: number | null;
  campus?: string;
  tradeMethod?: 'meetup' | 'express' | 'both';
  pickupLocation?: string;
  negotiable?: boolean;
  tags?: string[];
  images?: string[];
  action?: 'draft' | 'submit';
  /** When action=submit, approve it through the admin API (default true). */
  approve?: boolean;
}

/** Create a listing as `seller`; by default submit it and approve via admin so it is active. */
export async function createListing(
  seller: TestStudent,
  adminApi: APIRequestContext,
  options: ListingOptions = {},
): Promise<Listing> {
  const tail = uniqueTail(5);
  const categoryId = await getCategoryId(seller.api, options.categorySlug ?? 'books');
  const payload = {
    title: options.title ?? `【E2E】${tail} 信号与系统教材（含笔记）`,
    description:
      options.description ??
      '端到端测试商品：九成新教材，重点章节有手写笔记，附赠习题册；中关村校区图书馆南门面交，可小刀。',
    categoryId,
    condition: options.condition ?? '几乎全新',
    pricePoints: options.pricePoints ?? 300,
    originalPrice: options.originalPrice === undefined ? 480 : options.originalPrice,
    campus: options.campus ?? '中关村校区',
    tradeMethod: options.tradeMethod ?? 'meetup',
    pickupLocation: options.pickupLocation ?? '图书馆南门',
    negotiable: options.negotiable ?? true,
    tags: options.tags ?? ['毕业季', '高性价比', '可小刀', '教材'],
    images: options.images ?? [DEFAULT_LISTING_IMAGE],
    action: options.action ?? 'submit',
  };
  const created = await readJson<{ listing: Listing }>(
    await seller.api.post('/api/listings', { data: payload }),
    201,
    '发布商品',
  );
  if (created.listing.status !== 'pending' || options.approve === false) return created.listing;
  const reviewed = await readJson<{ listing: Listing }>(
    await adminApi.post(`/api/admin/listings/${created.listing.id}/review`, { data: { decision: 'approve' } }),
    200,
    '管理员审核通过商品',
  );
  expect(reviewed.listing.status).toBe('active');
  return reviewed.listing;
}

export async function createOrderViaApi(buyer: TestStudent, listingId: number): Promise<OrderDetail> {
  const body = await readJson<{ order: OrderDetail }>(
    await buyer.api.post('/api/orders', { data: { listingId } }),
    201,
    '创建订单',
  );
  return body.order;
}

export async function payOrderViaApi(buyer: TestStudent, orderId: number): Promise<OrderDetail> {
  const body = await readJson<{ order: OrderDetail }>(
    await buyer.api.post(`/api/orders/${orderId}/pay`),
    200,
    '支付订单',
  );
  return body.order;
}

export async function getOrder(api: APIRequestContext, orderId: number): Promise<OrderDetail> {
  const body = await readJson<{ order: OrderDetail }>(await api.get(`/api/orders/${orderId}`), 200, `读取订单 #${orderId}`);
  return body.order;
}

export async function getPoints(api: APIRequestContext): Promise<PointsResponse> {
  return readJson<PointsResponse>(await api.get('/api/points'), 200, '读取积分');
}

export async function getListing(api: APIRequestContext, listingId: number): Promise<Listing> {
  const body = await readJson<{ listing: Listing }>(await api.get(`/api/listings/${listingId}`), 200, `读取商品 #${listingId}`);
  return body.listing;
}

/** Create an order and pay for it via API, returning the paid order (pending_handover). */
export async function createPaidOrder(buyer: TestStudent, listingId: number): Promise<OrderDetail> {
  const created = await createOrderViaApi(buyer, listingId);
  const paid = await payOrderViaApi(buyer, created.id);
  expect(paid.status).toBe('pending_handover');
  expect(paid.handoverCode, '支付后应生成 6 位交接码').toMatch(/^\d{6}$/);
  return paid;
}

/** Seller enters the handover code via API so the order becomes pending_confirm. */
export async function handoverViaApi(seller: TestStudent, orderId: number, code: string): Promise<OrderDetail> {
  const body = await readJson<{ order: OrderDetail }>(
    await seller.api.post(`/api/orders/${orderId}/handover`, { data: { code } }),
    200,
    '卖家输入交接码',
  );
  return body.order;
}

/** Create a paid order, confirm handover, then submit a dispute (via buyer API). */
export async function createDisputedOrder(
  buyer: TestStudent,
  seller: TestStudent,
  listingId: number,
  payload: { reason: string; description?: string } = { reason: '商品与描述不符', description: '端到端测试：收到的教材缺页，申请平台核实退款。' },
): Promise<OrderDetail> {
  const order = await createPaidOrder(buyer, listingId);
  await handoverViaApi(seller, order.id, order.handoverCode!);
  const body = await readJson<{ order: OrderDetail }>(
    await buyer.api.post(`/api/orders/${order.id}/dispute`, { data: payload }),
    200,
    '买家申请售后',
  );
  expect(body.order.status).toBe('disputed');
  expect(body.order.dispute?.status).toBe('open');
  return body.order;
}

/* -------------------------------------------------------------------------- */
/* UI helpers                                                                 */
/* -------------------------------------------------------------------------- */

/** Log in through the real /login form and wait until we leave the login route. */
export async function loginViaUi(page: Page, loginId: string, password = DEFAULT_PASSWORD): Promise<void> {
  await page.goto('/login');
  await expect(page.locator('#loginId'), '登录页应渲染学号输入框').toBeVisible();
  await expect(page.getByRole('heading', { level: 1 })).toContainText('回到拾集');
  await page.locator('#loginId').fill(loginId);
  await page.locator('#password').fill(password);
  await page.getByRole('button', { name: '登录拾集', exact: true }).click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 20_000 });
}

/** Log in through the UI and verify the site header switches to the logged-in state. */
export async function loginStudentViaUi(page: Page, student: TestStudent): Promise<void> {
  await loginViaUi(page, student.loginId, student.password);
  await expect(page.getByRole('button', { name: /打开用户菜单|用户菜单/ }).or(page.locator('header button[aria-haspopup="menu"]'))).toBeVisible({
    timeout: 15_000,
  });
}

/** Open the avatar dropdown in SiteLayout and click 退出登录. */
export async function logoutViaUi(page: Page): Promise<void> {
  // The menu may already be open (e.g. a test just asserted its items).
  if (!(await page.getByRole('menu').isVisible().catch(() => false))) {
    await page.locator('header button[aria-haspopup="menu"]').click();
  }
  await page.getByRole('menuitem', { name: '退出登录' }).click();
  await page.waitForURL((url) => url.pathname === '/' || url.pathname === '/login', { timeout: 15_000 });
  // Known UX race: logging out from a /me/* page can let RequireAuth redirect to
  // /login?redirect=... before the post-logout navigate('/') lands. Accept both
  // destinations here (reported to the team as a minor bug).
  await page.waitForTimeout(500);
  if (new URL(page.url()).pathname === '/login') {
    await expect(page.getByRole('heading', { level: 1 })).toContainText('回到拾集');
  } else {
    await expect(page.getByRole('link', { name: '登录', exact: true })).toBeVisible({ timeout: 10_000 });
  }
}

/** Open the logged-in user's avatar menu and click one of its items. */
export async function openUserMenu(page: Page): Promise<void> {
  await page.locator('header button[aria-haspopup="menu"]').click();
  await expect(page.getByRole('menu')).toBeVisible();
}

/** Wait for the route to settle and (optionally) for a heading to be visible. */
export async function expectPageHeading(page: Page, text: string | RegExp, level: 1 | 2 | 3 = 1): Promise<void> {
  const heading = page.getByRole('heading', { level, name: text });
  await expect(heading, `页面应出现 ${level} 级标题「${text}」`).toBeVisible({ timeout: 15_000 });
}

/**
 * Assert the document does not scroll horizontally at the current viewport.
 * Also gathers likely offenders to make failures actionable (informational).
 */
export async function expectNoHorizontalOverflow(page: Page, label = '当前页面'): Promise<void> {
  await page.waitForTimeout(200);
  const info = await page.evaluate(() => {
    const inner = window.innerWidth;
    const doc = document.documentElement;
    const offenders: string[] = [];
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      const html = el as HTMLElement;
      const style = window.getComputedStyle(html);
      if (style.position === 'fixed' || style.display === 'none' || style.visibility === 'hidden') continue;
      const rect = html.getBoundingClientRect();
      if (rect.width > 0 && (rect.right > inner + 1 || rect.left < -1)) {
        let parent = html.parentElement;
        let clipped = false;
        while (parent && parent !== document.body) {
          const pStyle = window.getComputedStyle(parent);
          if (['hidden', 'auto', 'scroll', 'clip'].includes(pStyle.overflowX)) {
            clipped = true;
            break;
          }
          parent = parent.parentElement;
        }
        if (!clipped) {
          offenders.push(
            `${html.tagName.toLowerCase()}.${String(html.className).slice(0, 60)} [${Math.round(rect.left)},${Math.round(rect.right)}]`,
          );
        }
      }
      if (offenders.length >= 8) break;
    }
    return {
      inner,
      docScrollWidth: doc.scrollWidth,
      bodyScrollWidth: document.body.scrollWidth,
      docClientWidth: doc.clientWidth,
      offenders,
    };
  });
  expect(
    info.docScrollWidth,
    `${label} 在 ${info.inner}px 视口下出现横向溢出：document.scrollWidth=${info.docScrollWidth}（clientWidth=${info.docClientWidth}）；疑似越界元素：${info.offenders.join(' | ') || '无（可能被 html/body 隐藏）'}`,
  ).toBeLessThanOrEqual(info.inner + 1);
  expect(
    info.bodyScrollWidth,
    `${label} 在 ${info.inner}px 视口下 body.scrollWidth=${info.bodyScrollWidth} 超出视口`,
  ).toBeLessThanOrEqual(info.inner + 1);
}

/** Scroll through the page so lazy images start loading, then return to the top. */
export async function primeLazyImages(page: Page): Promise<void> {
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < height; y += 650) {
    await page.evaluate((top) => window.scrollTo(0, top), y);
    await page.waitForTimeout(70);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(250);
  await page
    .waitForFunction(() => Array.from(document.images).every((img) => img.complete), undefined, { timeout: 8_000 })
    .catch(() => undefined);
}

/**
 * Assert that images currently rendered in the page are real, loaded images
 * (or the local placeholder fallback). Returns the number of images checked.
 */
export async function assertImagesLoaded(page: Page, label = '页面'): Promise<number> {
  const result = await page.evaluate(() => {
    const wrappers = Array.from(document.querySelectorAll('img'));
    const report = wrappers
      .filter((img) => {
        const rect = img.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      })
      .map((img) => ({
        src: img.currentSrc || img.getAttribute('src') || '',
        alt: img.getAttribute('alt') ?? '',
        complete: img.complete,
        naturalWidth: img.naturalWidth,
        visible: img.getBoundingClientRect().top < window.innerHeight + 1200,
      }));
    return report;
  });
  const broken = result.filter((img) => img.src && (!img.complete || img.naturalWidth === 0));
  expect(
    broken.map((img) => `${img.src} (complete=${img.complete}, natural=${img.naturalWidth})`),
    `${label} 存在未加载成功的图片`,
  ).toEqual([]);
  const blankSrc = result.filter((img) => !img.src);
  expect(blankSrc.length, `${label} 存在 src 为空的 img`).toBe(0);
  const missingAlt = result.filter((img) => !img.alt);
  expect(missingAlt.length, `${label} 存在缺少 alt 的 img`).toBe(0);
  return result.length;
}

/* -------------------------------------------------------------------------- */
/* Console / page error guard                                                 */
/* -------------------------------------------------------------------------- */

export interface ConsoleGuard {
  errors: string[];
  /** Add an allowlist rule for an expected console error (e.g. wrong password 401). */
  allow(pattern: RegExp | string): void;
  /** Attach to an additional page (e.g. a second browser context). */
  attach(page: Page): void;
  /** Assert no unexpected console errors / uncaught page errors were recorded. */
  assertClean(): void;
}

function messageMatches(text: string, url: string, pattern: RegExp | string): boolean {
  const haystack = `${text} ${url}`;
  return typeof pattern === 'string' ? haystack.includes(pattern) : pattern.test(haystack);
}

/**
 * Collect console errors and uncaught page errors across a page's lifetime.
 * Expected noise from the auth probe (`GET /api/auth/me` → 401 for guests) and
 * favicon requests is ignored; everything else fails the test.
 */
export function createConsoleGuard(): ConsoleGuard {
  const errors: string[] = [];
  const allowlist: Array<RegExp | string> = [];
  const attached = new WeakSet<Page>();

  function isAllowed(text: string, url: string): boolean {
    if (/favicon\.ico$/i.test(url)) return true;
    // Guests trigger a designed 401 from the session probe. React handles it and
    // renders the anonymous header; Chromium still logs the failed response.
    if (/\/api\/auth\/me(\?.*)?$/.test(url) && /401/.test(text)) return true;
    return allowlist.some((pattern) => messageMatches(text, url, pattern));
  }

  function attach(page: Page): void {
    if (attached.has(page)) return;
    attached.add(page);
    page.on('console', (msg: ConsoleMessage) => {
      if (msg.type() !== 'error') return;
      const text = msg.text();
      const url = msg.location().url ?? '';
      if (isAllowed(text, url)) return;
      errors.push(`[console.error] ${text} @ ${url || 'unknown'}`);
    });
    page.on('pageerror', (err: Error) => {
      errors.push(`[pageerror] ${err.message}`);
    });
  }

  return {
    errors,
    allow(pattern) {
      allowlist.push(pattern);
    },
    attach,
    assertClean() {
      expect(
        errors,
        `页面出现未预期的 console error / 未捕获异常（共 ${errors.length} 条）：\n${errors.join('\n')}`,
      ).toEqual([]);
    },
  };
}

/** Convenience: make a random-ish but valid 6-digit code that will not match a real order. */
export function wrongHandoverCode(code: string): string {
  const digit = Number(code[0]);
  const flipped = String((digit + 1) % 10);
  return `${flipped}${code.slice(1)}`;
}

export type { Listing, OrderDetail, PointsResponse, Review };
