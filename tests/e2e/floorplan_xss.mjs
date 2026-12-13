// XSS / CSP regression test for the generated floorplan view.
//
// Generates floorplan.html from a malicious architecture.yaml (payloads in every
// field) into <tmp project>/.portal/views/floorplan.html, serves that project
// with a strict CSP (no 'unsafe-inline' for scripts), opens /views/floorplan.html,
// clicks every service and layer pill, hovers, and asserts that window.__xss
// stays undefined and that no CSP violation / page error occurs.
//
// Run (needs a venv where `pip install -e .` was done, and playwright):
//
//   . .venv/bin/activate
//   npm install --no-save playwright
//   PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome \
//     node tests/e2e/floorplan_xss.mjs
//
// Optional env:
//   FP_PORT=18719          port of the throw-away server
//   PORTAL_PYTHON=python   python interpreter that can import knowledge_portal
//   PORTAL_CSP=...         overrides the strict default CSP used here
import { chromium } from 'playwright';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';

const REPO = path.resolve(process.cwd());
const PORT = process.env.FP_PORT || '18719';
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PORTAL_PYTHON || 'python';
const CSP =
  process.env.PORTAL_CSP ||
  "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kp-fp-'));
const proj = path.join(tmp, 'proj');
fs.mkdirSync(proj, { recursive: true });
fs.writeFileSync(path.join(proj, 'README.md'), '# t\n');

const P = [
  `'"><img src=x onerror=window.__xss=1>`,
  `');window.__xss=2;//`,
  `</script><script>window.__xss=3</script>`,
  `javascript:window.__xss=4`,
];
const yq = (s) => JSON.stringify(s); // JSON strings are valid YAML scalars
const yaml = `title: ${yq(P[0] + P[2])}
description: ${yq(P[1] + P[0])}
layers:
  - id: ${yq('L' + P[0])}
    name: ${yq(P[1] + P[2])}
    color: ${yq(P[3])}
    services:
      - id: ${yq('s' + P[1])}
        name: ${yq(P[0])}
        desc: ${yq(P[2] + P[1])}
        status: ${yq(P[0])}
      - id: ${yq('t' + P[0])}
        name: ${yq(P[1])}
        desc: ${yq(P[3])}
  - id: ${yq('M' + P[1])}
    name: ${yq(P[0])}
    color: ${yq('red;background:url(' + P[3] + ')')}
    services:
      - id: ${yq('u')}
        name: ${yq(P[2])}
connections:
  - from: ${yq('L' + P[0])}
    to: ${yq('M' + P[1])}
`;
const yfile = path.join(tmp, 'architecture.yaml');
fs.writeFileSync(yfile, yaml);

let failed = 0;
const fail = (m) => {
  failed++;
  console.error('FAIL: ' + m);
};

const gen = spawnSync(
  PY,
  ['-m', 'knowledge_portal.cli', 'floorplan', yfile, '--output', path.join(proj, '.portal', 'views', 'floorplan.html')],
  { cwd: REPO, encoding: 'utf8' },
);
if (gen.status !== 0) {
  console.error(gen.stdout, gen.stderr);
  process.exit(2);
}

const server = spawn(PY, ['-m', 'knowledge_portal.cli', 'serve', '--dir', proj, '--port', PORT], {
  cwd: REPO,
  env: { ...process.env, PORTAL_CSP: CSP, PORTAL_ACCESS_LOG: '0' },
  stdio: 'ignore',
});
const cleanup = () => {
  try {
    server.kill();
  } catch {}
  fs.rmSync(tmp, { recursive: true, force: true });
};
process.on('exit', cleanup);

for (let i = 0; i < 60; i++) {
  try {
    if ((await fetch(BASE + '/views/floorplan.html')).ok) break;
  } catch {}
  await new Promise((r) => setTimeout(r, 250));
}

const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || '/usr/bin/google-chrome',
});
const page = await browser.newPage();
const violations = [];
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('dialog', async (d) => {
  fail('dialog opened: ' + d.message());
  await d.dismiss();
});
await page.addInitScript(() => {
  document.addEventListener('securitypolicyviolation', (e) =>
    (window.__cspv = window.__cspv || []).push(`${e.violatedDirective} ${e.blockedURI || ''}`.trim()),
  );
});
await page.goto(BASE + '/views/floorplan.html', { waitUntil: 'load' });

const nodes = await page.locator('.service-node').count();
const pills = await page.locator('.layer-pill').count();
if (nodes !== 3) fail(`expected 3 service nodes, got ${nodes}`);
if (pills !== 2) fail(`expected 2 layer pills, got ${pills}`);
if (await page.locator('img[src="x"]').count()) fail('injected <img> element present');

for (let i = 0; i < nodes; i++) {
  const n = page.locator('.service-node').nth(i);
  await n.hover();
  await n.click();
  const side = await page.locator('#side-name').textContent();
  if (!side) fail(`service ${i}: sidebar empty`);
}
for (let i = 0; i < pills; i++) {
  const b = page.locator('.layer-pill').nth(i);
  await b.hover();
  await b.click();
  await b.click();
}
for (const sel of ['[data-action="zoom"]', '[data-action="resetZoom"]', '[data-action="closeSidebar"]']) {
  await page.locator(sel).first().click({ force: true });
}
await page.fill('#fp-search', 'x');
await page.waitForTimeout(500);

const xss = await page.evaluate(() => window.__xss);
if (xss !== undefined) fail('window.__xss is set: ' + xss);
violations.push(...(await page.evaluate(() => window.__cspv || [])));
if (violations.length) fail('CSP violations: ' + violations.join(' | '));
if (errors.length) fail('page errors: ' + errors.join(' | '));

await browser.close();
console.log(failed ? `floorplan_xss: ${failed} failure(s)` : 'floorplan_xss: OK');
process.exit(failed ? 1 : 0);
