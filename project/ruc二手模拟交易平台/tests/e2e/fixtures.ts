/**
 * Playwright test fixture with an automatic console/page-error guard.
 *
 * Every test gets a `consoleGuard` (auto fixture) attached to the default
 * `page`. Tests that intentionally trigger an expected 4xx console message can
 * request `consoleGuard` and call `consoleGuard.allow(...)` before the action.
 * Additional pages (extra browser contexts) can be guarded via
 * `consoleGuard.attach(page)`.
 */
import { test as base, expect } from '@playwright/test';
import { createConsoleGuard, type ConsoleGuard } from './helpers';

export { expect };

export const test = base.extend<{ consoleGuard: ConsoleGuard }>({
  consoleGuard: [
    async ({ page }, use) => {
      const guard = createConsoleGuard();
      guard.attach(page);
      await use(guard);
      guard.assertClean();
    },
    { auto: true },
  ],
});
