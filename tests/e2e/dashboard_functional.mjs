// Functional + accessibility + CSP test for template/dashboard.html.
//
// Builds a throw-away project, scans it, serves a COPY of template/ against it under a STRICT
// Content-Security-Policy (no 'unsafe-inline' for scripts) and checks:
//   * markup hygiene: no inline <script> code, no on*= attributes, no javascript: URLs, one <h1>, landmarks
//   * zero securitypolicyviolation events / console errors / page errors in the dashboard frame
//   * Ctrl+K omni-search and sidebar search, opening a note in the reader, [[wiki-links]], Mermaid + lightbox
//   * the reader is read-only (no edit / save UI, no POST /api/file)
//   * Rebuild button sends POST /api/rebuild (JSON body) and polls /api/rebuild/status until done,
//     and on a server with PORTAL_API_TOKEN asks for the token once (401 -> prompt -> retry with X-Portal-Token)
//   * every visible tab can be reached with the keyboard only (ARIA tabs arrow keys + dropdown menus)
//   * deep links ?tab= / ?file= / #tab=
//   * axe-core 4 on the dashboard (iframes excluded) for every tab, dark and light: fails on critical/serious/moderate
//
// Run (same setup as the other e2e scripts):
//   . .venv/bin/activate && pip install -q -e '.[test]'
//   npm install --no-save playwright@1.65.2 axe-core@4
//   PORTAL_PYTHON=$PWD/.venv/bin/python PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome \
//     node tests/e2e/dashboard_functional.mjs
//
// Optional env:
//   FUNC_PORT=18340           port of the main throw-away server (FUNC_PORT+1 is used for the token server)
//   PORTAL_PYTHON=python      python interpreter that can import knowledge_portal
//   PORTAL_CSP="..."          override the strict CSP used for the run (default below)
//   PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome
//   FUNC_STRICT_FRAMES=1      also fail on CSP violations inside the view iframes (reported only by default,
//                             the views are owned by a different work stream)
//   AXE_TABS=all|main         axe every tab (default) or only the five main tabs
import { chromium } from 'playwright';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { createRequire } from 'module';

const REPO = path.resolve(process.cwd());
const PORT = Number(process.env.FUNC_PORT || 18340);
const PORT_TOKEN = PORT + 1;
const PY = process.env.PORTAL_PYTHON || 'python';
const STRICT_CSP =
  process.env.PORTAL_CSP ||
  "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'";
const TOKEN = 'functional-test-token';

let failures = 0;
const fail = (msg) => {
  console.error('FAIL ' + msg);
  failures++;
};
const ok = (msg) => console.log('ok   ' + msg);
const expect = (cond, msg) => {
  if (cond) ok(msg);
  else fail(msg);
};

// ---- throw-away project + template copy ------------------------------------------------------
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kp-func-'));
const proj = path.join(tmp, 'proj');
const tpl = path.join(tmp, 'template');
const w = (rel, content) => {
  const p = path.join(proj, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, content);
};
w(
  'README.md',
  [
    '# Functional Readme',
    '',
    'Intro paragraph with a [[Guide]] wiki link and a second [[Missing Note]] link.',
    '',
    '## Section A',
    '',
    'Text A.',
    '',
    '```python',
    'print("hello")',
    '```',
    '',
    '## Section B',
    '',
    'Text B.',
    '',
    '```mermaid',
    'graph TD',
    '  A[Start] --> B[End]',
    '```',
    '',
  ].join('\n'),
);
w('docs/Guide.md', '# Guide\n\nThe guide mentions [[README]].\n');
w('src/util.py', 'def helper():\n    return 1\n');
w('src/app.py', 'from src.util import helper\n\n\ndef handler():\n    """Handler."""\n    return helper()\n');
fs.cpSync(path.join(REPO, 'template'), tpl, { recursive: true });
let r = spawnSync(PY, ['-m', 'knowledge_portal.cli', 'scan', proj, '--output', path.join(tpl, 'data')], {
  cwd: REPO,
  encoding: 'utf8',
});
if (r.status !== 0) {
  console.error('scan failed', r.stdout, r.stderr);
  process.exit(2);
}

const servers = [];
function startServer(port, extraEnv = {}) {
  const code = `import knowledge_portal.server as s
s.run_server("127.0.0.1", ${port}, template_dir=${JSON.stringify(tpl)}, project_dir=${JSON.stringify(proj)}, data_dir=${JSON.stringify(path.join(tpl, 'data'))})`;
  const child = spawn(PY, ['-c', code], {
    cwd: REPO,
    env: { ...process.env, PORTAL_ACCESS_LOG: '0', PORTAL_CSP: STRICT_CSP, ...extraEnv },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let log = '';
  child.stdout.on('data', (d) => {
    log += d;
  });
  child.stderr.on('data', (d) => {
    log += d;
  });
  servers.push(child);
  return { child, log: () => log };
}
function cleanup() {
  for (const s of servers) {
    try {
      s.kill('SIGKILL');
    } catch (_) {}
  }
  try {
    fs.rmSync(tmp, { recursive: true, force: true });
  } catch (_) {}
}
process.on('exit', cleanup);
async function waitFor(base, srv) {
  for (let i = 0; i < 80; i++) {
    try {
      const res = await fetch(`${base}/dashboard.html`);
      if (res.ok) return;
    } catch (_) {}
    await new Promise((res) => setTimeout(res, 250));
  }
  console.error('server did not start\n' + srv.log());
  process.exit(2);
}
const main = startServer(PORT);
const tokenSrv = startServer(PORT_TOKEN, { PORTAL_API_TOKEN: TOKEN });
const BASE = `http://127.0.0.1:${PORT}`;
const BASE_TOKEN = `http://127.0.0.1:${PORT_TOKEN}`;
await waitFor(BASE, main);
await waitFor(BASE_TOKEN, tokenSrv);

// ---- 0. static markup hygiene (response served by the real server) ----------------------------
{
  const res = await fetch(`${BASE}/dashboard.html`);
  const html = await res.text();
  const csp = res.headers.get('content-security-policy') || '';
  expect(csp === STRICT_CSP, 'server sends the strict CSP under test');
  expect(
    !/'unsafe-inline'/.test(csp.split(';').find((d) => d.trim().startsWith('script-src')) || ''),
    'script-src has no unsafe-inline',
  );
  const inline = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)].filter(
    (m) => !/\bsrc\s*=/.test(m[1]) && !/type\s*=\s*["']application\/(ld\+)?json["']/.test(m[1]) && m[2].trim() !== '',
  );
  expect(inline.length === 0, `no inline <script> blocks with code (found ${inline.length})`);
  const handlers = html.match(/\son[a-z]+\s*=/gi) || [];
  expect(handlers.length === 0, `no on*= attributes (found ${handlers.length})`);
  expect(!/javascript:/i.test(html), 'no javascript: URLs');
  expect((html.match(/<h1[\s>]/g) || []).length === 1, 'exactly one <h1>');
  for (const tag of ['<header', '<nav', '<main', '<aside']) expect(html.includes(tag), `landmark ${tag}> present`);
  expect(/<html[^>]*\blang="en"/.test(html), '<html lang="en">');
  for (const f of fs.readdirSync(path.join(REPO, 'template', 'dashboard')).filter((n) => n.endsWith('.js'))) {
    const src = fs.readFileSync(path.join(REPO, 'template', 'dashboard', f), 'utf8');
    if (/\beval\s*\(|new\s+Function\s*\(|set(Timeout|Interval)\s*\(\s*['"`]/.test(src))
      fail(`dashboard/${f} uses eval / new Function / string timers`);
  }
}

// ---- browser ---------------------------------------------------------------------------------
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
});
const frameCsp = new Map();

async function newPage(ctx, label) {
  const page = await ctx.newPage();
  page.__label = label;
  page.__errors = [];
  page.on('dialog', (d) => {
    if (!page.__allowDialog) {
      fail(`${label}: unexpected dialog "${d.message()}"`);
      d.dismiss().catch(() => {});
    }
  });
  page.on('pageerror', (e) => page.__errors.push(`pageerror: ${e.message}`));
  page.on('console', (m) => {
    if (m.type() !== 'error') return;
    const loc = m.location().url || '';
    if (loc.includes('/views/')) return; // view frames: not part of the dashboard
    page.__errors.push(`console.error: ${m.text()} (${loc})`);
  });
  await page.addInitScript(() => {
    window.__cspv = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      window.__cspv.push(`${e.violatedDirective} ${e.blockedURI || ''}`.trim()),
    );
  });
  return page;
}
async function cspReport(page, label) {
  const own = await page.evaluate(() => window.__cspv);
  if (own.length) fail(`${label}: CSP violations in dashboard frame: ${own.join(' | ')}`);
  for (const f of page.frames()) {
    if (f === page.mainFrame()) continue;
    try {
      const v = await f.evaluate(() => window.__cspv || []);
      v.forEach((x) => frameCsp.set(`${f.url().replace(/^.*\/views\//, 'views/')} :: ${x}`, true));
    } catch (_) {}
  }
}
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await newPage(ctx, 'dashboard');
const activeTab = () => page.evaluate(() => (document.querySelector('.tab-pane.active') || {}).id || '');

await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
await page
  .waitForFunction(
    () => document.querySelector('#sv-files') && document.querySelector('#sv-files').textContent !== '—',
    null,
    { timeout: 8000 },
  )
  .catch(() => fail('home: stats did not load'));
await page.waitForSelector('.tree-file-row', { timeout: 8000 }).catch(() => fail('sidebar: tree did not render'));
expect((await page.locator('#tree-root .tree-file-row').count()) >= 1, 'sidebar tree lists the documents');
expect((await page.locator('#ast-scan-time').innerText()) !== 'Loading…', 'scan status filled from /api/live-status');

// ---- 1. search --------------------------------------------------------------------------------
await page.fill('#search-input', 'Guide');
await page
  .waitForSelector('#search-results .search-item', { timeout: 6000 })
  .catch(() => fail('sidebar search: no results for "Guide"'));
expect((await page.locator('#search-results .search-item').count()) > 0, 'sidebar search returns results');
await page.locator('#search-results .search-item').first().click();
await page
  .waitForFunction(
    () =>
      document.querySelector('#pane-reader.active') &&
      /guide/i.test(document.querySelector('#reader-body').textContent),
    null,
    { timeout: 6000 },
  )
  .catch(() => fail('sidebar search: clicking a result did not open it in the reader'));
expect((await page.inputValue('#search-input')) === '', 'search box cleared after picking a result');

await page.keyboard.press('Control+k');
expect((await page.locator('#omniModal.open').count()) === 1, 'Ctrl+K opens the omni-search dialog');
expect((await page.evaluate(() => document.activeElement.id)) === 'omniInput', 'omni input is focused');
await page.keyboard.type('mission control');
await page.waitForTimeout(300);
await page.keyboard.press('Enter');
await page.waitForTimeout(200);
expect((await activeTab()) === 'pane-mission-control', 'omni-search Enter opens the selected view');
expect((await page.locator('#omniModal.open').count()) === 0, 'omni-search closed after selecting');
await page.keyboard.press('Control+k');
await page.keyboard.press('Escape');
expect((await page.locator('#omniModal.open').count()) === 0, 'Escape closes omni-search');

// ---- 2. reader --------------------------------------------------------------------------------
await page.goto(`${BASE}/dashboard.html?tab=reader&file=README.md`, { waitUntil: 'domcontentloaded' });
await page
  .waitForSelector('#reader-body a.wiki-link', { timeout: 8000 })
  .catch(() => fail('reader: README did not render'));
expect((await page.locator('#current-filename').innerText()) === 'README', 'reader shows the file name');
expect((await page.locator('#reader-body .copy-code-btn').count()) >= 1, 'code blocks get a copy button');
await page
  .waitForSelector('#reader-body .mermaid-container svg', { timeout: 8000 })
  .catch(() => fail('reader: mermaid diagram not rendered'));
expect((await page.locator('#reader-toc a.toc-link').count()) >= 2, 'table of contents is built');
for (const sel of ['#edit-btn', '#save-btn', '#editor-textarea', '#toc-sidebar']) {
  expect((await page.locator(sel).count()) === 0, `read-only reader: ${sel} is gone`);
}
// lightbox via keyboard
await page.locator('#reader-body .mermaid-zoom-btn').focus();
await page.keyboard.press('Enter');
expect((await page.locator('#mermaid-lightbox.open').count()) === 1, 'mermaid lightbox opens with Enter');
await page.keyboard.press('Escape');
expect((await page.locator('#mermaid-lightbox.open').count()) === 0, 'Escape closes the lightbox');
// wiki link -> note
await page.locator('#reader-body a.wiki-link', { hasText: 'Guide' }).first().click();
await page
  .waitForFunction(() => document.querySelector('#current-filename').textContent === 'Guide', null, { timeout: 6000 })
  .catch(() => fail('reader: wiki link did not open the target note'));
await page.goto(`${BASE}/dashboard.html?tab=reader&file=src/util.py`, { waitUntil: 'domcontentloaded' });
await page
  .waitForSelector('#backlinks-panel.visible .backlink-item', { timeout: 6000 })
  .catch(() => fail('reader: backlinks not shown for src/util.py'));
// no POST to /api/file ever
let sawFilePost = false;
page.on('request', (req) => {
  if (req.method() === 'POST' && /\/api\/file/.test(req.url())) sawFilePost = true;
});
await page.keyboard.press('Control+s');
await page.keyboard.press('Control+e');
await page.waitForTimeout(200);
expect(!sawFilePost, 'Ctrl+S / Ctrl+E do nothing (no POST /api/file)');

// ---- 3. keyboard-only tab switching ----------------------------------------------------------
await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
await page.waitForSelector('#tab-home');
await page.locator('#tab-home').focus();
const mainTabs = await page.$$eval('.main-tablist [role=tab]', (els) => els.map((e) => e.dataset.tab));
const visited = [];
for (let i = 1; i < mainTabs.length; i++) {
  await page.keyboard.press('ArrowRight');
  const id = await activeTab();
  const sel = await page.$eval('.main-tablist [aria-selected=true]', (e) => e.dataset.tab);
  visited.push(sel);
  if (id !== `pane-${mainTabs[i]}` || sel !== mainTabs[i])
    fail(`ArrowRight: expected ${mainTabs[i]}, got pane ${id} / selected ${sel}`);
}
await page.keyboard.press('ArrowRight');
expect((await activeTab()) === 'pane-home', 'ArrowRight wraps from the last main tab to Home');
await page.keyboard.press('End');
expect((await activeTab()) === `pane-${mainTabs[mainTabs.length - 1]}`, 'End goes to the last tab');
await page.keyboard.press('Home');
expect((await activeTab()) === 'pane-home', 'Home goes to the first tab');
expect(
  (await page.$$eval('.main-tablist [role=tab]', (els) => els.filter((e) => e.tabIndex === 0).length)) === 1,
  'roving tabindex: exactly one tab stop',
);
expect(
  (await page.$$eval('.main-tablist [role=tab][aria-selected=true]', (els) => els.length)) === 1,
  'exactly one aria-selected tab',
);

const groups = await page.$$eval('.nav-dd', (gs) =>
  gs.map((g) => ({
    group: g.dataset.group,
    items: [...g.querySelectorAll('.nav-dd-item')].filter((i) => i.style.display !== 'none').map((i) => i.dataset.tab),
  })),
);
let menuTabs = 0;
for (const g of groups) {
  for (let i = 0; i < g.items.length; i++) {
    const btn = page.locator(`.nav-dd[data-group="${g.group}"] .nav-dd-btn`);
    await btn.focus();
    await page.keyboard.press('ArrowDown'); // opens the menu, focuses the first item
    for (let k = 0; k < i; k++) await page.keyboard.press('ArrowDown');
    const focused = await page.evaluate(() => document.activeElement.dataset.tab);
    if (focused !== g.items[i]) {
      fail(`menu ${g.group}: item ${i} focus is ${focused}, expected ${g.items[i]}`);
      continue;
    }
    await page.keyboard.press('Enter');
    const id = await activeTab();
    if (id !== `pane-${g.items[i]}`) fail(`menu ${g.group}: Enter on ${g.items[i]} opened ${id}`);
    menuTabs++;
  }
}
// Escape closes an open menu and returns focus to its trigger
await page.locator('.nav-dd[data-group="runtime"] .nav-dd-btn').focus();
await page.keyboard.press('Enter');
expect((await page.locator('.nav-dd.open').count()) === 1, 'Enter opens a dropdown');
expect(
  (await page.getAttribute('.nav-dd[data-group="runtime"] .nav-dd-btn', 'aria-expanded')) === 'true',
  'aria-expanded=true while open',
);
await page.keyboard.press('Escape');
expect((await page.locator('.nav-dd.open').count()) === 0, 'Escape closes the dropdown');
ok(`switched ${mainTabs.length} main tabs and ${menuTabs} dropdown tabs with the keyboard only`);
// skip link
await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
await page.keyboard.press('Tab');
expect(
  (await page.evaluate(() => document.activeElement.className)) === 'skip-link',
  'first Tab stop is the skip link',
);
await cspReport(page, 'dashboard tabs');

// ---- 4. deep links ---------------------------------------------------------------------------
for (const [url, expectPane] of [
  ['?tab=api-catalog', 'pane-api-catalog'],
  ['?tab=reader&file=README.md', 'pane-reader'],
  ['#tab=db-lineage', 'pane-db-lineage'],
  ['?tab=nope', 'pane-home'],
]) {
  await page.goto(`${BASE}/dashboard.html${url}`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(250);
  expect((await activeTab()) === expectPane, `deep link ${url} -> ${expectPane}`);
}
await page.goto(`${BASE}/dashboard.html?tab=reader&file=README.md`, { waitUntil: 'domcontentloaded' });
await page
  .waitForFunction(() => document.querySelector('#current-filename').textContent === 'README', null, { timeout: 6000 })
  .catch(() => fail('deep link ?file= did not load README'));
await page.goto(`${BASE}/dashboard.html?tab=impact-simulator&target=src%2Fapp.py`, { waitUntil: 'domcontentloaded' });
expect(
  ((await page.getAttribute('#impact-simulator-iframe', 'src')) || '').includes('target=src%2Fapp.py'),
  'deep link ?target= is forwarded to the impact simulator',
);
await page.goto(`${BASE}/dashboard.html#tab=home`, { waitUntil: 'domcontentloaded' });
await page.evaluate(() => {
  location.hash = '#tab=runbook-ops';
});
await page.waitForTimeout(250);
expect((await activeTab()) === 'pane-runbook-ops', 'hashchange switches tab');
// hub cards are links and work
await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
await page.locator('a.view-hub-card[data-view-id="graph-studio"]').first().click();
expect((await activeTab()) === 'pane-graph-studio', 'home hub card opens its view');

// ---- 5. rebuild (POST + polling) --------------------------------------------------------------
{
  const reqs = [];
  const p2 = await newPage(ctx, 'rebuild');
  p2.on('request', (req) => {
    if (/\/api\/rebuild/.test(req.url()))
      reqs.push({ method: req.method(), url: req.url(), body: req.postData(), token: req.headers()['x-portal-token'] });
  });
  await p2.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
  await p2.waitForSelector('#rebuild-btn');
  await p2.check('#rebuild-llm-toggle');
  await p2.click('#rebuild-btn');
  expect(await p2.isDisabled('#rebuild-btn'), 'rebuild button is disabled while running');
  await p2
    .waitForFunction(
      () => {
        const b = document.querySelector('#rebuild-btn');
        return !b.disabled && /Rebuild$/.test(b.textContent.trim());
      },
      null,
      { timeout: 60000 },
    )
    .catch(() => fail('rebuild: button did not return to idle (polling did not complete)'));
  const posts = reqs.filter((q) => q.method === 'POST' && /\/api\/rebuild$/.test(new URL(q.url).pathname));
  expect(posts.length === 1, 'exactly one POST /api/rebuild was sent');
  expect(posts[0] && JSON.parse(posts[0].body).llm === true, 'POST body carries {"llm": true}');
  expect(!reqs.some((q) => q.method === 'GET' && /\/api\/rebuild(\?|$)/.test(q.url)), 'no GET /api/rebuild');
  expect(reqs.filter((q) => /\/api\/rebuild\/status/.test(q.url)).length >= 1, 'status polling happened');
  expect(
    (await p2.locator('#kp-toast.show').count()) === 1 ||
      (await p2.locator('#kp-live').innerText()).includes('Rebuild'),
    'completion is announced',
  );
  await cspReport(p2, 'rebuild');
  await p2.close();
}
// token flow: POST -> 401 -> prompt once -> retry with X-Portal-Token
{
  const reqs = [];
  const p3 = await newPage(ctx, 'rebuild-token');
  let prompts = 0;
  p3.__allowDialog = true;
  p3.on('dialog', (d) => {
    prompts++;
    d.accept(TOKEN).catch(() => {});
  });
  p3.on('request', (req) => {
    if (req.method() === 'POST' && /\/api\/rebuild$/.test(new URL(req.url()).pathname))
      reqs.push(req.headers()['x-portal-token'] || '');
  });
  await p3.goto(`${BASE_TOKEN}/dashboard.html`, { waitUntil: 'domcontentloaded' });
  await p3.click('#rebuild-btn');
  await p3
    .waitForFunction(
      () => {
        const b = document.querySelector('#rebuild-btn');
        return !b.disabled && /Rebuild$/.test(b.textContent.trim());
      },
      null,
      { timeout: 60000 },
    )
    .catch(() => fail('rebuild(token): did not finish'));
  expect(prompts === 1, `token requested exactly once on 401 (prompts=${prompts})`);
  expect(
    reqs.length === 2 && reqs[0] === '' && reqs[1] === TOKEN,
    `POST retried with X-Portal-Token (${JSON.stringify(reqs)})`,
  );
  await p3.click('#rebuild-btn');
  await p3
    .waitForFunction(
      () => {
        const b = document.querySelector('#rebuild-btn');
        return !b.disabled && /Rebuild$/.test(b.textContent.trim());
      },
      null,
      { timeout: 60000 },
    )
    .catch(() => {});
  expect(
    prompts === 1 && reqs.length === 3 && reqs[2] === TOKEN,
    'later rebuilds reuse the stored token without prompting',
  );
  await p3.close();
}

// ---- 6. the dashboard itself: console / page errors, CSP -------------------------------------
for (const e of page.__errors) fail(`dashboard: ${e}`);
await page.close();
if (frameCsp.size) {
  console.log(
    `info: CSP violations inside view iframes (not the dashboard; owned by the views work stream): ${frameCsp.size}`,
  );
  for (const k of [...frameCsp.keys()].slice(0, 15)) console.log('     ' + k);
  if (process.env.FUNC_STRICT_FRAMES === '1') fail('CSP violations inside view iframes');
}

// ---- 7. axe-core -----------------------------------------------------------------------------
{
  const require = createRequire(import.meta.url);
  let axePath;
  try {
    axePath = require.resolve('axe-core/axe.min.js', { paths: [REPO] });
  } catch (_) {
    axePath = null;
  }
  if (!axePath) {
    fail('axe-core is not installed (npm install --no-save axe-core@4)');
  } else {
    const axeSrc = fs.readFileSync(axePath, 'utf8');
    const actx = await browser.newContext({ viewport: { width: 1440, height: 900 }, bypassCSP: true });
    const ap = await newPage(actx, 'axe');
    await ap.goto(`${BASE}/dashboard.html?tab=reader&file=README.md`, { waitUntil: 'domcontentloaded' });
    await ap.waitForSelector('#reader-body .mermaid-container svg', { timeout: 8000 }).catch(() => {});
    await ap.evaluate(axeSrc);
    const allTabs = await ap.evaluate(() => window.KP.TAB_IDS.filter((t) => document.getElementById('pane-' + t)));
    const tabs =
      process.env.AXE_TABS === 'main' ? ['home', 'mission-control', 'reader', 'graph-studio', 'arch-health'] : allTabs;
    const total = { critical: 0, serious: 0, moderate: 0, minor: 0 };
    const seen = new Map();
    const byRule = new Map();
    for (const theme of ['dark', 'light']) {
      await ap.evaluate((t) => document.documentElement.setAttribute('data-theme', t), theme);
      await ap.waitForTimeout(300);
      for (const tab of tabs) {
        await ap.evaluate((t) => window.KP.switchTab(t), tab);
        await ap.waitForTimeout(250); // let the 150ms colour transitions settle (axe samples computed colours)
        const res = await ap.evaluate(() =>
          window.axe.run({ include: [['body']], exclude: [['iframe']] }, { resultTypes: ['violations'] }),
        );
        for (const v of res.violations) {
          const key = `${v.impact} ${v.id} [${theme}/${tab}]`;
          if (!seen.has(`${v.impact}|${v.id}|${theme}`)) {
            seen.set(`${v.impact}|${v.id}|${theme}`, true);
            console.log(
              `axe ${key}: ${v.help} — ${v.nodes
                .slice(0, 3)
                .map((n) => n.target.join(' '))
                .join(' ; ')}`,
            );
          }
          total[v.impact] = (total[v.impact] || 0) + v.nodes.length;
          byRule.set(`${v.impact} ${v.id}`, (byRule.get(`${v.impact} ${v.id}`) || 0) + v.nodes.length);
        }
      }
    }
    for (const [k, n] of [...byRule.entries()].sort()) console.log(`axe rule ${k}: ${n} node(s)`);
    console.log(`axe totals (nodes, ${tabs.length} tabs x dark+light): ${JSON.stringify(total)}`);
    if (total.critical || total.serious || total.moderate)
      fail(`axe: ${total.critical} critical / ${total.serious} serious / ${total.moderate} moderate violations`);
    else ok('axe: 0 critical, 0 serious, 0 moderate');
    for (const e of ap.__errors) fail(`axe page: ${e}`);
    await actx.close();
  }
}

await browser.close();
console.log(`Failures: ${failures}`);
process.exit(failures ? 1 : 0);
