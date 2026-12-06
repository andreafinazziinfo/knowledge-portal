let DATA = { summary: {}, celery_tasks: [], beat_schedules: [] };
let queueFilter = 'all';

function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function setQueue(q) {
  queueFilter = q;
  render();
}

function parseBeatHours(sched) {
  const s = String(sched || '');
  const hours = [];
  const mEveryH = s.match(/hour\s*=\s*['"]?\*\/(\d+)/i);
  const mHour = s.match(/hour\s*=\s*['"]?(\d+(?:,\d+)*)/i);
  const mSec = s.match(/^\s*(\d+(?:\.\d+)?)\s*$/);
  const mMin = s.match(/minutes\s*=\s*(\d+)/i) || s.match(/minute\s*=\s*['"]?\*\/(\d+)/i);
  if (mEveryH) {
    const step = Math.max(1, parseInt(mEveryH[1], 10));
    for (let h = 0; h < 24; h += step) hours.push(h);
  } else if (mHour) {
    mHour[1].split(',').forEach((v) => {
      const n = parseInt(v, 10);
      if (!isNaN(n) && n >= 0 && n < 24) hours.push(n);
    });
  } else if (mSec) {
    const sec = parseFloat(mSec[1]);
    const step = Math.max(0.5, Math.min(24, sec / 3600));
    for (let h = 0; h < 24; h += step) hours.push(h);
  } else if (mMin) {
    for (let h = 0; h < 24; h += 1) hours.push(h);
  } else {
    for (let h = 0; h < 24; h += 4) hours.push(h);
  }
  return hours.slice(0, 48);
}

function renderBeatGantt(beats) {
  const box = document.getElementById('wt-gantt-svg');
  if (!box) return;
  const W = 960,
    leftPad = 210,
    rightPad = 24,
    axisW = W - leftPad - rightPad;
  const shown = (beats || []).slice(0, 14);
  const rowH = 26;
  const H = Math.max(150, 72 + Math.max(1, shown.length) * rowH);
  const hourlyLoad = new Array(24).fill(0);
  const parsed = shown.map((b) => {
    const hrs = parseBeatHours(b.schedule);
    hrs.forEach((h) => {
      hourlyLoad[Math.floor(h) % 24] += 1;
    });
    return { beat: b, hours: hrs };
  });
  const maxLoad = Math.max(1, ...hourlyLoad);
  let svg = Portal.html`<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="display:block;">`;
  // Peak load strip
  for (let h = 0; h < 24; h++) {
    const x = leftPad + (h / 24) * axisW;
    const bw = axisW / 24 - 2;
    const bh = Math.round((hourlyLoad[h] / maxLoad) * 20);
    const col = hourlyLoad[h] >= maxLoad && hourlyLoad[h] > 1 ? '#f59e0b' : '#38bdf8';
    svg = Portal.html`${svg}${Portal.html`<rect x="${x.toFixed(1)}" y="${(28 - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh}" rx="2" fill="${col}" fill-opacity="0.55"/>`}`;
  }
  svg = Portal.html`${svg}<text x="8" y="22" fill="#94a3b8" font-size="10.5" font-weight="700">HOURLY PEAKS</text>`;
  // Vertical gridlines every 3h
  for (let h = 0; h <= 24; h += 3) {
    const x = leftPad + (h / 24) * axisW;
    svg = Portal.html`${svg}${Portal.html`<line x1="${x.toFixed(1)}" y1="34" x2="${x.toFixed(1)}" y2="${H - 12}" stroke="#334155" stroke-dasharray="3,3" stroke-width="1"/>`}`;
    svg = Portal.html`${svg}${Portal.html`<text x="${x.toFixed(1)}" y="46" text-anchor="middle" fill="#94a3b8" font-size="10" font-family="ui-monospace,monospace">${String(h).padStart(2, '0')}:00</text>`}`;
  }
  if (!parsed.length) {
    svg = Portal.html`${svg}${Portal.html`<text x="${leftPad + axisW / 2}" y="${H / 2 + 18}" text-anchor="middle" fill="#94a3b8" font-size="12">No Beat schedules match current filter</text>`}`;
  } else {
    parsed.forEach((item, idx) => {
      const y = 60 + idx * rowH;
      const label = String(item.beat.name || item.beat.task || 'beat').slice(0, 26);
      svg = Portal.html`${svg}${Portal.html`<text x="8" y="${y + 13}" fill="#e2e8f0" font-size="11" font-family="ui-monospace,monospace">${label}</text>`}`;
      svg = Portal.html`${svg}${Portal.html`<line x1="${leftPad}" y1="${y + 9}" x2="${W - rightPad}" y2="${y + 9}" stroke="#1e293b" stroke-width="4" stroke-linecap="round"/>`}`;
      item.hours.forEach((h) => {
        const cx = leftPad + (h / 24) * axisW;
        svg = Portal.html`${svg}${Portal.html`<circle cx="${cx.toFixed(1)}" cy="${y + 9}" r="4" fill="#34d399" stroke="#0f172a" stroke-width="1"><title>${label} @ ${String(Math.floor(h)).padStart(2, '0')}:00 UTC (${item.beat.schedule})</title></circle>`}`;
      });
    });
  }
  svg = Portal.html`${svg}</svg>`;
  box.innerHTML = Portal.html`${svg}`;
}

function render() {
  const s = DATA.summary || {};
  const tasks = DATA.celery_tasks || [];
  const beats = DATA.beat_schedules || [];
  const queues = s.queues || [];
  document.getElementById('wt-ts').textContent = DATA.generated_at ? `Updated ${DATA.generated_at}` : '';

  const withRetry = tasks.filter((t) => t.max_retries != null || t.autoretry_for).length;
  document.getElementById('wt-kpis').innerHTML = Portal.html.join(
    [
      [tasks.length, 'Worker Tasks'],
      [beats.length, 'Beat Schedules'],
      [queues.length, 'Queues'],
      [s.producers_count || 0, 'Producer Call Sites'],
      [withRetry, 'Tasks w/ Retry Policy'],
    ].map(([v, l]) => Portal.html`<div class="kpi"><div class="kpi-v">${v}</div><div class="kpi-l">${l}</div></div>`),
    '',
  );

  document.getElementById('wt-queues').innerHTML = Portal.html.join(
    ['all', ...queues].map(
      (q) =>
        Portal.html`<button class="chip ${queueFilter === q ? 'active' : ''}" data-action="setQueue" data-arg="${q}">${q}</button>`,
    ),
    '',
  );

  const q = (document.getElementById('wt-q').value || '').trim().toLowerCase();
  const fTasks = tasks.filter((t) => {
    if (queueFilter !== 'all' && (t.queue || 'default') !== queueFilter) return false;
    return !q || JSON.stringify(t).toLowerCase().includes(q);
  });
  const fBeats = beats.filter((b) => {
    if (queueFilter !== 'all' && (b.queue || 'default') !== queueFilter) return false;
    return !q || JSON.stringify(b).toLowerCase().includes(q);
  });

  document.getElementById('wt-tasks-body').innerHTML = Portal.html`${
    fTasks.length
      ? Portal.html.join(
          fTasks.map((t) => {
            const prods = Portal.html.join(
              (t.producers || [])
                .slice(0, 6)
                .map(
                  (p) =>
                    Portal.html`<span class="pill"><span class="link" data-action="openInReader" data-arg="${p.file}">${p.file.split('/').pop()}:${p.line}</span> (${p.call})</span>`,
                ),
              '',
            );
            const retryStr =
              [
                t.max_retries != null ? `max=${t.max_retries}` : '',
                t.autoretry_for ? `auto=${JSON.stringify(t.autoretry_for)}` : '',
              ]
                .filter(Boolean)
                .join(' · ') || '—';
            const limStr =
              [
                t.soft_time_limit != null ? `soft=${t.soft_time_limit}s` : '',
                t.time_limit != null ? `hard=${t.time_limit}s` : '',
              ]
                .filter(Boolean)
                .join(' / ') || '—';
            return Portal.html`<tr>
      <td><div><strong>${t.function || t.name}</strong></div><div style="font-size:10px;color:#9ca3af;"><span class="link" data-action="openInReader" data-arg="${t.file}">${t.file}:${t.line}</span></div></td>
      <td><span class="q-badge">${t.queue || 'default'}</span></td>
      <td><span style="font-family:ui-monospace,monospace;font-size:11px;">${retryStr}</span></td>
      <td><span style="font-family:ui-monospace,monospace;font-size:11px;">${limStr}</span></td>
      <td>${t.rate_limit ?? '—'}</td>
      <td>${prods || Portal.html`<span style="color:#9ca3af;">Beat / external only</span>`}</td>
    </tr>`;
          }),
          '',
        )
      : Portal.html`<tr><td colspan="6" class="empty">No worker tasks match the current filter.</td></tr>`
  }`;

  renderBeatGantt(fBeats);

  document.getElementById('wt-beat-body').innerHTML = Portal.html`${
    fBeats.length
      ? Portal.html.join(
          fBeats.map(
            (b) => Portal.html`<tr>
    <td><strong>${b.name}</strong></td>
    <td><code>${b.task}</code></td>
    <td><span class="pill">${b.schedule}</span></td>
    <td><span class="q-badge">${b.queue || 'default'}</span></td>
    <td><span class="link" data-action="openInReader" data-arg="${b.file}">${b.file}:${b.line}</span></td>
  </tr>`,
          ),
          '',
        )
      : Portal.html`<tr><td colspan="5" class="empty">No Beat schedules match the current filter.</td></tr>`
  }`;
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
Portal.actions.register('setQueue', (a, el) => setQueue(a, el));

document.getElementById('wt-q').addEventListener('input', (ev) => render());
