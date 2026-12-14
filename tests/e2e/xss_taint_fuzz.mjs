// Taint-fuzz E2E: scans a project, then rewrites EVERY string (values and
// keys) in the generated data (template/data/*.json and *.js wrappers) so it
// carries an XSS payload carrying a unique id, serves a COPY of template/ over
// that data, opens the dashboard and every view, sweeps the mouse over the
// page (tooltips / hover cards) and clicks delegated handlers.
// Any payload that executes is reported with its id and the page.
//
//   FUZZ_PROJECT=/path/to/project   project to scan (default: ./sample_project)
//   FUZZ_PAYLOAD=html|js|url|both|all
//                                   payload flavour: html = attribute/tag break-out (<img onerror>),
//                                   js = JS-string break-out, url = javascript: URL (replaces the value),
//                                   both = html+js alternating, all = html/js/url cycling (default: both)
//   FUZZ_ONLY=views/foo.html,...    restrict to some pages (used for the negative control)
//   FUZZ_KEYS=data|all|none         which object keys to poison (default data: path-like / wide-map keys)
//   FUZZ_PARAMS=0                   skip the second pass that opens every view with poisoned query params
//   FUZZ_MODE=all|rare              poison all strings, or only strings that
//                                   occur <=5 times (keeps enum-like values so
//                                   view logic keeps working)  (default: rare)
//   XSS_PORT=18597  PORTAL_PYTHON=...  PLAYWRIGHT_CHROMIUM_EXECUTABLE=...
import { chromium } from 'playwright';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';

const REPO = path.resolve(process.cwd());
const PORT = process.env.XSS_PORT || '18597';
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PORTAL_PYTHON || 'python';
const PROJECT = path.resolve(process.env.FUZZ_PROJECT || path.join(REPO, 'sample_project'));
const FLAVOUR = process.env.FUZZ_PAYLOAD || 'both';
const MODE = process.env.FUZZ_MODE || 'rare';

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kp-fuzz-'));
const tpl = path.join(tmp, 'template');
fs.cpSync(path.join(REPO, 'template'), tpl, { recursive: true });
const dataDir = path.join(tpl, 'data');
let r = spawnSync(PY, ['-m', 'knowledge_portal.cli', 'scan', PROJECT, '--output', dataDir], {
  cwd: REPO,
  encoding: 'utf8',
});
if (r.status !== 0) {
  console.error('scan failed', r.stdout, r.stderr);
  process.exit(2);
}

// ---- poison ---------------------------------------------------------------
const counts = new Map();
const walk = (v, f) => {
  if (Array.isArray(v)) v.forEach((x) => walk(x, f));
  else if (v && typeof v === 'object')
    for (const [k, x] of Object.entries(v)) {
      f(k);
      walk(x, f);
    }
  else if (typeof v === 'string') f(v);
};
const files = fs.readdirSync(dataDir).filter((f) => f.endsWith('.json') || f.endsWith('.js'));
const parsed = new Map();
for (const f of files) {
  const txt = fs.readFileSync(path.join(dataDir, f), 'utf8');
  if (f.endsWith('.json')) {
    try {
      parsed.set(f, { json: JSON.parse(txt) });
    } catch (_) {
      continue;
    }
  } else {
    const m = txt.match(/^([\s\S]*?=\s*)(\{[\s\S]*\}|\[[\s\S]*\])\s*;?\s*$/);
    if (!m || (!m[2].startsWith('{"') && !m[2].startsWith('['))) continue; // non-JSON JS literal (config.js)
    try {
      parsed.set(f, { json: JSON.parse(m[2]), prefix: m[1] });
    } catch (_) {
      continue;
    }
  }
  walk(parsed.get(f).json, (s) => counts.set(s, (counts.get(s) || 0) + 1));
}
let nextId = 1;
const idMap = new Map(); // id -> original string
const poisoned = new Map(); // string -> poisoned
const flavourOf = (id) =>
  FLAVOUR === 'both' ? (id % 2 ? 'html' : 'js') : FLAVOUR === 'all' ? ['html', 'js', 'url'][id % 3] : FLAVOUR;
function payload(id, s) {
  switch (flavourOf(id)) {
    case 'html':
      return s + `"'><img src=x onerror=window.__xss=${id}>`;
    case 'js':
      return s + `');window.__xss=${id};//`;
    case 'url':
      return `javascript:window.__xss=${id};//` + s;
    default:
      return s;
  }
}
function poison(s) {
  if (!s || s.length > 400) return s;
  if (MODE === 'rare' && counts.get(s) > 5) return s;
  if (!poisoned.has(s)) {
    const id = nextId++;
    idMap.set(id, s);
    poisoned.set(s, payload(id, s));
  }
  return poisoned.get(s);
}
// Keys: schema keys ("nodes", "edges", "source") are left alone (poisoning them just breaks the view);
// keys that are data (paths, qualified names, mixed case, or members of wide maps) are poisoned.
const KEYS = process.env.FUZZ_KEYS || 'data';
const keyIsData = (k, obj) =>
  KEYS === 'all' || (KEYS === 'data' && (/[^a-z0-9_]/.test(k) || Object.keys(obj).length > 12));
const rewrite = (v) => {
  if (Array.isArray(v)) return v.map(rewrite);
  if (v && typeof v === 'object')
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [keyIsData(k, v) ? poison(k) : k, rewrite(x)]));
  return typeof v === 'string' ? poison(v) : v;
};
for (const [f, p] of parsed) {
  const out = JSON.stringify(rewrite(p.json));
  fs.writeFileSync(path.join(dataDir, f), p.prefix ? `${p.prefix}${out};\n` : out);
}
console.log(
  `poisoned ${poisoned.size} distinct strings in ${parsed.size} data files (mode=${MODE}, payload=${FLAVOUR})`,
);

// ---- serve ----------------------------------------------------------------
const serverCode = `
import knowledge_portal.server as s
s.run_server("127.0.0.1", ${PORT}, template_dir=${JSON.stringify(tpl)}, project_dir=${JSON.stringify(PROJECT)}, data_dir=${JSON.stringify(dataDir)})
`;
const serverLog = path.join(os.tmpdir(), `kp-fuzz-server-${PORT}.log`);
const server = spawn(PY, ['-c', serverCode], {
  cwd: REPO,
  env: { ...process.env, PORTAL_ACCESS_LOG: '0', PORTAL_LOG_LEVEL: 'DEBUG' },
  stdio: ['ignore', 'ignore', fs.openSync(serverLog, 'w')],
});
const cleanup = () => {
  try {
    server.kill('SIGKILL');
  } catch (_) {}
  try {
    fs.rmSync(tmp, { recursive: true, force: true });
  } catch (_) {}
};
process.on('exit', cleanup);
for (let i = 0; i < 60; i++) {
  try {
    const res = await fetch(`${BASE}/dashboard.html`);
    if (res.ok) break;
  } catch (_) {}
  await new Promise((res) => setTimeout(res, 250));
  if (i === 59) {
    console.error('server did not start');
    process.exit(2);
  }
}
// Self-check: the server must actually serve the poisoned data, otherwise "0 executed" proves nothing.
{
  const served = await (await fetch(`${BASE}/data/graph.json`)).text().catch(() => '');
  if (poisoned.size > 0 && !served.includes('window.__xss=')) {
    console.error('FAIL self-check: /data/graph.json is not the poisoned copy (server reads another data dir)');
    process.exit(2);
  }
}

// ---- browser --------------------------------------------------------------
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
});
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await ctx.addInitScript(() => {
  const log = [];
  try {
    Object.defineProperty(window, '__xssLog', { value: log });
  } catch (_) {}
  try {
    Object.defineProperty(window, '__xss', {
      configurable: true,
      get() {
        return undefined;
      },
      set(v) {
        log.push(v);
      },
    });
  } catch (_) {}
  // Record every force-graph / 3d-force-graph instance so the fuzzer can hover real nodes and links.
  window.__fgInstances = [];
  for (const name of ['ForceGraph', 'ForceGraph3D']) {
    let real;
    try {
      Object.defineProperty(window, name, {
        configurable: true,
        get() {
          return real;
        },
        set(factory) {
          if (typeof factory !== 'function') {
            real = factory;
            return;
          }
          const wrapped = function (...a) {
            const inst = factory.apply(this, a);
            try {
              window.__fgInstances.push({ kind: name, inst });
            } catch (_) {}
            return inst;
          };
          Object.assign(wrapped, factory);
          real = wrapped;
        },
      });
    } catch (_) {}
  }
});
const hits = new Map(); // id -> Set(where)
function record(ids, where) {
  for (const i of ids) {
    if (!hits.has(i)) hits.set(i, new Set());
    hits.get(i).add(where);
  }
}

async function harvest(page, where) {
  for (const f of page.frames()) {
    try {
      const l = await f.evaluate(() => window.__xssLog || []);
      record(l, `${where}${f === page.mainFrame() ? '' : ' [frame ' + f.url().split('/').pop() + ']'}`);
    } catch (_) {}
  }
}

const ONLY = (process.env.FUZZ_ONLY || '')
  .split(',')
  .map((x) => x.trim())
  .filter(Boolean);
const viewFiles = fs
  .readdirSync(path.join(tpl, 'views'))
  .filter((f) => f.endsWith('.html'))
  .sort();
const pages = ['dashboard.html', ...viewFiles.map((f) => `views/${f}`)].filter((p) => !ONLY.length || ONLY.includes(p));
const stats = { pages: 0, graphTargetsHovered: 0, syntheticEvents: 0, pageErrors: 0, serverErrors: 0 };
const serverErrorUrls = new Set();
const pageErrorList = [];

// Hover real nodes/links of force-graph instances (canvas tooltips only appear on a real hit).
async function hoverGraphs(page) {
  const targets = await page
    .evaluate(() => {
      const out = [];
      for (const { kind, inst } of window.__fgInstances || []) {
        try {
          const gd = inst.graphData();
          const el = (inst.renderer ? inst.renderer().domElement : null) || document.querySelector('canvas');
          const rects = [...document.querySelectorAll('canvas')].map((c) => c.getBoundingClientRect());
          const r = el ? el.getBoundingClientRect() : rects[0] || { left: 0, top: 0 };
          const toScreen = (o) => {
            const c =
              kind === 'ForceGraph3D'
                ? inst.graph2ScreenCoords(o.x || 0, o.y || 0, o.z || 0)
                : inst.graph2ScreenCoords(o.x || 0, o.y || 0);
            return { x: r.left + c.x, y: r.top + c.y };
          };
          (gd.nodes || []).slice(0, 40).forEach((n) => out.push(toScreen(n)));
          (gd.links || []).slice(0, 15).forEach((l) => {
            const s = typeof l.source === 'object' ? l.source : null,
              t = typeof l.target === 'object' ? l.target : null;
            if (s && t)
              out.push(toScreen({ x: (s.x + t.x) / 2, y: (s.y + t.y) / 2, z: ((s.z || 0) + (t.z || 0)) / 2 }));
          });
        } catch (e) {
          window.__fgErr = String(e);
        }
      }
      if (!out.length && (window.__fgInstances || []).length)
        console.log('fuzz: no hover targets; ' + (window.__fgErr || 'empty graph'));
      return out.filter((p) => isFinite(p.x) && isFinite(p.y));
    })
    .catch(() => []);
  for (const p of targets) {
    await page.mouse.move(p.x - 3, p.y - 3).catch(() => {});
    await page.mouse.move(p.x, p.y, { steps: 2 }).catch(() => {});
    await page.waitForTimeout(60);
    if (process.env.FUZZ_DEBUG) {
      const tip = await page
        .evaluate(() => {
          const t = [...document.querySelectorAll('div')].find((d) => /tooltip/i.test(d.className) && d.innerHTML);
          return t ? t.innerHTML.slice(0, 80) : 'no tooltip';
        })
        .catch(() => '?');
      console.log(`[hover ${Math.round(p.x)},${Math.round(p.y)}] ${tip}`);
    }
  }
  stats.graphTargetsHovered += targets.length;
}

// Fire hover/click events on SVG/DOM elements directly (d3 tooltips, delegated handlers, row clicks).
async function syntheticSweep(page) {
  const n = await page
    .evaluate(() => {
      const sel =
        'svg *, [data-action], button, summary, [role=button], [role=tab], .chip, .tab, tr, li, canvas, [class*=card], [class*=item], [class*=node], [class*=cell]';
      const all = [...document.querySelectorAll(sel)].filter((e) => !e.closest('a[href]'));
      const step = Math.max(1, Math.floor(all.length / 500));
      let fired = 0;
      for (let i = 0; i < all.length; i += step) {
        const el = all[i];
        const r = el.getBoundingClientRect();
        const init = {
          bubbles: true,
          cancelable: true,
          clientX: r.left + r.width / 2,
          clientY: r.top + r.height / 2,
          view: window,
        };
        for (const t of ['pointerover', 'mouseover', 'mouseenter', 'mousemove']) {
          try {
            el.dispatchEvent(new MouseEvent(t, init));
            fired++;
          } catch (_) {}
        }
        try {
          el.dispatchEvent(new MouseEvent('click', init));
          fired++;
        } catch (_) {}
        try {
          el.dispatchEvent(new MouseEvent('dblclick', init));
        } catch (_) {}
      }
      // type payload-ish text into inputs so reflected search UIs render something
      document.querySelectorAll('input[type=search],input[type=text],input:not([type]),textarea').forEach((inp) => {
        try {
          inp.value = 'a';
          inp.dispatchEvent(new Event('input', { bubbles: true }));
          inp.value = '';
          inp.dispatchEvent(new Event('input', { bubbles: true }));
        } catch (_) {}
      });
      document.querySelectorAll('select').forEach((sel) => {
        try {
          sel.selectedIndex = Math.min(1, sel.options.length - 1);
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        } catch (_) {}
      });
      return fired;
    })
    .catch(() => 0);
  stats.syntheticEvents += n;
}

async function exercise(page, vf, extra = '') {
  await page.waitForTimeout(1500);
  await hoverGraphs(page);
  await syntheticSweep(page);
  await page.waitForTimeout(300);
  await hoverGraphs(page);
  for (let y = 80; y < 880; y += 90) {
    for (let x = 60; x < 1400; x += 120) {
      await page.mouse.move(x, y).catch(() => {});
    }
  }
  await page.waitForTimeout(300);
  await syntheticSweep(page); // second round: re-rendered content after filters/tabs changed
  await page.waitForTimeout(400);
  await hoverGraphs(page);
  await harvest(page, vf + extra);
}

const PARAM_NAMES = [
  'focus',
  'mode',
  'target',
  'q',
  'path',
  'file',
  'node',
  'view',
  'tab',
  'filter',
  'search',
  'ref',
  'id',
  'layer',
  'community',
  'type',
];
for (const vf of pages) {
  const page = await ctx.newPage();
  stats.pages++;
  page.on('dialog', (d) => d.dismiss().catch(() => {}));
  page.on('pageerror', (err) => {
    stats.pageErrors++;
    pageErrorList.push(`${vf}: ${err && err.message ? err.message : err}`);
  });
  page.on('response', (resp) => {
    if (resp.status() >= 500) {
      stats.serverErrors++;
      serverErrorUrls.add(resp.url().replace(BASE, ''));
    }
  });
  if (process.env.FUZZ_DEBUG) page.on('console', (m) => console.log('[console]', m.text().slice(0, 200)));
  await page.goto(`${BASE}/${vf}`, { waitUntil: 'domcontentloaded', timeout: 20000 }).catch(() => {});
  if (vf === 'dashboard.html') {
    await page.waitForTimeout(1200);
    const tabs = await page.evaluate(() => (typeof TAB_IDS !== 'undefined' ? TAB_IDS : [])).catch(() => []);
    await exercise(page, vf);
    for (const t of tabs) {
      await page.evaluate((id) => {
        try {
          switchTab(id);
        } catch (_) {}
      }, t);
      await page.waitForTimeout(500);
      await syntheticSweep(page);
      for (let y = 100; y < 800; y += 100)
        for (let x = 100; x < 1400; x += 150) await page.mouse.move(x, y).catch(() => {});
      await harvest(page, `dashboard tab ${t}`);
    }
  } else {
    await exercise(page, vf);
  }
  await page.close();

  // Pass 2: deep-link parameters carrying a payload (reflected into the DOM / selectors / fetch URLs).
  if (vf !== 'dashboard.html' && process.env.FUZZ_PARAMS !== '0') {
    const id = nextId++;
    idMap.set(id, `query parameters of ${vf}`);
    const pl =
      flavourOf(id) === 'js'
        ? `');window.__xss=${id};//`
        : flavourOf(id) === 'url'
          ? `javascript:window.__xss=${id};//`
          : `"'><img src=x onerror=window.__xss=${id}>`;
    const qs = PARAM_NAMES.map((k) => `${k}=${encodeURIComponent(pl)}`).join('&');
    const p2 = await ctx.newPage();
    p2.on('dialog', (d) => d.dismiss().catch(() => {}));
    await p2
      .goto(`${BASE}/${vf}?${qs}#${encodeURIComponent(pl)}`, { waitUntil: 'domcontentloaded', timeout: 20000 })
      .catch(() => {});
    await p2.waitForTimeout(1200);
    await syntheticSweep(p2);
    await harvest(p2, `${vf}?<params>`);
    await p2.close();
  }
}
await browser.close();

let failures = 0;
for (const [id, where] of [...hits].sort((a, b) => a[0] - b[0])) {
  failures++;
  console.error(
    `FAIL payload ${id} (poisoned string ${JSON.stringify(idMap.get(id))}) executed in: ${[...where].join(', ')}`,
  );
}
for (const u of [...serverErrorUrls].sort()) {
  failures++;
  console.error(`FAIL server error (5xx) on poisoned data: ${u}`);
}
if (serverErrorUrls.size) {
  const log = fs.readFileSync(serverLog, 'utf8');
  console.error(`--- server stderr (last 60 lines, ${serverLog}) ---\n${log.split('\n').slice(-60).join('\n')}`);
}
// Uncaught page errors fail the run. Allowlist: substrings of known, justified messages (keep empty).
const PAGE_ERROR_ALLOWLIST = [];
const badPageErrors = pageErrorList.filter((e) => !PAGE_ERROR_ALLOWLIST.some((a) => e.includes(a)));
for (const e of badPageErrors) {
  failures++;
  console.error(`FAIL uncaught page error on ${e.replace(': ', ' -> ')}`);
}
console.log(`Fuzz coverage: ${JSON.stringify(stats)}`);
console.log(`Taint fuzz complete. Failures (payloads, 5xx, page errors): ${failures}`);
process.exit(failures > 0 ? 1 : 0);
