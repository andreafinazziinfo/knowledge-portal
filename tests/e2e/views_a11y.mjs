// Accessibility check for every view (and the dashboard shell is NOT included: it is owned elsewhere).
// Runs axe-core on each template/views/*.html and fails on critical/serious/moderate violations;
// minor ones are only counted and printed.
//
//   PORTAL_BASE_URL=http://127.0.0.1:18399  use a running server (scan the sample project first)
//   (unset)                                 scan sample_project into a temp copy of template/ and serve it
//   A11Y_PORT=18381  PORTAL_PYTHON=...  PLAYWRIGHT_CHROMIUM_EXECUTABLE=...
//   A11Y_ONLY=graph.html,db-lineage.html    restrict to some views
//   A11Y_VERBOSE=1                          print every violated node (target + summary)
import { chromium } from 'playwright';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { createRequire } from 'module';

const require = createRequire(import.meta.url);
const REPO = path.resolve(process.cwd());
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const PY = process.env.PORTAL_PYTHON || 'python';
let BASE = process.env.PORTAL_BASE_URL;
let server = null,
  tmp = null;

if (!BASE) {
  const PORT = process.env.A11Y_PORT || '18381';
  BASE = `http://127.0.0.1:${PORT}`;
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kp-a11y-'));
  const tpl = path.join(tmp, 'template');
  fs.cpSync(path.join(REPO, 'template'), tpl, { recursive: true });
  const project = path.join(REPO, 'sample_project');
  const r = spawnSync(PY, ['-m', 'knowledge_portal.cli', 'scan', project, '--output', path.join(tpl, 'data')], {
    cwd: REPO,
    encoding: 'utf8',
  });
  if (r.status !== 0) {
    console.error('scan failed', r.stdout, r.stderr);
    process.exit(2);
  }
  server = spawn(
    PY,
    [
      '-c',
      `import knowledge_portal.server as s\ns.run_server("127.0.0.1", ${PORT}, template_dir=${JSON.stringify(tpl)}, project_dir=${JSON.stringify(project)}, data_dir=${JSON.stringify(path.join(tpl, 'data'))})`,
    ],
    { cwd: REPO, env: { ...process.env, PORTAL_ACCESS_LOG: '0' }, stdio: 'ignore' },
  );
  for (let i = 0; i < 60; i++) {
    try {
      if ((await fetch(`${BASE}/dashboard.html`)).ok) break;
    } catch (_) {}
    await new Promise((res) => setTimeout(res, 250));
    if (i === 59) {
      console.error('server did not start');
      process.exit(2);
    }
  }
}
const cleanup = () => {
  try {
    server && server.kill('SIGKILL');
  } catch (_) {}
  try {
    tmp && fs.rmSync(tmp, { recursive: true, force: true });
  } catch (_) {}
};
process.on('exit', cleanup);

const viewsDir = path.join(REPO, 'template', 'views');
const only = (process.env.A11Y_ONLY || '')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);
const views = fs
  .readdirSync(viewsDir)
  .filter((f) => f.endsWith('.html'))
  .filter((f) => !only.length || only.includes(f))
  .sort();

const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
});
const totals = { critical: 0, serious: 0, moderate: 0, minor: 0 };
const failing = [];
for (const v of views) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/views/${v}`, { waitUntil: 'load', timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(1800);
  // Evaluating a string via CDP is not subject to the page CSP (no unsafe-eval needed).
  await page.evaluate(axeSource).catch(() => {});
  const res = await page
    .evaluate(async () => {
      // eslint-disable-next-line no-undef
      return await axe.run(document, { resultTypes: ['violations'] });
    })
    .catch((e) => ({ error: String(e), violations: [] }));
  const per = { critical: 0, serious: 0, moderate: 0, minor: 0 };
  const lines = [];
  for (const viol of res.violations || []) {
    per[viol.impact] = (per[viol.impact] || 0) + viol.nodes.length;
    lines.push(`    [${viol.impact}] ${viol.id} x${viol.nodes.length}: ${viol.help}`);
    if (process.env.A11Y_VERBOSE)
      for (const n of viol.nodes.slice(0, 8))
        lines.push(
          `        ${n.target.join(' ')}  ${(n.failureSummary || '').split('\n').slice(1, 2).join(' ').trim()}`,
        );
  }
  for (const k of Object.keys(totals)) totals[k] += per[k] || 0;
  const bad = per.critical + per.serious + per.moderate > 0 || res.error;
  if (bad) failing.push(v);
  console.log(
    `${bad ? 'FAIL' : 'ok  '} ${v.padEnd(28)} critical=${per.critical} serious=${per.serious} moderate=${per.moderate} minor=${per.minor}${res.error ? ' ERROR ' + res.error : ''}`,
  );
  if (bad || process.env.A11Y_VERBOSE) for (const l of lines) console.log(l);
  await ctx.close();
}
await browser.close();
console.log(
  `\nviews: ${views.length}  critical=${totals.critical} serious=${totals.serious} moderate=${totals.moderate} minor=${totals.minor}`,
);
console.log(
  failing.length
    ? `A11y FAILED for ${failing.length} view(s): ${failing.join(', ')}`
    : 'A11y OK (no critical/serious/moderate violations)',
);
process.exit(failing.length ? 1 : 0);
