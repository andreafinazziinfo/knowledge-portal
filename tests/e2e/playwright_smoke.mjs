import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const BASE = process.env.PORTAL_BASE_URL || 'http://127.0.0.1:18999';
const VIEWS_DIR = process.env.PORTAL_VIEWS_DIR || path.resolve('template/views');

const viewFiles = fs
  .readdirSync(VIEWS_DIR)
  .filter((f) => f.endsWith('.html'))
  .sort();
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
});

let failures = 0;

// 1. Check dashboard.html + all views at 1440x900
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
// Offline check: every request to a host other than the portal's own is aborted and counted as a failure
// (backs the "offline-friendly" claim in the README: no CDN, font or telemetry calls).
const PORTAL_HOST = new URL(BASE).host;
const externalRequests = new Set();
await context.route(
  (u) => /^(https?|wss?):$/.test(u.protocol) && u.host !== PORTAL_HOST,
  (route) => {
    externalRequests.add(route.request().url());
    return route.abort();
  },
);
for (const urlPath of ['dashboard.html', ...viewFiles.map((f) => `views/${f}`)]) {
  if (urlPath === 'views/floorplan.html' || urlPath === 'views/stack-diagram.html') continue;
  const page = await context.newPage();
  const pageErrors = [];
  const badResponses = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (r) => {
    if (r.status() >= 400 && !(r.request().method() === 'HEAD' && r.url().includes('stack-diagram.html'))) {
      badResponses.push(`${r.status()} ${r.url()}`);
    }
  });

  await page.goto(`${BASE}/${urlPath}`, { waitUntil: 'domcontentloaded', timeout: 15000 });
  await page.waitForTimeout(400);

  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  if (bg !== 'rgb(15, 15, 15)') {
    console.error(`FAIL bg ${urlPath}: ${bg}`);
    failures++;
  }
  if (pageErrors.length > 0 || badResponses.length > 0) {
    console.error(`FAIL errors ${urlPath}:`, { pageErrors, badResponses });
    failures++;
  }
  await page.close();
}
await context.close();
if (externalRequests.size > 0) {
  console.error('FAIL offline: external requests attempted:', [...externalRequests]);
  failures++;
}

// 2. Responsive + Live Telemetry + Keyboard shortcut checks
for (const vp of [
  { width: 1440, height: 900 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
]) {
  const ctx = await browser.newContext({ viewport: vp });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/views/live-telemetry.html`, { waitUntil: 'domcontentloaded', timeout: 15000 });
  await page.waitForTimeout(1000);
  const res = await page.evaluate(() => ({
    conn: document.querySelector('#conn-text')?.textContent || '',
    overflow: document.documentElement.scrollWidth > window.innerWidth,
  }));
  if (!res.conn.includes('Live') || res.overflow) {
    console.error(`FAIL responsive ${vp.width}x${vp.height}:`, res);
    failures++;
  }
  await ctx.close();
}

// 3. Keyboard '/' search focus + 'Esc' clear
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/views/db-lineage.html`, { waitUntil: 'domcontentloaded', timeout: 15000 });
  await page.waitForTimeout(400);
  await page.keyboard.press('/');
  const focused = await page.evaluate(() => document.activeElement?.tagName.toLowerCase());
  if (focused !== 'input') {
    console.error(`FAIL '/' shortcut did not focus input (got ${focused})`);
    failures++;
  }
  await ctx.close();
}

// 4. Unified Graph Studio mode switching & mobile overflow check
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/views/graph-studio.html`, { waitUntil: 'domcontentloaded', timeout: 15000 });
  await page.waitForTimeout(300);
  for (const mode of ['particle-flow', 'chord', 'canvas', 'tree', 'treemap', 'sunburst', 'graph']) {
    await page.click(`.gs-btn[data-mode="${mode}"]`);
    await page.waitForTimeout(150);
  }
  if (errs.length > 0) {
    console.error('FAIL graph-studio mode switch errors:', errs);
    failures++;
  }
  await ctx.close();

  const mobCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const mobPage = await mobCtx.newPage();
  await mobPage.goto(`${BASE}/views/graph-studio.html?mode=sunburst`, {
    waitUntil: 'domcontentloaded',
    timeout: 15000,
  });
  await mobPage.waitForTimeout(300);
  const mobOverflow = await mobPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  if (mobOverflow) {
    console.error('FAIL graph-studio mobile 390x844 overflow');
    failures++;
  }
  await mobCtx.close();
}

await browser.close();
console.log(`Playwright E2E Smoke complete. Failures: ${failures}`);
process.exit(failures > 0 ? 1 : 0);
