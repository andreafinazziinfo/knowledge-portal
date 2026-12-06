let CG = { summary: {}, chains: [] };
let selectedIdx = 0;

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

function renderSidebar() {
  const q = (document.getElementById('cg-search').value || '').trim().toLowerCase();
  const list = document.getElementById('chainList');
  const items = (CG.chains || [])
    .map((c, idx) => ({ c, idx }))
    .filter(({ c }) => {
      if (!q) return true;
      return `${c.label} ${c.file} ${(c.db_tables || []).join(' ')}`.toLowerCase().includes(q);
    });
  if (!items.length) {
    list.innerHTML = '<div style="color:#a1a1aa;padding:12px;font-size:12px;">No matching call chains.</div>';
    return;
  }
  list.innerHTML = Portal.html.join(
    items.map(
      ({ c, idx }) => Portal.html`
    <div class="chain-item ${idx === selectedIdx ? 'active' : ''}" role="button" tabindex="0" data-action="selectChain" data-arg="${idx}">
      <div class="chain-lbl">${c.label}</div>
      <div class="chain-meta">${c.steps.length} hops · ${(c.db_tables || []).length} DB tables · ${c.file}</div>
    </div>
  `,
    ),
    '',
  );
}

function selectChain(idx) {
  selectedIdx = idx;
  renderSidebar();
  const c = (CG.chains || [])[idx];
  const stage = document.getElementById('chainStage');
  if (!c) return;

  const stepsHtml = Portal.html.join(
    (c.steps || []).map(
      (st, i) => Portal.html`
    <div class="step-card" style="margin-left:${Math.min(3, st.depth) * 22}px;" data-action="openInReader" data-arg="${st.file}">
      <div class="step-top">
        <div>
          <span class="depth-pill d${Math.min(3, st.depth)}">d=${st.depth}</span>
          <strong style="margin-left:8px;font-family:ui-monospace,monospace;">${st.qname}</strong>
        </div>
        <span style="font-size:11px;color:#38bdf8;font-family:ui-monospace,monospace;">${st.file}:${st.line}</span>
      </div>
      <div style="font-size:11px;color:#9ca3af;margin-top:6px;font-family:ui-monospace,monospace;">${st.signature}</div>
      ${
        (st.db_tables || []).length
          ? Portal.html`<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;">${Portal.html.join(
              st.db_tables.map((t) => Portal.html`<span class="db-pill">🗄️ ${t}</span>`),
              '',
            )}</div>`
          : ''
      }
    </div>
  `,
    ),
    '',
  );

  stage.innerHTML = Portal.html`
    <div style="margin-bottom:14px;">
      <h2 style="font-size:16px;color:#fff;">${c.label}</h2>
      <div style="font-size:12px;color:#9ca3af;margin-top:4px;">Entry: <code>${c.file}:${c.line}</code> · Hops: <strong>${c.steps.length}</strong> · Touched DB Tables: ${
        (c.db_tables || []).length
          ? Portal.html.join(
              c.db_tables.map((t) => Portal.html`<code>${t}</code>`),
              ', ',
            )
          : 'none'
      }</div>
    </div>
    <div class="svg-box" id="seq-svg"></div>
    ${stepsHtml}
  `;

  // Render D3 horizontal sequence lane diagram
  if (typeof d3 !== 'undefined' && c.steps.length) {
    const W = Math.max(640, c.steps.length * 145),
      H = 120;
    const svg = d3.select('#seq-svg').append('svg').attr('width', W).attr('height', H);
    const colors = ['#38bdf8', '#34d399', '#fbbf24', '#c084fc'];
    c.steps.forEach((st, i) => {
      const x = 16 + i * 142;
      if (i > 0) {
        svg
          .append('line')
          .attr('x1', x - 20)
          .attr('y1', 56)
          .attr('x2', x)
          .attr('y2', 56)
          .attr('stroke', '#525252')
          .attr('stroke-width', 1.8);
      }
      const g = svg
        .append('g')
        .attr('transform', `translate(${x},22)`)
        .style('cursor', 'pointer')
        .on('click', () => openInReader(st.file));
      g.append('rect')
        .attr('width', 122)
        .attr('height', 68)
        .attr('rx', 8)
        .attr('fill', '#191919')
        .attr('stroke', colors[Math.min(3, st.depth)])
        .attr('stroke-width', 1.6);
      g.append('text')
        .attr('x', 8)
        .attr('y', 20)
        .attr('fill', colors[Math.min(3, st.depth)])
        .attr('font-size', 10)
        .attr('font-weight', 700)
        .text(`d=${st.depth}`);
      g.append('text')
        .attr('x', 8)
        .attr('y', 38)
        .attr('fill', '#fff')
        .attr('font-size', 11)
        .attr('font-weight', 600)
        .text(st.qname.slice(0, 16));
      g.append('text')
        .attr('x', 8)
        .attr('y', 55)
        .attr('fill', '#9ca3af')
        .attr('font-size', 9)
        .text(st.file.split('/').pop().slice(0, 18));
    });
  }
}

async function init() {
  let loaded = window.CALL_GRAPH || null;
  if (!loaded) {
    for (const url of ['/api/call-graph', '../data/call-graph.json', 'data/call-graph.json']) {
      try {
        const r = await fetch(url);
        if (r.ok) {
          const j = await r.json();
          if (j && Array.isArray(j.chains)) {
            loaded = j;
            break;
          }
        }
      } catch (_) {}
    }
  }
  if (loaded) CG = loaded;
  const s = CG.summary || {};
  document.getElementById('cg-badge').textContent =
    `${s.total_symbols ?? 0} SYMBOLS · ${s.total_call_edges ?? 0} CALL EDGES · ${(CG.chains || []).length} CHAINS`;
  renderSidebar();
  if ((CG.chains || []).length) selectChain(0);
}
init();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));

document.getElementById('cg-search').addEventListener('input', (ev) => renderSidebar());
Portal.actions.register('selectChain', (a) => selectChain(Number(a)));
