/**
 * 01 · 登录、演示账号、退出与首页
 *
 * Covers:
 * - /login structure (labels, demo accounts, inline validation + wrong password)
 * - demo-account one-click login → home → avatar menu → logout
 * - a freshly registered student logging in with student number + password
 * - home page sections, hero search, category entries, images and a11y basics
 */
import {
  ApiActors,
  DEFAULT_PASSWORD,
  assertImagesLoaded,
  expectNoHorizontalOverflow,
  expectPageHeading,
  loginStudentViaUi,
  loginViaUi,
  logoutViaUi,
  openUserMenu,
  primeLazyImages,
  type TestStudent,
} from './helpers';
import { expect, test } from './fixtures';

let actors: ApiActors;
let student: TestStudent;

test.beforeAll(async () => {
  actors = new ApiActors();
  student = await actors.register('登录');
});

test.afterAll(async () => {
  await actors.dispose();
});

test.describe('登录页', () => {
  test('展示表单、演示账号入口；错误密码给出明确提示且停留在登录页', async ({ page, consoleGuard }) => {
    // The expected 401 from POST /api/auth/login is logged by Chromium as a failed resource.
    consoleGuard.allow(/Failed to load resource.*401/);

    await page.goto('/login');
    await expectPageHeading(page, /回到拾集/);
    await expect(page.locator('#loginId')).toBeVisible();
    await expect(page.locator('#password')).toBeVisible();
    await expect(page.getByLabel('学号 / 管理员账号')).toHaveValue('');
    // Field labels are associated with the inputs.
    await expect(page.locator('label[for="loginId"]')).toContainText('学号 / 管理员账号');
    await expect(page.locator('label[for="password"]')).toContainText('登录密码');
    await expect(page.getByRole('button', { name: '登录拾集', exact: true })).toBeVisible();

    // Demo accounts: three cards, each with a one-click login button.
    await expect(page.getByText('演示账号 · 一键体验')).toBeVisible();
    for (const label of ['买家体验', '卖家体验', '管理后台']) {
      await expect(page.getByText(label, { exact: true })).toBeVisible();
    }
    await expect(page.getByRole('button', { name: '一键体验买家体验账号' })).toBeVisible();
    await expect(page.getByRole('button', { name: '一键体验卖家体验账号' })).toBeVisible();
    await expect(page.getByRole('button', { name: '一键体验管理后台账号' })).toBeVisible();
    await expect(page.getByText('课程演示环境 · 模拟学号密码，不接学校统一认证')).toBeVisible();

    // Password visibility toggle works.
    const password = page.locator('#password');
    await expect(password).toHaveAttribute('type', 'password');
    await page.getByRole('button', { name: '显示密码' }).click();
    await expect(password).toHaveAttribute('type', 'text');
    await page.getByRole('button', { name: '隐藏密码' }).click();
    await expect(password).toHaveAttribute('type', 'password');

    // Empty submit triggers inline validation instead of a network round-trip.
    await page.getByRole('button', { name: '登录拾集', exact: true }).click();
    await expect(page.locator('#loginId-error')).toHaveText('请输入学号或管理员账号');
    await expect(page.locator('#password-error')).toHaveText('请输入密码');

    // Wrong password → server 401 → error alert + toast, stays on /login.
    await page.locator('#loginId').fill('2023200123');
    await page.locator('#password').fill('definitely-wrong-123');
    await page.getByRole('button', { name: '登录拾集', exact: true }).click();
    const alert = page.getByRole('alert').filter({ hasText: '登录没有成功' });
    await expect(alert).toBeVisible({ timeout: 10_000 });
    await expect(alert).toContainText('学号或密码不正确');
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.locator('#loginId')).toHaveValue('2023200123');

    await expectNoHorizontalOverflow(page, '登录页（桌面）');
  });

  test('演示账号一键体验：自动登录买家账号 → 首页 → 头像菜单 → 退出登录', async ({ page }) => {
    await page.goto('/login');
    await page.getByRole('button', { name: '一键体验买家体验账号' }).click();

    await page.waitForURL((url) => url.pathname === '/', { timeout: 20_000 });
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);
    // Logged-in header: user menu + publish entry exist; guest login link is gone.
    const menuButton = page.locator('header button[aria-haspopup="menu"]');
    await expect(menuButton).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole('link', { name: '登录', exact: true })).toHaveCount(0);
    await expect(page.locator('header').getByRole('link', { name: '发布闲置' })).toBeVisible();

    // Session is real: /api/auth/me returns the seeded demo buyer.
    const me = await page.request.get('/api/auth/me');
    expect(me.status()).toBe(200);
    const meBody = (await me.json()) as { user: { nickname: string; loginId: string; role: string } };
    expect(meBody.user.loginId).toBe('2023200123');
    expect(meBody.user.role).toBe('student');

    await openUserMenu(page);
    await expect(page.getByRole('menu')).toContainText('知夏');
    await expect(page.getByRole('menuitem', { name: '我的订单' })).toBeVisible();
    await expect(page.getByRole('menuitem', { name: '积分明细' })).toBeVisible();
    await expect(page.getByRole('menuitem', { name: '退出登录' })).toBeVisible();

    await logoutViaUi(page);
    await expect(page.getByRole('link', { name: '登录', exact: true })).toBeVisible();
    await expect(page.locator('header button[aria-haspopup="menu"]')).toHaveCount(0);
    // Server session is gone as well.
    const afterLogout = await page.request.get('/api/auth/me');
    expect(afterLogout.status()).toBe(401);
  });

  test('新注册学生用学号 + 密码登录成功，已登录访问 /login 自动回首页', async ({ page }) => {
    await loginStudentViaUi(page, student);
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);

    const me = await page.request.get('/api/auth/me');
    expect(me.status()).toBe(200);
    const meBody = (await me.json()) as { user: { nickname: string; loginId: string; role: string } };
    expect(meBody.user.loginId).toBe(student.loginId);
    expect(meBody.user.nickname).toBe(student.nickname);
    expect(meBody.user.role).toBe('student');

    await openUserMenu(page);
    await expect(page.getByRole('menu')).toContainText(student.nickname);
    await expect(page.getByRole('menuitem', { name: '我的中心' })).toBeVisible();
    await page.keyboard.press('Escape');

    // Already signed in → visiting /login bounces back to the home page.
    await page.goto('/login');
    await page.waitForURL((url) => url.pathname === '/', { timeout: 15_000 });
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);

    // Protected page works while signed in.
    await page.goto('/me');
    await expect(page).toHaveURL(/\/me$/);
    await expect(page.locator('header button[aria-haspopup="menu"]')).toBeVisible();

    // Clean up our own session.
    await page.goto('/');
    await logoutViaUi(page);
  });
});

test.describe('首页', () => {
  test('主视觉、公告、分类、精选、毕业季、求购墙、最新上架与图片均可加载', async ({ page, consoleGuard }) => {
    await page.goto('/');
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);

    // Hero + search entry.
    await expect(page.getByRole('region', { name: '拾集 RUC · 校园闲置流转' })).toBeVisible();
    const heroSearch = page.getByRole('textbox', { name: '搜索闲置好物' });
    await expect(heroSearch).toBeVisible();
    await expect(page.getByRole('button', { name: /找好物/ })).toBeVisible();

    // Announcement bar (seeded active announcements).
    const announce = page.getByRole('region', { name: '平台公告' });
    await expect(announce).toBeVisible();
    await expect(announce).not.toBeEmpty();

    // Main sections delivered by GET /api/home.
    await expectPageHeading(page, '按兴趣，逛一逛', 2);
    await expectPageHeading(page, '被反复收藏的几件好物', 2);
    await expectPageHeading(page, '轻装告别，把回忆留给下一届。', 2);
    await expectPageHeading(page, '正在找的，也许你刚好有', 2);
    await expectPageHeading(page, '刚刚上架的新鲜好物', 2);
    await expect(page.getByRole('heading', { level: 2, name: '把信任，设计进每一步里。' })).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: /你闲置的，\s*正是别人在找的。/ })).toBeVisible();

    // 8 categories, each linking into /browse?category=...
    const categoryLinks = page.locator('a[href^="/browse?category="]');
    expect(await categoryLinks.count()).toBeGreaterThanOrEqual(8);
    await expect(page.getByRole('link', { name: /教材书籍/ }).first()).toBeVisible();

    // Listing cards are rendered across featured / graduation / latest sections.
    const cards = page.locator('article');
    expect(await cards.count()).toBeGreaterThanOrEqual(8);

    // Wanted wall has at least one post.
    await expect(page.locator('a[href="/wanted"]').first()).toBeVisible();

    // All images (incl. lazy-loaded ones) must load; every img must have alt text.
    await primeLazyImages(page);
    const checked = await assertImagesLoaded(page, '首页');
    expect(checked).toBeGreaterThanOrEqual(4);

    // Visible links/buttons must expose an accessible name.
    const unnamed = await page.evaluate(() => {
      const nodes = Array.from(document.querySelectorAll('a, button'));
      return nodes
        .filter((el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        })
        .filter((el) => !(el.getAttribute('aria-label') || el.textContent || '').trim())
        .map((el) => el.outerHTML.slice(0, 140));
    });
    expect(unnamed, '首页存在可见但无可访问名称的链接/按钮').toEqual([]);

    // Hero search navigates to /browse with q + loads results.
    await page.getByRole('textbox', { name: '搜索闲置好物' }).fill('教材');
    await page.getByRole('button', { name: /找好物/ }).click();
    await page.waitForURL((url) => url.pathname === '/browse' && url.searchParams.get('q') === '教材');
    await expectPageHeading(page, '逛闲置。');
    await expect(page.getByRole('textbox', { name: '搜索好物' })).toHaveValue('教材');
    await expect(page.getByText(/已按 1 个条件筛选/)).toBeVisible();
    // Console guard asserts zero unexpected errors in teardown.
    void consoleGuard;
  });

  test('首页分类入口 → 带 category 参数进入逛闲置', async ({ page }) => {
    await page.goto('/');
    await expectPageHeading(page, /让好物，在校园里\s*再走一程/);
    await page.getByRole('link', { name: /教材书籍/ }).first().click();
    await page.waitForURL((url) => url.pathname === '/browse' && url.searchParams.get('category') === 'books');
    await expectPageHeading(page, '逛闲置。');
    // Category chip carries its count in the accessible name, e.g. "教材书籍 5".
    await expect(page.getByRole('button', { name: /^教材书籍\s*\d*$/ })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByText(/已按 1 个条件筛选/)).toBeVisible();
  });
});

// Keep a reference so the shared default password is not tree-shaken if we add more tests here.
void DEFAULT_PASSWORD;
void loginViaUi;
