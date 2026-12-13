(async function () {
  document.querySelectorAll('.ah-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.ah-tab').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.ah-panel').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      const p = document.getElementById(btn.dataset.panel);
      if (p) p.classList.add('active');
      if (btn.dataset.panel === 'p-diff') {
        const df = document.getElementById('ah-diff-frame');
        if (df && !df.getAttribute('src')) df.setAttribute('src', df.getAttribute('data-src'));
      }
    });
  });

  const tip = document.getElementById('ah-tip');
  function showTip(ev, html) {
    tip.innerHTML = Portal.html`${html}`;
    tip.style.display = 'block';
    tip.style.left = ev.clientX + 12 + 'px';
    tip.style.top = ev.clientY - 10 + 'px';
  }
  function hideTip() {
    tip.style.display = 'none';
  }

  let data = null;
  for (const url of ['/api/health-audit', '../data/arch-health.json']) {
    try {
      const res = await fetch(url);
      if (res.ok) {
        const j = await res.json();
        if (j && j.summary) {
          data = j;
          break;
        }
      }
    } catch (_) {}
  }
  if (!data) {
    document.getElementById('ah-kpis').innerHTML =
      '<div class="ah-empty">No arch-health.json data available yet.</div>';
    return;
  }

  const s = data.summary || {};
  const comp = data.complexity || {};
  const ai = comp.ai_readiness || {};
  const git = data.git_crime_scene || {};
  const cov = data.coverage || {};
  const dbh = data.db_health || {};
  const gradeColor =
    s.grade === 'A' ? '#34d399' : s.grade === 'B' ? '#38bdf8' : s.grade === 'C' ? '#fbbf24' : '#f87171';
  document.getElementById('ah-score').textContent = `${s.health_score ?? '--'}/100`;
  const gEl = document.getElementById('ah-grade');
  gEl.textContent = `Grade ${s.grade ?? '-'}`;
  gEl.style.background = gradeColor;

  const kpis = [
    { lbl: 'File Modules', val: (s.total_modules || s.total_nodes || 0).toLocaleString() },
    { lbl: 'Module Edges', val: (s.total_edges || 0).toLocaleString() },
    { lbl: 'Cycles (SCC)', val: s.cycle_count || 0 },
    {
      lbl: 'Avg Maintainability',
      val: comp.avg_maintainability_index != null ? `${comp.avg_maintainability_index}/100` : 'N/A',
    },
    { lbl: 'OWASP Findings', val: ((data.health_v4 || {}).owasp_audit || {}).findings_count ?? 0 },
    { lbl: 'SRE / Reliability', val: ((data.health_v4 || {}).reliability_ast || {}).total_issues ?? 0 },
    { lbl: 'AI Readiness', val: ai.score != null ? `${ai.score}/100` : 'N/A' },
    { lbl: 'Orphan Files', val: (s.orphan_count || 0).toLocaleString() },
  ];
  document.getElementById('ah-kpis').innerHTML = Portal.html.join(
    kpis.map(
      (k) =>
        Portal.html`<div class="ah-kpi"><div class="ah-kpi-val">${k.val}</div><div class="ah-kpi-lbl">${k.lbl}</div></div>`,
    ),
    '',
  );

  // 1. Radar
  if (typeof d3 !== 'undefined' && data.radar) {
    const entries = Object.entries(data.radar);
    const size = 260,
      r = 88;
    const svg = d3.select('#chart-radar').append('svg').attr('width', size).attr('height', size);
    const g = svg.append('g').attr('transform', `translate(${size / 2},${size / 2})`);
    const step = (2 * Math.PI) / entries.length;
    [0.25, 0.5, 0.75, 1].forEach((lvl) => {
      const pts = entries.map((_, i) => [
        Math.cos(i * step - Math.PI / 2) * r * lvl,
        Math.sin(i * step - Math.PI / 2) * r * lvl,
      ]);
      g.append('polygon')
        .attr('points', pts.map((p) => p.join(',')).join(' '))
        .attr('fill', 'none')
        .attr('stroke', '#2a2a2a');
    });
    entries.forEach(([k], i) => {
      const ang = i * step - Math.PI / 2;
      g.append('line')
        .attr('x1', 0)
        .attr('y1', 0)
        .attr('x2', Math.cos(ang) * r)
        .attr('y2', Math.sin(ang) * r)
        .attr('stroke', '#2a2a2a');
      g.append('text')
        .attr('x', Math.cos(ang) * (r + 18))
        .attr('y', Math.sin(ang) * (r + 14))
        .attr('text-anchor', 'middle')
        .attr('fill', '#b4b4b4')
        .attr('font-size', 10)
        .text(k);
    });
    const polyPts = entries.map(([, v], i) => {
      const ang = i * step - Math.PI / 2;
      const dist = (Math.max(0, Math.min(100, v)) / 100) * r;
      return [Math.cos(ang) * dist, Math.sin(ang) * dist];
    });
    g.append('polygon')
      .attr('points', polyPts.map((p) => p.join(',')).join(' '))
      .attr('fill', 'rgba(56,189,248,0.28)')
      .attr('stroke', '#38bdf8')
      .attr('stroke-width', 2);
    entries.forEach(([k, v], i) => {
      g.append('circle')
        .attr('cx', polyPts[i][0])
        .attr('cy', polyPts[i][1])
        .attr('r', 4)
        .attr('fill', '#fff')
        .on('mousemove', (ev) => showTip(ev, Portal.html`<strong>${k}</strong>: ${v}/100`))
        .on('mouseleave', hideTip);
    });
  }

  // 2. Trend Line
  const hist = data.history || [];
  document.getElementById('cnt-hist').textContent = `${hist.length} scans`;
  if (typeof d3 !== 'undefined' && hist.length) {
    const W = 340,
      H = 220,
      pad = 32;
    const svg = d3.select('#chart-trend').append('svg').attr('width', W).attr('height', H);
    const x = d3
      .scaleLinear()
      .domain([0, Math.max(1, hist.length - 1)])
      .range([pad, W - 16]);
    const y = d3
      .scaleLinear()
      .domain([0, 100])
      .range([H - pad, 16]);
    svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(4)).attr('color', '#a1a1aa');
    const line = d3
      .line()
      .x((_, i) => x(i))
      .y((d) => y(d.health_score || 0));
    svg
      .append('path')
      .datum(hist)
      .attr('fill', 'none')
      .attr('stroke', '#34d399')
      .attr('stroke-width', 2.2)
      .attr('d', line);
    svg
      .selectAll('circle')
      .data(hist)
      .join('circle')
      .attr('cx', (_, i) => x(i))
      .attr('cy', (d) => y(d.health_score || 0))
      .attr('r', 4)
      .attr('fill', '#ffffff')
      .on('mousemove', (ev, d) =>
        showTip(ev, Portal.html`Score: <strong>${d.health_score}/100</strong> (${d.grade}) · Cycles: ${d.cycle_count}`),
      )
      .on('mouseleave', hideTip);
  }

  // 3. Fix Queue
  const fq = data.fix_queue || [];
  document.getElementById('cnt-fix').textContent = fq.length;
  document.getElementById('list-fix').innerHTML = Portal.html`${
    fq.length
      ? Portal.html.join(
          fq.map(
            (f) =>
              Portal.html`<div class="ah-row"><span class="ah-prio ${f.priority === 'P0' ? 'ah-p0' : f.priority === 'P1' ? 'ah-p1' : 'ah-p2'}">${f.priority}</span><strong>[${f.category}]</strong> <code>${f.target}</code> — ${f.action}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero critical architectural issues in fix queue!</div>`
  }`;

  // 4. Martin Scatter
  if (typeof d3 !== 'undefined' && Array.isArray(data.martin_metrics) && data.martin_metrics.length) {
    const W = 330,
      H = 260,
      pad = 34;
    const svg = d3.select('#chart-martin').append('svg').attr('width', W).attr('height', H);
    const x = d3
      .scaleLinear()
      .domain([0, 1])
      .range([pad, W - 16]);
    const y = d3
      .scaleLinear()
      .domain([0, 1])
      .range([H - pad, 16]);
    svg
      .append('polygon')
      .attr('points', `${x(0)},${y(0)} ${x(0.45)},${y(0)} ${x(0)},${y(0.45)}`)
      .attr('fill', 'rgba(248,113,113,0.12)');
    svg
      .append('polygon')
      .attr('points', `${x(1)},${y(1)} ${x(0.55)},${y(1)} ${x(1)},${y(0.55)}`)
      .attr('fill', 'rgba(251,191,36,0.12)');
    svg
      .append('line')
      .attr('x1', x(0))
      .attr('y1', y(1))
      .attr('x2', x(1))
      .attr('y2', y(0))
      .attr('stroke', '#34d399')
      .attr('stroke-dasharray', '4,4')
      .attr('stroke-width', 1.5);
    svg
      .append('g')
      .attr('transform', `translate(0,${H - pad})`)
      .call(d3.axisBottom(x).ticks(4))
      .attr('color', '#a1a1aa');
    svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(4)).attr('color', '#a1a1aa');
    svg
      .selectAll('circle.mod')
      .data(data.martin_metrics)
      .join('circle')
      .attr('class', 'mod')
      .attr('cx', (d) => x(d.instability))
      .attr('cy', (d) => y(d.abstractness))
      .attr('r', (d) => Math.min(13, Math.max(4, Math.sqrt(d.files))))
      .attr('fill', (d) => (d.zone === 'Balanced' ? '#34d399' : d.zone === 'Zone of Pain' ? '#f87171' : '#fbbf24'))
      .attr('fill-opacity', 0.78)
      .attr('stroke', '#fff')
      .attr('stroke-width', 0.8)
      .on('mousemove', (ev, d) =>
        showTip(
          ev,
          Portal.html`<strong>${d.domain}</strong><br>Files:${d.files} · Ca:${d.ca} · Ce:${d.ce}<br>I=${d.instability} · A=${d.abstractness} · D=${d.distance} (${d.zone})`,
        ),
      )
      .on('mouseleave', hideTip);
  }

  // 5. DSM Heatmap
  if (typeof d3 !== 'undefined' && data.dsm && data.dsm.domains && data.dsm.domains.length) {
    const doms = data.dsm.domains,
      mat = data.dsm.matrix,
      n = doms.length,
      lp = 88;
    const cell = Math.max(11, Math.min(17, Math.floor(205 / n)));
    const W = lp + n * cell + 12,
      H = lp + n * cell + 12;
    const color = d3.scaleSequential(d3.interpolateBlues).domain([0, Math.max(1, ...mat.flat())]);
    const svg = d3.select('#chart-dsm').append('svg').attr('width', W).attr('height', H);
    for (let i = 0; i < n; i++) {
      svg
        .append('text')
        .attr('x', lp - 5)
        .attr('y', lp + i * cell + cell * 0.75)
        .attr('text-anchor', 'end')
        .attr('fill', '#9ca3af')
        .attr('font-size', 9)
        .text(doms[i].slice(0, 14));
      svg
        .append('text')
        .attr('transform', `translate(${lp + i * cell + cell * 0.7},${lp - 5}) rotate(-55)`)
        .attr('fill', '#9ca3af')
        .attr('font-size', 9)
        .text(doms[i].slice(0, 14));
      for (let j = 0; j < n; j++) {
        const v = mat[i][j] || 0;
        const cyc = i !== j && v > 0 && (mat[j][i] || 0) > 0;
        svg
          .append('rect')
          .attr('x', lp + j * cell)
          .attr('y', lp + i * cell)
          .attr('width', cell - 1)
          .attr('height', cell - 1)
          .attr('rx', 2)
          .attr('fill', v === 0 ? '#161616' : cyc ? '#ef4444' : color(v))
          .on('mousemove', (ev) =>
            showTip(
              ev,
              Portal.html`<strong>${doms[i]}</strong> → <strong>${doms[j]}</strong>: ${v}${cyc ? ' (cycle!)' : ''}`,
            ),
          )
          .on('mouseleave', hideTip);
      }
    }
  }

  // Cycles & Hubs
  const cycles = data.cycles || [];
  document.getElementById('cnt-cycles').textContent = cycles.length;
  document.getElementById('list-cycles').innerHTML = Portal.html`${
    cycles.length
      ? Portal.html.join(
          cycles.map(
            (c, i) =>
              Portal.html`<div class="ah-cycle"><strong>Cycle #${i + 1}:</strong> ${c.join(' → ')} → ${c[0]}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No dependency cycles detected.</div>`
  }`;

  const hubs = data.god_files || [];
  document.getElementById('cnt-hubs').textContent = hubs.length;
  const maxDeg = Math.max(1, ...hubs.map((h) => h.total_degree || 1));
  document.getElementById('list-hubs').innerHTML = Portal.html`${
    hubs.length
      ? Portal.html.join(
          hubs.map(
            (h) =>
              Portal.html`<div class="ah-bar-row"><div class="ah-bar-head"><span class="ah-bar-path">${h.path || h.id}</span><span class="ah-bar-meta">in:${h.in_degree} · out:${h.out_degree}</span></div><div class="ah-bar-track"><div class="ah-bar-fill" style="width:${Math.max(6, Math.round((100 * (h.total_degree || 1)) / maxDeg))}%"></div></div></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No high-coupling god-files detected.</div>`
  }`;

  function openInReader(filePath) {
    if (!filePath) return;
    try {
      window.parent.postMessage({ action: 'openFile', path: filePath }, '*');
    } catch (_) {}
  }
  window.openInReader = openInReader;

  // Tab 3: Git Hotspot Bubble Chart (Churn vs McCabe)
  const hots = git.hotspots || [];
  const cfiles = comp.top_complex_files || [];
  if (typeof d3 !== 'undefined' && (hots.length || cfiles.length)) {
    const compByPath = new Map(cfiles.map((f) => [f.path, f]));
    const pts = hots.map((h) => {
      const cf = compByPath.get(h.path) || {};
      return {
        path: h.path,
        commits: h.commits || 1,
        mccabe: cf.mccabe || Math.max(2, Math.round(h.lines_churned / 40)),
        loc: cf.loc || Math.max(30, h.lines_churned),
        score: h.hotspot_score || 1,
      };
    });
    if (pts.length) {
      const W = 620,
        H = 230,
        pad = 38;
      const svg = d3.select('#chart-hotspots').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
      const x = d3
        .scaleLinear()
        .domain([0, Math.max(5, d3.max(pts, (d) => d.commits) * 1.1)])
        .range([pad, W - 20]);
      const y = d3
        .scaleLinear()
        .domain([0, Math.max(10, d3.max(pts, (d) => d.mccabe) * 1.15)])
        .range([H - pad, 16]);
      svg
        .append('g')
        .attr('transform', `translate(0,${H - pad})`)
        .call(d3.axisBottom(x).ticks(6))
        .attr('color', '#a1a1aa');
      svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(5)).attr('color', '#a1a1aa');
      svg
        .append('text')
        .attr('x', W / 2)
        .attr('y', H - 4)
        .attr('fill', '#9ca3af')
        .attr('font-size', 10)
        .attr('text-anchor', 'middle')
        .text('Git Commits (Last 90d)');
      svg
        .append('text')
        .attr('x', 12)
        .attr('y', H / 2)
        .attr('fill', '#9ca3af')
        .attr('font-size', 10)
        .attr('transform', `rotate(-90,12,${H / 2})`)
        .attr('text-anchor', 'middle')
        .text('McCabe Complexity');
      svg
        .selectAll('circle.hb')
        .data(pts)
        .join('circle')
        .attr('class', 'hb')
        .attr('cx', (d) => x(d.commits))
        .attr('cy', (d) => y(d.mccabe))
        .attr('r', (d) => Math.min(18, Math.max(5, Math.sqrt(d.loc) * 0.45)))
        .attr('fill', (d) => (d.mccabe >= 25 ? '#ef4444' : d.commits >= 6 ? '#f59e0b' : '#38bdf8'))
        .attr('fill-opacity', 0.72)
        .attr('stroke', '#fff')
        .attr('stroke-width', 0.8)
        .style('cursor', 'pointer')
        .on('mousemove', (ev, d) =>
          showTip(
            ev,
            Portal.html`<strong>${d.path}</strong><br>Commits: ${d.commits} · McCabe: ${d.mccabe} · LOC: ${d.loc}<br><em>Click to open in Reader</em>`,
          ),
        )
        .on('mouseleave', hideTip)
        .on('click', (_, d) => openInReader(d.path));
    }
  }

  // Tab 3b: Parallel Coordinates (LOC, McCabe, Cognitive, MI)
  if (typeof d3 !== 'undefined' && cfiles.length) {
    const dims = ['loc', 'mccabe', 'cognitive', 'maintainability_index'];
    const labels = { loc: 'LOC', mccabe: 'McCabe', cognitive: 'Cognitive', maintainability_index: 'MI (0-100)' };
    const W = 440,
      H = 225,
      padX = 36,
      padY = 26;
    const svg = d3.select('#chart-parallel').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const x = d3
      .scalePoint()
      .domain(dims)
      .range([padX, W - padX]);
    const yScales = {};
    dims.forEach((d) => {
      const mx =
        d === 'maintainability_index'
          ? 100
          : Math.max(
              10,
              d3.max(cfiles, (f) => f[d] || 0),
            );
      yScales[d] = d3
        .scaleLinear()
        .domain([0, mx])
        .range([H - padY, padY]);
    });
    const lineGen = d3.line();
    svg
      .selectAll('path.pc')
      .data(cfiles.slice(0, 25))
      .join('path')
      .attr('class', 'pc')
      .attr('fill', 'none')
      .attr('d', (f) => lineGen(dims.map((d) => [x(d), yScales[d](f[d] || 0)])))
      .attr('stroke', (f) => (f.mccabe >= 60 ? '#ef4444' : f.mccabe >= 30 ? '#fbbf24' : '#38bdf8'))
      .attr('stroke-opacity', 0.45)
      .attr('stroke-width', 1.4)
      .style('cursor', 'pointer')
      .on('mouseenter', function (ev, f) {
        d3.select(this).attr('stroke-opacity', 1).attr('stroke-width', 2.8);
        showTip(
          ev,
          Portal.html`<strong>${f.path}</strong><br>LOC:${f.loc} · McCabe:${f.mccabe} · Cog:${f.cognitive} · MI:${f.maintainability_index}`,
        );
      })
      .on('mouseleave', function () {
        d3.select(this).attr('stroke-opacity', 0.45).attr('stroke-width', 1.4);
        hideTip();
      })
      .on('click', (_, f) => openInReader(f.path));

    dims.forEach((d) => {
      const gx = svg
        .append('g')
        .attr('transform', `translate(${x(d)},0)`)
        .call(d3.axisLeft(yScales[d]).ticks(4))
        .attr('color', '#a1a1aa');
      gx.append('text')
        .attr('y', 14)
        .attr('text-anchor', 'middle')
        .attr('fill', '#e5e7eb')
        .attr('font-size', 10)
        .attr('font-weight', 600)
        .text(labels[d]);
    });
  }

  document.getElementById('cnt-hot').textContent = hots.length;
  document.getElementById('list-hotspots').innerHTML = Portal.html`${
    hots.length
      ? Portal.html.join(
          hots.map(
            (h) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${h.path}"><strong>${h.path}</strong> — ${h.commits} commits · ${h.lines_churned} LOC churned · McCabe <strong>${h.max_mccabe ?? 1}</strong> · CodeScene Risk <strong>${h.codescene_risk ?? h.hotspot_score}</strong></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Git history not available in this environment.</div>`
  }`;

  const htcs = git.hidden_temporal_coupling || (hv4.codescene_risk || {}).hidden_temporal_coupling || [];
  const htcBadge = document.getElementById('cnt-htc');
  const htcList = document.getElementById('list-htc');
  if (htcBadge) htcBadge.textContent = htcs.length;
  if (htcList) {
    htcList.innerHTML = Portal.html`${
      htcs.length
        ? Portal.html.join(
            htcs.map(
              (t) =>
                Portal.html`<div class="ah-row"><strong>${t.co_changes}×</strong> (${t.coupling_ratio_pct ?? Math.round((t.coupling_strength || 0) * 100)}%): <code style="cursor:pointer;color:#f59e0b;" data-action="openInReader" data-arg="${t.file_a}">${t.file_a}</code> ↔ <code style="cursor:pointer;color:#f59e0b;" data-action="openInReader" data-arg="${t.file_b}">${t.file_b}</code></div>`,
            ),
            '',
          )
        : Portal.html`<div class="ah-empty">Zero hidden temporal coupling pairs (no-import co-changes &ge;3) detected.</div>`
    }`;
  }

  const fg = data.fitness_gate || {};
  const fgBadge = document.getElementById('cnt-fitness');
  const fgList = document.getElementById('list-fitness');
  if (fgBadge) {
    fgBadge.textContent = fg.available
      ? fg.passed
        ? `PASS (${fg.rules_count} rules)`
        : `FAIL (${fg.errors_count} err)`
      : 'Not configured';
  }
  if (fgList) {
    if (!fg.available) {
      fgList.innerHTML = '<div class="ah-empty">No <code>.arch-rules.json</code> configured in project root.</div>';
    } else if (!(fg.violations || []).length) {
      fgList.innerHTML = Portal.html`<div class="ah-row" style="color:#34d399;"><strong>PASS</strong> — All ${fg.rules_count || 0} architectural boundary rules satisfied (0 violations).</div>`;
    } else {
      fgList.innerHTML = Portal.html.join(
        fg.violations.map(
          (v) =>
            Portal.html`<div class="ah-row"><span class="ah-prio" style="background:${v.severity === 'ERROR' ? '#ef4444' : '#f59e0b'};color:#0f0f0f;">${v.severity}</span><strong>${v.rule_id}</strong>: <code>${v.source}</code> → <code>${v.target}</code> — ${v.message || ''}</div>`,
        ),
        '',
      );
    }
  }

  const tcs = git.temporal_coupling || [];
  document.getElementById('cnt-tc').textContent = tcs.length;
  document.getElementById('list-tc').innerHTML = Portal.html`${
    tcs.length
      ? Portal.html.join(
          tcs.map(
            (t) =>
              Portal.html`<div class="ah-row"><strong>${t.co_changes}×</strong> co-changed: <code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${t.file_a}">${t.file_a}</code> ↔ <code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${t.file_b}">${t.file_b}</code></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No strong temporal coupling pairs (>=3 co-changes) detected.</div>`
  }`;

  document.getElementById('cnt-cc').textContent = cfiles.length;
  document.getElementById('list-complex').innerHTML = Portal.html`${
    cfiles.length
      ? Portal.html.join(
          cfiles.map(
            (f) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${f.path}"><strong>${f.path}</strong> — McCabe: <strong>${f.mccabe}</strong> · Cognitive: ${f.cognitive} · MI: <strong>${f.maintainability_index}/100</strong> · LOC: ${f.loc}${f.worst_fn ? Portal.html` · worst fn: <code>${f.worst_fn.name}()</code> (cc=${f.worst_fn.mccabe})` : ''}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No complexity metrics computed yet.</div>`
  }`;

  // Tab 4: Test-to-Code Ratio & Coverage
  const ext = data.extended_checks || {};
  const tr = ext.test_ratio || {};
  document.getElementById('tr-badge').textContent = `${tr.ratio_pct ?? 0}%`;
  document.getElementById('list-tr').innerHTML = Portal.html.join(
    [
      Portal.html`<div class="ah-row"><strong>Production Source Files:</strong> ${tr.prod_files ?? 0}</div>`,
      Portal.html`<div class="ah-row"><strong>Test / Spec Files:</strong> ${tr.test_files ?? 0}</div>`,
      Portal.html`<div class="ah-row"><strong>Test-to-Code Ratio:</strong> <strong>${tr.ratio_pct ?? 0}%</strong></div>`,
    ],
    '',
  );

  document.getElementById('cov-badge').textContent = cov.available
    ? `${cov.overall_pct}% (${cov.files_measured} files)`
    : 'No report';
  document.getElementById('list-cov').innerHTML = Portal.html`${
    cov.available
      ? Portal.html.join(
          (cov.lowest_covered || []).map(
            (c) => Portal.html`<div class="ah-row"><strong>${c.coverage_pct}%</strong> — <code>${c.path}</code></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No coverage.xml or lcov.info found in workspace root. Run pytest --cov-report=xml or vitest --coverage to populate automatically.</div>`
  }`;

  // Tab 5: Security Hygiene, Code Clones, Dependency Pinning, Layer Violations, SQL/Perf & DB Health
  const secF = (ext.security_hygiene || {}).findings || [];
  document.getElementById('cnt-sec').textContent = (ext.security_hygiene || {}).findings_count || 0;
  document.getElementById('list-sec').innerHTML = Portal.html`${
    secF.length
      ? Portal.html.join(
          secF.map(
            (f) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${f.path}"><strong>[${f.rule}]</strong> <code>${f.path}:${f.line}</code></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero risky security patterns (eval/exec/pickle/shell=True) in production code!</div>`
  }`;

  const clones = (ext.code_clones || {}).top_clones || [];
  document.getElementById('cnt-clones').textContent = (ext.code_clones || {}).count || 0;
  document.getElementById('list-clones').innerHTML = Portal.html`${
    clones.length
      ? Portal.html.join(
          clones.map(
            (c) =>
              Portal.html`<div class="ah-row"><strong>${c.occurrences}× files</strong>: ${Portal.html.join(
                c.files.map(
                  (p) =>
                    Portal.html`<code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${p}">${p}</code>`,
                ),
                ', ',
              )}<br><span style="color:#8b8b8b;font-size:11px;">${c.preview}</span></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero 6-line copy-paste clones detected!</div>`
  }`;

  const unp = (ext.dependency_hygiene || {}).unpinned || [];
  document.getElementById('cnt-deps').textContent = (ext.dependency_hygiene || {}).unpinned_count || 0;
  document.getElementById('list-deps').innerHTML = Portal.html`${
    unp.length
      ? Portal.html.join(
          unp.map((d) => Portal.html`<div class="ah-row"><strong>${d.file}</strong>: <code>${d.dep}</code></div>`),
          '',
        )
      : Portal.html`<div class="ah-empty">All declared dependencies are pinned!</div>`
  }`;
  const viols = data.layer_violations || [];
  document.getElementById('cnt-viol').textContent = viols.length;
  document.getElementById('list-viol').innerHTML = Portal.html`${
    viols.length
      ? Portal.html.join(
          viols.map((v) => Portal.html`<div class="ah-row"><strong>${v.rule}</strong><br>${v.detail}</div>`),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero UI → DB layer violations.</div>`
  }`;

  const perf = comp.perf_bloat || {};
  const smells = (perf.sql_smells || [])
    .map(
      (x) =>
        Portal.html`<div class="ah-row"><strong>SQL SELECT * (${x.select_star_count}×)</strong> — <code>${x.path}</code></div>`,
    )
    .concat(
      (perf.large_files || []).map(
        (x) =>
          Portal.html`<div class="ah-row"><strong>Large File (${x.size_kb} KB)</strong> — <code>${x.path}</code></div>`,
      ),
    );
  document.getElementById('cnt-sql').textContent = smells.length;
  document.getElementById('list-sql').innerHTML = Portal.html`${
    smells.length
      ? Portal.html.join(smells, '')
      : Portal.html`<div class="ah-empty">No large files (>500KB) or SELECT * smells detected.</div>`
  }`;

  const htCount = dbh.hypertables_count || 0;
  const caggCount = dbh.caggs_count || 0;
  document.getElementById('cnt-db').textContent =
    `${dbh.total_tables || 0} tables · ⚡${htCount} HT · 📊${caggCount} CAGG`;
  if (dbh.available) {
    const dbRows = [];
    (dbh.hypertables || []).forEach((ht) => {
      const meta = [
        ht.time_column ? `time: ${ht.time_column}` : '',
        ht.chunk_interval ? `chunk: ${ht.chunk_interval}` : '',
        ht.compression_enabled ? 'compressed' : '',
      ]
        .filter(Boolean)
        .join(' · ');
      dbRows.push(
        Portal.html`<div class="ah-row"><span class="ah-ts-badge ah-ts-ht">⚡ Hypertable</span><code>${ht.name}</code>${meta ? Portal.html` <span style="color:#9ca3af;font-size:11px;">(${meta})</span>` : ''}</div>`,
      );
    });
    (dbh.caggs || []).forEach((cg) => {
      dbRows.push(
        Portal.html`<div class="ah-row"><span class="ah-ts-badge ah-ts-cagg">📊 CAGG</span><code>${cg.name}</code>${cg.source_table ? Portal.html` <span style="color:#9ca3af;font-size:11px;">← ${cg.source_table}</span>` : ''}</div>`,
      );
    });
    (dbh.tables_without_pk || []).forEach((t) => {
      dbRows.push(
        Portal.html`<div class="ah-row"><span class="ah-prio ah-p2">NO PK</span>Table missing explicit PK: <code>${t}</code></div>`,
      );
    });
    document.getElementById('list-db').innerHTML = Portal.html`${
      dbRows.length
        ? Portal.html.join(dbRows, '')
        : Portal.html`<div class="ah-empty">All indexed DB tables have primary keys.</div>`
    }`;
  } else {
    document.getElementById('list-db').innerHTML = '<div class="ah-empty">No db-schema.json indexed.</div>';
  }

  // Tab 6: AI Readiness, Context Bombs & Orphans
  const hv4 = data.health_v4 || {};
  const scAi = hv4.supply_chain_and_ai || {};
  const drift = scAi.llms_txt_drift || {};
  const driftBadge =
    drift.status === 'fresh'
      ? Portal.html`<span style="color:#34d399;">fresh</span>`
      : drift.status === 'stale'
        ? Portal.html`<span style="color:#f59e0b;">stale (${drift.drift_hours}h behind git)</span>`
        : Portal.html`<span style="color:#f87171;">missing</span>`;
  document.getElementById('ai-score-badge').textContent = ai.score != null ? `${ai.score}/100` : 'N/A';
  document.getElementById('list-ai').innerHTML = Portal.html.join(
    [
      Portal.html`<div class="ah-row"><strong>Python Docstring Coverage:</strong> ${ai.docstring_coverage_pct ?? 0}% (${ai.python_functions_analyzed ?? 0} functions analyzed)</div>`,
      Portal.html`<div class="ah-row"><strong>Python Type-Hint Coverage:</strong> ${ai.type_hint_coverage_pct ?? 0}%</div>`,
      Portal.html`<div class="ah-row"><strong>llms.txt Freshness vs Git:</strong> ${driftBadge}${drift.path ? Portal.html` (<code>${drift.path}</code>)` : ''}</div>`,
      Portal.html`<div class="ah-row"><strong>Machine-Readable Manifests:</strong> <a href="/llms.txt" target="_blank" style="color:#38bdf8;">/llms.txt</a> · <a href="/llms-full.txt" target="_blank" style="color:#38bdf8;">/llms-full.txt</a> · <code>/api/context-pack</code> · <code>MCP --code-mode</code></div>`,
    ],
    '',
  );

  const bombs = scAi.context_bombs || [];
  document.getElementById('cnt-bombs').textContent = scAi.context_bombs_count || 0;
  document.getElementById('list-bombs').innerHTML = Portal.html`${
    bombs.length
      ? Portal.html.join(
          bombs.map(
            (b) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${b.path}"><strong>${b.loc} LOC</strong> (${b.size_kb} KB) — <code>${b.path}</code></div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero oversized LLM Context Bombs (&gt;800 LOC / &gt;30KB) detected!</div>`
  }`;

  // ── Health Engine 4.0 Charts & Interactive Cards (ADR-075) ──
  // Chart #1: CodeScene Risk Matrix Bubble Chart (Tab 3)
  const csRisk = hv4.codescene_risk || {};
  const topRisks = csRisk.top_risks || [];
  document.getElementById('cnt-cs-risk').textContent = topRisks.length;
  if (typeof d3 !== 'undefined' && topRisks.length) {
    const W = 520,
      H = 230,
      pad = 38;
    const svg = d3.select('#chart-codescene-risk').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const x = d3
      .scaleLinear()
      .domain([0, Math.max(5, d3.max(topRisks, (d) => d.commits) * 1.15)])
      .range([pad, W - 20]);
    const y = d3
      .scaleLinear()
      .domain([0, Math.max(10, d3.max(topRisks, (d) => d.risk_score) * 1.15)])
      .range([H - pad, 16]);
    svg
      .append('g')
      .attr('transform', `translate(0,${H - pad})`)
      .call(d3.axisBottom(x).ticks(5))
      .attr('color', '#a1a1aa');
    svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(5)).attr('color', '#a1a1aa');
    svg
      .append('text')
      .attr('x', W / 2)
      .attr('y', H - 4)
      .attr('fill', '#9ca3af')
      .attr('font-size', 10)
      .attr('text-anchor', 'middle')
      .text('Git Commits (90d)');
    svg
      .append('text')
      .attr('x', 12)
      .attr('y', H / 2)
      .attr('fill', '#9ca3af')
      .attr('font-size', 10)
      .attr('transform', `rotate(-90,12,${H / 2})`)
      .attr('text-anchor', 'middle')
      .text('CodeScene Risk Score');
    svg
      .selectAll('circle.cs')
      .data(topRisks)
      .join('circle')
      .attr('class', 'cs')
      .attr('cx', (d) => x(d.commits))
      .attr('cy', (d) => y(d.risk_score))
      .attr('r', (d) => Math.min(18, Math.max(5, Math.sqrt(d.mccabe || 4) * 1.8)))
      .attr('fill', (d) => (d.risk_score >= 30 ? '#ef4444' : d.risk_score >= 12 ? '#f59e0b' : '#38bdf8'))
      .attr('fill-opacity', 0.75)
      .attr('stroke', '#fff')
      .attr('stroke-width', 0.8)
      .style('cursor', 'pointer')
      .on('mousemove', (ev, d) =>
        showTip(
          ev,
          Portal.html`<strong>${d.path}</strong><br>Risk: <strong>${d.risk_score}</strong> · Commits: ${d.commits} · McCabe: ${d.mccabe} · Cov: ${d.coverage_pct}%<br><em>Click → Reader</em>`,
        ),
      )
      .on('mouseleave', hideTip)
      .on('click', (_, d) => openInReader(d.path));
  } else {
    document.getElementById('chart-codescene-risk').innerHTML =
      '<div class="ah-empty">No git churn hotspots available for CodeScene Risk Matrix.</div>';
  }

  const busDoms = csRisk.bus_factor_by_domain || [];
  document.getElementById('cnt-bus-dom').textContent = busDoms.length;
  document.getElementById('list-bus-dom').innerHTML = Portal.html`${
    busDoms.length
      ? Portal.html.join(
          busDoms.map(
            (b) =>
              Portal.html`<div class="ah-row"><strong>${b.domain}</strong> — ${b.single_author_hotspots} single-author hotspot(s) (max ${b.max_commits} commits)</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">No single-author domain hotspots detected in last 90d.</div>`
  }`;

  // Ownership & Conway's Law Map (ADR-077)
  (async function loadOwnership() {
    let ow = null;
    for (const u of ['/api/ownership', '../data/ownership.json', 'data/ownership.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          const j = await r.json();
          if (j && Array.isArray(j.domains)) {
            ow = j;
            break;
          }
        }
      } catch (_) {}
    }
    const doms = (ow && ow.domains) || [];
    document.getElementById('cnt-own').textContent =
      `${doms.length} domains${ow && ow.codeowners_file ? ' · CODEOWNERS' : ''}`;
    document.getElementById('list-own').innerHTML = Portal.html`${
      doms.length
        ? Portal.html.join(
            doms.map((d) => {
              const stCol =
                d.conway_status === 'Healthy' ? '#34d399' : d.conway_status.includes('Single') ? '#f59e0b' : '#ef4444';
              const owners =
                d.codeowners && d.codeowners.length
                  ? d.codeowners.join(', ')
                  : (d.top_authors || [])
                      .slice(0, 2)
                      .map((a) => `${a.author} (${a.share_pct}%)`)
                      .join(', ') || 'n/a';
              return Portal.html`<div class="ah-row"><span class="ah-prio" style="background:${stCol};color:#0f0f0f;">${d.conway_status}</span><strong>${d.domain}</strong> — Bus Factor: <strong>${d.bus_factor}</strong> · Authors: ${d.unique_authors} · Touches: ${d.total_touches} · Owner(s): <code>${owners}</code></div>`;
            }),
            '',
          )
        : Portal.html`<div class="ah-empty">No ownership/git history data available yet.</div>`
    }`;
  })();

  // Enrich temporal coupling with coupling ratio % if available
  const tcEnriched = csRisk.temporal_coupling_enriched || [];
  if (tcEnriched.length) {
    document.getElementById('list-tc').innerHTML = Portal.html.join(
      tcEnriched.map(
        (t) =>
          Portal.html`<div class="ah-row"><strong>${t.co_changes}×</strong> (${t.coupling_ratio_pct}% ratio): <code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${t.file_a}">${t.file_a}</code> ↔ <code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${t.file_b}">${t.file_b}</code></div>`,
      ),
      '',
    );
  }

  // Chart #2: Per-Domain Test-to-Code Ratio Horizontal Bar Chart (Tab 4)
  const tq = hv4.test_quality || {};
  const domTests = (tq.by_domain || []).slice(0, 14);
  if (typeof d3 !== 'undefined' && domTests.length) {
    const W = 500,
      rowH = 20,
      H = Math.max(160, domTests.length * rowH + 34),
      lp = 150,
      rp = 46;
    const svg = d3.select('#chart-domain-tests').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const x = d3
      .scaleLinear()
      .domain([0, Math.max(100, d3.max(domTests, (d) => d.ratio_pct) || 100)])
      .range([lp, W - rp]);
    const y = d3
      .scaleBand()
      .domain(domTests.map((d) => d.domain))
      .range([10, H - 24])
      .padding(0.24);
    svg
      .selectAll('rect.dt')
      .data(domTests)
      .join('rect')
      .attr('class', 'dt')
      .attr('x', lp)
      .attr('y', (d) => y(d.domain))
      .attr('width', (d) => Math.max(3, x(d.ratio_pct) - lp))
      .attr('height', y.bandwidth())
      .attr('rx', 3)
      .attr('fill', (d) => (d.ratio_pct < 20 ? '#ef4444' : d.ratio_pct < 50 ? '#f59e0b' : '#34d399'))
      .on('mousemove', (ev, d) =>
        showTip(
          ev,
          Portal.html`<strong>${d.domain}</strong><br>Test files: ${d.test_files} / Prod files: ${d.prod_files} (${d.ratio_pct}%)`,
        ),
      )
      .on('mouseleave', hideTip);
    svg
      .selectAll('text.dl')
      .data(domTests)
      .join('text')
      .attr('class', 'dl')
      .attr('x', lp - 6)
      .attr('y', (d) => y(d.domain) + y.bandwidth() * 0.72)
      .attr('text-anchor', 'end')
      .attr('fill', '#d4d4d8')
      .attr('font-size', 10)
      .text((d) => (d.domain.length > 22 ? d.domain.slice(0, 21) + '…' : d.domain));
    svg
      .selectAll('text.dv')
      .data(domTests)
      .join('text')
      .attr('class', 'dv')
      .attr('x', (d) => Math.max(lp + 6, x(d.ratio_pct) + 5))
      .attr('y', (d) => y(d.domain) + y.bandwidth() * 0.72)
      .attr('fill', '#9ca3af')
      .attr('font-size', 10)
      .text((d) => `${d.ratio_pct}%`);
  } else {
    document.getElementById('chart-domain-tests').innerHTML =
      '<div class="ah-empty">No per-domain test ratio data available.</div>';
  }

  const tSmells = tq.test_smells || [];
  document.getElementById('cnt-test-smells').textContent = tq.test_smells_count || 0;
  document.getElementById('list-test-smells').innerHTML = Portal.html`${
    tSmells.length
      ? Portal.html.join(
          tSmells.map(
            (sm) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${sm.path}"><strong>[${sm.rule}]</strong> <code>${sm.path}:${sm.line}</code> — ${sm.detail}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero test smells (assert-less, skipped, or sleep) detected!</div>`
  }`;

  // Chart #3: Enterprise Findings Severity Breakdown Stacked Bar Chart (Tab 5)
  const sevSum = hv4.severity_summary || [];
  if (typeof d3 !== 'undefined' && sevSum.length) {
    const W = 760,
      H = 205,
      pad = 38;
    const svg = d3.select('#chart-severity').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const keys = ['critical', 'high', 'medium'];
    const colors = { critical: '#ef4444', high: '#f59e0b', medium: '#38bdf8' };
    const stacked = d3.stack().keys(keys)(sevSum);
    const x = d3
      .scaleBand()
      .domain(sevSum.map((d) => d.category))
      .range([pad, W - 20])
      .padding(0.32);
    const maxY = Math.max(5, d3.max(sevSum, (d) => (d.critical || 0) + (d.high || 0) + (d.medium || 0)) * 1.15);
    const y = d3
      .scaleLinear()
      .domain([0, maxY])
      .range([H - pad, 18]);
    svg
      .append('g')
      .attr('transform', `translate(0,${H - pad})`)
      .call(d3.axisBottom(x))
      .attr('color', '#9ca3af');
    svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(4)).attr('color', '#a1a1aa');
    stacked.forEach((layer) => {
      svg
        .selectAll(`rect.s-${layer.key}`)
        .data(layer)
        .join('rect')
        .attr('x', (d) => x(d.data.category))
        .attr('y', (d) => y(d[1]))
        .attr('height', (d) => Math.max(0, y(d[0]) - y(d[1])))
        .attr('width', x.bandwidth())
        .attr('rx', 2)
        .attr('fill', colors[layer.key])
        .on('mousemove', (ev, d) =>
          showTip(
            ev,
            Portal.html`<strong>${d.data.category}</strong><br>CRITICAL: ${d.data.critical} · HIGH: ${d.data.high} · MEDIUM: ${d.data.medium}`,
          ),
        )
        .on('mouseleave', hideTip);
    });
  } else {
    document.getElementById('chart-severity').innerHTML =
      '<div class="ah-empty">No severity summary available yet.</div>';
  }

  // Tab 5 Health Engine 4.0 Cards
  const owasp = hv4.owasp_audit || {};
  const owList = owasp.findings || [];
  document.getElementById('cnt-owasp').textContent = owasp.findings_count || 0;
  document.getElementById('list-owasp').innerHTML = Portal.html`${
    owList.length
      ? Portal.html.join(
          owList.map(
            (f) =>
              Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${f.path}"><span class="ah-prio ${f.severity === 'CRITICAL' ? 'ah-p0' : f.severity === 'HIGH' ? 'ah-p1' : 'ah-p2'}">${f.severity}</span><strong>[${f.rule}]</strong> <code>${f.path}:${f.line}</code> — ${f.detail}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ah-empty">Zero OWASP secrets, SQLi AST, verify=False, CORS *, or XSS sinks detected!</div>`
  }`;

  const relAst = hv4.reliability_ast || {};
  document.getElementById('cnt-rel').textContent = relAst.total_issues || 0;
  const relRows = []
    .concat(
      (relAst.async_blocking || []).map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><span class="ah-prio ah-p0">ASYNC</span><code>${x.path}:${x.line}</code> — blocking <code>${x.call}</code> in <code>${x.func}()</code></div>`,
      ),
    )
    .concat(
      (relAst.missing_timeout || []).map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><span class="ah-prio ah-p1">TIMEOUT</span><code>${x.path}:${x.line}</code> — <code>${x.call}()</code> without timeout=</div>`,
      ),
    )
    .concat(
      (relAst.silent_except || []).map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><span class="ah-prio ah-p2">${x.kind}</span><code>${x.path}:${x.line}</code></div>`,
      ),
    );
  document.getElementById('list-rel').innerHTML = Portal.html`${
    relRows.length
      ? Portal.html.join(relRows.slice(0, 30), '')
      : Portal.html`<div class="ah-empty">Zero reliability/resilience AST anti-patterns detected!</div>`
  }`;

  const apiGov = hv4.api_governance || {};
  document.getElementById('cnt-api').textContent =
    `${apiGov.unprotected_count || 0} unauth / ${apiGov.mutating_routes_scanned || 0}`;
  const apiRows = []
    .concat([
      Portal.html`<div class="ah-row"><strong>OpenAPI Spec:</strong> ${(apiGov.openapi_spec || {}).present ? Portal.html`<code>${apiGov.openapi_spec.path}</code> (age ${apiGov.openapi_spec.age_days}d)` : 'Not found in repo root'}</div>`,
    ])
    .concat(
      (apiGov.unprotected_mutating_routes || []).map(
        (r) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${r.path}"><span class="ah-prio ah-p1">NO AUTH</span><strong>${r.method}</strong> <code>${r.route}</code> (${r.path}:${r.line})</div>`,
      ),
    )
    .concat(
      (apiGov.missing_response_model || [])
        .slice(0, 10)
        .map(
          (r) =>
            Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${r.path}"><span class="ah-prio ah-p2">NO MODEL</span><strong>${r.method}</strong> <code>${r.route}</code> (${r.path}:${r.line})</div>`,
        ),
    );
  document.getElementById('list-api').innerHTML = Portal.html.join(apiRows, '');

  const dbGov = hv4.db_governance || {};
  document.getElementById('cnt-db-gov').textContent =
    (dbGov.n_plus_one_count || 0) + (dbGov.unbounded_select_count || 0) + (dbGov.unreferenced_tables_count || 0);
  const dbGovRows = []
    .concat(
      (dbGov.n_plus_one_loops || []).map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><span class="ah-prio ah-p1">N+1 LOOP</span><code>${x.path}:${x.line}</code> — <code>${x.call}</code></div>`,
      ),
    )
    .concat(
      (dbGov.unbounded_selects || []).map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><span class="ah-prio ah-p2">UNBOUNDED</span><code>${x.path}:${x.line}</code> — ${x.snippet}</div>`,
      ),
    )
    .concat(
      (dbGov.unreferenced_tables || []).map(
        (t) =>
          Portal.html`<div class="ah-row"><span class="ah-prio ah-p2">UNUSED TBL</span>Table <code>${t}</code> not referenced in production source</div>`,
      ),
    );
  document.getElementById('list-db-gov').innerHTML = Portal.html`${
    dbGovRows.length
      ? Portal.html.join(dbGovRows.slice(0, 30), '')
      : Portal.html`<div class="ah-empty">Zero N+1 loops, unbounded SELECTs, or unreferenced DB tables!</div>`
  }`;

  const obs = hv4.observability || {};
  document.getElementById('cnt-obs').textContent = (obs.prod_print_count || 0) + (obs.prod_console_log_count || 0);
  const obsRows = [
    Portal.html`<div class="ah-row"><strong>Health Probe (/health):</strong> ${obs.has_health_probe ? Portal.html`<span style="color:#34d399;">Present</span>` : Portal.html`<span style="color:#f59e0b;">Missing</span>`} · <strong>Readiness (/ready):</strong> ${obs.has_ready_probe ? Portal.html`<span style="color:#34d399;">Present</span>` : Portal.html`<span style="color:#f59e0b;">Missing</span>`}</div>`,
    Portal.html`<div class="ah-row"><strong>Prod print():</strong> ${obs.prod_print_count || 0} · <strong>Prod console.log():</strong> ${obs.prod_console_log_count || 0}</div>`,
  ].concat(
    (obs.samples || [])
      .slice(0, 12)
      .map(
        (x) =>
          Portal.html`<div class="ah-row" style="cursor:pointer;" data-action="openInReader" data-arg="${x.path}"><code>${x.kind}</code> — <code>${x.path}:${x.line}</code></div>`,
      ),
  );
  document.getElementById('list-obs').innerHTML = Portal.html.join(obsRows, '');

  document.getElementById('cnt-sc').textContent = `${scAi.pyproject_unpinned_count || 0} unpinned`;
  const scRows = [
    Portal.html`<div class="ah-row"><strong>Lockfiles:</strong> ${
      scAi.has_lockfile
        ? Portal.html.join(
            (scAi.lockfiles_present || []).map((l) => Portal.html`<code>${l}</code>`),
            ', ',
          )
        : Portal.html`<span style="color:#f59e0b;">No lockfile detected</span>`
    }</div>`,
  ].concat(
    (scAi.pyproject_unpinned || []).map(
      (d) => Portal.html`<div class="ah-row"><strong>${d.file}</strong>: <code>${d.dep}</code></div>`,
    ),
  );
  document.getElementById('list-sc').innerHTML = Portal.html.join(scRows, '');

  const orphans = data.orphans || [];
  document.getElementById('cnt-orphans').textContent = s.orphan_count || orphans.length;
  function renderOrphans(q) {
    const low = (q || '').trim().toLowerCase();
    const filtered = low ? orphans.filter((o) => (o.path || o.id).toLowerCase().includes(low)) : orphans;
    document.getElementById('list-orphans').innerHTML = Portal.html`${
      filtered.length
        ? Portal.html.join(
            filtered.slice(0, 50).map((o) => Portal.html`<div class="ah-row">${o.path || o.id}</div>`),
            '',
          )
        : Portal.html`<div class="ah-empty">No matching orphan files.</div>`
    }`;
  }
  renderOrphans('');
  document.getElementById('orphan-filter').addEventListener('input', (e) => renderOrphans(e.target.value));

  // Export Markdown & SARIF 2.1.0 (works both live & offline static export!)
  function downloadBlob(name, text, mime) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: mime }));
    a.download = name;
    a.click();
  }
  const mdBtn = document.getElementById('btn-exp-md');
  if (mdBtn) {
    mdBtn.addEventListener('click', () => {
      const lines = [
        `# Health & Audit Executive Summary`,
        ``,
        `- **Health Score**: **${s.health_score ?? 0}/100** (Grade **${s.grade ?? '-'}**)`,
        `- **Modules**: ${s.total_modules ?? 0} · **Edges**: ${s.total_edges ?? 0} · **Cycles**: ${s.cycle_count ?? 0}`,
        `- **OWASP Findings**: ${owasp.findings_count ?? 0} · **Reliability AST**: ${relAst.total_issues ?? 0} · **DB N+1**: ${dbGov.n_plus_one_count ?? 0} · **API Unauth**: ${apiGov.unprotected_count ?? 0}`,
        ``,
        `## Top Fix Queue`,
        ...fq.map((f) => `- **[${f.priority}] [${f.category}]** \`${f.target}\` — ${f.action}`),
      ];
      downloadBlob('health-audit-report.md', lines.join('\n') + '\n', 'text/markdown;charset=utf-8');
    });
  }
  const sarifBtn = document.getElementById('btn-exp-sarif');
  if (sarifBtn) {
    sarifBtn.addEventListener('click', () => {
      const results = (owasp.findings || []).map((f) => ({
        ruleId: `KP-OWASP-${f.rule}`,
        level: f.severity === 'CRITICAL' || f.severity === 'HIGH' ? 'error' : 'warning',
        message: { text: f.detail || f.rule },
        locations: [{ physicalLocation: { artifactLocation: { uri: f.path }, region: { startLine: f.line || 1 } } }],
      }));
      const sarif = {
        $schema: 'https://json.schemastore.org/sarif-2.1.0.json',
        version: '2.1.0',
        runs: [{ tool: { driver: { name: 'Knowledge Portal Health Engine 4.0', version: '4.0.0' } }, results }],
      };
      downloadBlob('health-audit.sarif.json', JSON.stringify(sarif, null, 2), 'application/json');
    });
  }

  // Tab 8: Compliance & Audit Evidence Pack (ADR-078)
  (async function loadCompliance() {
    let ce = null;
    for (const u of ['/api/compliance', '../data/compliance-evidence.json', 'data/compliance-evidence.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          const j = await r.json();
          if (j && Array.isArray(j.controls)) {
            ce = j;
            break;
          }
        }
      } catch (_) {}
    }
    if (!ce) {
      document.getElementById('list-comp').innerHTML =
        '<div class="ah-empty">Run portal scan to generate compliance-evidence.json.</div>';
      return;
    }
    const fw = ce.frameworks || {};
    const cs = ce.summary || {};
    document.getElementById('comp-kpis').innerHTML = Portal.html.join(
      [
        { lbl: 'Overall Readiness', val: `${cs.overall_readiness_pct ?? 0}%` },
        { lbl: 'SOC2 Type II', val: `${(fw.SOC2 || {}).readiness_pct ?? 0}%` },
        { lbl: 'ISO 27001:2022', val: `${(fw.ISO27001 || {}).readiness_pct ?? 0}%` },
        { lbl: 'EU AI Act', val: `${(fw.EU_AI_ACT || {}).readiness_pct ?? 0}%` },
        {
          lbl: 'Controls PASS / WARN / FAIL',
          val: `${cs.pass_count ?? 0} / ${cs.warn_count ?? 0} / ${cs.fail_count ?? 0}`,
        },
      ].map(
        (k) =>
          Portal.html`<div class="ah-kpi"><div class="ah-kpi-val">${k.val}</div><div class="ah-kpi-lbl">${k.lbl}</div></div>`,
      ),
      '',
    );
    document.getElementById('list-comp').innerHTML = Portal.html.join(
      (ce.controls || []).map((c) => {
        const col = c.status === 'PASS' ? '#34d399' : c.status === 'WARN' ? '#f59e0b' : '#ef4444';
        return Portal.html`<div class="ah-row"><span class="ah-prio" style="background:${col};color:#0f0f0f;">${c.status}</span><strong>[${c.framework} ${c.control_id}]</strong> ${c.title} — <span style="color:#9ca3af;">${c.evidence}</span></div>`;
      }),
      '',
    );
    const evBtn = document.getElementById('btn-exp-evidence');
    if (evBtn)
      evBtn.addEventListener('click', () =>
        downloadBlob('compliance-evidence-pack.json', JSON.stringify(ce, null, 2), 'application/json'),
      );
  })();

  // Tab 9: Runtime Bugs v2 (Python AST + Vue/TS), CI/CD Hardening & CVE/SBOM (ADR-080 P0)
  (async function loadRuntimeBugsAndCiCve() {
    let iac = null;
    for (const u of ['/api/iac-topology', '../data/iac-topology.json', 'data/iac-topology.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          const j = await r.json();
          if (j && Array.isArray(j.misconfigs)) {
            iac = j;
            break;
          }
        }
      } catch (_) {}
    }
    let cve = data.cve_report || null;
    if (!cve || !Array.isArray(cve.vulnerabilities)) {
      for (const u of ['/api/cve-report', '../data/cve-report.json', 'data/cve-report.json']) {
        try {
          const r = await fetch(u);
          if (r.ok) {
            const j = await r.json();
            if (j && Array.isArray(j.vulnerabilities)) {
              cve = j;
              break;
            }
          }
        } catch (_) {}
      }
    }
    let sarif = data.sarif_findings || null;
    if (!sarif || !Array.isArray(sarif.findings)) {
      for (const u of ['/api/sarif-findings?detail=full', '../data/sarif-findings.json', 'data/sarif-findings.json']) {
        try {
          const r = await fetch(u);
          if (r.ok) {
            const j = await r.json();
            if (j && Array.isArray(j.findings)) {
              sarif = j;
              break;
            }
          }
        } catch (_) {}
      }
    }

    const rt2 = hv4.runtime_bugs_v2 || {};
    const rows = [];

    (rt2.findings || []).forEach((f) => {
      const isPy = String(f.language || 'python').toLowerCase() === 'python';
      rows.push({
        cat: isPy ? 'python' : 'frontend',
        catLabel: isPy ? 'Python AST' : 'Vue/TS',
        severity: String(f.severity || 'MEDIUM').toUpperCase(),
        rule: f.rule || 'RUNTIME_BUG',
        path: f.path || '',
        line: f.line || 1,
        detail: f.detail || '',
        remediation: f.remediation || '',
      });
    });

    ((iac && iac.misconfigs) || []).forEach((m) => {
      rows.push({
        cat: 'cicd',
        catLabel: 'CI/CD Hardening',
        severity: String(m.severity || 'MEDIUM').toUpperCase(),
        rule: m.rule || 'IAC_MISCONFIG',
        path: m.file || '',
        line: m.line || 1,
        detail: m.detail || '',
        remediation: m.remediation || '',
      });
    });

    ((cve && cve.vulnerabilities) || []).forEach((v) => {
      rows.push({
        cat: 'cve',
        catLabel: 'CVE/SBOM',
        severity: String(v.severity || 'MEDIUM').toUpperCase(),
        rule: v.id || 'CVE',
        path: v.source_file || 'sbom.cdx.json',
        line: 1,
        detail: `[${v.package}@${v.installed_version || '*'}] ${v.summary || ''}${v.in_sbom ? ' (SBOM matched)' : ''}`,
        remediation: v.fixed_version
          ? `Upgrade ${v.package} to >= ${v.fixed_version}`
          : `Review advisory ${v.advisory_id || v.id}`,
      });
    });

    ((sarif && sarif.findings) || []).forEach((sf) => {
      rows.push({
        cat: 'sarif',
        catLabel: `SARIF:${sf.tool || 'tool'}`,
        severity: String(sf.severity || 'MEDIUM').toUpperCase(),
        rule: sf.rule_id || 'SARIF',
        path: sf.path || sf.source || '',
        line: sf.line || 1,
        detail: sf.message || '',
        remediation: `Inspect ${sf.tool || 'SARIF'} rule ${sf.rule_id || ''} in ${sf.source || 'reports/*.sarif'}.`,
      });
    });

    const sevOrder = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };
    rows.sort((a, b) => (sevOrder[a.severity] ?? 4) - (sevOrder[b.severity] ?? 4) || a.path.localeCompare(b.path));

    const pyCnt = rows.filter((r) => r.cat === 'python').length;
    const feCnt = rows.filter((r) => r.cat === 'frontend').length;
    const ciCnt = rows.filter((r) => r.cat === 'cicd').length;
    const cveCnt = rows.filter((r) => r.cat === 'cve').length;
    const sarifCnt = rows.filter((r) => r.cat === 'sarif').length;
    const critCnt = rows.filter((r) => r.severity === 'CRITICAL').length;

    document.getElementById('cnt-rt-total').textContent = `${rows.length} findings`;
    document.getElementById('rt-kpis').innerHTML = Portal.html.join(
      [
        { val: rows.length, lbl: 'Total Findings' },
        { val: critCnt, lbl: 'CRITICAL Issues', col: critCnt > 0 ? '#ef4444' : '#34d399' },
        { val: pyCnt, lbl: 'Python AST Bugs', col: pyCnt > 0 ? '#f59e0b' : '#34d399' },
        { val: feCnt, lbl: 'Vue / TS Antipatterns', col: feCnt > 0 ? '#38bdf8' : '#34d399' },
        { val: ciCnt, lbl: 'CI/CD & IaC Hardening', col: ciCnt > 0 ? '#f59e0b' : '#34d399' },
        {
          val: cveCnt,
          lbl: `CVE / SBOM (${cve && cve.available ? 'Active' : 'No local report'})`,
          col: cveCnt > 0 ? '#ef4444' : '#34d399',
        },
        {
          val: sarifCnt,
          lbl: `SARIF (${sarif && sarif.available ? 'Active' : 'No SARIF'})`,
          col: sarifCnt > 0 ? '#f59e0b' : '#34d399',
        },
      ].map(
        (k) =>
          Portal.html`<div class="ah-kpi"><div class="ah-kpi-val" style="${k.col ? `color:${k.col};` : ''}">${k.val}</div><div class="ah-kpi-lbl">${k.lbl}</div></div>`,
      ),
      '',
    );

    let activeCat = 'all';
    let activeSev = 'all';
    const searchEl = document.getElementById('rt-search');
    const tbody = document.getElementById('rt-table-body');

    function renderTable() {
      const q = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
      const filtered = rows.filter((r) => {
        if (activeCat !== 'all' && r.cat !== activeCat) return false;
        if (activeSev !== 'all' && r.severity !== activeSev) return false;
        if (!q) return true;
        return `${r.rule} ${r.path} ${r.detail} ${r.remediation} ${r.catLabel}`.toLowerCase().includes(q);
      });
      if (!filtered.length) {
        tbody.innerHTML =
          '<tr><td colspan="5" class="ah-empty" style="text-align:center;padding:18px;">No findings match the selected filters.</td></tr>';
        return;
      }
      tbody.innerHTML = Portal.html.join(
        filtered.slice(0, 200).map((r) => {
          const pClass = r.severity === 'CRITICAL' ? 'ah-p0' : r.severity === 'HIGH' ? 'ah-p1' : 'ah-p2';
          const safePath = String(r.path ?? '');
          return Portal.html`<tr>
          <td><span class="ah-prio ${pClass}">${r.severity}</span></td>
          <td><span class="ah-badge">${r.catLabel}</span></td>
          <td><code>${r.rule}</code></td>
          <td><code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${safePath}">${r.path}:${r.line}</code></td>
          <td><div>${r.detail}</div>${r.remediation ? Portal.html`<div class="ah-remed">💡 ${r.remediation}</div>` : ''}</td>
        </tr>`;
        }),
        '',
      );
    }

    document.querySelectorAll('#rt-cat-bar .ah-chip[data-cat]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#rt-cat-bar .ah-chip[data-cat]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        activeCat = btn.dataset.cat;
        renderTable();
      });
    });
    document.querySelectorAll('#rt-cat-bar .ah-chip[data-sev]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#rt-cat-bar .ah-chip[data-sev]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        activeSev = btn.dataset.sev;
        renderTable();
      });
    });
    if (searchEl) searchEl.addEventListener('input', renderTable);
    renderTable();
  })();

  // Tab 10: Deep Audit — Dead Code, Migrations & SRE, Frontend & a11y, Telemetry, AST Clones (ADR-080 P1+P2)
  (async function loadDeepAuditTab10() {
    const dc = hv4.dead_code_symbols || {};
    const dcSum = dc.summary || {};
    const ms = hv4.migration_sre || {};
    const mig = ms.migration_safety || {};
    const sre = ms.sre_resilience || {};
    const feh = hv4.frontend_hygiene || {};
    const feSum = feh.summary || {};
    const qt = hv4.quality_telemetry || {};
    const qtSum = qt.summary || {};
    const scl = hv4.semantic_clones || {};

    const rows = [];

    // 1. Dead Code
    (dc.vue_unused_components || []).forEach((x) =>
      rows.push({
        cat: 'deadcode',
        catLabel: 'Dead Code',
        severity: String(x.severity || 'MEDIUM').toUpperCase(),
        rule: x.rule || 'DEAD_VUE_COMPONENT',
        path: x.file || '',
        line: x.line || 1,
        detail: x.detail || `Unused Vue component ${x.symbol || ''}`,
        remediation: x.remediation || '',
      }),
    );
    (dc.python_dead_symbols || []).forEach((x) =>
      rows.push({
        cat: 'deadcode',
        catLabel: 'Dead Code',
        severity: String(x.severity || 'LOW').toUpperCase(),
        rule: x.rule || 'DEAD_PYTHON_SYMBOL',
        path: x.file || '',
        line: x.line || 1,
        detail: x.detail || `Unreferenced Python symbol ${x.symbol || ''}`,
        remediation: x.remediation || '',
      }),
    );
    (dc.js_unused_exports || []).forEach((x) =>
      rows.push({
        cat: 'deadcode',
        catLabel: 'Dead Code',
        severity: String(x.severity || 'LOW').toUpperCase(),
        rule: x.rule || 'DEAD_JS_EXPORT',
        path: x.file || '',
        line: x.line || 1,
        detail: x.detail || `Unused JS/TS export ${x.symbol || ''}`,
        remediation: x.remediation || '',
      }),
    );

    // 2. Migrations & SRE
    (ms.findings || []).forEach((x) =>
      rows.push({
        cat: 'migsre',
        catLabel: 'Migrations & SRE',
        severity: String(x.severity || 'MEDIUM').toUpperCase(),
        rule: x.rule || 'MIG_SRE',
        path: x.path || '',
        line: x.line || 1,
        detail: x.detail || '',
        remediation: x.remediation || '',
      }),
    );

    // 3. Frontend & a11y
    (feh.findings || []).forEach((x) =>
      rows.push({
        cat: 'frontend',
        catLabel: 'Frontend & a11y',
        severity: String(x.severity || 'MEDIUM').toUpperCase(),
        rule: x.rule || 'FE_HYGIENE',
        path: x.path || '',
        line: x.line || 1,
        detail: x.detail || '',
        remediation: x.remediation || '',
      }),
    );

    // 4. Quality Telemetry (JUnit failures, Ruff, Mypy, TSC, Low-coverage domains)
    const junit = qt.junit || {};
    (junit.failed_tests || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'Quality Telemetry',
        severity: 'HIGH',
        rule: 'JUNIT_FAILURE',
        path: x.file || x.classname || 'junit.xml',
        line: 1,
        detail: `[${x.name}] ${x.message || 'Test failed'}`,
        remediation: 'Investigate failing test case in CI JUnit artifact.',
      }),
    );
    ((qt.ruff && qt.ruff.findings) || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'Quality Telemetry',
        severity: 'MEDIUM',
        rule: `RUFF_${x.code || 'LINT'}`,
        path: x.path || '',
        line: x.line || 1,
        detail: x.message || '',
        remediation: 'Run `ruff check --fix` to resolve lint diagnostics.',
      }),
    );
    ((qt.typecheck && qt.typecheck.mypy && qt.typecheck.mypy.findings) || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'Quality Telemetry',
        severity: 'MEDIUM',
        rule: `MYPY_${x.code || 'TYPE'}`,
        path: x.path || '',
        line: x.line || 1,
        detail: x.message || '',
        remediation: 'Resolve static type mismatch reported by mypy.',
      }),
    );
    ((qt.typecheck && qt.typecheck.tsc && qt.typecheck.tsc.findings) || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'Quality Telemetry',
        severity: 'MEDIUM',
        rule: x.code || 'TSC_ERROR',
        path: x.path || '',
        line: x.line || 1,
        detail: x.message || '',
        remediation: 'Resolve TypeScript / vue-tsc type error.',
      }),
    );
    ((qt.eslint && qt.eslint.findings) || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'ESLint',
        severity: x.severity === 'error' ? 'HIGH' : 'MEDIUM',
        rule: `ESLINT_${x.rule || 'RULE'}`,
        path: x.path || '',
        line: x.line || 1,
        detail: x.message || '',
        remediation: 'Fix ESLint diagnostic in frontend source.',
      }),
    );
    ((qt.knip && qt.knip.sample_files) || []).forEach((f) =>
      rows.push({
        cat: 'deadcode',
        catLabel: 'Knip',
        severity: 'LOW',
        rule: 'KNIP_UNUSED_FILE',
        path: f,
        line: 1,
        detail: 'Unused TS/Vue file reported by Knip.',
        remediation: 'Remove or export unused module.',
      }),
    );
    ((qt.vulture && qt.vulture.findings) || []).forEach((x) =>
      rows.push({
        cat: 'deadcode',
        catLabel: 'Vulture',
        severity: 'LOW',
        rule: 'VULTURE_DEAD_CODE',
        path: x.path || '',
        line: x.line || 1,
        detail: `${x.name || ''} (${x.confidence || 60}%): ${x.message || ''}`,
        remediation: 'Remove unused Python symbol or whitelist.',
      }),
    );
    ((qt.deptry && qt.deptry.findings) || []).forEach((x) =>
      rows.push({
        cat: 'telemetry',
        catLabel: 'Deptry',
        severity: 'MEDIUM',
        rule: `DEPTRY_${x.code || 'DEP'}`,
        path: x.path || '',
        line: 1,
        detail: `[${x.module || ''}] ${x.message || ''}`,
        remediation: 'Sync Python dependencies in pyproject.toml.',
      }),
    );
    ((qt.coverage && qt.coverage.by_domain) || []).forEach((d) => {
      if (Number(d.coverage_pct) < 50) {
        rows.push({
          cat: 'telemetry',
          catLabel: 'Quality Telemetry',
          severity: 'LOW',
          rule: 'LOW_DOMAIN_COVERAGE',
          path: d.domain || '',
          line: 1,
          detail: `Domain coverage is ${d.coverage_pct}% across ${d.files_measured || 0} measured files`,
          remediation: 'Add unit tests for uncovered branches in this domain.',
        });
      }
    });

    // 5. AST Semantic Clones
    (scl.top_clones || []).forEach((g) => {
      const fns = g.functions || [];
      const first = fns[0] || {};
      const peers = fns
        .slice(1, 4)
        .map((f) => `${f.file}:${f.line} (${f.name})`)
        .join(', ');
      rows.push({
        cat: 'clones',
        catLabel: 'AST Semantic Clones',
        severity: g.occurrences >= 4 ? 'HIGH' : 'MEDIUM',
        rule: `AST_CLONE_${g.fingerprint || 'GRP'}`,
        path: first.file || '',
        line: first.line || 1,
        detail: `${g.occurrences || 2} semantically identical functions (${g.statements || 0} stmts): ${first.name || ''}${peers ? ' ≅ ' + peers : ''}`,
        remediation: 'Extract shared parameterized helper to eliminate structural duplication.',
      });
    });

    const sevOrder = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };
    rows.sort((a, b) => (sevOrder[a.severity] ?? 4) - (sevOrder[b.severity] ?? 4) || a.path.localeCompare(b.path));

    const dcTotal = dcSum.total ?? rows.filter((r) => r.cat === 'deadcode').length;
    const migTotal = mig.total_issues ?? 0;
    const sreScore = sre.score_pct ?? 0;
    const feTotal = feSum.total_issues ?? rows.filter((r) => r.cat === 'frontend').length;
    const cloneGroups = scl.clone_groups_count ?? 0;
    const qtSources = qtSum.sources_count ?? 0;

    document.getElementById('cnt-deep-total').textContent = `${rows.length} findings`;
    document.getElementById('deep-kpis').innerHTML = Portal.html.join(
      [
        {
          val: dcTotal,
          lbl: `Dead Code (Py:${dcSum.python_count || 0} JS:${dcSum.js_export_count || 0} Vue:${dcSum.vue_component_count || 0})`,
          col: dcTotal > 0 ? '#f59e0b' : '#34d399',
        },
        { val: migTotal, lbl: 'SQL/Alembic Migration Risks', col: migTotal > 0 ? '#ef4444' : '#34d399' },
        {
          val: `${sreScore}%`,
          lbl: `SRE Resilience (f-logs: ${sre.fstring_logging_count || 0})`,
          col: sreScore >= 75 ? '#34d399' : '#f59e0b',
        },
        {
          val: feTotal,
          lbl: `Frontend & a11y (Lazy: ${feSum.lazy_route_coverage_pct ?? 100}%)`,
          col: feTotal > 0 ? '#38bdf8' : '#34d399',
        },
        {
          val: qtSources,
          lbl: `Telemetry Sources (Cov: ${qtSum.coverage_pct != null ? qtSum.coverage_pct + '%' : 'N/A'})`,
          col: qtSources > 0 ? '#34d399' : '#94a3b8',
        },
        {
          val: cloneGroups,
          lbl: `AST Semantic Clones (${scl.duplicated_functions_count || 0} fns)`,
          col: cloneGroups > 0 ? '#f59e0b' : '#34d399',
        },
      ].map(
        (k) =>
          Portal.html`<div class="ah-kpi"><div class="ah-kpi-val" style="${k.col ? `color:${k.col};` : ''}">${k.val}</div><div class="ah-kpi-lbl">${k.lbl}</div></div>`,
      ),
      '',
    );

    let activeCat = 'all';
    let activeSev = 'all';
    const searchEl = document.getElementById('deep-search');
    const tbody = document.getElementById('deep-table-body');

    function renderDeepTable() {
      const q = (searchEl && searchEl.value ? searchEl.value : '').trim().toLowerCase();
      const filtered = rows.filter((r) => {
        if (activeCat !== 'all' && r.cat !== activeCat) return false;
        if (activeSev !== 'all' && r.severity !== activeSev) return false;
        if (!q) return true;
        return `${r.rule} ${r.path} ${r.detail} ${r.remediation} ${r.catLabel}`.toLowerCase().includes(q);
      });
      if (!filtered.length) {
        tbody.innerHTML =
          '<tr><td colspan="5" class="ah-empty" style="text-align:center;padding:18px;">No deep audit findings match the selected filters.</td></tr>';
        return;
      }
      tbody.innerHTML = Portal.html.join(
        filtered.slice(0, 250).map((r) => {
          const pClass = r.severity === 'CRITICAL' ? 'ah-p0' : r.severity === 'HIGH' ? 'ah-p1' : 'ah-p2';
          const safePath = String(r.path ?? '');
          return Portal.html`<tr>
          <td><span class="ah-prio ${pClass}">${r.severity}</span></td>
          <td><span class="ah-badge">${r.catLabel}</span></td>
          <td><code>${r.rule}</code></td>
          <td><code style="cursor:pointer;color:#38bdf8;" data-action="openInReader" data-arg="${safePath}">${r.path}:${r.line}</code></td>
          <td><div>${r.detail}</div>${r.remediation ? Portal.html`<div class="ah-remed">💡 ${r.remediation}</div>` : ''}</td>
        </tr>`;
        }),
        '',
      );
    }

    document.querySelectorAll('#deep-cat-bar .ah-chip[data-cat]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#deep-cat-bar .ah-chip[data-cat]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        activeCat = btn.dataset.cat;
        renderDeepTable();
      });
    });
    document.querySelectorAll('#deep-cat-bar .ah-chip[data-sev]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#deep-cat-bar .ah-chip[data-sev]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        activeSev = btn.dataset.sev;
        renderDeepTable();
      });
    });
    if (searchEl) searchEl.addEventListener('input', renderDeepTable);
    renderDeepTable();
  })();
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('print', () => window.print());
Portal.actions.register('openInReader', (a) => window.openInReader(a));
