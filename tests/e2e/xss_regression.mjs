// XSS regression test for the static frontend (dashboard + views).
//
// Builds a throw-away project whose Markdown/file names/ADR titles/routes/SQL
// tables carry XSS payloads, scans it, serves the packaged UI against it
// (generated data lives in the temporary project's .portal/ directory) and asserts that no
// payload ever executes (window.__xss must stay undefined in every frame).
//
// Run (same env vars as playwright_smoke.mjs; BASE URL is NOT used because the
// test starts its own server):
//
//   . .venv/bin/activate            # a venv where `pip install -e .` was done
//   npm install --no-save playwright
//   PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome \
//     node tests/e2e/xss_regression.mjs
//
// Optional env:
//   XSS_PORT=18398                  port of the throw-away server
//   PORTAL_PYTHON=python            python interpreter that can import knowledge_portal
//   PORTAL_CSP="default-src 'self'; ..."  if set, the server adds this
//                                   Content-Security-Policy header and CSP
//                                   violations are reported (informational).
import { chromium } from 'playwright';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';

const REPO = path.resolve(process.cwd());
const PORT = process.env.XSS_PORT || '18398';
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PORTAL_PYTHON || 'python';
const CSP = process.env.PORTAL_CSP || '';

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kp-xss-'));
const proj = path.join(tmp, 'proj');

function w(rel, content) {
  const p = path.join(proj, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, content);
}

// ---- malicious project ---------------------------------------------------
w(
  'README.md',
  [
    '# Evil readme',
    '',
    '<img src=x onerror="window.__xss=1">',
    '',
    '<script>window.__xss=4</script>',
    '',
    '[click](javascript:window.__xss=14)',
    '',
    '<a href="javascript:window.__xss=15">js-link</a> <svg onload="window.__xss=16"></svg>',
    '',
    "[[x' onmouseover='window.__xss=2]]",
    '',
    '[[<img src=x onerror=window.__xss=17>]]',
    '',
    '<span id="pcall-gadget" data-pcall="__xssProbe" data-parg="18">pcall gadget</span>',
    '',
    '```mermaid',
    'graph TD',
    '  A["<img src=x onerror=window.__xss=18>"] --> B[ok]',
    '  click A call window.__xss=19',
    '```',
    '',
  ].join('\n'),
);
w('docs/<img src=x onerror=window.__xss=3>.md', '# <img src=x onerror=window.__xss=3>\n\nbody\n');
w(
  'docs/adr/0001-evil.md',
  '# ADR-0001: <img src=x onerror=window.__xss=6>\n\nStatus: Accepted\n\n## Decision\n\n<img src=x onerror=window.__xss=6>\n',
);
w(
  'docs/runbooks/evil.md',
  '# Runbook <img src=x onerror=window.__xss=20>\n\n1. `<img src=x onerror=window.__xss=20>`\n',
);
w(
  'src/evil\'"><img src=x onerror=window.__xss=7>.py',
  'def handler():\n    """<img src=x onerror=window.__xss=8>"""\n    return 1\n',
);
w(
  'src/api.py',
  [
    'from fastapi import FastAPI',
    'app = FastAPI()',
    '',
    '@app.get("/<img src=x onerror=window.__xss=9>")',
    'def evil():',
    '    return {}',
    '',
  ].join('\n'),
);
w('db/schema.sql', 'CREATE TABLE "x\'<img src=x onerror=window.__xss=10>" (id int primary key);\n');
w('CODEOWNERS', '/src/ @<img src=x onerror=window.__xss=21>\n');

// ---- scan (data lands in <proj>/.portal/data, inside the temp dir) + serve ----
let r = spawnSync(PY, ['-m', 'knowledge_portal.cli', 'scan', proj], { cwd: REPO, encoding: 'utf8' });
if (r.status !== 0) {
  console.error('scan failed', r.stdout, r.stderr);
  process.exit(2);
}

const serverCode = `
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
import knowledge_portal.server as s
csp = ${JSON.stringify(CSP)}
if csp:
    orig = s.PortalRequestHandler.send_security_headers
    def patched(self):
        orig(self)
        self.send_header("Content-Security-Policy", csp)
    s.PortalRequestHandler.send_security_headers = patched
s.run_server("127.0.0.1", ${PORT}, project_dir=${JSON.stringify(proj)})
`;
const server = spawn(PY, ['-c', serverCode], {
  cwd: REPO,
  env: { ...process.env, PORTAL_ACCESS_LOG: '0' },
  stdio: ['ignore', 'pipe', 'pipe'],
});
let serverLog = '';
server.stdout.on('data', (d) => {
  serverLog += d;
});
server.stderr.on('data', (d) => {
  serverLog += d;
});

function cleanup() {
  try {
    server.kill('SIGKILL');
  } catch (_) {}
  try {
    fs.rmSync(tmp, { recursive: true, force: true });
  } catch (_) {}
}
process.on('exit', cleanup);

for (let i = 0; i < 60; i++) {
  try {
    const res = await fetch(`${BASE}/dashboard.html`);
    if (res.ok) break;
  } catch (_) {}
  await new Promise((res) => setTimeout(res, 250));
  if (i === 59) {
    console.error('server did not start\n' + serverLog);
    process.exit(2);
  }
}

// ---- browser --------------------------------------------------------------
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
let failures = 0;
const fail = (msg) => {
  console.error('FAIL ' + msg);
  failures++;
};
const cspViolations = new Map();

async function newPage() {
  const page = await ctx.newPage();
  page.on('dialog', (d) => {
    fail(`dialog opened (${d.message()}) on ${page.url()}`);
    d.dismiss().catch(() => {});
  });
  await page.addInitScript(() => {
    window.__cspv = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      window.__cspv.push(`${e.violatedDirective} ${e.blockedURI || ''}`.trim()),
    );
  });
  return page;
}

async function xssValues(page) {
  const out = [];
  for (const f of page.frames()) {
    try {
      const v = await f.evaluate(() => window.__xss);
      if (v !== undefined) out.push(`${v} in ${f.url()}`);
    } catch (_) {}
  }
  return out;
}

async function collectCsp(page, label) {
  if (!CSP) return;
  for (const f of page.frames()) {
    try {
      const v = await f.evaluate(() => window.__cspv || []);
      for (const x of v) cspViolations.set(`${label} :: ${x}`, true);
    } catch (_) {}
  }
}

async function check(page, label) {
  await page.waitForTimeout(900);
  const seen = (page.__seen = page.__seen || new Set());
  const hits = (await xssValues(page)).filter((h) => !seen.has(h));
  hits.forEach((h) => seen.add(h));
  if (hits.length) fail(`${label}: payload executed -> ${hits.join('; ')}`);
  await collectCsp(page, label);
}

// 1. Dashboard reader with malicious README
{
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html?tab=reader&file=README.md`, { waitUntil: 'domcontentloaded' });
  await page
    .waitForSelector('#reader-body a.wiki-link', { timeout: 8000 })
    .catch(() => fail('reader: wiki link not rendered (README did not load?)'));
  await check(page, 'reader README');
  const info = await page.evaluate(() => {
    const body = document.getElementById('reader-body');
    const a = body && body.querySelector('a.wiki-link');
    return {
      hasScript: !!(body && body.querySelector('script')),
      hasImgOnerror: !!(body && body.querySelector('[onerror],[onload],[onclick],[onmouseover]')),
      jsHref: !!(
        body &&
        Array.from(body.querySelectorAll('a[href]')).some((x) => /^\s*javascript:/i.test(x.getAttribute('href')))
      ),
      wikiAttrs: a ? a.getAttributeNames() : null,
      wikiTarget: a ? a.dataset.target : null,
    };
  });
  if (info.hasScript) fail('reader: <script> survived in #reader-body');
  if (info.hasImgOnerror) fail('reader: inline event-handler attribute survived in #reader-body');
  if (info.jsHref) fail('reader: javascript: href survived in #reader-body');
  if (info.wikiAttrs && info.wikiAttrs.some((n) => n.startsWith('on')))
    fail(`reader: wiki link has handler attrs ${info.wikiAttrs}`);
  if (info.wikiTarget === null) fail('reader: wiki link missing');
  const links = page.locator('#reader-body a.wiki-link');
  const n = await links.count();
  for (let i = 0; i < n; i++) {
    await links
      .nth(i)
      .hover()
      .catch(() => {});
    await page.waitForTimeout(500);
    await links
      .nth(i)
      .click({ timeout: 2000 })
      .catch(() => {});
    await page.waitForTimeout(300);
    // clicking navigates inside the dashboard (loadFileByName); go back to README for next link
    await page.goto(`${BASE}/dashboard.html?tab=reader&file=README.md`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#reader-body a.wiki-link', { timeout: 8000 }).catch(() => {});
  }
  await check(page, 'reader README after hover/click wiki links');
  // data-pcall gadget: a global function must not be reachable from sanitized Markdown
  await page.evaluate(() => {
    window.__xssProbe = (arg) => {
      window.__xss = 'pcall:' + arg;
    };
  });
  const gadget = await page.evaluate(() => {
    const el = document.querySelector('#reader-body #pcall-gadget');
    return el ? el.getAttributeNames() : null;
  });
  if (!gadget) fail('reader: pcall gadget element not rendered (test is not exercising the dispatcher)');
  console.log('pcall gadget attrs after sanitize:', JSON.stringify(gadget));
  await page
    .locator('#reader-body #pcall-gadget')
    .click({ timeout: 2000 })
    .catch(() => {});
  await check(page, 'reader README data-pcall gadget');
  // click on elements that carry inline-handler-looking data
  await page.close();
}

// 2. Malicious file names / params in the dashboard
const evilNames = [
  'docs/<img src=x onerror=window.__xss=3>.md',
  '<img src=x onerror=window.__xss=11>',
  "x'); window.__xss=12; ('",
  '"><svg onload=window.__xss=13>',
];
for (const name of evilNames) {
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html?tab=reader&file=${encodeURIComponent(name)}`, {
    waitUntil: 'domcontentloaded',
  });
  await check(page, `dashboard ?file=${name}`);
  await page.close();
}
for (const t of [
  '<img src=x onerror=window.__xss=11>',
  'impact-simulator&target=%3Cimg%20src%3Dx%20onerror%3Dwindow.__xss%3D11%3E',
]) {
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html?tab=${t}`, { waitUntil: 'domcontentloaded' });
  await check(page, `dashboard ?tab=${t}`);
  await page.close();
}
{
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html#tab=<img src=x onerror=window.__xss=11>`, { waitUntil: 'domcontentloaded' });
  await check(page, 'dashboard #tab=');
  await page.close();
}

// 3. Dashboard search / omni-search with payload text
{
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(800);
  for (const q of ['<img src=x onerror=window.__xss=22>', 'img', 'evil', 'docs']) {
    const input = page.locator('#search-input');
    if (await input.count()) {
      await input.fill(q);
      await page.waitForTimeout(700);
    }
  }
  await check(page, 'dashboard search');
  await page.close();
}

// 4. Every view, with malicious URL params, then click first few delegated handlers
const VIEWS_DIR = path.join(REPO, 'template', 'views');
const viewFiles = fs
  .readdirSync(VIEWS_DIR)
  .filter((f) => f.endsWith('.html'))
  .sort();
const P1 = encodeURIComponent('"><img src=x onerror=window.__xss=23>');
const P2 = encodeURIComponent("';window.__xss=24;//");
for (const vf of ['dashboard.html', ...viewFiles.map((f) => `views/${f}`)]) {
  const page = await newPage();
  const qs = `?focus=${P1}&file=${P2}&target=${P1}&mode=${P2}&tab=${P1}&q=${P1}`;
  await page.goto(`${BASE}/${vf}${qs}#${P1}`, { waitUntil: 'domcontentloaded', timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(500);
  const clicked = await page
    .evaluate(() => {
      let n = 0;
      document.querySelectorAll('[data-pcall]').forEach((el) => {
        if (n++ < 6) el.click();
      });
      return n;
    })
    .catch(() => 0);
  await check(page, `${vf} (params, ${clicked} delegated clicks)`);
  await page.close();
}

// 5. Dashboard with every tab opened (iframes get the malicious scanned data)
{
  const page = await newPage();
  await page.goto(`${BASE}/dashboard.html`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(600);
  const tabs = await page.evaluate(() => (typeof TAB_IDS !== 'undefined' ? TAB_IDS : []));
  for (const t of tabs) {
    await page.evaluate((id) => {
      try {
        switchTab(id);
      } catch (_) {}
    }, t);
    await page.waitForTimeout(350);
    await check(page, `dashboard tab ${t}`);
  }
  await page.close();
}

await browser.close();
if (CSP && cspViolations.size) {
  console.log('CSP violations observed (informational):');
  for (const k of [...cspViolations.keys()].sort()) console.log('  ' + k);
}
console.log(`XSS regression complete. Failures: ${failures}`);
process.exit(failures > 0 ? 1 : 0);
