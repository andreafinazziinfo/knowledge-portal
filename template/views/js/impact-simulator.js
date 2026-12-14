function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}

async function runSimulation(preset) {
  const target = (preset || document.getElementById('imp-target').value || '').trim();
  if (!target) return;
  document.getElementById('imp-target').value = target;
  const svgBox = document.getElementById('imp-svg');
  svgBox.innerHTML = '<div style="color:#9ca3af;">Computing reverse-dependency blast radius...</div>';

  let data = null;
  try {
    const res = await fetch(`/api/impact?target=${encodeURIComponent(target)}&depth=3`);
    if (res.ok) data = await res.json();
  } catch (_) {}

  if (!data || data.error) {
    svgBox.innerHTML = Portal.html`<div style="color:#f87171;">${(data && data.error) || 'Could not reach /api/impact'}</div>`;
    return;
  }

  const risk = data.risk || 'LOW';
  const rb = document.getElementById('risk-badge');
  rb.textContent = `${risk} (${(data.counts || {}).total || 0} impacted)`;
  rb.style.background =
    risk === 'CRITICAL' ? '#ef4444' : risk === 'HIGH' ? '#f59e0b' : risk === 'MEDIUM' ? '#38bdf8' : '#34d399';

  const byDepth = data.by_depth || {};
  const d1 = byDepth.d1 || [],
    d2 = byDepth.d2 || [],
    d3 = byDepth.d3 || [];
  document.getElementById('cnt-badge').textContent = `d1:${d1.length} · d2:${d2.length} · d3:${d3.length}`;

  // Draw D3 concentric rings
  svgBox.innerHTML = '';
  if (typeof d3 !== 'undefined') {
    const W = 480,
      H = 380,
      cx = W / 2,
      cy = H / 2;
    const svg = d3.select('#imp-svg').append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const rings = [
      { r: 165, color: 'rgba(56,189,248,0.16)', stroke: '#38bdf8', label: 'd=3', items: d3.slice(0, 18) },
      { r: 118, color: 'rgba(245,158,11,0.18)', stroke: '#f59e0b', label: 'd=2', items: d2.slice(0, 14) },
      { r: 72, color: 'rgba(239,68,68,0.22)', stroke: '#ef4444', label: 'd=1', items: d1.slice(0, 12) },
    ];
    rings.forEach((rg) => {
      svg
        .append('circle')
        .attr('cx', cx)
        .attr('cy', cy)
        .attr('r', rg.r)
        .attr('fill', rg.color)
        .attr('stroke', rg.stroke)
        .attr('stroke-dasharray', '4,3');
      svg
        .append('text')
        .attr('x', cx)
        .attr('y', cy - rg.r + 13)
        .attr('text-anchor', 'middle')
        .attr('fill', rg.stroke)
        .attr('font-size', 10)
        .attr('font-weight', 700)
        .text(`${rg.label} (${rg.items.length})`);
      rg.items.forEach((it, idx) => {
        const ang = (2 * Math.PI * idx) / Math.max(1, rg.items.length) - Math.PI / 2;
        const nx = cx + Math.cos(ang) * rg.r;
        const ny = cy + Math.sin(ang) * rg.r;
        const label = typeof it === 'string' ? it : it.path || it.label || it.id || '';
        svg
          .append('circle')
          .attr('cx', nx)
          .attr('cy', ny)
          .attr('r', 5.5)
          .attr('fill', rg.stroke)
          .attr('stroke', '#fff')
          .attr('stroke-width', 0.8)
          .style('cursor', 'pointer')
          .on('click', () => openInReader(label))
          .append('title')
          .text(`${rg.label}: ${label}`);
      });
    });
    svg.append('circle').attr('cx', cx).attr('cy', cy).attr('r', 26).attr('fill', '#ffffff');
    svg
      .append('text')
      .attr('x', cx)
      .attr('y', cy + 4)
      .attr('text-anchor', 'middle')
      .attr('fill', '#0f0f0f')
      .attr('font-size', 10)
      .attr('font-weight', 800)
      .text(target.split('/').pop().slice(0, 10));
  }

  // List impacted items & infer pytest command
  const rows = [];
  const testFiles = new Set();
  [
    ['d=1 (Direct)', d1, '#ef4444'],
    ['d=2 (Indirect)', d2, '#f59e0b'],
    ['d=3 (Transitive)', d3, '#38bdf8'],
  ].forEach(([lbl, arr, col]) => {
    arr.slice(0, 20).forEach((it) => {
      const p = typeof it === 'string' ? it : it.path || it.label || it.id || '';
      if (p.includes('test_')) testFiles.add(p);
      rows.push(
        Portal.html`<div class="row" data-action="openInReader" data-arg="${p}"><strong style="color:${col};">[${lbl}]</strong> <code>${p}</code></div>`,
      );
    });
  });
  document.getElementById('imp-list').innerHTML = Portal.html`${
    rows.length
      ? Portal.html.join(rows, '')
      : Portal.html`<div style="color:#a1a1aa;font-size:12px;">Zero downstream callers detected — safe isolated module!</div>`
  }`;

  const cmdEl = document.getElementById('imp-cmd');
  const stem = target.split('/').pop().replace(/\.py$/, '');
  cmdEl.style.display = 'block';
  cmdEl.textContent = testFiles.size
    ? `Suggested verification: pytest ${Array.from(testFiles).slice(0, 5).join(' ')}`
    : `Suggested verification: pytest -k "${stem}"`;
}

document.getElementById('imp-target').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') runSimulation();
});
const qp = new URLSearchParams(window.location.search).get('target');
if (qp) runSimulation(qp);

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('runSimulation', (a, el) => runSimulation());
