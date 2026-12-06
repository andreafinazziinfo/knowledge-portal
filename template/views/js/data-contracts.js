let DC = {
  summary: {},
  pydantic_models: [],
  ts_types: [],
  matched_schemas: [],
  schema_drift: [],
  untyped_routes: [],
  error_taxonomy: {},
  db_rw_matrix: [],
};
let RM = { summary: {}, modes: [], feature_flags: [] };
let activeTab = 'drift';

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p.split(':')[0] }, '*');
    } catch (_) {}
}
function setTab(t) {
  activeTab = t;
  document.querySelectorAll('.chip[data-tab]').forEach((el) => el.classList.toggle('active', el.dataset.tab === t));
  render();
}

function renderKpis() {
  const s = DC.summary || {};
  const rs = RM.summary || {};
  const items = [
    { v: s.pydantic_models_count ?? 0, l: 'Pydantic Models' },
    { v: s.ts_types_count ?? 0, l: 'TypeScript Types' },
    { v: s.schema_drift_count ?? 0, l: 'Schema Drifts', c: (s.schema_drift_count || 0) > 0 ? '#fbbf24' : '#34d399' },
    { v: `${s.untyped_routes_count ?? 0} (${s.untyped_routes_pct ?? 0}%)`, l: 'Untyped Routes' },
    { v: `${s.http_exceptions_count ?? 0} / ${s.custom_exceptions_count ?? 0}`, l: 'HTTP / Custom Errors' },
    { v: s.db_rw_tables_count ?? 0, l: 'DB R/W Tables' },
    { v: `${rs.modes_detected_count ?? 0}/${rs.modes_count ?? 5}`, l: 'Runtime Modes' },
    { v: rs.feature_flags_count ?? 0, l: 'Feature Flags' },
  ];
  document.getElementById('dc-kpis').innerHTML = Portal.html.join(
    items.map(
      (i) =>
        Portal.html`<div class="kpi"><div class="kpi-v" style="${i.c ? Portal.html`${'color:'}${i.c}` : ''}">${i.v}</div><div class="kpi-l">${i.l}</div></div>`,
    ),
    '',
  );
  document.getElementById('dc-ts').textContent = DC.generated_at
    ? `Updated ${DC.generated_at.slice(0, 19).replace('T', ' ')} UTC`
    : '';
}

function renderSankey(q) {
  const box = document.getElementById('dc-sankey-svg');
  if (!box) return;
  const matched = (DC.matched_schemas || []).filter((m) => !q || JSON.stringify(m).toLowerCase().includes(q));
  const drifts = (DC.schema_drift || []).filter((d) => !q || JSON.stringify(d).toLowerCase().includes(q));
  const dbRows = (DC.db_rw_matrix || []).filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q));
  const rows = [];
  const seen = new Set();
  drifts.slice(0, 10).forEach((d) => {
    const key = (d.pydantic_model || '') + '->' + (d.ts_type || '');
    if (!seen.has(key)) {
      seen.add(key);
      rows.push({
        left: d.pydantic_model || 'Schema',
        mid:
          'DRIFT (' +
          ((d.missing_in_ts || []).length + (d.missing_in_py || []).length + (d.type_mismatches || []).length) +
          ')',
        right: d.ts_type || 'TS Type',
        drift: true,
      });
    }
  });
  matched.slice(0, 12).forEach((m) => {
    const key = (m.pydantic_model || '') + '->' + (m.ts_type || '');
    if (!seen.has(key) && rows.length < 16) {
      seen.add(key);
      const isDrift = m.status && m.status !== 'SYNCED';
      rows.push({
        left: m.pydantic_model || 'Schema',
        mid: isDrift ? 'API (DRIFT)' : 'API (SYNCED)',
        right: m.ts_type || 'TS Type',
        drift: isDrift,
      });
    }
  });
  if (!rows.length && dbRows.length) {
    dbRows.slice(0, 10).forEach((r) => {
      rows.push({
        left: r.model || r.file || 'Backend Model',
        mid: (r.reads || 0) + 'R / ' + (r.writes || 0) + 'W',
        right: r.table || 'SQL Table',
        drift: false,
      });
    });
  }
  const W = 960;
  const rowH = 32;
  const H = Math.max(180, 56 + Math.max(1, rows.length) * rowH);
  let svg = Portal.html`<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="display:block;">`;
  svg = Portal.html`${svg}<text x="24" y="24" fill="#94a3b8" font-size="11" font-weight="700">PYDANTIC / PROTO</text>`;
  svg = Portal.html`${svg}<text x="410" y="24" fill="#94a3b8" font-size="11" font-weight="700">API CONTRACT</text>`;
  svg = Portal.html`${svg}<text x="720" y="24" fill="#94a3b8" font-size="11" font-weight="700">TS / SQL TARGET</text>`;
  if (!rows.length) {
    svg = Portal.html`${svg}<rect x="24" y="54" width="912" height="72" rx="8" fill="rgba(16,185,129,0.08)" stroke="#10b981" stroke-dasharray="4,4"/>`;
    svg = Portal.html`${svg}<text x="480" y="95" text-anchor="middle" fill="#94a3b8" font-size="13">0 schema drift pairs in current filter — Pydantic/Proto ↔ API ↔ TS/SQL aligned</text>`;
  } else {
    rows.forEach((r, idx) => {
      const y = 44 + idx * rowH;
      const cy = y + 12;
      const col = r.drift ? '#ef4444' : '#10b981';
      const dash = r.drift ? ' stroke-dasharray="6,4"' : '';
      svg = Portal.html`${svg}${Portal.html`<path d="M 254 ${cy} C 315 ${cy}, 335 ${cy}, 396 ${cy}" fill="none" stroke="${col}" stroke-width="2"${dash} stroke-opacity="0.85"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<path d="M 556 ${cy} C 620 ${cy}, 645 ${cy}, 706 ${cy}" fill="none" stroke="${col}" stroke-width="2"${dash} stroke-opacity="0.85"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<rect x="24" y="${y}" width="230" height="24" rx="5" fill="rgba(56,189,248,0.12)" stroke="#38bdf8" stroke-opacity="0.5"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="32" y="${y + 16}" fill="#e2e8f0" font-size="11" font-family="ui-monospace,monospace">${String(r.left).slice(0, 28)}</text>`}`;
      svg = Portal.html`${svg}${Portal.html`<rect x="396" y="${y}" width="160" height="24" rx="5" fill="${r.drift ? 'rgba(239,68,68,0.15)' : 'rgba(16,185,129,0.15)'}" stroke="${col}" stroke-opacity="0.65"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="476" y="${y + 16}" text-anchor="middle" fill="${col}" font-size="10.5" font-weight="700">${String(r.mid).slice(0, 20)}</text>`}`;
      svg = Portal.html`${svg}${Portal.html`<rect x="706" y="${y}" width="230" height="24" rx="5" fill="rgba(168,85,247,0.12)" stroke="#a855f7" stroke-opacity="0.5"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="714" y="${y + 16}" fill="#e2e8f0" font-size="11" font-family="ui-monospace,monospace">${String(r.right).slice(0, 28)}</text>`}`;
    });
  }
  svg = Portal.html`${svg}</svg>`;
  box.innerHTML = Portal.html`${svg}`;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'data-contracts-sankey.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'data-contracts-sankey.svg' }),
      { once: true },
    );
}

function render() {
  const q = (document.getElementById('dc-q').value || '').trim().toLowerCase();
  renderSankey(q);
  const box = document.getElementById('dc-content');

  if (activeTab === 'drift') {
    const drifts = (DC.schema_drift || []).filter((d) => !q || JSON.stringify(d).toLowerCase().includes(q));
    const untyped = (DC.untyped_routes || []).filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q));
    box.innerHTML = Portal.html`
      <div class="panel" style="padding:0;overflow:hidden;">
        <table>
          <thead><tr><th>Pydantic Model</th><th>TypeScript Type</th><th>Missing in TS</th><th>Missing in Py</th><th>Type Mismatches</th></tr></thead>
          <tbody>
            ${
              drifts.length
                ? Portal.html.join(
                    drifts.slice(0, 150).map(
                      (d) => Portal.html`
              <tr>
                <td><strong>${d.pydantic_model}</strong><br><span class="link" data-action="openInReader" data-arg="${d.pydantic_file}">${d.pydantic_file}</span></td>
                <td><strong>${d.ts_type}</strong><br><span class="link" data-action="openInReader" data-arg="${d.ts_file}">${d.ts_file}</span></td>
                <td>${
                  Portal.html.join(
                    (d.missing_in_ts || []).map((f) => Portal.html`<span class="pill">${f}</span>`),
                    '',
                  ) || '—'
                }</td>
                <td>${
                  Portal.html.join(
                    (d.missing_in_py || []).map((f) => Portal.html`<span class="pill">${f}</span>`),
                    '',
                  ) || '—'
                }</td>
                <td>${
                  Portal.html.join(
                    (d.type_mismatches || []).map(
                      (m) => Portal.html`<span class="badge b-err">${m.field}: ${m.py_type} ≠ ${m.ts_type}</span>`,
                    ),
                    ' ',
                  ) || '—'
                }</td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="5" class="empty">No schema drift detected.</td></tr>`
            }
          </tbody>
        </table>
      </div>
      <div class="panel" style="padding:0;overflow:hidden;">
        <div style="padding:10px 14px;border-bottom:1px solid #262626;font-size:12px;font-weight:700;">Untyped / Generic API Routes (${untyped.length})</div>
        <table>
          <thead><tr><th>Method</th><th>Path</th><th>Handler</th><th>Reason</th><th>File</th></tr></thead>
          <tbody>
            ${
              untyped.length
                ? Portal.html.join(
                    untyped.slice(0, 120).map(
                      (r) => Portal.html`
              <tr>
                <td><span class="badge b-info">${r.method}</span></td>
                <td style="font-family:ui-monospace,monospace;">${r.path}</td>
                <td>${r.handler}</td>
                <td><span class="badge b-warn">${r.reason}</span></td>
                <td><span class="link" data-action="openInReader" data-arg="${r.file}">${r.file}:${r.line}</span></td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="5" class="empty">All scanned routes declare typed response models.</td></tr>`
            }
          </tbody>
        </table>
      </div>`;
    return;
  }

  if (activeTab === 'schemas') {
    const matched = (DC.matched_schemas || []).filter((m) => !q || JSON.stringify(m).toLowerCase().includes(q));
    box.innerHTML = Portal.html`
      <div class="panel" style="padding:0;overflow:hidden;">
        <table>
          <thead><tr><th>Status</th><th>Pydantic Model</th><th>TypeScript Type</th><th>Drift Summary</th></tr></thead>
          <tbody>
            ${
              matched.length
                ? Portal.html.join(
                    matched.slice(0, 200).map(
                      (m) => Portal.html`
              <tr>
                <td><span class="badge ${m.status === 'SYNCED' ? 'b-ok' : 'b-warn'}">${m.status}</span></td>
                <td><strong>${m.pydantic_model}</strong> <span class="link" data-action="openInReader" data-arg="${m.pydantic_file}">${m.pydantic_file}</span></td>
                <td><strong>${m.ts_type}</strong> <span class="link" data-action="openInReader" data-arg="${m.ts_file}">${m.ts_file}</span></td>
                <td>${m.status === 'SYNCED' ? 'Exact field parity' : `-${(m.missing_in_ts || []).length} TS / -${(m.missing_in_py || []).length} Py / ${(m.type_mismatches || []).length} type`}</td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="4" class="empty">No matched Pydantic ↔ TypeScript pairs for current filter.</td></tr>`
            }
          </tbody>
        </table>
      </div>`;
    return;
  }

  if (activeTab === 'errors') {
    const err = DC.error_taxonomy || {};
    const httpEx = (err.http_exceptions || []).filter((e) => !q || JSON.stringify(e).toLowerCase().includes(q));
    const customEx = (err.custom_exceptions || []).filter((e) => !q || JSON.stringify(e).toLowerCase().includes(q));
    box.innerHTML = Portal.html`
      <div class="panel" style="padding:0;overflow:hidden;">
        <div style="padding:10px 14px;border-bottom:1px solid #262626;font-size:12px;font-weight:700;">HTTPException Calls (${httpEx.length})</div>
        <table>
          <thead><tr><th>Status</th><th>Detail</th><th>Function</th><th>Location</th></tr></thead>
          <tbody>
            ${
              httpEx.length
                ? Portal.html.join(
                    httpEx.slice(0, 150).map(
                      (e) => Portal.html`
              <tr>
                <td><span class="badge ${e.status_code >= 500 ? 'b-err' : 'b-warn'}">${e.status_code}</span></td>
                <td>${e.detail || '—'}</td>
                <td style="font-family:ui-monospace,monospace;">${e.function}</td>
                <td><span class="link" data-action="openInReader" data-arg="${e.file}">${e.file}:${e.line}</span></td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="4" class="empty">No HTTPException calls found.</td></tr>`
            }
          </tbody>
        </table>
      </div>
      <div class="panel" style="padding:0;overflow:hidden;">
        <div style="padding:10px 14px;border-bottom:1px solid #262626;font-size:12px;font-weight:700;">Custom Exception Classes (${customEx.length})</div>
        <table>
          <thead><tr><th>Class</th><th>Bases</th><th>Docstring</th><th>Location</th></tr></thead>
          <tbody>
            ${
              customEx.length
                ? Portal.html.join(
                    customEx.slice(0, 120).map(
                      (c) => Portal.html`
              <tr>
                <td><strong>${c.name}</strong></td>
                <td>${Portal.html.join(
                  (c.bases || []).map((b) => Portal.html`<span class="pill">${b}</span>`),
                  '',
                )}</td>
                <td>${c.docstring || '—'}</td>
                <td><span class="link" data-action="openInReader" data-arg="${c.file}">${c.file}:${c.line}</span></td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="4" class="empty">No custom exception classes found.</td></tr>`
            }
          </tbody>
        </table>
      </div>`;
    return;
  }

  if (activeTab === 'db_rw') {
    const rows = (DC.db_rw_matrix || []).filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q));
    box.innerHTML = Portal.html`
      <div class="panel" style="padding:0;overflow:hidden;">
        <table>
          <thead><tr><th>Table</th><th>Readers</th><th>Writers</th><th>Migrations</th></tr></thead>
          <tbody>
            ${
              rows.length
                ? Portal.html.join(
                    rows.map(
                      (r) => Portal.html`
              <tr>
                <td><strong>${r.table}</strong> ${r.is_orphan ? Portal.html`<span class="badge b-warn">ORPHAN</span>` : ''}</td>
                <td>${
                  Portal.html.join(
                    (r.readers || [])
                      .slice(0, 6)
                      .map(
                        (x) =>
                          Portal.html`<span class="pill link" data-action="openInReader" data-arg="${x}">${x}</span>`,
                      ),
                    '',
                  ) || '—'
                }</td>
                <td>${
                  Portal.html.join(
                    (r.writers || [])
                      .slice(0, 6)
                      .map(
                        (x) =>
                          Portal.html`<span class="pill link" data-action="openInReader" data-arg="${x}">${x}</span>`,
                      ),
                    '',
                  ) || '—'
                }</td>
                <td>${
                  Portal.html.join(
                    (r.migrations || []).slice(0, 4).map((x) => Portal.html`<span class="pill">${x}</span>`),
                    '',
                  ) || '—'
                }</td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="4" class="empty">No DB tables indexed yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>`;
    return;
  }

  if (activeTab === 'modes') {
    const modes = (RM.modes || []).filter((m) => !q || JSON.stringify(m).toLowerCase().includes(q));
    const flags = (RM.feature_flags || []).filter((f) => !q || JSON.stringify(f).toLowerCase().includes(q));
    box.innerHTML = Portal.html`
      <div class="modes-grid" style="margin-bottom:16px;">
        ${Portal.html.join(
          modes.map(
            (m) => Portal.html`
          <div class="mode-card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <strong style="font-size:14px;">${m.label}</strong>
              <span class="badge ${m.risk_level === 'CRITICAL' ? 'b-err' : m.risk_level === 'HIGH' ? 'b-warn' : 'b-ok'}">${m.risk_level}</span>
            </div>
            <div style="font-size:11px;color:#9ca3af;margin-bottom:8px;">Services: ${Portal.html.join(
              (m.required_services || []).map((s) => Portal.html`<span class="pill">${s}</span>`),
              '',
            )}</div>
            <div style="font-size:11px;color:#9ca3af;margin-bottom:8px;">Guards (${m.active_guards_detected_count}/${(m.active_guards || []).length}): ${Portal.html.join(
              (m.active_guards || []).map(
                (g) =>
                  Portal.html`<span class="badge ${g.detected_in_code ? 'b-ok' : 'b-warn'}" style="margin:2px;">${g.guard}</span>`,
              ),
              '',
            )}</div>
            <div style="font-size:11px;color:#9ca3af;">Env Vars: ${
              Portal.html.join(
                (m.controlling_env_vars || []).slice(0, 6).map((v) => Portal.html`<span class="pill">${v.name}</span>`),
                '',
              ) || '—'
            }</div>
          </div>`,
          ),
          '',
        )}
      </div>
      <div class="panel" style="padding:0;overflow:hidden;">
        <div style="padding:10px 14px;border-bottom:1px solid #262626;font-size:12px;font-weight:700;">Feature Flags &amp; Mode Env Vars (${flags.length})</div>
        <table>
          <thead><tr><th>Env Var</th><th>Default (Sanitized)</th><th>Referenced In</th></tr></thead>
          <tbody>
            ${
              flags.length
                ? Portal.html.join(
                    flags.slice(0, 120).map(
                      (f) => Portal.html`
              <tr>
                <td style="font-family:ui-monospace,monospace;font-weight:600;">${f.name}</td>
                <td><span class="pill">${f.default || '—'}</span></td>
                <td>${Portal.html.join(
                  (f.files || [])
                    .slice(0, 4)
                    .map((p) => Portal.html`<span class="link" data-action="openInReader" data-arg="${p}">${p}</span>`),
                  ', ',
                )}</td>
              </tr>`,
                    ),
                    '',
                  )
                : Portal.html`<tr><td colspan="3" class="empty">No feature flags detected.</td></tr>`
            }
          </tbody>
        </table>
      </div>`;
  }
}

async function boot() {
  try {
    const [r1, r2] = await Promise.all([
      fetch('../data/data-contracts.json', { cache: 'no-store' }).catch(() => null),
      fetch('../data/runtime-modes.json', { cache: 'no-store' }).catch(() => null),
    ]);
    if (r1 && r1.ok) DC = await r1.json();
    else if (window.DATA_CONTRACTS_DATA) DC = window.DATA_CONTRACTS_DATA;
    if (r2 && r2.ok) RM = await r2.json();
    else if (window.RUNTIME_MODES_DATA) RM = window.RUNTIME_MODES_DATA;
  } catch (_) {
    if (window.DATA_CONTRACTS_DATA) DC = window.DATA_CONTRACTS_DATA;
    if (window.RUNTIME_MODES_DATA) RM = window.RUNTIME_MODES_DATA;
  }
  renderKpis();
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('setTab', (a, el) => setTab(a, el));

document.getElementById('dc-q').addEventListener('input', (ev) => render());
