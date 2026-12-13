let DATAOPS = null;
let ASYNC = { celery_tasks: [], beat_schedules: [] };
let DBSCHEMA = { tables: [] };

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

function render() {
  const s = (DATAOPS && DATAOPS.summary) || {};
  const tables = Array.isArray(DBSCHEMA.tables) ? DBSCHEMA.tables : Object.values(DBSCHEMA.tables || {});
  const hypertables = tables.filter((t) => t && t.is_hypertable);
  const caggs = tables.filter((t) => t && t.is_cagg);
  const feeds = (DATAOPS && DATAOPS.feeds) || [];
  const pipelines = (DATAOPS && DATAOPS.pipelines) || [];
  const ingestTasks = (ASYNC.celery_tasks || []).filter((t) =>
    /ingest|sync|refresh|backfill|seed|gap|feed|etl|import/i.test(`${t.name} ${t.function} ${t.file}`),
  );

  document.getElementById('di-ts').textContent = (DATAOPS && DATAOPS.generated_at) || ASYNC.generated_at || '';
  document.getElementById('di-kpis').innerHTML = Portal.html.join(
    [
      [feeds.length, 'Live Feeds'],
      [ingestTasks.length, 'Ingestion Workers'],
      [pipelines.length, 'ETL / SQL Pipelines'],
      [s.hypertables_count ?? hypertables.length, 'Hypertables'],
      [s.caggs_count ?? caggs.length, 'Continuous Aggs'],
      [s.total_tables ?? tables.length, 'Total DB Tables'],
    ].map(([v, l]) => Portal.html`<div class="kpi"><div class="kpi-v">${v}</div><div class="kpi-l">${l}</div></div>`),
    '',
  );

  const stages = [
    {
      title: '1. Feeds & Sources',
      color: '#38bdf8',
      items: feeds.length ? feeds.map((f) => f.provider || f.id) : ['API / File / Stream Feeds'],
    },
    {
      title: '2. Ingestion Workers',
      color: '#f59e0b',
      items: ingestTasks.length ? ingestTasks.slice(0, 6).map((t) => t.function || t.name) : ['Background Workers'],
    },
    {
      title: '3. SQL / ETL Scripts',
      color: '#a78bfa',
      items: pipelines.length ? pipelines.slice(0, 6).map((p) => p.name) : ['Schema Migrations'],
    },
    {
      title: '4. Storage & Aggregates',
      color: '#34d399',
      items: (hypertables.length ? hypertables : tables).slice(0, 6).map((t) => t.name),
    },
  ];
  const colW = 240,
    gap = 36,
    pad = 16;
  const maxRows = Math.max(2, ...stages.map((st) => st.items.length));
  const h = 58 + maxRows * 32 + 14;
  const w = pad * 2 + stages.length * colW + (stages.length - 1) * gap;
  let svg = Portal.html`<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" xmlns="http://www.w3.org/2000/svg" style="min-width:960px;">`;
  stages.forEach((st, i) => {
    const x = pad + i * (colW + gap);
    svg = Portal.html`${svg}${Portal.html`<rect x="${x}" y="8" width="${colW}" height="${h - 16}" rx="8" fill="#171717" stroke="${st.color}" stroke-opacity="0.45"/>`}`;
    svg = Portal.html`${svg}${Portal.html`<text x="${x + 10}" y="27" fill="${st.color}" font-size="11" font-weight="700">${st.title}</text>`}`;
    st.items.forEach((txt, ri) => {
      const y = 42 + ri * 32;
      const label = String(txt || '');
      const clipped = label.length > 28 ? label.slice(0, 26) + '…' : label;
      svg = Portal.html`${svg}${Portal.html`<rect x="${x + 8}" y="${y}" width="${colW - 16}" height="24" rx="5" fill="#222" stroke="${st.color}" stroke-opacity="0.35"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<text x="${x + 14}" y="${y + 15}" fill="#e5e7eb" font-size="10.5" font-family="ui-monospace,monospace">${clipped}</text>`}`;
    });
    if (i < stages.length - 1) {
      const ax1 = x + colW,
        ax2 = x + colW + gap,
        ay = Math.round(h / 2);
      svg = Portal.html`${svg}${Portal.html`<line x1="${ax1}" y1="${ay}" x2="${ax2 - 4}" y2="${ay}" stroke="#64748b" stroke-width="1.6"/>`}`;
      svg = Portal.html`${svg}${Portal.html`<polygon points="${ax2 - 6},${ay - 4} ${ax2},${ay} ${ax2 - 6},${ay + 4}" fill="#64748b"/>`}`;
    }
  });
  svg = Portal.html`${svg}</svg>`;
  const diSvgBox = document.getElementById('di-svg');
  diSvgBox.innerHTML = Portal.html`${svg}`;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(diSvgBox, { minZoom: 0.3, maxZoom: 4, exportName: 'data-ingestion-pipeline.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(diSvgBox, {
          minZoom: 0.3,
          maxZoom: 4,
          exportName: 'data-ingestion-pipeline.svg',
        }),
      { once: true },
    );

  const workerRows = Portal.html.join(
    ingestTasks.map(
      (t) => Portal.html`<tr>
    <td><span class="link" data-action="openInReader" data-arg="${t.file}">${t.function || t.name}</span></td>
    <td><span class="pill">${t.queue || 'default'}</span></td>
    <td>${(t.producers || []).length}</td>
  </tr>`,
    ),
    '',
  );

  const tableRows = Portal.html.join(
    (hypertables.concat(caggs).length ? hypertables.concat(caggs) : tables).slice(0, 20).map(
      (t) => Portal.html`<tr>
    <td><code>${t.name}</code></td>
    <td>${t.is_hypertable ? Portal.html`<span class="pill b-ok">HYPERTABLE</span>` : t.is_cagg ? Portal.html`<span class="pill b-warn">CAGG</span>` : Portal.html`<span class="pill">TABLE</span>`}</td>
    <td>${t.compression_enabled ? Portal.html`<span class="pill b-ok">compressed</span>` : '—'}</td>
    <td>${(t.writers || []).length}W / ${(t.readers || []).length}R</td>
  </tr>`,
    ),
    '',
  );

  const pipeRows = Portal.html.join(
    pipelines.map(
      (p) => Portal.html`<tr>
    <td><span class="link" data-action="openInReader" data-arg="${p.path}">${p.name}</span></td>
    <td><span class="pill">${p.kind || 'script'}</span></td>
    <td>${p.size_bytes || 0} B</td>
  </tr>`,
    ),
    '',
  );

  const backupHtml = DATAOPS
    ? Portal.html`
    <div style="font-size:12px;line-height:1.7;">
      <div><strong>Backup 3-2-1 Ready:</strong> <span class="pill ${s.backup_321_ready ? 'b-ok' : 'b-warn'}">${s.backup_321_ready ? 'READY' : 'CHECK'}</span></div>
      <div><strong>Backup Scripts:</strong> ${s.backup_scripts_count || 0}</div>
      <div><strong>Repositories:</strong> ${
        Portal.html.join(
          (DATAOPS.db_repositories || [])
            .slice(0, 8)
            .map((r) => Portal.html`<span class="pill">${String(r).split('/').pop()}</span>`),
          '',
        ) || '—'
      }</div>
    </div>
  `
    : Portal.html`<div class="empty">Generic OSS mode: add an optional <code>data/hub-dataops.json</code> adapter for custom feed/backup telemetry.</div>`;

  document.getElementById('di-grid').innerHTML = Portal.html`
    <div class="panel"><h2>⚙️ Ingestion &amp; Refresh Workers</h2><table><thead><tr><th>Task</th><th>Queue</th><th>Producers</th></tr></thead><tbody>${workerRows || Portal.html`<tr><td colspan="3" class="empty">No ingestion workers detected</td></tr>`}</tbody></table></div>
    <div class="panel"><h2>🗄️ Target Tables / Hypertables / CAGGs</h2><table><thead><tr><th>Table</th><th>Type</th><th>Compression</th><th>R/W</th></tr></thead><tbody>${tableRows || Portal.html`<tr><td colspan="4" class="empty">No DB schema tables detected</td></tr>`}</tbody></table></div>
    <div class="panel"><h2>📜 Data Pipelines &amp; SQL Scripts</h2><table><thead><tr><th>Pipeline</th><th>Kind</th><th>Size</th></tr></thead><tbody>${pipeRows || Portal.html`<tr><td colspan="3" class="empty">No pipeline scripts detected</td></tr>`}</tbody></table></div>
    <div class="panel"><h2>🛡️ Backup &amp; Repository Governance</h2>${backupHtml}</div>
  `;
}

async function boot() {
  if (window.HUB_DATAOPS_DATA) {
    DATAOPS = window.HUB_DATAOPS_DATA;
  }
  try {
    const r2 = await fetch('../data/async-topology.json', { cache: 'no-store' });
    if (r2.ok) ASYNC = await r2.json();
    else if (window.ASYNC_TOPOLOGY_DATA) ASYNC = window.ASYNC_TOPOLOGY_DATA;
  } catch (_) {
    if (window.ASYNC_TOPOLOGY_DATA) ASYNC = window.ASYNC_TOPOLOGY_DATA;
  }
  try {
    const r3 = await fetch('../data/db-schema.json', { cache: 'no-store' });
    if (r3.ok) DBSCHEMA = await r3.json();
    else if (window.DB_SCHEMA_DATA) DBSCHEMA = window.DB_SCHEMA_DATA;
  } catch (_) {
    if (window.DB_SCHEMA_DATA) DBSCHEMA = window.DB_SCHEMA_DATA;
  }
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
