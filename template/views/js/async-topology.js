let DATA = {
  summary: {},
  celery_tasks: [],
  beat_schedules: [],
  redis_keys: [],
  pubsub_channels: [],
  ws_streams: [],
  sse_streams: [],
  graph: { nodes: [], edges: [] },
};
let kindFilter = 'all';

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function setKind(k, el) {
  kindFilter = k;
  document.querySelectorAll('.chip').forEach((c) => c.classList.remove('active'));
  if (el) el.classList.add('active');
  render();
}

function renderSvg(q) {
  const box = document.getElementById('at-svg');
  const g = DATA.graph || { nodes: [], edges: [] };
  const nodes = (g.nodes || []).filter((n) => !q || JSON.stringify(n).toLowerCase().includes(q));
  if (!nodes.length) {
    box.innerHTML = '<div class="empty">No async topology nodes detected in this repository.</div>';
    return;
  }

  const lanes = [
    { key: 'producers', title: 'Producers & Beat', color: '#38bdf8', kinds: ['producer', 'beat_schedule'] },
    { key: 'tasks', title: 'Background Tasks', color: '#f59e0b', kinds: ['celery_task'] },
    { key: 'redis', title: 'Redis Keys & Pub/Sub', color: '#f43f5e', kinds: ['redis_lock', 'redis_key', 'pubsub'] },
    {
      key: 'streams',
      title: 'WS / SSE & Consumers',
      color: '#a78bfa',
      kinds: ['websocket', 'sse', 'subscriber', 'frontend_consumer'],
    },
  ];

  const colW = 240,
    gap = 46,
    pad = 16;
  const laneNodes = lanes.map((l) => nodes.filter((n) => l.kinds.includes(n.kind)).slice(0, 12));
  const maxRows = Math.max(3, ...laneNodes.map((a) => a.length));
  const h = 58 + maxRows * 32 + 16;
  const w = pad * 2 + lanes.length * colW + (lanes.length - 1) * gap;
  const pos = {};

  let svg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" xmlns="http://www.w3.org/2000/svg" style="min-width:980px;">`;
  lanes.forEach((lane, li) => {
    const x = pad + li * (colW + gap);
    svg += `<rect x="${x}" y="8" width="${colW}" height="${h - 16}" rx="8" fill="#171717" stroke="${lane.color}" stroke-opacity="0.4"/>`;
    svg += `<text x="${x + 10}" y="27" fill="${lane.color}" font-size="11" font-weight="700">${Portal.esc.html(lane.title)} (${laneNodes[li].length})</text>`;
    laneNodes[li].forEach((n, ri) => {
      const y = 42 + ri * 32;
      pos[n.id] = { x, y: y + 12, right: x + colW };
      const label = String(n.label || n.id);
      const clipped = label.length > 29 ? label.slice(0, 27) + '…' : label;
      svg += `<rect x="${x + 8}" y="${y}" width="${colW - 16}" height="24" rx="5" fill="#222" stroke="${lane.color}" stroke-opacity="0.45"/>`;
      svg += `<text x="${x + 14}" y="${y + 15}" fill="#e5e7eb" font-size="10.5" font-family="ui-monospace,monospace">${Portal.esc.html(clipped)}</text>`;
    });
  });

  (g.edges || []).slice(0, 120).forEach((e) => {
    const s = pos[e.source],
      t = pos[e.target];
    if (!s || !t) return;
    const x1 = s.right - 8,
      y1 = s.y,
      x2 = t.x + 8,
      y2 = t.y;
    const cx = (x1 + x2) / 2;
    svg += `<path d="M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}" fill="none" stroke="#64748b" stroke-opacity="0.55" stroke-width="1.2"/>`;
  });
  svg += '</svg>';
  box.innerHTML = svg;
  if (window.PortalSVGViewport)
    window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'async-topology.svg' });
  else
    window.addEventListener(
      'DOMContentLoaded',
      () =>
        window.PortalSVGViewport &&
        window.PortalSVGViewport.attach(box, { minZoom: 0.3, maxZoom: 4, exportName: 'async-topology.svg' }),
      { once: true },
    );
}

function render() {
  const s = DATA.summary || {};
  document.getElementById('at-ts').textContent = DATA.generated_at ? `Updated ${DATA.generated_at}` : '';
  document.getElementById('at-kpis').innerHTML = [
    [s.celery_tasks_count || 0, 'Worker Tasks'],
    [s.beat_schedules_count || 0, 'Beat Schedules'],
    [s.redis_keys_count || 0, 'Redis Keys'],
    [s.redis_locks_count || 0, 'Dist. Locks'],
    [s.pubsub_channels_count || 0, 'Pub/Sub Channels'],
    [(s.ws_streams_count || 0) + (s.sse_streams_count || 0), 'WS & SSE Streams'],
  ]
    .map(
      ([v, l]) =>
        `<div class="kpi"><div class="kpi-v">${Portal.esc.html(v)}</div><div class="kpi-l">${Portal.esc.html(l)}</div></div>`,
    )
    .join('');

  const q = (document.getElementById('at-q').value || '').trim().toLowerCase();
  renderSvg(q);

  const match = (item) => !q || JSON.stringify(item).toLowerCase().includes(q);
  const panels = [];

  if (kindFilter === 'all' || kindFilter === 'pubsub') {
    const rows = (DATA.pubsub_channels || [])
      .filter(match)
      .map(
        (c) => `<tr>
      <td><code>${Portal.esc.html(c.channel)}</code> ${c.pattern ? '<span class="pill">pattern</span>' : ''}</td>
      <td>${(c.publishers || []).map((p) => `<span class="link" data-action="openInReader" data-arg="${Portal.esc.html(p.file)}">${Portal.esc.html(p.function)}</span>`).join(', ') || '—'}</td>
      <td>${(c.subscribers || []).map((p) => `<span class="link" data-action="openInReader" data-arg="${Portal.esc.html(p.file)}">${Portal.esc.html(p.function)}</span>`).join(', ') || '—'}</td>
    </tr>`,
      )
      .join('');
    panels.push(
      `<div class="panel"><h2>📡 Redis Pub/Sub Channels</h2><table><thead><tr><th>Channel</th><th>Publishers</th><th>Subscribers</th></tr></thead><tbody>${rows || '<tr><td colspan="3" class="empty">None</td></tr>'}</tbody></table></div>`,
    );
  }

  if (kindFilter === 'all' || kindFilter === 'streams') {
    const streams = [...(DATA.ws_streams || []), ...(DATA.sse_streams || [])].filter(match);
    const rows = streams
      .map(
        (st) => `<tr>
      <td><span class="pill ${st.protocol === 'sse' ? 'b-sse' : 'b-ws'}">${Portal.esc.html((st.protocol || 'ws').toUpperCase())}</span> <code>${Portal.esc.html(st.path)}</code></td>
      <td><span class="link" data-action="openInReader" data-arg="${Portal.esc.html(st.file)}">${Portal.esc.html(st.handler)}</span></td>
      <td>${(st.consumers || []).map((c) => `<span class="pill">${Portal.esc.html(c.file.split('/').pop())}</span>`).join('') || '—'}</td>
    </tr>`,
      )
      .join('');
    panels.push(
      `<div class="panel"><h2>🔌 WebSocket &amp; SSE Streams</h2><table><thead><tr><th>Endpoint</th><th>Handler</th><th>Frontend Consumers</th></tr></thead><tbody>${rows || '<tr><td colspan="3" class="empty">None</td></tr>'}</tbody></table></div>`,
    );
  }

  if (kindFilter === 'all' || kindFilter === 'redis') {
    const rows = (DATA.redis_keys || [])
      .filter(match)
      .slice(0, 40)
      .map(
        (r) => `<tr>
      <td><code>${Portal.esc.html(r.key_pattern)}</code> ${r.kind === 'lock' ? '<span class="pill b-lock">LOCK</span>' : ''}</td>
      <td>${Portal.esc.html(r.ttl ?? '—')}</td>
      <td>${(r.operations || []).map((o) => `<span class="pill">${Portal.esc.html(o)}</span>`).join('')}</td>
      <td>${(r.producers || []).length}W / ${(r.consumers || []).length}R</td>
    </tr>`,
      )
      .join('');
    panels.push(
      `<div class="panel"><h2>🔑 Redis Keys &amp; Distributed Locks</h2><table><thead><tr><th>Key Pattern</th><th>TTL</th><th>Ops</th><th>R/W</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="empty">None</td></tr>'}</tbody></table></div>`,
    );
  }

  if (kindFilter === 'all' || kindFilter === 'celery') {
    const rows = (DATA.celery_tasks || [])
      .filter(match)
      .slice(0, 40)
      .map(
        (t) => `<tr>
      <td><span class="link" data-action="openInReader" data-arg="${Portal.esc.html(t.file)}">${Portal.esc.html(t.function || t.name)}</span></td>
      <td><span class="pill">${Portal.esc.html(t.queue || 'default')}</span></td>
      <td>${Portal.esc.html(t.max_retries ?? '—')} / ${Portal.esc.html(t.soft_time_limit ?? '—')}s</td>
      <td>${(t.producers || []).length}</td>
    </tr>`,
      )
      .join('');
    panels.push(
      `<div class="panel"><h2>⚙️ Background Worker Tasks</h2><table><thead><tr><th>Task</th><th>Queue</th><th>Retry / Soft Limit</th><th>Producers</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="empty">None</td></tr>'}</tbody></table></div>`,
    );
  }

  document.getElementById('at-tables').innerHTML = panels.join('');
}

async function boot() {
  try {
    const r = await fetch('../data/async-topology.json', { cache: 'no-store' });
    if (r.ok) DATA = await r.json();
    else if (window.ASYNC_TOPOLOGY_DATA) DATA = window.ASYNC_TOPOLOGY_DATA;
  } catch (_) {
    if (window.ASYNC_TOPOLOGY_DATA) DATA = window.ASYNC_TOPOLOGY_DATA;
  }
  render();
}
boot();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('setKind', (a, el) => setKind(a, el));

document.getElementById('at-q').addEventListener('input', (ev) => render());
