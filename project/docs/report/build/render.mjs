/**
 * 拾集 RUC · 报告与图表构建脚本
 *
 * 用法（在 D:\agent1 下）：
 *   node docs/report/build/render.mjs diagrams    # diagrams.html → assets/diagrams/*.png
 *   node docs/report/build/render.mjs report      # report.html → docs/课程设计报告.pdf
 *   node docs/report/build/render.mjs preview     # report.html → build/preview/page-N.png（逐页自检）
 *   node docs/report/build/render.mjs all
 */
import { chromium } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const reportDir = path.resolve(here, '..');
const docsDir = path.resolve(reportDir, '..');
const assetsDir = path.join(reportDir, 'assets');
const diagramsDir = path.join(assetsDir, 'diagrams');
const previewDir = path.join(here, 'preview');
const mode = process.argv[2] || 'all';

fs.mkdirSync(diagramsDir, { recursive: true });
fs.mkdirSync(previewDir, { recursive: true });

const browser = await chromium.launch({ channel: 'msedge', headless: true });

async function renderDiagrams() {
  const context = await browser.newContext({
    viewport: { width: 1400, height: 1200 },
    deviceScaleFactor: 2,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  });
  const page = await context.newPage();
  const url = pathToFileURL(path.join(here, 'diagrams.html')).href;
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  const shots = await page.locator('[data-shot]').evaluateAll((els) =>
    els.map((el) => ({ name: el.getAttribute('data-shot'), w: el.scrollWidth, h: el.scrollHeight })),
  );
  for (const s of shots) {
    const loc = page.locator(`[data-shot="${s.name}"]`);
    const out = path.join(diagramsDir, `${s.name}.png`);
    await loc.screenshot({ path: out });
    console.log(`diagram ${s.name}: ${s.w}x${s.h} css → ${out}`);
  }
  await context.close();
}

async function renderReport(pdfPath) {
  const context = await browser.newContext({
    viewport: { width: 1100, height: 1600 },
    deviceScaleFactor: 1,
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  });
  const page = await context.newPage();
  const url = pathToFileURL(path.join(reportDir, 'report.html')).href;
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(500);

  // 版式自检：每张 A4 sheet 是否溢出（按固定高度测算）
  const sheets = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll('.sheet').forEach((el, i) => {
      const body = el.querySelector('.s-body');
      if (!body) { out.push({ page: i + 1, cover: true }); return; }
      const br = body.getBoundingClientRect();
      let maxBottom = 0;
      body.querySelectorAll(':scope > *').forEach((c) => {
        const r = c.getBoundingClientRect();
        maxBottom = Math.max(maxBottom, r.bottom - br.top);
      });
      out.push({ page: i + 1, bodyH: body.clientHeight, bodyScroll: body.scrollHeight, maxBottom: Math.round(maxBottom), overflow: Math.round(body.scrollHeight - body.clientHeight) });
    });
    return out;
  });
  let overflow = 0;
  for (const s of sheets) {
    if (s.cover) continue;
    const flag = s.overflow > 2 || s.maxBottom > s.bodyH + 2;
    if (flag) {
      overflow += 1;
      console.log(`[OVERFLOW] page ${s.page}: bodyH=${s.bodyH} scrollH=${s.bodyScroll} contentBottom=${s.maxBottom} over=${s.overflow}`);
    }
  }
  console.log(`sheets=${sheets.length} overflowSuspects=${overflow}`);

  // 逐页截图（用于人工检查）
  const pageEls = page.locator('.sheet');
  const count = await pageEls.count();
  for (let i = 0; i < count; i += 1) {
    const name = `page-${String(i + 1).padStart(2, '0')}.png`;
    try {
      await pageEls.nth(i).screenshot({ path: path.join(previewDir, name) });
    } catch (e) {
      console.log('preview screenshot failed on page', i + 1, e.message);
    }
  }
  console.log(`preview frames: ${count} → ${previewDir}`);

  await page.pdf({
    path: pdfPath,
    preferCSSPageSize: true,
    printBackground: true,
    displayHeaderFooter: false,
    margin: { top: '0', right: '0', bottom: '0', left: '0' },
  });
  console.log(`pdf → ${pdfPath}`);
  await context.close();
}

try {
  if (mode === 'diagrams') {
    await renderDiagrams();
  } else if (mode === 'report') {
    await renderReport(path.join(docsDir, '课程设计报告.pdf'));
  } else if (mode === 'preview') {
    await renderReport(path.join(previewDir, '_preview.pdf'));
  } else if (mode === 'all') {
    await renderDiagrams();
    await renderReport(path.join(docsDir, '课程设计报告.pdf'));
  } else {
    console.error('unknown mode', mode);
  }
} finally {
  await browser.close();
}
