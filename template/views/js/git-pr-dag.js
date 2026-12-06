let DATA = null;
let STATUS_FILTER = 'all';

function ciColor(st) {
  if (st === 'green' || st === 'active') return '#34d399';
  if (st === 'red' || st === 'stale') return '#ef4444';
  if (st === 'pending') return '#fbbf24';
  if (st === 'draft' || st === 'merged') return '#9ca3af';
  return '#38bdf8';
}

function renderDag(d) {
  const box = document.getElementById('dag-svg');
  box.innerHTML = '';
  const nodes = d.nodes || [];
  const edges = d.edges || [];
  document.getElementById('dag-mode').textContent =
    d.open_prs && d.open_prs.length
      ? `${d.open_prs.length} Open PRs (gh live)`
      : `Offline Local Branch Topology (${nodes.length} nodes)`;

  if (!nodes.length) {
    box.innerHTML =
      '<div style="padding:24px;font-size:12px;color:#8b8b8b;">No git branches or open PRs detected.</div>';
    return;
  }

  const byDepth = {};
  nodes.forEach((n) => {
    const dp = n.depth || 0;
    (byDepth[dp] = byDepth[dp] || []).push(n);
  });
  const depths = Object.keys(byDepth)
    .map(Number)
    .sort((a, b) => a - b);
  const colW = 210,
    rowH = 44,
    padX = 20,
    padY = 20;
  const maxRows = Math.max(...depths.map((dp) => byDepth[dp].length), 1);
  const W = Math.max(640, depths.length * colW + 40);
  const H = Math.max(190, maxRows * rowH + 40);

  const pos = {};
  depths.forEach((dp, ci) => {
    byDepth[dp].forEach((n, ri) => {
      pos[n.id] = { x: padX + ci * colW, y: padY + ri * rowH, node: n };
    });
  });

  const edgePaths = Portal.html.join(
    edges.map((e) => {
      const s = pos[e.source],
        t = pos[e.target];
      if (!s || !t) return '';
      const x1 = s.x + 172,
        y1 = s.y + 15,
        x2 = t.x,
        y2 = t.y + 15;
      const mx = (x1 + x2) / 2;
      return Portal.html`<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" fill="none" stroke="rgba(148,163,184,0.45)" stroke-width="1.6"/>`;
    }),
    '',
  );

  const nodeEls = Portal.html.join(
    nodes.map((n) => {
      const p = pos[n.id];
      if (!p) return '';
      const col = ciColor(n.ci_status);
      const lbl = (n.label || n.id).slice(0, 24);
      return Portal.html`<g transform="translate(${p.x},${p.y})">
      <rect width="172" height="30" rx="6" fill="#191919" stroke="${col}" stroke-width="1.4"/>
      <circle cx="11" cy="15" r="4" fill="${col}"/>
      <text x="21" y="19" fill="#ececec" font-size="11" font-family="Inter,system-ui,sans-serif">${lbl}</text>
    </g>`;
    }),
    '',
  );

  box.innerHTML = Portal.html`<svg width="100%" viewBox="0 0 ${W} ${H}" style="display:block;min-width:${Math.min(W, 600)}px;">${edgePaths}${nodeEls}</svg>`;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'git-pr-dag.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'git-pr-dag.svg' }),
      { once: true },
    );
}

function renderWorktrees() {
  const tbody = document.getElementById('wt-tbody');
  const q = (document.getElementById('wt-search').value || '').trim().toLowerCase();
  const rows = ((DATA && DATA.worktrees) || []).filter((w) => {
    if (STATUS_FILTER !== 'all' && w.status !== STATUS_FILTER) return false;
    if (q && !`${w.name} ${w.branch} ${w.head} ${w.status}`.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!rows.length) {
    tbody.innerHTML =
      '<tr><td colspan="6" style="color:var(--text-muted,#8b8b8b);text-align:center;padding:18px;">No matching worktrees.</td></tr>';
    return;
  }
  tbody.innerHTML = Portal.html.join(
    rows.map(
      (w) => Portal.html`
    <tr>
      <td><strong>${w.name}</strong>${w.is_primary ? Portal.html` <span class="badge st-locked">primary</span>` : ''}</td>
      <td><code>${w.branch}</code></td>
      <td><code>${w.head || '-'}</code></td>
      <td><span class="badge st-${w.status}">${w.status}</span></td>
      <td>${w.modified_files ?? 0}</td>
      <td>${w.age_days == null ? '-' : w.age_days}</td>
    </tr>
  `,
    ),
    '',
  );
}

function render(d) {
  DATA = d;
  const s = d.summary || {};
  document.getElementById('gd-sub').textContent =
    `Default branch: ${d.default_branch || 'main'} · Current: ${d.current_branch || '-'} (${d.head_sha || '-'})`;

  document.getElementById('gd-kpis').innerHTML = Portal.html.join(
    [
      { v: s.total_worktrees ?? 0, l: 'Total Worktrees', col: '#38bdf8' },
      { v: s.clean_worktrees ?? 0, l: 'Clean', col: '#34d399' },
      { v: s.dirty_worktrees ?? 0, l: 'Dirty', col: (s.dirty_worktrees || 0) > 0 ? '#fbbf24' : '#34d399' },
      { v: s.detached_worktrees ?? 0, l: 'Detached', col: '#c084fc' },
      { v: s.stale_worktrees ?? 0, l: 'Stale (>14d)', col: (s.stale_worktrees || 0) > 0 ? '#ef4444' : '#34d399' },
      { v: s.open_prs_count ?? 0, l: 'Open PRs', col: '#38bdf8' },
      { v: s.stacked_chains_count ?? 0, l: 'Stacked Chains', col: '#fbbf24' },
      { v: s.workflows_count ?? 0, l: 'CI Workflows', col: '#ececec' },
    ].map(
      (k) =>
        Portal.html`<div class="kpi"><div class="kpi-v" style="color:${k.col};">${k.v}</div><div class="kpi-l">${k.l}</div></div>`,
    ),
    '',
  );

  renderDag(d);
  renderWorktrees();

  const mo = d.merge_order || [];
  document.getElementById('merge-cnt').textContent = `${mo.length} steps`;
  document.getElementById('merge-list').innerHTML = Portal.html`${
    mo.length
      ? Portal.html.join(
          mo.map(
            (m) =>
              Portal.html`<div class="merge-item"><strong>${m.step}. #${m.pr_number}</strong> ${m.title}<div style="font-size:11px;color:var(--text-muted,#8b8b8b);margin-top:3px;"><code>${m.head}</code> → <code>${m.base}</code> · CI: <strong style="color:${ciColor(m.ci_status)};">${m.ci_status}</strong></div></div>`,
          ),
          '',
        )
      : Portal.html`<div style="font-size:12px;color:var(--text-muted,#8b8b8b);">No open stacked PRs (offline or zero open PRs). Local branches are shown in the DAG.</div>`
  }`;

  const wfs = d.workflows || [];
  document.getElementById('wf-cnt').textContent = `${wfs.length} workflows`;
  document.getElementById('wf-list').innerHTML = Portal.html`${
    wfs.length
      ? Portal.html.join(
          wfs.map(
            (wf) =>
              Portal.html`<div class="wf-chip"><strong>${wf.name}</strong><div style="font-size:10.5px;color:var(--text-muted,#8b8b8b);margin-top:2px;">${wf.file} · ${(wf.triggers || []).join(', ') || 'manual'}</div></div>`,
          ),
          '',
        )
      : Portal.html`<div style="font-size:12px;color:var(--text-muted,#8b8b8b);">No .github/workflows/*.yml detected.</div>`
  }`;
}

async function loadData(refresh) {
  if (!refresh && window.GIT_DAG && window.GIT_DAG.summary) {
    render(window.GIT_DAG);
    return;
  }
  const urls = refresh ? ['/api/git-dag?refresh=1'] : ['/api/git-dag', '../data/git-dag.json'];
  for (const u of urls) {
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

document.getElementById('wt-search').addEventListener('input', renderWorktrees);
document.querySelectorAll('#wt-filters .pill').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#wt-filters .pill').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    STATUS_FILTER = btn.dataset.st || 'all';
    renderWorktrees();
  });
});
document.getElementById('btn-refresh').addEventListener('click', () => loadData(true));
loadData(false);
