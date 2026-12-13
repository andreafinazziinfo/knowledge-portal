function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

(async function init() {
  let d = window.AI_REGISTRY || null;
  if (!d) {
    for (const u of ['/api/ai-registry', '../data/ai-registry.json', 'data/ai-registry.json']) {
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
  const sdks = Object.keys(s.sdks_detected || {});
  document.getElementById('ai-kpis').innerHTML = Portal.html.join(
    [
      { v: sdks.length, l: 'AI / LLM SDKs' },
      { v: s.unique_models_count ?? 0, l: 'Unique Model IDs' },
      { v: s.prompts_cataloged ?? 0, l: 'Cataloged Prompts' },
      {
        v: s.guardrail_findings_count ?? 0,
        l: 'Guardrail Findings',
        col: (s.guardrail_findings_count || 0) > 0 ? '#ef4444' : '#34d399',
      },
    ].map(
      (k) =>
        Portal.html`<div class="kpi"><div class="kpi-v" style="${k.col ? Portal.html`${'color:'}${k.col}` : ''}">${k.v}</div><div class="kpi-l">${k.l}</div></div>`,
    ),
    '',
  );

  // Bipartite Flow: SDK -> Models
  if (typeof d3 !== 'undefined') {
    const models = Array.from(new Set((d.model_refs || []).map((m) => m.model))).slice(0, 12);
    const left = sdks.length ? sdks : ['No LLM SDK'];
    const right = models.length ? models : ['No Hardcoded Model ID'];
    const H = Math.max(170, Math.max(left.length, right.length) * 32 + 30),
      W = 820;
    const svg = d3.select('#ai-svg').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const lPos = {},
      rPos = {};
    left.forEach((k, i) => {
      const y = 24 + i * 32;
      lPos[k] = y + 11;
      svg
        .append('rect')
        .attr('x', 20)
        .attr('y', y)
        .attr('width', 180)
        .attr('height', 22)
        .attr('rx', 5)
        .attr('fill', '#17202a')
        .attr('stroke', '#38bdf8');
      svg
        .append('text')
        .attr('x', 30)
        .attr('y', y + 15)
        .attr('fill', '#fff')
        .attr('font-size', 11)
        .text(`${k} (${(s.sdks_detected || {})[k] || 0})`);
    });
    right.forEach((m, i) => {
      const y = 24 + i * 32;
      rPos[m] = y + 11;
      svg
        .append('rect')
        .attr('x', 540)
        .attr('y', y)
        .attr('width', 250)
        .attr('height', 22)
        .attr('rx', 5)
        .attr('fill', '#1e1b2e')
        .attr('stroke', '#c084fc');
      svg
        .append('text')
        .attr('x', 550)
        .attr('y', y + 15)
        .attr('fill', '#e5e7eb')
        .attr('font-size', 11)
        .text(m.slice(0, 32));
    });
    const drawn = new Set();
    (d.model_refs || []).forEach((mr) => {
      const k = `${mr.sdk}|${mr.model}`;
      if (drawn.has(k) || lPos[mr.sdk] == null || rPos[mr.model] == null) return;
      drawn.add(k);
      svg
        .append('path')
        .attr('d', `M200,${lPos[mr.sdk]} C370,${lPos[mr.sdk]} 370,${rPos[mr.model]} 540,${rPos[mr.model]}`)
        .attr('fill', 'none')
        .attr('stroke', '#38bdf8')
        .attr('stroke-opacity', 0.45)
        .attr('stroke-width', 1.6);
    });
  }

  const prs = d.prompts || [];
  document.getElementById('cnt-pr').textContent = prs.length;
  document.getElementById('list-pr').innerHTML = Portal.html`${
    prs.length
      ? Portal.html.join(
          prs.map(
            (p) =>
              Portal.html`<div class="row" data-action="openInReader" data-arg="${p.file}"><strong>${p.name}</strong> (~${p.est_tokens} tokens · ${p.kind}) — <code>${p.file}:${p.line}</code></div>`,
          ),
          '',
        )
      : Portal.html`<div style="color:#a1a1aa;font-size:12px;">No prompt templates or SYSTEM_PROMPT constants detected.</div>`
  }`;

  const grs = d.guardrails || [];
  document.getElementById('cnt-gr').textContent = grs.length;
  document.getElementById('list-gr').innerHTML = Portal.html`${
    grs.length
      ? Portal.html.join(
          grs.map(
            (g) =>
              Portal.html`<div class="row" data-action="openInReader" data-arg="${g.file}"><span class="pill p-${g.severity}">${g.severity}</span><strong>[${g.rule}]</strong> <code>${g.file}:${g.line}</code> — ${g.detail}</div>`,
          ),
          '',
        )
      : Portal.html`<div style="color:#a1a1aa;font-size:12px;">Zero LLM guardrail or prompt-injection risks detected!</div>`
  }`;
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
