let DATA = { summary: {}, source_to_tests: {}, symbol_to_tests: {}, blind_spots: [] };
let activeTab = 'sources';
let lastCmd = '';

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function setTab(t, el) {
  activeTab = t;
  document.querySelectorAll('.chip').forEach((c) => c.classList.remove('active'));
  if (el) el.classList.add('active');
  render();
}
function buildCmd(testPaths) {
  const unique = [...new Set(testPaths)].slice(0, 8);
  const py = unique.filter((p) => p.endsWith('.py'));
  const js = unique.filter((p) => !p.endsWith('.py'));
  const parts = [];
  if (py.length) parts.push('pytest -q ' + py.join(' '));
  if (js.length) parts.push('npx vitest run ' + js.join(' '));
  return parts.join(' && ');
}
function selectTestsJson(j) {
  try {
    const a = JSON.parse(j);
    if (Array.isArray(a)) selectTests(a.map(String));
  } catch (_) {}
}
function selectTests(testPaths) {
  lastCmd = buildCmd(testPaths);
  const wrap = document.getElementById('to-cmd-wrap');
  if (lastCmd) {
    document.getElementById('to-cmd').textContent = lastCmd;
    wrap.style.display = 'flex';
  } else {
    wrap.style.display = 'none';
  }
}
function copyCmd() {
  if (!lastCmd) return;
  if (navigator.clipboard) navigator.clipboard.writeText(lastCmd).catch(() => {});
}

function filterByDomain(dom) {
  const inp = document.getElementById('to-q');
  if (!inp) return;
  inp.value = inp.value.trim().toLowerCase() === dom.toLowerCase() ? '' : dom;
  render();
}

function renderTreemap() {
  const box = document.getElementById('to-treemap-svg');
  if (!box) return;
  const domains = {};
  function domOf(path) {
    const parts = String(path || 'root')
      .replace(/^\.\//, '')
      .split('/');
    return parts.length >= 2 ? parts[0] + '/' + parts[1] : parts[0];
  }
  Object.keys(DATA.source_to_tests || {}).forEach((src) => {
    const d = domOf(src);
    domains[d] = domains[d] || { name: d, covered: 0, blind: 0 };
    domains[d].covered += 1;
  });
  (DATA.blind_spots || []).forEach((b) => {
    const d = domOf(b.path || b);
    domains[d] = domains[d] || { name: d, covered: 0, blind: 0 };
    domains[d].blind += 1;
  });
  const items = Object.values(domains)
    .map((x) => ({
      name: x.name,
      covered: x.covered,
      blind: x.blind,
      total: Math.max(1, x.covered + x.blind),
      ratio: x.blind / Math.max(1, x.covered + x.blind),
    }))
    .sort((a, b) => b.total - a.total)
    .slice(0, 18);

  const W = 960,
    H = 200;
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="display:block;border-radius:6px;">`;
  if (!items.length) {
    svg += `<rect x="2" y="2" width="${W - 4}" height="${H - 4}" rx="6" fill="rgba(16,185,129,0.12)" stroke="#10b981"/>`;
    svg += `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#94a3b8" font-size="13">No domain coverage records yet</text>`;
  } else {
    // 2-row squarified partition by area weight
    const totalArea = items.reduce((a, b) => a + b.total, 0);
    const rows = [[], []];
    let acc = 0;
    items.forEach((it) => {
      if (acc < totalArea * 0.55 || rows[0].length === 0) {
        rows[0].push(it);
        acc += it.total;
      } else rows[1].push(it);
    });
    if (!rows[1].length) rows.pop();
    let curY = 2;
    rows.forEach((row) => {
      const rowSum = row.reduce((a, b) => a + b.total, 0);
      const rowH = Math.max(54, ((H - 4) * rowSum) / totalArea);
      let curX = 2;
      row.forEach((it) => {
        const w = Math.max(46, ((W - 4) * it.total) / rowSum);
        const fill =
          it.ratio > 0.45
            ? 'rgba(239,68,68,0.28)'
            : it.ratio > 0.15
              ? 'rgba(245,158,11,0.26)'
              : 'rgba(16,185,129,0.24)';
        const stroke = it.ratio > 0.45 ? '#ef4444' : it.ratio > 0.15 ? '#f59e0b' : '#10b981';
        const pct = Math.round(it.ratio * 100);
        const rw = Math.max(10, Math.min(w - 4, W - curX - 2));
        svg += `<g style="cursor:pointer;" data-action="filterByDomain" data-arg="${Portal.esc.html(it.name)}">`;
        svg += `<title>${Portal.esc.html(it.name)}: ${it.covered} covered, ${it.blind} blind spots (${pct}% blind)</title>`;
        svg += `<rect x="${curX.toFixed(1)}" y="${curY.toFixed(1)}" width="${rw.toFixed(1)}" height="${(rowH - 4).toFixed(1)}" rx="5" fill="${fill}" stroke="${stroke}" stroke-width="1.2"/>`;
        if (rw > 68) {
          svg += `<text x="${(curX + 7).toFixed(1)}" y="${(curY + 18).toFixed(1)}" fill="#f1f5f9" font-size="11" font-weight="700">${Portal.esc.html(it.name.slice(0, Math.floor(rw / 7)))}</text>`;
          svg += `<text x="${(curX + 7).toFixed(1)}" y="${(curY + 34).toFixed(1)}" fill="#cbd5e1" font-size="10">${it.total} src · ${pct}% blind</text>`;
        }
        svg += '</g>';
        curX += w;
      });
      curY += rowH;
    });
  }
  svg += '</svg>';
  box.innerHTML = svg;
}

function render() {
  const s = DATA.summary || {};
  renderTreemap();
  const byTier = s.by_tier || {};
  document.getElementById('to-ts').textContent = DATA.generated_at ? `Updated ${DATA.generated_at}` : '';
  document.getElementById('to-kpis').innerHTML = [
    [s.total_test_files || 0, 'Test Files'],
    [s.total_test_cases || 0, 'Test Cases'],
    [s.mapped_sources || 0, 'Mapped Sources'],
    [s.mapped_symbols || 0, 'Mapped Symbols'],
    [byTier.fast || 0, 'Fast Tests (<1s)'],
    [s.blind_spots_count || (DATA.blind_spots || []).length, 'Blind Spots'],
  ]
    .map(
      ([v, l]) =>
        `<div class="kpi"><div class="kpi-v">${Portal.esc.html(v)}</div><div class="kpi-l">${Portal.esc.html(l)}</div></div>`,
    )
    .join('');

  const q = (document.getElementById('to-q').value || '').trim().toLowerCase();
  const wrap = document.getElementById('to-table-wrap');

  if (activeTab === 'sources') {
    const entries = Object.entries(DATA.source_to_tests || {}).filter(([src, tests]) => {
      if (!q) return true;
      return (
        src.toLowerCase().includes(q) ||
        tests.some((t) =>
          String(t.test || '')
            .toLowerCase()
            .includes(q),
        )
      );
    });
    if (entries.length) {
      selectTests(entries[0][1].map((t) => t.test));
    } else {
      selectTests([]);
    }
    if (!entries.length) {
      wrap.innerHTML = '<div class="empty">No matching source-to-test mappings.</div>';
      return;
    }
    const rows = entries
      .slice(0, 100)
      .map(([src, tests]) => {
        const tlist = (tests || []).slice(0, 5);
        const badges = tlist
          .map(
            (t) =>
              `<div style="margin-bottom:4px;"><span class="tier t-${Portal.esc.html(t.tier || 'fast')}">${Portal.esc.html(t.tier || 'fast')}</span> <span class="link" data-action="openInReader" data-arg="${Portal.esc.html(t.test)}">${Portal.esc.html(t.test)}</span> <span class="pill">${Portal.esc.html(t.confidence || '')}</span></div>`,
          )
          .join('');
        const cmd = buildCmd(tlist.map((t) => t.test));
        return `<tr>
        <td><span class="link" data-action="openInReader" data-arg="${Portal.esc.html(src)}">${Portal.esc.html(src)}</span></td>
        <td>${badges}</td>
        <td><button class="btn" style="padding:4px 9px;font-size:11px;" data-action="selectTestsJson" data-arg="${Portal.esc.html(JSON.stringify(tlist.map((t) => t.test)))}">Select Cmd</button></td>
      </tr>`;
      })
      .join('');
    wrap.innerHTML = `<table><thead><tr><th>Source File</th><th>Pertinent Tests (Fastest First)</th><th>Action</th></tr></thead><tbody>${rows}</tbody></table>`;
  } else if (activeTab === 'symbols') {
    const entries = Object.entries(DATA.symbol_to_tests || {}).filter(([sym, tests]) => {
      if (!q) return true;
      return sym.toLowerCase().includes(q) || tests.some((t) => String(t).toLowerCase().includes(q));
    });
    selectTests(entries.length ? entries[0][1] : []);
    if (!entries.length) {
      wrap.innerHTML = '<div class="empty">No matching symbol-to-test mappings.</div>';
      return;
    }
    const rows = entries
      .slice(0, 100)
      .map(([sym, tests]) => {
        const tlist = (tests || []).slice(0, 6);
        return `<tr>
        <td><code style="color:#f59e0b;">${Portal.esc.html(sym)}</code></td>
        <td>${tlist.map((t) => `<span class="pill"><span class="link" data-action="openInReader" data-arg="${Portal.esc.html(t)}">${Portal.esc.html(t)}</span></span>`).join('')}</td>
        <td><button class="btn" style="padding:4px 9px;font-size:11px;" data-action="selectTestsJson" data-arg="${Portal.esc.html(JSON.stringify(tlist))}">Select Cmd</button></td>
      </tr>`;
      })
      .join('');
    wrap.innerHTML = `<table><thead><tr><th>Symbol</th><th>Covering Tests</th><th>Action</th></tr></thead><tbody>${rows}</tbody></table>`;
  } else {
    selectTests([]);
    const spots = (DATA.blind_spots || []).filter((b) => !q || JSON.stringify(b).toLowerCase().includes(q));
    if (!spots.length) {
      wrap.innerHTML = '<div class="empty">No untested blind spots detected!</div>';
      return;
    }
    const rows = spots
      .slice(0, 100)
      .map(
        (b) => `<tr>
      <td><span class="link" data-action="openInReader" data-arg="${Portal.esc.html(b.path)}">${Portal.esc.html(b.path)}</span></td>
      <td>${Portal.esc.html(b.loc || 0)}</td>
      <td><span class="badge-blind">${Portal.esc.html(b.reason || 'untested')}</span></td>
    </tr>`,
      )
      .join('');
    wrap.innerHTML = `<table><thead><tr><th>Untested High-Risk Source</th><th>LOC</th><th>Blind-Spot Reason</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
}

async function boot() {
  try {
    const r = await fetch('../data/test-oracle.json', { cache: 'no-store' });
    if (r.ok) DATA = await r.json();
    else if (window.TEST_ORACLE_DATA) DATA = window.TEST_ORACLE_DATA;
  } catch (_) {
    if (window.TEST_ORACLE_DATA) DATA = window.TEST_ORACLE_DATA;
  }
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('copyCmd', (a, el) => copyCmd());
Portal.actions.register('filterByDomain', (a, el) => filterByDomain(a, el));
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('selectTestsJson', (a, el) => selectTestsJson(a, el));
Portal.actions.register('setTab', (a, el) => setTab(a, el));

document.getElementById('to-q').addEventListener('input', (ev) => render());
