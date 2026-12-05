function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

(async function init() {
  let d = window.IAC_TOPOLOGY || null;
  if (!d) {
    for (const u of ['/api/iac-topology', '../data/iac-topology.json', 'data/iac-topology.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          const j = await r.json();
          if (j && j.summary) {
            d = j;
            break;
          }
        }
      } catch (_) {}
    }
  }
  if (!d) return;
  const s = d.summary || {};
  document.getElementById('iac-kpis').innerHTML = [
    { v: s.dockerfiles ?? 0, l: 'Dockerfiles' },
    { v: s.compose_services ?? 0, l: 'Compose Services' },
    { v: s.nginx_configs ?? 0, l: 'Nginx / Ingress' },
    { v: s.ci_workflows ?? 0, l: 'CI/CD Workflows' },
    { v: (s.terraform_resources ?? 0) + (s.k8s_workloads ?? 0), l: 'Terraform / K8s' },
    { v: s.misconfigs_count ?? 0, l: 'Misconfigurations', col: (s.misconfigs_count || 0) > 0 ? '#f59e0b' : '#34d399' },
  ]
    .map(
      (k) =>
        `<div class="kpi"><div class="kpi-v" style="${k.col ? 'color:' + k.col : ''}">${Portal.esc.html(k.v)}</div><div class="kpi-l">${Portal.esc.html(k.l)}</div></div>`,
    )
    .join('');

  // 4-Lane Swimlane D3/SVG
  if (typeof d3 !== 'undefined') {
    const lanes = [
      {
        title: '1. Ingress / Nginx',
        color: '#38bdf8',
        items: (d.nginx_proxies || []).map((x) => ({ lbl: x.file.split('/').pop(), file: x.file })),
      },
      {
        title: '2. Compose Services',
        color: '#34d399',
        items: (d.compose_services || []).slice(0, 10).map((x) => ({ lbl: x.name, file: x.file })),
      },
      {
        title: '3. Dockerfiles',
        color: '#fbbf24',
        items: (d.dockerfiles || []).slice(0, 10).map((x) => ({ lbl: x.file, file: x.file })),
      },
      {
        title: '4. CI/CD Workflows',
        color: '#c084fc',
        items: (d.ci_workflows || []).slice(0, 10).map((x) => ({ lbl: x.name, file: x.file })),
      },
    ];
    const maxRows = Math.max(2, ...lanes.map((l) => l.items.length));
    const W = 980,
      H = 56 + maxRows * 34;
    const svg = d3.select('#iac-svg').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    lanes.forEach((lane, li) => {
      const lx = 12 + li * 242;
      svg
        .append('rect')
        .attr('x', lx)
        .attr('y', 8)
        .attr('width', 228)
        .attr('height', H - 16)
        .attr('rx', 8)
        .attr('fill', '#141414')
        .attr('stroke', '#262626');
      svg
        .append('text')
        .attr('x', lx + 12)
        .attr('y', 28)
        .attr('fill', lane.color)
        .attr('font-size', 11)
        .attr('font-weight', 700)
        .text(`${lane.title} (${lane.items.length})`);
      lane.items.forEach((it, idx) => {
        const y = 40 + idx * 32;
        const g = svg
          .append('g')
          .attr('transform', `translate(${lx + 10},${y})`)
          .style('cursor', 'pointer')
          .on('click', () => openInReader(it.file));
        g.append('rect')
          .attr('width', 208)
          .attr('height', 24)
          .attr('rx', 5)
          .attr('fill', '#1e1e1e')
          .attr('stroke', lane.color)
          .attr('stroke-opacity', 0.45);
        g.append('text')
          .attr('x', 8)
          .attr('y', 16)
          .attr('fill', '#e5e7eb')
          .attr('font-size', 10)
          .text(it.lbl.slice(0, 30));
      });
    });
  }

  const mis = d.misconfigs || [];
  document.getElementById('cnt-mis').textContent = mis.length;
  document.getElementById('list-mis').innerHTML = mis.length
    ? mis
        .map(
          (m) =>
            `<div class="row" data-action="openInReader" data-arg="${Portal.esc.html(m.file)}"><span class="pill p-${Portal.esc.html(m.severity)}">${Portal.esc.html(m.severity)}</span><strong>[${Portal.esc.html(m.rule)}]</strong> <code>${Portal.esc.html(m.file)}:${m.line}</code> — ${Portal.esc.html(m.detail)}</div>`,
        )
        .join('')
    : '<div style="color:#a1a1aa;font-size:12px;">Zero IaC / Docker / CI misconfigurations detected!</div>';

  const invRows = []
    .concat(
      (d.compose_services || []).map(
        (c) =>
          `<div class="row" data-action="openInReader" data-arg="${Portal.esc.html(c.file)}"><strong>[COMPOSE]</strong> <code>${Portal.esc.html(c.name)}</code> (${Portal.esc.html(c.image)}) ${(c.ports || []).length ? `· ports: <code>${Portal.esc.html(c.ports.join(', '))}</code>` : ''}</div>`,
      ),
    )
    .concat(
      (d.dockerfiles || []).map(
        (df) =>
          `<div class="row" data-action="openInReader" data-arg="${Portal.esc.html(df.file)}"><strong>[DOCKER]</strong> <code>${Portal.esc.html(df.file)}</code> · non-root: ${df.non_root ? '✅' : '❌'} · multi-stage: ${df.multi_stage ? '✅' : '—'}</div>`,
      ),
    )
    .concat(
      (d.ci_workflows || []).map(
        (w) =>
          `<div class="row" data-action="openInReader" data-arg="${Portal.esc.html(w.file)}"><strong>[CI]</strong> <code>${Portal.esc.html(w.name)}</code> (${w.actions_count} actions, ${w.unpinned_actions} unpinned)</div>`,
      ),
    );
  document.getElementById('list-inv').innerHTML = invRows.length
    ? invRows.join('')
    : '<div style="color:#a1a1aa;font-size:12px;">No IaC files detected.</div>';
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
