let VS = { summary: {}, stores: [] };
let AH = {};
let mode = 'all';

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function setMode(m, el) {
  mode = m;
  document.querySelectorAll('.chip').forEach((c) => c.classList.remove('active'));
  if (el) el.classList.add('active');
  render();
}

function renderBipartite(stores, godMap) {
  const box = document.getElementById('fs-bipartite-svg');
  if (!box) return;
  const topStores = (stores || []).slice(0, 12);
  const compCounts = {};
  topStores.forEach((st) => {
    (st.consumers || []).forEach((c) => {
      const name =
        typeof c === 'string'
          ? c.split('/').pop()
          : String(c.name || c.file || c)
              .split('/')
              .pop();
      compCounts[name] = (compCounts[name] || 0) + 1;
    });
  });
  const topComps = Object.entries(compCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 14)
    .map((e) => e[0]);
  const W = 960;
  const maxRows = Math.max(1, topStores.length, topComps.length);
  const H = Math.max(180, 52 + maxRows * 30);
  let svg = Portal.html`<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="display:block;">`;
  svg = Portal.html`${svg}${Portal.html`<text x="24" y="22" fill="#94a3b8" font-size="11" font-weight="700">PINIA / STATE STORES (${topStores.length})</text>`}`;
  svg = Portal.html`${svg}${Portal.html`<text x="690" y="22" fill="#94a3b8" font-size="11" font-weight="700">CONSUMER COMPONENTS (${topComps.length})</text>`}`;
  if (!topStores.length) {
    svg = Portal.html`${svg}${Portal.html`<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="#94a3b8" font-size="12">No stores match current filter</text>`}`;
  } else {
    const compY = {};
    topComps.forEach((c, i) => {
      compY[c] = 40 + i * 30 + 11;
    });
    topStores.forEach((st, i) => {
      const sy = 40 + i * 30 + 11;
      const isGod = Boolean(st.is_god_store || godMap[st.file]);
      const stroke = isGod ? '#ef4444' : '#38bdf8';
      const sw = Math.min(3.5, 1 + (st.api_calls_count || 0) * 0.15);
      (st.consumers || []).forEach((c) => {
        const cname =
          typeof c === 'string'
            ? c.split('/').pop()
            : String(c.name || c.file || c)
                .split('/')
                .pop();
        if (compY[cname] !== undefined) {
          const cy = compY[cname];
          svg = Portal.html`${svg}${Portal.html`<path d="M 274 ${sy} C 460 ${sy}, 500 ${cy}, 686 ${cy}" fill="none" stroke="${stroke}" stroke-opacity="0.45" stroke-width="${sw.toFixed(1)}"/>`}`;
        }
      });
    });
    topStores.forEach((st, i) => {
      const y = 40 + i * 30;
      const isGod = Boolean(st.is_god_store || godMap[st.file]);
      const col = isGod ? '#ef4444' : '#38bdf8';
      const lbl = String(st.name || st.file || 'store').slice(0, 28);
      svg = Portal.html`${svg}${Portal.html`<rect x="24" y="${y}" width="250" height="22" rx="5" fill="${isGod ? 'rgba(239,68,68,0.16)' : 'rgba(56,189,248,0.14)'}" stroke="${col}" stroke-opacity="0.65"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="32" y="${y + 15}" fill="#f1f5f9" font-size="11" font-family="ui-monospace,monospace">${lbl}</text>`}`;
    });
    topComps.forEach((c, i) => {
      const y = 40 + i * 30;
      svg = Portal.html`${svg}${Portal.html`<rect x="686" y="${y}" width="250" height="22" rx="5" fill="rgba(168,85,247,0.14)" stroke="#a855f7" stroke-opacity="0.6"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="694" y="${y + 15}" fill="#f1f5f9" font-size="11" font-family="ui-monospace,monospace">${String(c).slice(0, 28)}</text>`}`;
    });
  }
  svg = Portal.html`${svg}</svg>`;
  box.innerHTML = Portal.html`${svg}`;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'frontend-state-bipartite.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'frontend-state-bipartite.svg' }),
      { once: true },
    );
}

function render() {
  const stores = VS.stores || [];
  const fh = (AH.health_v4 && AH.health_v4.frontend_hygiene) || AH.frontend_hygiene || {};
  const godMap = {};
  (fh.god_stores || []).forEach((g) => {
    if (g.path) godMap[g.path] = g;
  });

  const godCount = stores.filter((s) => s.is_god_store || godMap[s.file]).length;
  const totalCalls = stores.reduce((acc, s) => acc + (s.api_calls_count || 0), 0);
  const totalConsumers = stores.reduce((acc, s) => acc + (s.consumers || []).length, 0);

  document.getElementById('fs-ts').textContent = VS.generated_at ? `Updated ${VS.generated_at}` : '';
  document.getElementById('fs-kpis').innerHTML = Portal.html.join(
    [
      [stores.length, 'State Stores'],
      [godCount, 'God-Stores'],
      [totalConsumers, 'Component Links'],
      [totalCalls, 'Store API Calls'],
      [(VS.summary || {}).components_count || 0, 'Total Components'],
    ].map(([v, l]) => Portal.html`<div class="kpi"><div class="kpi-v">${v}</div><div class="kpi-l">${l}</div></div>`),
    '',
  );

  const q = (document.getElementById('fs-q').value || '').trim().toLowerCase();
  const filtered = stores.filter((st) => {
    const isGod = Boolean(st.is_god_store || godMap[st.file]);
    if (mode === 'god' && !isGod) return false;
    if (mode === 'api' && !(st.api_calls_count > 0)) return false;
    return !q || JSON.stringify(st).toLowerCase().includes(q);
  });

  renderBipartite(filtered, godMap);
  const box = document.getElementById('fs-cards');
  if (!filtered.length) {
    box.innerHTML = '<div class="empty">No frontend state stores match the current filter.</div>';
    return;
  }

  box.innerHTML = Portal.html.join(
    filtered.map((st) => {
      const gm = godMap[st.file] || {};
      const isGod = Boolean(st.is_god_store || gm.path);
      const consumers = (st.consumers || []).slice(0, 8);
      const eps = (st.endpoints || []).slice(0, 6);
      const deps = (st.cross_store_deps || []).slice(0, 6);
      return Portal.html`<div class="card ${isGod ? 'god' : ''}">
      <div class="card-top">
        <div>
          <div style="font-size:14px;font-weight:700;">${st.name} <span class="pill">${st.framework || 'store'}</span></div>
          <div style="font-size:11px;margin-top:2px;"><span class="link" data-action="openInReader" data-arg="${st.file}">${st.file}</span></div>
        </div>
        <span class="${isGod ? 'badge-god' : 'badge-ok'}">${isGod ? 'GOD-STORE' : 'HEALTHY'}</span>
      </div>
      <div class="metrics">
        <span>LOC: <strong>${gm.loc || st.loc || 0}</strong></span>
        <span>Refs: <strong>${gm.state_refs || st.state_refs || 0}</strong></span>
        <span>Actions: <strong>${gm.actions || st.actions || 0}</strong></span>
        <span>API Calls: <strong>${st.api_calls_count || 0}</strong></span>
      </div>
      <div class="sec-title">UI Consumers (${(st.consumers || []).length})</div>
      <div>${
        consumers.length
          ? Portal.html.join(
              consumers.map((c) => Portal.html`<span class="pill">${c.split('/').pop()}</span>`),
              '',
            )
          : Portal.html`<span style="font-size:11px;color:#9ca3af;">No direct component imports detected</span>`
      }</div>
      <div class="sec-title">Endpoints (${(st.endpoints || []).length})</div>
      <div>${
        eps.length
          ? Portal.html.join(
              eps.map((e) => Portal.html`<span class="pill" style="border-color:#38bdf8;">${e}</span>`),
              '',
            )
          : Portal.html`<span style="font-size:11px;color:#9ca3af;">Pure local state</span>`
      }</div>
      ${
        deps.length
          ? Portal.html`<div class="sec-title">Cross-Store Coupling</div><div>${Portal.html.join(
              deps.map((d) => Portal.html`<span class="pill" style="border-color:#f59e0b;">${d}</span>`),
              '',
            )}</div>`
          : ''
      }
    </div>`;
    }),
    '',
  );
}

async function boot() {
  try {
    const r = await fetch('../data/vertical-slices.json', { cache: 'no-store' });
    if (r.ok) VS = await r.json();
    else if (window.VERTICAL_SLICES_DATA) VS = window.VERTICAL_SLICES_DATA;
  } catch (_) {
    if (window.VERTICAL_SLICES_DATA) VS = window.VERTICAL_SLICES_DATA;
  }
  try {
    const r2 = await fetch('../data/arch-health.json', { cache: 'no-store' });
    if (r2.ok) AH = await r2.json();
    else if (window.ARCH_HEALTH_DATA) AH = window.ARCH_HEALTH_DATA;
  } catch (_) {
    if (window.ARCH_HEALTH_DATA) AH = window.ARCH_HEALTH_DATA;
  }
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('setMode', (a, el) => setMode(a, el));

document.getElementById('fs-q').addEventListener('input', (ev) => render());
