function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

let DATA = null;
let STATUS_FILTER = 'all';
let SELECTED_RB = null;

function statusColor(st) {
  if (st === 'Accepted') return '#34d399';
  if (st === 'Proposed' || st === 'Draft') return '#fbbf24';
  return '#9ca3af';
}

function filteredAdrs() {
  const q = (document.getElementById('adr-search').value || '').trim().toLowerCase();
  return ((DATA && DATA.nodes) || []).filter((n) => {
    if (STATUS_FILTER !== 'all' && n.status !== STATUS_FILTER) return false;
    if (q && !`${n.id} ${n.title} ${n.domain} ${n.status} ${n.summary}`.toLowerCase().includes(q)) return false;
    return true;
  });
}

function renderAdrGraphAndCards() {
  const nodes = filteredAdrs();
  const kept = new Set(nodes.map((n) => n.id));
  const edges = ((DATA && DATA.edges) || []).filter((e) => kept.has(e.source) && kept.has(e.target));

  const svgBox = document.getElementById('adr-svg');
  if (!nodes.length) {
    svgBox.innerHTML =
      '<div style="padding:20px;font-size:12px;color:#8b8b8b;">No ADRs found under docs/adr/ or adr/. Add Markdown ADRs and re-scan.</div>';
  } else {
    const colW = 152,
      padX = 20,
      yNode = 76;
    const W = Math.max(680, nodes.length * colW + 40);
    const H = 160;
    const pos = {};
    nodes.forEach((n, i) => {
      pos[n.id] = { x: padX + i * colW, y: yNode, node: n };
    });

    const edgeSvg = Portal.html.join(
      edges.map((e) => {
        const s = pos[e.source],
          t = pos[e.target];
        if (!s || !t) return '';
        const x1 = s.x + 64,
          x2 = t.x + 64;
        const mid = (x1 + x2) / 2;
        const arcY = e.type === 'supersedes' ? 16 : 142;
        const stroke = e.type === 'supersedes' ? '#fbbf24' : '#38bdf8';
        const dash = e.type === 'supersedes' ? '4,3' : 'none';
        return Portal.html`<path d="M${x1},${yNode + (e.type === 'supersedes' ? 0 : 34)} Q${mid},${arcY} ${x2},${yNode + (e.type === 'supersedes' ? 0 : 34)}" fill="none" stroke="${stroke}" stroke-dasharray="${dash}" stroke-opacity="0.7" stroke-width="1.5"/>`;
      }),
      '',
    );

    const nodeSvg = Portal.html.join(
      nodes.map((n) => {
        const p = pos[n.id];
        const col = statusColor(n.status);
        return Portal.html`<g transform="translate(${p.x},${p.y})" style="cursor:pointer;" data-action="openInReader" data-arg="${n.path}">
        <rect width="132" height="34" rx="6" fill="#191919" stroke="${col}" stroke-width="1.4"/>
        <text x="10" y="15" fill="#fff" font-size="11" font-weight="700">${n.id}</text>
        <text x="10" y="28" fill="#9ca3af" font-size="9.5">${n.domain} · ${n.status}</text>
      </g>`;
      }),
      '',
    );

    svgBox.innerHTML = Portal.html`<svg width="100%" viewBox="0 0 ${W} ${H}" style="display:block;min-width:${Math.min(W, 640)}px;">${edgeSvg}${nodeSvg}</svg>`;
    if (window.PortalSVGViewport)
      window.PortalSVGViewport.attach(svgBox, { minZoom: 0.3, maxZoom: 4, exportName: 'adr-dependency-graph.svg' });
    else
      window.addEventListener(
        'DOMContentLoaded',
        () =>
          window.PortalSVGViewport &&
          window.PortalSVGViewport.attach(svgBox, { minZoom: 0.3, maxZoom: 4, exportName: 'adr-dependency-graph.svg' }),
        { once: true },
      );
  }

  document.getElementById('adr-cnt').textContent = `${nodes.length} records`;
  document.getElementById('adr-cards').innerHTML = Portal.html`${
    nodes.length
      ? Portal.html.join(
          nodes.map(
            (n) => Portal.html`
      <div class="adr-card" data-action="openInReader" data-arg="${n.path}">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;">
          <strong>${n.id}</strong>
          <span class="badge st-${n.status}">${n.status}</span>
        </div>
        <div style="font-size:13px;font-weight:600;margin-bottom:4px;">${n.title}</div>
        <div style="font-size:11px;color:var(--text-muted,#8b8b8b);line-height:1.4;">${n.summary || n.path}</div>
        <div style="font-size:10.5px;color:#38bdf8;margin-top:6px;">${n.domain}${n.date ? Portal.html`${' · '}${n.date}` : ''}</div>
      </div>
    `,
          ),
          '',
        )
      : Portal.html`<div style="font-size:12px;color:var(--text-muted,#8b8b8b);">No matching ADRs.</div>`
  }`;
}

function rbStorageKey(id) {
  return 'kp_runbook_chk_' + id;
}
function loadChecked(id) {
  try {
    return JSON.parse(localStorage.getItem(rbStorageKey(id)) || '{}');
  } catch (_) {
    return {};
  }
}
function saveChecked(id, map) {
  try {
    localStorage.setItem(rbStorageKey(id), JSON.stringify(map));
  } catch (_) {}
}

function renderRunbookDetail(rb) {
  SELECTED_RB = rb;
  document.getElementById('rb-title').textContent = rb.title;
  document.getElementById('rb-meta').textContent = `${rb.category} · ${rb.path}`;
  const state = loadChecked(rb.id);
  const steps = rb.steps || [];
  const doneCount = steps.filter((s) => (state[s.id] !== undefined ? state[s.id] : s.checked)).length;
  const pct = steps.length ? Math.round((doneCount / steps.length) * 100) : 0;
  document.getElementById('rb-prog').style.width = pct + '%';

  document.getElementById('rb-steps').innerHTML = Portal.html`${
    steps.length
      ? Portal.html.join(
          steps.map((s) => {
            const chk = state[s.id] !== undefined ? !!state[s.id] : !!s.checked;
            return Portal.html`<label class="step-row ${chk ? 'done' : ''}">
          <input type="checkbox" data-sid="${s.id}" ${chk ? 'checked' : ''}>
          <span>${s.text}</span>
        </label>`;
          }),
          '',
        )
      : Portal.html`<div style="font-size:12px;color:var(--text-muted,#8b8b8b);">No checklist steps parsed in this runbook.</div>`
  }`;

  document.querySelectorAll('#rb-steps input[type="checkbox"]').forEach((cb) => {
    cb.addEventListener('change', () => {
      const cur = loadChecked(rb.id);
      cur[cb.dataset.sid] = cb.checked;
      saveChecked(rb.id, cur);
      renderRunbookDetail(rb);
    });
  });

  const cmds = rb.commands || [];
  document.getElementById('rb-cmds').innerHTML = Portal.html`${
    cmds.length
      ? Portal.html`<h3 style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:var(--text-muted,#8b8b8b);margin-top:14px;">Diagnostic / Ops Commands</h3>${Portal.html.join(
          cmds.map(
            (c, idx) =>
              Portal.html`<div class="cmd-box"><button class="copy-btn" type="button" data-ci="${idx}">Copy</button>${c}</div>`,
          ),
          '',
        )}`
      : ''
  }`;

  document.querySelectorAll('#rb-cmds .copy-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const text = cmds[Number(btn.dataset.ci)] || '';
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).catch(() => {});
      btn.textContent = 'Copied!';
      setTimeout(() => {
        btn.textContent = 'Copy';
      }, 1400);
    });
  });
}

function renderRunbooks() {
  const rbs = (DATA && DATA.runbooks) || [];
  const list = document.getElementById('rb-list');
  if (!rbs.length) {
    list.innerHTML =
      '<div style="font-size:12px;color:var(--text-muted,#8b8b8b);">No runbooks found in docs/runbooks/ or docs/ops/.</div>';
    return;
  }
  list.innerHTML = Portal.html.join(
    rbs.map(
      (r, i) => Portal.html`
    <div class="rb-item ${SELECTED_RB && SELECTED_RB.id === r.id ? 'active' : ''}" data-ri="${i}">
      <div style="font-size:12.5px;font-weight:700;">${r.title}</div>
      <div style="font-size:11px;color:var(--text-muted,#8b8b8b);margin-top:2px;">${r.category} · ${r.step_count} steps</div>
    </div>
  `,
    ),
    '',
  );
  list.querySelectorAll('.rb-item').forEach((el) => {
    el.addEventListener('click', () => {
      renderRunbookDetail(rbs[Number(el.dataset.ri)]);
      renderRunbooks();
    });
  });
  if (!SELECTED_RB && rbs.length) renderRunbookDetail(rbs[0]);
}

function render(d) {
  DATA = d;
  const s = d.summary || {};
  document.getElementById('hub-kpis').innerHTML = Portal.html.join(
    [
      { v: s.total_adrs ?? 0, l: 'Total ADRs', col: '#38bdf8' },
      { v: s.accepted_count ?? 0, l: 'Accepted', col: '#34d399' },
      { v: s.proposed_count ?? 0, l: 'Proposed / Draft', col: '#fbbf24' },
      { v: s.superseded_count ?? 0, l: 'Superseded', col: '#9ca3af' },
      { v: s.edges_count ?? 0, l: 'ADR Links', col: '#c084fc' },
      { v: s.total_runbooks ?? 0, l: 'Runbooks', col: '#38bdf8' },
    ].map(
      (k) =>
        Portal.html`<div class="kpi"><div class="kpi-v" style="color:${k.col};">${k.v}</div><div class="kpi-l">${k.l}</div></div>`,
    ),
    '',
  );
  renderAdrGraphAndCards();
  renderRunbooks();
}

async function init() {
  if (window.ADR_GRAPH && window.ADR_GRAPH.summary) {
    render(window.ADR_GRAPH);
    return;
  }
  for (const u of ['/api/adr-graph', '../data/adr-graph.json']) {
    try {
      const r = await fetch(u);
      if (r.ok) {
        const j = await r.json();
        if (j && j.summary) {
          render(j);
          return;
        }
      }
    } catch (_) {}
  }
}

document.getElementById('tab-adr').addEventListener('click', () => {
  document.getElementById('tab-adr').classList.add('active');
  document.getElementById('tab-rb').classList.remove('active');
  document.getElementById('panel-adr').classList.remove('hidden');
  document.getElementById('panel-rb').classList.add('hidden');
});
document.getElementById('tab-rb').addEventListener('click', () => {
  document.getElementById('tab-rb').classList.add('active');
  document.getElementById('tab-adr').classList.remove('active');
  document.getElementById('panel-rb').classList.remove('hidden');
  document.getElementById('panel-adr').classList.add('hidden');
});
document.getElementById('adr-search').addEventListener('input', renderAdrGraphAndCards);
document.querySelectorAll('#status-filters .pill').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#status-filters .pill').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    STATUS_FILTER = btn.dataset.st || 'all';
    renderAdrGraphAndCards();
  });
});
document.getElementById('rb-reset').addEventListener('click', () => {
  if (!SELECTED_RB) return;
  saveChecked(SELECTED_RB.id, {});
  renderRunbookDetail(SELECTED_RB);
});

init();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
