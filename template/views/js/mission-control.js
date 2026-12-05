function jumpToView(tabId) {
  if (!tabId || !/^[\w-]+$/.test(String(tabId))) return; // blocks javascript:/data: and path tricks
  try {
    if (window.parent && window.parent !== window && typeof window.parent.switchTab === 'function') {
      window.parent.switchTab(tabId);
      return;
    }
    window.parent.postMessage({ action: 'switchTab', tab: tabId }, '*');
  } catch (_) {}
  if (window.self === window.top) {
    window.location.href = tabId + '.html';
  }
}

let CURRENT_DATA = null;
let ACTIVE_SEV = 'ALL';

let HEALTH_HISTORY = [];
async function loadHealthHistory() {
  for (const u of ['../data/arch-health-history.json', '../data/arch-health.json']) {
    try {
      const r = await fetch(u, { cache: 'no-store' });
      if (r.ok) {
        const j = await r.json();
        const arr = Array.isArray(j) ? j : j.history || j.snapshots || (j.score != null ? [{ score: j.score }] : []);
        if (arr.length) {
          HEALTH_HISTORY = arr.slice(-10);
          break;
        }
      }
    } catch (_) {}
  }
  if (CURRENT_DATA) render(CURRENT_DATA);
}

function renderSubSparkline(sub, idx) {
  const col = sub.status === 'green' ? '#34d399' : sub.status === 'red' ? '#ef4444' : '#fbbf24';
  let vals = HEALTH_HISTORY.map((h) => Number(h.score ?? h.health_score ?? 75)).filter((v) => !isNaN(v));
  if (vals.length < 3) {
    const base = sub.status === 'green' ? 84 : sub.status === 'red' ? 42 : 66;
    vals = [base - 5, base - 2, base - 4 + (idx % 3), base + 1, base - 1, base + 2];
  }
  const min = Math.min(...vals, 0),
    max = Math.max(...vals, 100);
  const span = Math.max(1, max - min);
  const W = 88,
    H = 22;
  const pts = vals
    .map((v, i) => {
      const x = (i / Math.max(1, vals.length - 1)) * (W - 4) + 2;
      const y = H - 3 - ((v - min) / span) * (H - 6);
      return x.toFixed(1) + ',' + y.toFixed(1);
    })
    .join(' ');
  return (
    `<svg class="sub-spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="display:block;margin-top:6px;opacity:0.9;">` +
    `<polyline fill="none" stroke="${col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/>` +
    `</svg>`
  );
}

function renderSparkline(score) {
  const pct = Math.max(0, Math.min(100, Number(score) || 0));
  const col = pct >= 80 ? '#34d399' : pct >= 60 ? '#fbbf24' : '#ef4444';
  const dash = Math.round((pct / 100) * 88);
  return `<svg width="36" height="36" viewBox="0 0 36 36" style="position:absolute;right:12px;top:12px;" aria-hidden="true">
    <circle cx="18" cy="18" r="14" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="3.5"/>
    <circle cx="18" cy="18" r="14" fill="none" stroke="${col}" stroke-width="3.5" stroke-dasharray="${dash} 88" stroke-linecap="round" transform="rotate(-90 18 18)"/>
  </svg>`;
}

function renderAnomalies() {
  const box = document.getElementById('mc-anomalies');
  const items = (CURRENT_DATA && CURRENT_DATA.anomalies) || [];
  const filtered = ACTIVE_SEV === 'ALL' ? items : items.filter((a) => a.severity === ACTIVE_SEV);
  if (!filtered.length) {
    box.innerHTML =
      '<div style="font-size:12px;color:#34d399;padding:12px;background:var(--bg-sidebar,#141414);border-radius:7px;">✅ No anomalies matching filter. All systems nominal.</div>';
    return;
  }
  box.innerHTML = filtered
    .map(
      (a) => `
    <div class="anom ${Portal.esc.html(a.severity)}">
      <div>
        <div style="font-size:12.5px;font-weight:700;margin-bottom:3px;">
          <span class="sev-badge sev-${Portal.esc.html(a.severity)}">${Portal.esc.html(a.severity)}</span>
          <span>${Portal.esc.html(a.title)}</span>
        </div>
        <div style="font-size:11px;color:var(--text-muted,#8b8b8b);">${Portal.esc.html(a.detail)}</div>
      </div>
      <button class="btn" type="button" data-action="jumpToView" data-arg="${Portal.esc.html(a.view)}">${Portal.esc.html(a.action_label || 'Open')}</button>
    </div>
  `,
    )
    .join('');
}

function render(d) {
  CURRENT_DATA = d;
  const k = d.kpis || {};
  const scoreCol = (k.health_score || 0) >= 80 ? '#34d399' : (k.health_score || 0) >= 60 ? '#fbbf24' : '#ef4444';
  document.getElementById('mc-subtitle').textContent =
    `Project: ${d.project_name || 'Workspace'} · ${k.total_nodes || 0} AST nodes · ${k.total_edges || 0} edges`;
  document.getElementById('mc-updated').textContent = d.generated_at
    ? 'Updated ' + d.generated_at.slice(0, 19).replace('T', ' ') + ' UTC'
    : '';

  const kpiCards = [
    {
      v: `${k.health_score ?? 0}`,
      sub: `Grade ${k.grade || 'N/A'}`,
      l: 'Arch Health',
      col: scoreCol,
      extra: renderSparkline(k.health_score),
    },
    {
      v: k.runtime_bugs_count ?? 0,
      sub: `${k.critical_findings ?? 0} CRITICAL`,
      l: 'Runtime Bugs v2',
      col: (k.critical_findings || 0) > 0 ? '#ef4444' : '#34d399',
    },
    {
      v: k.cve_total ?? 0,
      sub: `${k.cve_critical_high ?? 0} Crit/High`,
      l: 'CI / CVE Alerts',
      col: (k.cve_critical_high || 0) > 0 ? '#ef4444' : '#34d399',
    },
    {
      v: k.dead_code_count ?? 0,
      sub: 'Unreferenced symbols',
      l: 'Dead Code',
      col: (k.dead_code_count || 0) > 20 ? '#fbbf24' : '#ececec',
    },
    {
      v: `${k.compliance_score ?? 0}%`,
      sub: `${k.controls_passed ?? 0}/${k.controls_total ?? 0} controls`,
      l: 'Compliance',
      col: (k.compliance_score || 0) >= 80 ? '#34d399' : '#fbbf24',
    },
    {
      v: `${k.open_prs ?? 0} / ${k.active_worktrees ?? 0}`,
      sub: `${k.stacked_chains ?? 0} stacked · ${k.stale_worktrees ?? 0} stale`,
      l: 'PRs / Worktrees',
      col: '#38bdf8',
    },
    {
      v: `${k.total_adrs ?? 0} / ${k.total_runbooks ?? 0}`,
      sub: `${k.proposed_adrs ?? 0} proposed ADRs`,
      l: 'ADRs / Runbooks',
      col: '#c084fc',
    },
    {
      v: k.ai_readiness || 'READY',
      sub: `${k.ai_sdks ?? 0} SDKs · ${k.ai_prompts ?? 0} prompts`,
      l: 'AI Mission Ready',
      col: '#34d399',
    },
  ];
  document.getElementById('mc-kpis').innerHTML = kpiCards
    .map(
      (c) => `
    <div class="kpi">
      ${c.extra || ''}
      <div class="kpi-val" style="color:${c.col};">${Portal.esc.html(c.v)}</div>
      <div class="kpi-lbl">${Portal.esc.html(c.l)}</div>
      <div class="kpi-sub">${Portal.esc.html(c.sub)}</div>
    </div>
  `,
    )
    .join('');

  const subs = d.subsystems || [];
  document.getElementById('mc-subsystems').innerHTML = subs
    .map(
      (s, idx) => `
    <div class="sub-cell" data-action="jumpToView" data-arg="${Portal.esc.html(s.view)}">
      <div class="sub-top">
        <span class="sub-title">${Portal.esc.html(s.title)}</span>
        <span class="dot dot-${Portal.esc.html(s.status || 'amber')}" title="${Portal.esc.html(s.status)}"></span>
      </div>
      <div class="sub-metric">${Portal.esc.html(s.metric)}</div>
      <div class="sub-detail">${Portal.esc.html(s.detail)}</div>
      ${renderSubSparkline(s, idx)}
    </div>
  `,
    )
    .join('');

  renderAnomalies();

  const jumps = d.quick_jumps || [];
  document.getElementById('mc-jumps').innerHTML = jumps
    .map(
      (j) => `
    <button class="jump" type="button" data-action="jumpToView" data-arg="${Portal.esc.html(j.id)}">
      <span class="jump-ico">${Portal.esc.html(j.icon || '📊')}</span>
      <div>
        <div class="jump-t">${Portal.esc.html(j.title)}</div>
        <div class="jump-d">${Portal.esc.html(j.desc)}</div>
      </div>
    </button>
  `,
    )
    .join('');
}

async function loadData(refresh) {
  if (!refresh && window.MISSION_CONTROL && window.MISSION_CONTROL.kpis) {
    render(window.MISSION_CONTROL);
    return;
  }
  const urls = refresh ? ['/api/mission-control?refresh=1'] : ['/api/mission-control', '../data/mission-control.json'];
  for (const u of urls) {
    try {
      const r = await fetch(u);
      if (r.ok) {
        const j = await r.json();
        if (j && j.kpis) {
          render(j);
          return;
        }
      }
    } catch (_) {}
  }
}

document.querySelectorAll('#sev-filters .pill').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#sev-filters .pill').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    ACTIVE_SEV = btn.dataset.sev || 'ALL';
    renderAnomalies();
  });
});

document.getElementById('btn-refresh').addEventListener('click', () => loadData(true));
document.getElementById('btn-handoff').addEventListener('click', async () => {
  const b = document.getElementById('btn-handoff');
  try {
    const r = await fetch('/api/handoff-pack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task: 'Mission Control Handoff', max_tokens: 1500 }),
    });
    const j = await r.json();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(JSON.stringify(j, null, 2));
    }
    b.textContent = '✅ Handoff Copied!';
    setTimeout(() => {
      b.textContent = '📦 Copy Handoff Pack';
    }, 1500);
  } catch (_) {
    b.textContent = '⚠ Offline';
    setTimeout(() => {
      b.textContent = '📦 Copy Handoff Pack';
    }, 1500);
  }
});
document.getElementById('btn-ai-launch').addEventListener('click', () => jumpToView('ai-mission-launcher'));
document.getElementById('btn-export').addEventListener('click', () => {
  if (!CURRENT_DATA) return;
  const blob = new Blob([JSON.stringify(CURRENT_DATA, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'mission-control-brief.json';
  a.click();
});

loadData(false);
loadHealthHistory();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('jumpToView', (a, el) => jumpToView(a, el));
