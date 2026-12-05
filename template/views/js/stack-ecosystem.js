let allRows = [];
let activeFilter = 'all';

function setFilter(cat, el) {
  activeFilter = cat;
  document.querySelectorAll('.chip').forEach((c) => c.classList.remove('active'));
  if (el) el.classList.add('active');
  renderTable();
}

function renderTable() {
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const tbody = document.getElementById('tableBody');
  const filtered = allRows.filter((r) => {
    if (activeFilter !== 'all' && r.group !== activeFilter) return false;
    if (!q) return true;
    return (r.name + ' ' + r.category + ' ' + r.detail + ' ' + r.scope + ' ' + r.source).toLowerCase().includes(q);
  });
  if (!filtered.length) {
    tbody.innerHTML =
      '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:24px;">No matching items found.</td></tr>';
    return;
  }
  tbody.innerHTML = filtered
    .slice(0, 400)
    .map(
      (r) => `
    <tr>
      <td><strong>${Portal.esc.html(r.name)}</strong></td>
      <td><span class="badge ${r.badgeClass}">${Portal.esc.html(r.category)}</span></td>
      <td class="mono">${Portal.esc.html(r.detail)}</td>
      <td><span class="badge">${Portal.esc.html(r.license || '-')}</span></td>
      <td>${Portal.esc.html(r.scope)}</td>
      <td class="mono" style="color:var(--muted);">${Portal.esc.html(r.source)}</td>
    </tr>
  `,
    )
    .join('');
}

function hydrate(data) {
  if (!data) return;
  const s = data.summary || {};
  document.getElementById('kpi-total').textContent = s.total_dependencies ?? 0;
  document.getElementById('kpi-py').textContent = s.python_dependencies ?? 0;
  document.getElementById('kpi-node').textContent = s.node_dependencies ?? 0;
  document.getElementById('kpi-docker').textContent = s.docker_services ?? 0;
  document.getElementById('kpi-tools').textContent = s.tools_and_ci ?? 0;
  document.getElementById('kpi-repos').textContent = s.repositories ?? 0;
  const licEl = document.getElementById('kpi-lic');
  if (licEl) licEl.textContent = `${data.project_license || 'Unknown'} (${s.copyleft_count ?? 0})`;
  if (data.project) {
    document.getElementById('subtitle').textContent =
      `Project: ${data.project} — Unified inventory, CycloneDX 1.5 SBOM, licenses, containers, CI/CD, and repositories.`;
  }

  allRows = [];
  (data.dependencies || []).forEach((d) => {
    const isPy = (d.ecosystem || '').includes('Python');
    allRows.push({
      group: isPy ? 'python' : 'node',
      badgeClass: isPy ? 'py' : 'js',
      name: d.name,
      category: d.ecosystem,
      detail: d.version || '*',
      license: d.license || 'Unknown',
      scope: d.scope || 'runtime',
      source: d.source || '',
    });
  });
  (data.docker_services || []).forEach((svc) => {
    allRows.push({
      group: 'docker',
      badgeClass: 'docker',
      name: svc.name,
      category: 'Docker Service',
      detail: svc.image || 'custom-build',
      scope: 'container',
      source: svc.source || '',
    });
  });
  (data.tools || []).forEach((t) => {
    allRows.push({
      group: 'tools',
      badgeClass: 'tool',
      name: t.name,
      category: t.category || 'Tooling',
      detail: 'configured',
      scope: 'dev/ci',
      source: t.source || '',
    });
  });
  (data.repositories || []).forEach((repo) => {
    allRows.push({
      group: 'repos',
      badgeClass: 'repo',
      name: repo.name,
      category: repo.type || 'git-remote',
      detail: repo.url || '',
      scope: 'vcs',
      source: '.git',
    });
  });
  renderTable();
}

async function checkDiagram() {
  try {
    const res = await fetch('stack-diagram.html', { method: 'HEAD' });
    if (res.ok) {
      document.getElementById('diagram-status').textContent = 'Self-contained SVG/HTML (Offline)';
      document.getElementById('openDiagramBtn').style.display = 'inline-block';
      document.getElementById('diagram-container').innerHTML =
        '<iframe class="diagram-frame" src="stack-diagram.html" title="Stack Architecture Diagram"></iframe>';
      return;
    }
  } catch (e) {}
  document.getElementById('diagram-status').textContent = 'Not generated';
}

(async function init() {
  if (window.STACK_ECOSYSTEM) {
    hydrate(window.STACK_ECOSYSTEM);
  } else {
    try {
      const r = await fetch('data/stack-ecosystem.json');
      if (r.ok) hydrate(await r.json());
    } catch (e) {}
  }
  checkDiagram();
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('setFilter', (a, el) => setFilter(a, el));

document.getElementById('searchInput').addEventListener('input', (ev) => renderTable());
