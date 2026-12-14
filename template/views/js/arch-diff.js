(async function () {
  let data = null;
  for (const url of ['/api/arch-diff', '../data/arch-diff.json']) {
    try {
      const r = await fetch(url);
      if (r.ok) {
        const j = await r.json();
        if (j && j.summary) {
          data = j;
          break;
        }
      }
    } catch (_) {}
  }
  if (!data) {
    document.getElementById('ad-kpis').innerHTML = '<div class="ad-empty">No diff snapshot available yet.</div>';
    return;
  }
  const s = data.summary || {};
  const fmtDelta = (v) => (v > 0 ? `+${v}` : `${v}`);
  const kpis = [
    { lbl: 'Current Modules', val: (s.current_modules || 0).toLocaleString() },
    { lbl: 'Current Edges', val: (s.current_edges || 0).toLocaleString() },
    { lbl: 'Added Modules', val: `+${s.added_modules || 0}`, col: '#34d399' },
    { lbl: 'Removed Modules', val: `-${s.removed_modules || 0}`, col: '#ef4444' },
    {
      lbl: 'Δ Health Score',
      val: fmtDelta(s.score_delta || 0),
      col: (s.score_delta || 0) >= 0 ? '#34d399' : '#ef4444',
    },
    { lbl: 'Δ Cycles', val: fmtDelta(s.cycle_delta || 0), col: (s.cycle_delta || 0) <= 0 ? '#34d399' : '#ef4444' },
  ];
  document.getElementById('ad-kpis').innerHTML = Portal.html.join(
    kpis.map(
      (k) =>
        Portal.html`<div class="ad-kpi"><div class="ad-val" style="${k.col ? Portal.html`${'color:'}${k.col}` : ''}">${k.val}</div><div class="ad-lbl">${k.lbl}</div></div>`,
    ),
    '',
  );

  const hist = data.history || [];
  document.getElementById('ad-hist-cnt').textContent = `${hist.length} scans`;
  if (typeof d3 !== 'undefined' && hist.length) {
    const W = 760,
      H = 200,
      pad = 36;
    const svg = d3.select('#ad-chart').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const x = d3
      .scaleLinear()
      .domain([0, Math.max(1, hist.length - 1)])
      .range([pad, W - 20]);
    const y = d3
      .scaleLinear()
      .domain([0, 100])
      .range([H - pad, 16]);
    svg.append('g').attr('transform', `translate(${pad},0)`).call(d3.axisLeft(y).ticks(4)).attr('color', '#a1a1aa');
    const area = d3
      .area()
      .x((_, i) => x(i))
      .y0(H - pad)
      .y1((d) => y(d.health_score || 0));
    svg.append('path').datum(hist).attr('fill', 'rgba(52,211,153,0.16)').attr('d', area);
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
      .attr('r', 4.5)
      .attr('fill', '#fff')
      .append('title')
      .text((d) => `Score: ${d.health_score}/100 (${d.grade}) · Cycles: ${d.cycle_count} · Edges: ${d.total_edges}`);
  }

  function openFile(p) {
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
  }
  window.__adOpen = openFile;

  const am = data.added_modules || [],
    rm = data.removed_modules || [];
  const ae = data.added_edges || [],
    re = data.removed_edges || [];
  document.getElementById('cnt-am').textContent = am.length;
  document.getElementById('cnt-rm').textContent = rm.length;
  document.getElementById('cnt-ae').textContent = ae.length;
  document.getElementById('cnt-re').textContent = re.length;

  const noPrevMsg = data.has_previous_snapshot
    ? 'No changes detected.'
    : 'Baseline snapshot recorded — run a second scan to see module/edge diffs.';
  document.getElementById('list-am').innerHTML = Portal.html`${
    am.length
      ? Portal.html.join(
          am.map((m) => Portal.html`<div class="ad-item ad-add" data-action="__adOpen" data-arg="${m}">+ ${m}</div>`),
          '',
        )
      : Portal.html`<div class="ad-empty">${noPrevMsg}</div>`
  }`;
  document.getElementById('list-rm').innerHTML = Portal.html`${
    rm.length
      ? Portal.html.join(
          rm.map((m) => Portal.html`<div class="ad-item ad-rem">- ${m}</div>`),
          '',
        )
      : Portal.html`<div class="ad-empty">${noPrevMsg}</div>`
  }`;
  document.getElementById('list-ae').innerHTML = Portal.html`${
    ae.length
      ? Portal.html.join(
          ae.map(
            (e) =>
              Portal.html`<div class="ad-item ad-add" data-action="__adOpen" data-arg="${e.source}">+ ${e.source} → ${e.target}</div>`,
          ),
          '',
        )
      : Portal.html`<div class="ad-empty">${noPrevMsg}</div>`
  }`;
  document.getElementById('list-re').innerHTML = Portal.html`${
    re.length
      ? Portal.html.join(
          re.map((e) => Portal.html`<div class="ad-item ad-rem">- ${e.source} → ${e.target}</div>`),
          '',
        )
      : Portal.html`<div class="ad-empty">${noPrevMsg}</div>`
  }`;

  window.runGitRefDiff = async function () {
    const ref = (document.getElementById('git-ref-inp').value || 'main').trim();
    const panel = document.getElementById('git-ref-panel');
    panel.style.display = 'block';
    document.getElementById('gr-label').textContent = `${ref}..HEAD`;
    document.getElementById('gr-changed').innerHTML = '<div class="ad-empty">Computing git diff & doc-drift...</div>';
    document.getElementById('gr-stale').innerHTML = '';
    try {
      const r = await fetch(`/api/pr-context?base=${encodeURIComponent(ref)}`);
      if (!r.ok) throw new Error('API unavailable');
      const d = await r.json();
      const ch = d.code_files_changed || [];
      const st = d.stale_docs || [];
      const ts = d.impacted_tests || [];
      document.getElementById('gr-cnt').textContent =
        `${d.changed_files_count || 0} changed · ${st.length} stale docs · ${ts.length} tests`;
      document.getElementById('gr-changed').innerHTML = Portal.html`${
        ch.length
          ? Portal.html.join(
              ch.map(
                (f) => Portal.html`<div class="ad-item ad-add" data-action="__adOpen" data-arg="${f}">Δ ${f}</div>`,
              ),
              '',
            )
          : Portal.html`<div class="ad-empty">No code changes between base ref and HEAD.</div>`
      }`;
      const rightRows = st
        .map(
          (s) =>
            Portal.html`<div class="ad-item ad-rem" data-action="__adOpen" data-arg="${s.doc}">📝 Stale Doc: <strong>${s.doc}</strong> (cites ${s.referenced_changed_files.join(', ')})</div>`,
        )
        .concat(
          ts.map(
            (t) =>
              Portal.html`<div class="ad-item" data-action="__adOpen" data-arg="${t}">🧪 Impacted Test: <code>${t}</code></div>`,
          ),
        );
      document.getElementById('gr-stale').innerHTML = Portal.html`${
        rightRows.length
          ? Portal.html.join(rightRows, '')
          : Portal.html`<div class="ad-empty">✅ Zero stale docs detected for this diff.</div>`
      }`;
    } catch (_) {
      document.getElementById('gr-changed').innerHTML =
        '<div class="ad-empty">Git-Ref Diff requires live portal server (/api/pr-context).</div>';
    }
  };
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('__adOpen', (a, el) => window.__adOpen(a, el));
Portal.actions.register('runGitRefDiff', () => window.runGitRefDiff());
