let CATALOG = { summary: { total_endpoints: 0, total_tags: 0 }, tags: [], endpoints: [], openapi: {} };
let activeTag = 'ALL';
let activeMethod = 'ALL';

function openInReader(filePath) {
  if (!filePath) return;
  try {
    window.parent.postMessage({ action: 'openFile', path: filePath }, '*');
  } catch (_) {}
}
function selectTag(t) {
  activeTag = t;
  renderSidebar();
  renderList();
}
function selectMethod(m, btn) {
  activeMethod = m;
  document.querySelectorAll('#methodBar .m-chip').forEach((b) => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderList();
}
function switchApiView(mode) {
  document.getElementById('view-native-btn').classList.toggle('active', mode === 'native');
  document.getElementById('view-scalar-btn').classList.toggle('active', mode === 'scalar');
  document.getElementById('nativeWrap').style.display = mode === 'native' ? 'flex' : 'none';
  document.getElementById('methodBar').style.display = mode === 'native' ? 'flex' : 'none';
  document.getElementById('scalar-container').style.display = mode === 'scalar' ? 'block' : 'none';
}
function downloadOpenApi() {
  const blob = new Blob([JSON.stringify(CATALOG.openapi || {}, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'openapi.json';
  a.click();
}

function renderSidebar() {
  const eps = CATALOG.endpoints || [];
  const counts = {};
  eps.forEach((e) => {
    counts[e.tag || 'General'] = (counts[e.tag || 'General'] || 0) + 1;
  });
  const sb = document.getElementById('tagSidebar');
  let html = `<div class="tag-item ${activeTag === 'ALL' ? 'active' : ''}" data-action="selectTag" data-arg="ALL"><span>All Tags</span><span>${eps.length}</span></div>`;
  Object.keys(counts)
    .sort()
    .forEach((t) => {
      html += `<div class="tag-item ${activeTag === t ? 'active' : ''}" data-action="selectTag" data-arg="${Portal.esc.html(t)}"><span>${Portal.esc.html(t)}</span><span style="opacity:0.65;">${counts[t]}</span></div>`;
    });
  sb.innerHTML = html;
}

function renderList() {
  const q = (document.getElementById('searchInput').value || '').trim().toLowerCase();
  const eps = (CATALOG.endpoints || []).filter((e) => {
    if (activeTag !== 'ALL' && (e.tag || 'General') !== activeTag) return false;
    if (activeMethod !== 'ALL' && e.method !== activeMethod) return false;
    if (!q) return true;
    return `${e.method} ${e.path} ${e.tag} ${e.summary} ${e.handler} ${e.file}`.toLowerCase().includes(q);
  });
  const el = document.getElementById('endpointsList');
  if (!eps.length) {
    el.innerHTML = '<div class="empty">No matching endpoints discovered.</div>';
    return;
  }
  el.innerHTML = eps
    .map(
      (e) => `
    <div class="ep-card">
      <div class="ep-top">
        <div class="ep-left">
          <span class="method-badge m-${Portal.esc.html(e.method)}">${Portal.esc.html(e.method)}</span>
          <span class="ep-path">${Portal.esc.html(e.path)}</span>
          <span class="badge">${Portal.esc.html(e.tag || 'General')}</span>
        </div>
        <span class="auth-badge auth-${Portal.esc.html(e.auth || 'Public')}">${Portal.esc.html(e.auth || 'Public')}</span>
      </div>
      <div class="ep-summary">${Portal.esc.html(e.summary || '')}</div>
      <div class="ep-details">
        <span>Handler: <code>${Portal.esc.html(e.handler || '-')}</code></span>
        <span>File: <span class="ep-link" data-action="openInReader" data-arg="${Portal.esc.html(e.file)}">${Portal.esc.html(e.file)}:${e.line || 1}</span></span>
        ${e.response_model ? `<span>Response: <code>${Portal.esc.html(e.response_model)}</code></span>` : ''}
        <span>Stack: ${Portal.esc.html(e.framework || 'HTTP')}</span>
      </div>
    </div>
  `,
    )
    .join('');
}

async function init() {
  let loaded = window.API_CATALOG || null;
  if (!loaded) {
    for (const url of ['/api/endpoints', '../data/api-catalog.json', 'data/api-catalog.json']) {
      try {
        const res = await fetch(url);
        if (res.ok) {
          const j = await res.json();
          if (j && Array.isArray(j.endpoints)) {
            loaded = j;
            break;
          }
        }
      } catch (_) {}
    }
  }
  if (loaded) CATALOG = loaded;
  const s = CATALOG.summary || {};
  document.getElementById('ep-stats-badge').textContent =
    `${s.total_endpoints ?? (CATALOG.endpoints || []).length} ENDPOINTS · ${s.total_tags ?? (CATALOG.tags || []).length} TAGS`;
  document.getElementById('openapiPre').textContent = JSON.stringify(CATALOG.openapi || {}, null, 2);
  renderSidebar();
  renderList();
}
init();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('downloadOpenApi', (a, el) => downloadOpenApi());
Portal.actions.register('openInReader', (a, el) => openInReader(a, el));
Portal.actions.register('selectMethod', (a, el) => selectMethod(a, el));
Portal.actions.register('selectTag', (a, el) => selectTag(a, el));
Portal.actions.register('switchApiView', (a, el) => switchApiView(a, el));

document.getElementById('searchInput').addEventListener('input', (ev) => renderList());
