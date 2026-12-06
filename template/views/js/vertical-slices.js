let DATA = { summary: {}, slices: [], cross_stack_edges: [], stores: [] };
let activeFeature = 'all';
let selectedSliceId = null;

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function shortName(p) {
  const s = String(p || '');
  const parts = s.split('/');
  return parts[parts.length - 1] || s;
}

function setFeature(f) {
  activeFeature = f;
  render();
}

function selectSlice(id) {
  selectedSliceId = id;
  renderSwimlane();
  document.querySelectorAll('#vs-body tr').forEach((tr) => {
    tr.classList.toggle('row-sel', tr.dataset.id === id);
  });
}

function renderSwimlane() {
  const box = document.getElementById('vs-swimlane');
  const lbl = document.getElementById('vs-selected-label');
  const slices = DATA.slices || [];
  const sl = slices.find((s) => s.id === selectedSliceId) || slices[0];
  if (!sl) {
    lbl.textContent = 'No vertical slices detected';
    box.innerHTML =
      '<div class="empty">Run a portal scan on a full-stack repository to populate 6-layer vertical slices.</div>';
    return;
  }
  selectedSliceId = sl.id;
  lbl.textContent = `${sl.method} ${sl.endpoint} (conf ${sl.confidence})`;

  const L = sl.layers || {};
  const br = L.backend_route || {};
  const st = L.services_and_tasks || {};
  const stor = L.storage || {};

  const cols = [
    { title: '1. UI Components', color: '#38bdf8', items: (L.components || []).slice(0, 5).map(shortName) },
    { title: '2. State Stores', color: '#a78bfa', items: (L.stores || []).slice(0, 5).map((s) => s.split(' ')[0]) },
    { title: '3. API Clients', color: '#fbbf24', items: (L.api_clients || []).slice(0, 5).map(shortName) },
    {
      title: '4. Backend Route',
      color: '#34d399',
      items: [
        `${sl.method} ${sl.endpoint}`,
        br.handler ? `fn: ${br.handler}` : '',
        br.file ? shortName(br.file) : '',
      ].filter(Boolean),
    },
    {
      title: '5. Services & Tasks',
      color: '#f97316',
      items: [
        ...(st.celery_tasks || []).slice(0, 3).map((t) => `task: ${t}`),
        ...(st.services || []).slice(0, 3).map(shortName),
      ],
    },
    {
      title: '6. Redis & DB',
      color: '#f43f5e',
      items: [
        ...(stor.db_tables || []).slice(0, 4).map((t) => `db: ${t}`),
        ...(stor.redis_keys || []).slice(0, 2).map((k) => `redis: ${k}`),
      ],
    },
  ];

  const colW = 205,
    gap = 18,
    pad = 16;
  const maxItems = Math.max(2, ...cols.map((c) => c.items.length));
  const h = 64 + maxItems * 34 + 18;
  const w = pad * 2 + cols.length * colW + (cols.length - 1) * gap;

  let svg = Portal.html`<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" xmlns="http://www.w3.org/2000/svg" style="min-width:960px;">`;
  cols.forEach((col, ci) => {
    const x = pad + ci * (colW + gap);
    svg = Portal.html`${svg}${Portal.html`<rect x="${x}" y="10" width="${colW}" height="${h - 20}" rx="8" fill="#171717" stroke="${col.color}" stroke-opacity="0.45" stroke-width="1.2"/>`}`;
    svg = Portal.html`${svg}${Portal.html`<text x="${x + 10}" y="30" fill="${col.color}" font-size="11" font-weight="700" font-family="Inter,system-ui,sans-serif">${col.title}</text>`}`;
    svg = Portal.html`${svg}${Portal.html`<line x1="${x + 8}" y1="38" x2="${x + colW - 8}" y2="38" stroke="#2c2c2c" stroke-width="1"/>`}`;
    if (col.items.length === 0) {
      svg = Portal.html`${svg}${Portal.html`<text x="${x + 12}" y="66" fill="#9ca3af" font-size="11" font-style="italic">(none detected)</text>`}`;
    } else {
      col.items.forEach((txt, ri) => {
        const y = 48 + ri * 34;
        const clipped = txt.length > 26 ? txt.slice(0, 24) + '…' : txt;
        svg = Portal.html`${svg}${Portal.html`<rect x="${x + 8}" y="${y}" width="${colW - 16}" height="26" rx="5" fill="#222" stroke="${col.color}" stroke-opacity="0.35"/>`}`;
        svg = Portal.html`${svg}${Portal.html`<text x="${x + 15}" y="${y + 16}" fill="#e5e7eb" font-size="10.5" font-family="ui-monospace,monospace">${clipped}</text>`}`;
      });
    }
    if (ci < cols.length - 1) {
      const ax1 = x + colW;
      const ax2 = x + colW + gap;
      const ay = Math.round(h / 2);
      svg = Portal.html`${svg}${Portal.html`<line x1="${ax1}" y1="${ay}" x2="${ax2 - 4}" y2="${ay}" stroke="#64748b" stroke-width="1.6"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<polygon points="${ax2 - 6},${ay - 4} ${ax2},${ay} ${ax2 - 6},${ay + 4}" fill="#64748b"/>`}`;
    }
  });
  svg = Portal.html`${svg}</svg>`;
  box.innerHTML = Portal.html`${svg}`;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'vertical-slices-swimlane.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'vertical-slices-swimlane.svg' }),
      { once: true },
    );
}

function render() {
  const s = DATA.summary || {};
  document.getElementById('vs-ts').textContent = DATA.generated_at ? `Updated ${DATA.generated_at}` : '';
  document.getElementById('vs-kpis').innerHTML = Portal.html.join(
    [
      [s.total_slices || 0, 'Vertical Slices'],
      [s.cross_stack_edges_count || 0, 'FE→BE Edges'],
      [s.exact_matches || 0, 'Exact Matches (1.0)'],
      [s.stores_count || 0, 'State Stores'],
      [s.components_count || 0, 'UI Components'],
      [s.features_count || 0, 'Feature Domains'],
    ].map(([v, l]) => Portal.html`<div class="kpi"><div class="kpi-v">${v}</div><div class="kpi-l">${l}</div></div>`),
    '',
  );

  const featMap = s.by_feature || {};
  const feats = ['all', ...Object.keys(featMap).slice(0, 12)];
  document.getElementById('vs-features').innerHTML = Portal.html.join(
    feats.map((f) => {
      const cnt = f === 'all' ? s.total_slices || 0 : featMap[f];
      return Portal.html`<button class="chip ${activeFeature === f ? 'active' : ''}" data-action="setFeature" data-arg="${f}">${f} (${cnt})</button>`;
    }),
    '',
  );

  const q = (document.getElementById('vs-q').value || '').trim().toLowerCase();
  const rows = (DATA.slices || []).filter((sl) => {
    if (activeFeature !== 'all' && sl.feature !== activeFeature) return false;
    if (!q) return true;
    return JSON.stringify(sl).toLowerCase().includes(q);
  });

  if (!rows.some((r) => r.id === selectedSliceId) && rows.length) {
    selectedSliceId = rows[0].id;
  }
  renderSwimlane();

  const tbody = document.getElementById('vs-body');
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty">No matching vertical slices.</td></tr>';
    return;
  }
  tbody.innerHTML = Portal.html.join(
    rows.slice(0, 120).map((sl) => {
      const L = sl.layers || {};
      const br = L.backend_route || {};
      const st = L.services_and_tasks || {};
      const stor = L.storage || {};
      const comps = Portal.html.join(
        (L.components || []).slice(0, 3).map((c) => Portal.html`<span class="pill">${shortName(c)}</span>`),
        '',
      );
      const stores = Portal.html.join(
        (L.stores || []).slice(0, 2).map((x) => Portal.html`<span class="pill">${x.split(' ')[0]}</span>`),
        '',
      );
      const downstream = Portal.html.join(
        [
          ...(st.celery_tasks || [])
            .slice(0, 2)
            .map((t) => Portal.html`<span class="pill" style="border-color:#f97316;">⚙ ${t}</span>`),
          ...(stor.db_tables || [])
            .slice(0, 3)
            .map((t) => Portal.html`<span class="pill" style="border-color:#f43f5e;">🗄 ${t}</span>`),
        ],
        '',
      );
      const confCls = (sl.confidence || 0) >= 1 ? 'conf-hi' : 'conf-md';
      return Portal.html`<tr class="clickable ${sl.id === selectedSliceId ? 'row-sel' : ''}" data-id="${sl.id}" data-action="selectSlice" data-arg="${sl.id}">
      <td><span class="method m-${sl.method}">${sl.method}</span> <code style="font-size:11.5px;">${sl.endpoint}</code></td>
      <td><span class="pill">${sl.feature}</span></td>
      <td>${comps || Portal.html`<span style="color:#9ca3af;">—</span>`}</td>
      <td>${stores || Portal.html`<span style="color:#9ca3af;">—</span>`}</td>
      <td><span class="link" data-action="openInReader" data-arg="${br.file}">${shortName(br.file)}</span><div style="font-size:10px;color:#9ca3af;">${br.handler || ''}</div></td>
      <td>${downstream || Portal.html`<span style="color:#9ca3af;">—</span>`}</td>
      <td><span class="conf ${confCls}">${sl.confidence}</span></td>
    </tr>`;
    }),
    '',
  );
}

async function boot() {
  try {
    const r = await fetch('../data/vertical-slices.json', { cache: 'no-store' });
    if (r.ok) DATA = await r.json();
    else if (window.VERTICAL_SLICES_DATA) DATA = window.VERTICAL_SLICES_DATA;
  } catch (_) {
    if (window.VERTICAL_SLICES_DATA) DATA = window.VERTICAL_SLICES_DATA;
  }
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('selectSlice', (a, el) => selectSlice(a, el));
Portal.actions.register('setFeature', (a, el) => setFeature(a, el));

document.getElementById('vs-q').addEventListener('input', (ev) => render());
