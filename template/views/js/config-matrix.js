let DATA = { summary: {}, variables: [], sdk_feature_flags: [] };
let mode = 'all';
function openInReader(p) {
  if (p)
    try {
      window.parent.postMessage({ action: 'openFile', path: p }, '*');
    } catch (_) {}
}
function setMode(m, el) {
  mode = m;
  document.querySelectorAll('.chip').forEach((c) => c.classList.remove('active'));
  if (el) el.classList.add('active');
  render();
}
function downloadEnvExample() {
  const vars = (DATA.variables || []).filter((v) => v.in_code || v.in_compose);
  const txt =
    '# Auto-generated clean .env.example (values intentionally blank)\n' +
    vars.map((v) => `${v.name}=`).join('\n') +
    '\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], { type: 'text/plain' }));
  a.download = '.env.example';
  a.click();
}
function render() {
  const q = (document.getElementById('cm-q').value || '').trim().toLowerCase();
  const rows = (DATA.variables || []).filter((v) => {
    if (mode === 'drift' && (v.status === 'OK' || v.status === 'BUILTIN')) return false;
    if (mode === 'builtin' && v.status !== 'BUILTIN') return false;
    if (mode === 'flags' && !v.is_feature_flag) return false;
    if (!q) return true;
    return `${v.name} ${(v.files || []).join(' ')}`.toLowerCase().includes(q);
  });
  const tb = document.getElementById('cm-body');
  tb.innerHTML = rows.length
    ? rows
        .slice(0, 300)
        .map(
          (v) => `
    <tr>
      <td><code>${Portal.esc.html(v.name)}</code>${v.is_feature_flag ? '<span class="ff">FLAG</span>' : ''}</td>
      <td><span class="st st-${Portal.esc.html(v.status)}">${Portal.esc.html(v.status)}</span></td>
      <td>${v.in_code ? `✅ (${v.usage_count})` : '—'}</td>
      <td>${v.in_example ? '✅' : '❌'}</td>
      <td>${v.in_compose ? '✅' : '—'}</td>
      <td>${
        (v.files || [])
          .slice(0, 3)
          .map(
            (f) =>
              `<span class="link" data-action="openInReader" data-arg="${Portal.esc.html(f)}">${Portal.esc.html(f)}</span>`,
          )
          .join(', ') || '—'
      }</td>
    </tr>
  `,
        )
        .join('')
    : '<tr><td colspan="6" style="text-align:center;color:#a1a1aa;padding:20px;">No matching variables.</td></tr>';
}
(async function init() {
  let loaded = window.CONFIG_MATRIX || null;
  if (!loaded) {
    for (const u of ['/api/config-matrix', '../data/config-matrix.json', 'data/config-matrix.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          const j = await r.json();
          if (j && Array.isArray(j.variables)) {
            loaded = j;
            break;
          }
        }
      } catch (_) {}
    }
  }
  if (loaded) DATA = loaded;
  const s = DATA.summary || {};
  document.getElementById('cm-kpis').innerHTML = [
    { v: s.total_variables ?? 0, l: 'Total Env Vars' },
    {
      v: s.undocumented_count ?? 0,
      l: 'Undocumented (Drift)',
      col: (s.undocumented_count || 0) > 0 ? '#ef4444' : '#34d399',
    },
    { v: s.unused_count ?? 0, l: 'Unused in .env.example', col: '#f59e0b' },
    { v: s.builtin_count ?? 0, l: 'Built-in (Vite/Node/OS)', col: '#38bdf8' },
    { v: s.feature_flags_count ?? 0, l: 'Feature Flags', col: '#818cf8' },
  ]
    .map(
      (k) =>
        `<div class="kpi"><div class="kpi-v" style="${k.col ? 'color:' + k.col : ''}">${Portal.esc.html(k.v)}</div><div class="kpi-l">${Portal.esc.html(k.l)}</div></div>`,
    )
    .join('');
  render();
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('downloadEnvExample', (a, el) => downloadEnvExample());
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('setMode', (a, el) => setMode(a, el));

document.getElementById('cm-q').addEventListener('input', (ev) => render());
