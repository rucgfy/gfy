/**
 * 拾集 RUC · QA 截图脚本
 *
 * 启动一个独立的 e2e 服务（.e2e/e2e.db，重新 seed），用真实预置演示账号
 * （知夏 / 陈屿 / admin）通过正常页面访问生成 docs/screenshots 下的验收截图。
 *
 * 运行：npx tsx scripts/qa-screenshots.ts
 * 前置：3100 端口空闲（脚本会等它空闲后自行启动 `npm run start:e2e` 并在结束时关闭）。
 */
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { chromium, request, type APIRequestContext, type Browser, type BrowserContext, type Page } from '@playwright/test';

const ROOT = process.cwd();
const BASE = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:3100';
const OUT_DIR = path.join(ROOT, 'docs', 'screenshots');
const DESKTOP = { width: 1440, height: 960 };
const MOBILE = { width: 390, height: 844 };

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...args: unknown[]) => console.log('[screenshots]', ...args);

async function healthOk(): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/api/health`, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

async function waitHealthy(up: boolean, timeoutMs: number): Promise<void> {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const ok = await healthOk();
    if (ok === up) return;
    await sleep(400);
  }
  throw new Error(up ? 'e2e server did not become healthy' : 'port 3100 did not become free');
}

async function startServer(): Promise<ChildProcess | null> {
  if (process.env.QA_SCREENSHOT_REUSE === '1' && (await healthOk())) {
    log('reusing existing server at', BASE);
    return null;
  }
  if (await healthOk()) {
    log('port 3100 busy — waiting up to 120s for the current e2e run to finish…');
    await waitHealthy(false, 120_000);
  }
  log('starting e2e server (resets .e2e DB and seeds demo data)…');
  const child = spawn('npm.cmd', ['run', 'start:e2e'], {
    cwd: ROOT,
    stdio: 'ignore',
    shell: true,
    windowsHide: true,
  });
  await waitHealthy(true, 90_000);
  log('e2e server ready');
  return child;
}

function stopServer(child: ChildProcess | null): void {
  if (!child || !child.pid) return;
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true });
    } else {
      child.kill('SIGTERM');
    }
  } catch {
    /* best effort */
  }
}

interface ShotOptions {
  fullPage?: boolean;
  /** Resolve when the page's primary content is ready (defaults to first h1 visible). */
  ready?: () => Promise<void>;
  /** Extra settle time in ms (default 600). */
  settle?: number;
  /** Scroll to a locator before taking the screenshot (useful on mobile detail/order pages). */
  scrollTo?: () => Promise<void>;
}

async function capture(page: Page, name: string, opts: ShotOptions = {}): Promise<void> {
  const { fullPage = false, ready, settle = 600, scrollTo } = opts;
  if (ready) {
    await ready();
  } else {
    await page.locator('h1').first().waitFor({ state: 'visible', timeout: 15_000 }).catch(() => undefined);
  }
  await page.waitForLoadState('networkidle', { timeout: 3500 }).catch(() => undefined);
  await page.evaluate(() => (document as any).fonts?.ready).catch(() => undefined);
  await page
    .waitForFunction(
      () => Array.from(document.images).filter((img) => img.getBoundingClientRect().width > 0).every((img) => img.complete),
      undefined,
      { timeout: 6000 },
    )
    .catch(() => undefined);
  await page.waitForTimeout(settle);
  if (scrollTo) {
    await scrollTo().catch(() => undefined);
    await page.waitForTimeout(450);
  }
  const file = path.join(OUT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage, animations: 'disabled' });
  const size = fs.statSync(file).size;
  log(`wrote ${name}.png (${(size / 1024).toFixed(0)} KB)`);
  if (size < 12_000) throw new Error(`${name}.png looks blank/suspiciously small (${size} bytes)`);
}

async function json<T = any>(res: Awaited<ReturnType<APIRequestContext['get']>>, label: string): Promise<T> {
  if (!res.ok()) throw new Error(`${label} failed: HTTP ${res.status()} ${await res.text()}`);
  return (await res.json()) as T;
}

async function loginViaApi(ctx: BrowserContext, loginId: string, password: string): Promise<void> {
  const res = await ctx.request.post('/api/auth/login', { data: { loginId, password } });
  if (!res.ok()) throw new Error(`login ${loginId} failed: ${res.status()} ${await res.text()}`);
}

async function main(): Promise<void> {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const server = await startServer();
  let browser: Browser | null = null;
  try {
    // API discovery session (知夏 + admin) to pick real demo data for screenshots.
    const api = await request.newContext({ baseURL: BASE });
    const adminApi = await request.newContext({ baseURL: BASE });
    const zhixiaLogin = await api.post('/api/auth/login', { data: { loginId: '2023200123', password: 'ruc123456' } });
    if (!zhixiaLogin.ok()) throw new Error('demo buyer login failed');
    const adminLogin = await adminApi.post('/api/auth/login', { data: { loginId: 'admin', password: 'admin123456' } });
    if (!adminLogin.ok()) throw new Error('admin login failed');

    // Pick a rich, attractive active listing (prefer multi-image + popular).
    const list = await json<{ items: Array<{ id: number; title: string; images: string[]; favoriteCount: number }> }>(
      await api.get('/api/listings?sort=popular&pageSize=48'),
      'listings',
    );
    const detailListing =
      [...list.items].sort((a, b) => (b.images?.length ?? 0) - (a.images?.length ?? 0) || b.favoriteCount - a.favoriteCount)[0] ??
      list.items[0];
    if (!detailListing) throw new Error('no listings found');

    // Buyer 知夏's pending-handover order (has the 6-digit handover code) — fallback to any open state.
    const orders = await json<{ items: Array<{ id: number; status: string; listing: { title: string } }> }>(
      await api.get('/api/orders?role=buyer'),
      'orders',
    );
    const order =
      orders.items.find((o) => o.status === 'pending_handover') ??
      orders.items.find((o) => o.status === 'pending_confirm') ??
      orders.items.find((o) => o.status === 'pending_payment') ??
      orders.items[0];
    if (!order) throw new Error('no demo order found');

    // 知夏's conversation with 陈屿 (rich seeded chat), fallback to the first conversation.
    const convs = await json<{ items: Array<{ id: number; otherUser: { nickname: string }; lastMessage: { content: string } | null }> }>(
      await api.get('/api/conversations'),
      'conversations',
    );
    const conv =
      convs.items.find((c) => c.otherUser.nickname === '陈屿') ?? convs.items.find((c) => c.lastMessage) ?? convs.items[0];
    if (!conv) throw new Error('no demo conversation found');
    log(`picked listing #${detailListing.id} "${detailListing.title}", order #${order.id} (${order.status}), conversation #${conv.id}`);

    browser = await chromium.launch({ channel: 'msedge', headless: true });

    /* ----------------------------- Desktop: anonymous ----------------------------- */
    const anon = await browser.newContext({ baseURL: BASE, viewport: DESKTOP, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
    const anonPage = await anon.newPage();

    await anonPage.goto('/login');
    await capture(anonPage, 'desktop-login', {
      ready: () => anonPage.getByRole('heading', { level: 1 }).filter({ hasText: '回到拾集' }).waitFor({ timeout: 15_000 }),
      settle: 700,
    });

    await anonPage.goto('/');
    await capture(anonPage, 'desktop-home', {
      ready: () => anonPage.getByRole('heading', { level: 1 }).filter({ hasText: '让好物' }).waitFor({ timeout: 15_000 }),
      settle: 900,
    });
    await capture(anonPage, 'desktop-home-full', { fullPage: true, settle: 900 });

    await anonPage.goto('/browse');
    await capture(anonPage, 'desktop-browse', {
      ready: async () => {
        await anonPage.getByRole('heading', { level: 1, name: '逛闲置。' }).waitFor({ timeout: 15_000 });
        await anonPage.locator('#browse-results article').first().waitFor({ timeout: 15_000 });
      },
      settle: 800,
    });

    await anonPage.goto('/browse?tag=' + encodeURIComponent('毕业季'));
    await capture(anonPage, 'desktop-graduation', {
      ready: async () => {
        await anonPage.getByRole('heading', { level: 1 }).filter({ hasText: '毕业季' }).waitFor({ timeout: 15_000 });
        await anonPage.locator('#browse-results article').first().waitFor({ timeout: 15_000 });
      },
      settle: 800,
    });

    await anonPage.goto(`/item/${detailListing.id}`);
    await capture(anonPage, 'desktop-listing-detail', {
      ready: async () => {
        await anonPage.getByRole('heading', { level: 1, name: detailListing.title }).waitFor({ timeout: 15_000 });
        await anonPage.getByRole('button', { name: '立即兑换' }).first().waitFor({ timeout: 15_000 });
      },
      settle: 1000,
    });
    await anon.close();

    /* ----------------------------- Desktop: 知夏 ----------------------------- */
    const zCtx = await browser.newContext({ baseURL: BASE, viewport: DESKTOP, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
    await loginViaApi(zCtx, '2023200123', 'ruc123456');
    const zPage = await zCtx.newPage();

    await zPage.goto(`/me/orders/${order.id}`);
    await capture(zPage, 'desktop-order-detail', {
      ready: async () => {
        await zPage.getByRole('heading', { level: 1 }).filter({ hasText: /交接|确认收货|支付|完成|纠纷/ }).waitFor({ timeout: 15_000 });
        await zPage.getByRole('group', { name: /^交接码 / }).or(zPage.getByRole('heading', { level: 2, name: /交接码|交接信息/ })).first().waitFor({ timeout: 10_000 }).catch(() => undefined);
      },
      settle: 1000,
    });
    await capture(zPage, 'desktop-order-detail-full', { fullPage: true, settle: 900 });
    await capture(zPage, 'desktop-order-detail-code', {
      settle: 500,
      scrollTo: () => zPage.getByRole('group', { name: /^交接码 / }).first().scrollIntoViewIfNeeded(),
    });

    await zPage.goto('/me/points');
    await capture(zPage, 'desktop-points', {
      ready: async () => {
        await zPage.getByRole('heading', { level: 1, name: '每一分，都有来处' }).waitFor({ timeout: 15_000 });
        await zPage.getByRole('region', { name: '可用积分' }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });

    await zPage.goto(`/messages/${conv.id}`);
    await capture(zPage, 'desktop-messages', {
      ready: async () => {
        await zPage.getByRole('textbox', { name: '输入消息' }).waitFor({ timeout: 15_000 });
        await zPage.getByRole('link', { name: new RegExp(conv.otherUser.nickname) }).first().waitFor({ timeout: 10_000 }).catch(() => undefined);
      },
      settle: 1000,
    });
    await zCtx.close();

    /* ----------------------------- Desktop: admin ----------------------------- */
    const aCtx = await browser.newContext({ baseURL: BASE, viewport: DESKTOP, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
    await loginViaApi(aCtx, 'admin', 'admin123456');
    const aPage = await aCtx.newPage();

    await aPage.goto('/admin');
    await capture(aPage, 'desktop-admin-dashboard', {
      ready: async () => {
        await aPage.getByRole('heading', { level: 1 }).filter({ hasText: '拾集小管家' }).waitFor({ timeout: 15_000 });
        await aPage.getByRole('heading', { name: '近 7 日流转趋势' }).waitFor({ timeout: 15_000 });
      },
      settle: 1000,
    });
    await capture(aPage, 'desktop-admin-dashboard-full', { fullPage: true, settle: 900 });

    await aPage.goto('/admin/listings?status=pending');
    await capture(aPage, 'desktop-admin-listings', {
      ready: async () => {
        await aPage.getByRole('heading', { level: 1, name: '商品审核' }).waitFor({ timeout: 15_000 });
        await aPage.getByRole('button', { name: /^通过商品「.+」的审核$/ }).first().waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });

    await aPage.goto('/admin/disputes');
    await capture(aPage, 'desktop-admin-disputes', {
      ready: async () => {
        await aPage.getByRole('heading', { level: 1, name: '纠纷处理' }).waitFor({ timeout: 15_000 });
        await aPage.getByRole('button', { name: /^查看(并处理)?纠纷 #/ }).first().waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });

    await aPage.goto('/admin/users');
    await capture(aPage, 'desktop-admin-users', {
      ready: async () => {
        await aPage.getByRole('heading', { level: 1, name: '用户管理' }).waitFor({ timeout: 15_000 });
        await aPage.getByRole('textbox', { name: '搜索用户昵称、姓名、学号、登录账号或学院' }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });
    await aCtx.close();

    /* ----------------------------- Mobile 390×844 ----------------------------- */
    const mAnon = await browser.newContext({ baseURL: BASE, viewport: MOBILE, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', isMobile: true, hasTouch: true });
    const mAnonPage = await mAnon.newPage();

    await mAnonPage.goto('/login');
    await capture(mAnonPage, 'mobile-login', {
      settle: 700,
      ready: () => mAnonPage.getByRole('heading', { level: 1 }).filter({ hasText: '回到拾集' }).waitFor({ timeout: 15_000 }),
    });

    await mAnonPage.goto('/');
    await capture(mAnonPage, 'mobile-home', {
      ready: () => mAnonPage.getByRole('heading', { level: 1 }).filter({ hasText: '让好物' }).waitFor({ timeout: 15_000 }),
      settle: 900,
    });
    await capture(mAnonPage, 'mobile-home-full', { fullPage: true, settle: 800 });

    await mAnonPage.goto('/browse');
    await capture(mAnonPage, 'mobile-browse', {
      ready: async () => {
        await mAnonPage.getByRole('heading', { level: 1, name: '逛闲置。' }).waitFor({ timeout: 15_000 });
        await mAnonPage.locator('#browse-results article').first().waitFor({ timeout: 15_000 });
      },
      settle: 800,
    });

    await mAnonPage.goto(`/item/${detailListing.id}`);
    await capture(mAnonPage, 'mobile-listing-detail', {
      ready: async () => {
        await mAnonPage.getByRole('heading', { level: 1, name: detailListing.title }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });
    await mAnon.close();

    const mZ = await browser.newContext({ baseURL: BASE, viewport: MOBILE, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', isMobile: true, hasTouch: true });
    await loginViaApi(mZ, '2023200123', 'ruc123456');
    const mZPage = await mZ.newPage();

    await mZPage.goto(`/me/orders/${order.id}`);
    await capture(mZPage, 'mobile-order-detail', {
      ready: async () => {
        await mZPage.getByRole('heading', { level: 1 }).filter({ hasText: /交接|确认收货|支付|完成|纠纷/ }).waitFor({ timeout: 15_000 });
        await mZPage.getByRole('group', { name: /^交接码 / }).first().waitFor({ timeout: 10_000 }).catch(() => undefined);
      },
      settle: 900,
    });
    await capture(mZPage, 'mobile-order-detail-full', { fullPage: true, settle: 800 });
    await capture(mZPage, 'mobile-order-detail-code', {
      settle: 500,
      scrollTo: () => mZPage.getByRole('group', { name: /^交接码 / }).first().scrollIntoViewIfNeeded(),
    });

    await mZPage.goto('/me/points');
    await capture(mZPage, 'mobile-points', {
      ready: async () => {
        await mZPage.getByRole('heading', { level: 1, name: '每一分，都有来处' }).waitFor({ timeout: 15_000 });
        await mZPage.getByRole('region', { name: '可用积分' }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });

    await mZPage.goto('/me');
    await capture(mZPage, 'mobile-me', {
      ready: () => mZPage.getByRole('heading', { level: 1, name: '个人中心' }).waitFor({ timeout: 15_000 }),
      settle: 800,
    });

    await mZPage.goto(`/messages/${conv.id}`);
    await capture(mZPage, 'mobile-messages', {
      ready: () => mZPage.getByRole('textbox', { name: '输入消息' }).waitFor({ timeout: 15_000 }),
      settle: 900,
    });
    await mZ.close();

    const mA = await browser.newContext({ baseURL: BASE, viewport: MOBILE, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', isMobile: true, hasTouch: true });
    await loginViaApi(mA, 'admin', 'admin123456');
    const mAPage = await mA.newPage();

    await mAPage.goto('/admin');
    await capture(mAPage, 'mobile-admin-dashboard', {
      ready: async () => {
        await mAPage.getByRole('heading', { level: 1 }).filter({ hasText: '拾集小管家' }).waitFor({ timeout: 15_000 });
        await mAPage.getByRole('heading', { name: '近 7 日流转趋势' }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });

    await mAPage.goto('/admin/listings');
    await capture(mAPage, 'mobile-admin-listings', {
      ready: async () => {
        await mAPage.getByRole('heading', { level: 1, name: '商品审核' }).waitFor({ timeout: 15_000 });
        await mAPage.getByRole('textbox', { name: '搜索商品标题或卖家昵称' }).waitFor({ timeout: 15_000 });
      },
      settle: 900,
    });
    await mA.close();

    await api.dispose();
    await adminApi.dispose();

    const files = fs.readdirSync(OUT_DIR).filter((f) => f.endsWith('.png')).sort();
    log(`done — ${files.length} screenshots in ${OUT_DIR}`);
    for (const f of files) log(`  - ${f} (${(fs.statSync(path.join(OUT_DIR, f)).size / 1024).toFixed(0)} KB)`);
  } finally {
    if (browser) await browser.close().catch(() => undefined);
    stopServer(server);
  }
}

main().catch((err) => {
  console.error('[screenshots] FAILED', err);
  process.exitCode = 1;
});
