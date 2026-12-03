  const API_BASE = (window.location.protocol === 'file:') ? 'http://127.0.0.1:18115' : '';
  const histCpu = [];
  const histMem = [];
  const MAX_PTS = 30;

  function pushHist(arr, val) {
    arr.push(Math.max(0, Math.min(100, Number(val) || 0)));
    if (arr.length > MAX_PTS) arr.shift();
  }

  function renderSpark(svgId, data) {
    const svg = document.getElementById(svgId);
    if (!svg || data.length < 2) return;
    const w = 240, h = 54;
    const step = w / (MAX_PTS - 1);
    const pts = data.map((v, i) => {
      const x = (i * step).toFixed(1);
      const y = (h - 6 - (v / 100) * (h - 12)).toFixed(1);
      return `${x},${y}`;
    });
    const lastX = ((data.length - 1) * step).toFixed(1);
    const area = `0,${h} ${pts.join(' ')} ${lastX},${h}`;
    svg.innerHTML =
      `<polygon points="${area}" fill="rgba(236,236,236,0.08)"></polygon>` +
      `<polyline points="${pts.join(' ')}" fill="none" stroke="#ececec" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"></polyline>`;
  }

  function fmtTime(ts) {
    if (!ts || ts <= 0) return 'Mai';
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  function fmtUptime(sec) {
    if (!sec) return '--';
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    return `${h}h ${m}m`;
  }

  function renderTelemetry(t) {
    const dot = document.getElementById('conn-dot');
    const ctxt = document.getElementById('conn-text');
    dot.className = 'dot-live';
    ctxt.textContent = 'Live Connected';
    document.getElementById('last-update').textContent = 'Agg.: ' + fmtTime(t.timestamp || Date.now() / 1000);
    document.getElementById('mode-badge').textContent = 'Mode: ' + (t.mode || 'generic');

    const host = t.host || {};
    const cpu = Number(host.cpu_pct || 0);
    const mem = Number(host.mem_pct || 0);
    const disk = Number(host.disk_pct || 0);

    document.getElementById('kpi-cpu').textContent = cpu.toFixed(1) + '%';
    document.getElementById('bar-cpu').style.width = Math.min(100, cpu) + '%';
    pushHist(histCpu, cpu);
    renderSpark('spark-cpu', histCpu);

    document.getElementById('kpi-mem').textContent = mem.toFixed(1) + '%';
    document.getElementById('kpi-mem-sub').textContent =
      host.mem_total_mb ? `${host.mem_used_mb} / ${host.mem_total_mb} MB · Up ${fmtUptime(host.uptime_sec)}` : '--';
    document.getElementById('bar-mem').style.width = Math.min(100, mem) + '%';
    pushHist(histMem, mem);
    renderSpark('spark-mem', histMem);

    document.getElementById('kpi-disk').textContent = disk.toFixed(1) + '%';
    document.getElementById('kpi-disk-sub').textContent = `${host.disk_free_gb ?? '--'} GB liberi`;
    document.getElementById('bar-disk').style.width = Math.min(100, disk) + '%';

    const rb = t.rebuild || {};
    const scan = t.scan || {};
    document.getElementById('kpi-rebuild').textContent = rb.rebuilding ? `${rb.percent || 0}%` : 'Idle';
    document.getElementById('kpi-rebuild-sub').textContent =
      rb.rebuilding ? (rb.message || rb.phase) : `AST: ${scan.ast_scan || '--'} · LLM: ${scan.llm_scan || '--'}`;
    document.getElementById('bar-rebuild').style.width = (rb.rebuilding ? (rb.percent || 15) : 100) + '%';

    // Services
    const be = t.backend || {};
    const rows = [
      { name: 'Knowledge Portal Server', ok: true, meta: 'HTTP 200 · SSE Ready' },
      {
        name: 'Watcher Auto-Sync',
        ok: !!(t.watcher && t.watcher.active),
        meta: (t.watcher && t.watcher.active) ? `Active · Last ${fmtTime(t.watcher.last_sync)}` : 'Standby / Manual',
      },
    ];
    if (be.fastapi) {
      rows.push({
        name: 'Backend API Gateway',
        ok: be.fastapi.status === 'online',
        meta: be.fastapi.status === 'online' ? `Online · ${be.fastapi.latency_ms} ms` : 'Offline / Standalone',
      });
    }
    document.getElementById('service-list').innerHTML = rows.map(r => `
      <div class="service-row">
        <div class="service-name"><span class="dot-live ${r.ok ? '' : 'offline'}"></span>${Portal.esc.html(r.name)}</div>
        <div class="service-meta">${Portal.esc.html(r.meta)}</div>
      </div>
    `).join('');

    // Watcher Domains
    const w = t.watcher || {};
    document.getElementById('watcher-badge').textContent = w.active ? 'Watcher: Active' : 'Watcher: Idle';
    const doms = w.domains || {};
    const keys = Object.keys(doms);
    const wtbody = document.getElementById('watcher-tbody');
    if (keys.length === 0) {
      wtbody.innerHTML = '<tr><td colspan="3" style="color:#8b8b8b;padding:10px 6px;">Modalita standalone (nessun domain watcher configurato).</td></tr>';
    } else {
      wtbody.innerHTML = keys.map(k => {
        const ts = doms[k];
        return `<tr>
          <td class="mono" style="padding:8px 6px;">${Portal.esc.html(k)}</td>
          <td style="padding:8px 6px;"><span class="badge">${ts > 0 ? 'Synced' : 'Watched'}</span></td>
          <td class="mono" style="padding:8px 6px;color:#8b8b8b;">${fmtTime(ts)}</td>
        </tr>`;
      }).join('');
    }

    // Backend Ops
    const opsCard = document.getElementById('backend-ops-card');
    if (be.reachable) {
      opsCard.classList.remove('hidden');
      const gaps = (be.dataops && typeof be.dataops.open_gaps === 'number') ? be.dataops.open_gaps : '--';
      document.getElementById('gaps-badge').textContent = `Open Gaps: ${gaps}`;
      const runs = Array.isArray(be.recent_runs) ? be.recent_runs : [];
      const rtbody = document.getElementById('runs-tbody');
      if (runs.length === 0) {
        rtbody.innerHTML = '<tr><td colspan="3" style="color:#8b8b8b;padding:10px 6px;">Nessun run recente registrato.</td></tr>';
      } else {
        rtbody.innerHTML = runs.map(r => `
          <tr>
            <td class="mono" style="padding:8px 6px;">${Portal.esc.html(r.run_id || r.id || '--')}</td>
            <td style="padding:8px 6px;"><span class="badge">${Portal.esc.html(r.status || 'unknown')}</span></td>
            <td style="padding:8px 6px;color:#b4b4b4;">${Portal.esc.html(r.strategy || r.symbol || r.created_at || '--')}</td>
          </tr>
        `).join('');
      }
    } else {
      opsCard.classList.add('hidden');
    }
  }

  function renderOffline() {
    document.getElementById('conn-dot').className = 'dot-live warn';
    document.getElementById('conn-text').textContent = 'Static Snapshot (Offline)';
  }

  async function fetchTelemetry() {
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1800);
      const res = await fetch(`${API_BASE}/api/telemetry`, { signal: ctrl.signal });
      clearTimeout(timer);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      renderTelemetry(data);
    } catch (_) {
      renderOffline();
    }
  }

  async function triggerSync() {
    const btn = document.getElementById('btn-sync-now');
    btn.disabled = true;
    btn.textContent = 'Syncing...';
    try {
      await fetch(`${API_BASE}/api/sync`);
      await fetchTelemetry();
    } catch (_) {}
    btn.disabled = false;
    btn.textContent = 'Sync Now';
  }

  async function triggerRebuild() {
    const btn = document.getElementById('btn-rebuild-now');
    btn.disabled = true;
    btn.textContent = 'Starting...';
    try {
      await fetch(`${API_BASE}/api/rebuild?llm=false`);
      await fetchTelemetry();
    } catch (_) {}
    btn.disabled = false;
    btn.textContent = 'Rebuild AST';
  }

  fetchTelemetry();
  setInterval(fetchTelemetry, 2500);

/* Delegated click actions (replace inline on*= / data-pcall handlers). */
Portal.actions.register('triggerSync', () => triggerSync());
Portal.actions.register('triggerRebuild', () => triggerRebuild());
