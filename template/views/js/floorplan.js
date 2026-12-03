let currentScale = 1.0;
const STATUS_COLORS = {
  active: '#10b981',
  dev: '#f59e0b',
  frozen: '#a855f7',
  deprecated: '#f43f5e'
};

function zoom(factor) {
  currentScale *= factor;
  document.getElementById('svg-wrap').style.transform = `scale(${currentScale})`;
}
function resetZoom() {
  currentScale = 1.0;
  document.getElementById('svg-wrap').style.transform = 'scale(1)';
}
function selectService(id, el) {
  const ds = (el && el.dataset) || {};
  const name = ds.title || id, desc = ds.text, status = ds.state;
  document.getElementById('side-id').textContent = id;
  document.getElementById('side-name').textContent = name;
  document.getElementById('side-desc').textContent = desc || 'No description provided.';
  const stElem = document.getElementById('side-status');
  if (stElem) {
    const st = (status || 'active').toLowerCase();
    stElem.textContent = st.toUpperCase();
    const c = STATUS_COLORS[st] || '#10b981';
    stElem.style.borderColor = c;
    stElem.style.color = c;
    stElem.style.background = c + '22';
  }
  document.getElementById('sidebar').classList.add('open');
}
function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
}
function filterServices(q) {
  const query = (q || '').trim().toLowerCase();
  const nodes = document.querySelectorAll('.service-node');
  nodes.forEach(node => {
    if (!query) {
      node.style.opacity = '1';
      node.style.filter = 'none';
      return;
    }
    const name = node.getAttribute('data-name') || '';
    const id = node.getAttribute('data-id') || '';
    const desc = node.getAttribute('data-desc') || '';
    if (name.includes(query) || id.includes(query) || desc.includes(query)) {
      node.style.opacity = '1';
      node.style.filter = 'drop-shadow(0 0 6px #38bdf8)';
    } else {
      node.style.opacity = '0.2';
      node.style.filter = 'none';
    }
  });
}
function toggleLayer(layerId, btn) {
  const layerElem = document.getElementById('layer-' + layerId);
  if (!layerElem) return;
  const isHidden = layerElem.style.display === 'none';
  if (isHidden) {
    layerElem.style.display = '';
    btn.classList.add('active');
  } else {
    layerElem.style.display = 'none';
    btn.classList.remove('active');
  }
}

/* Delegated click actions (replace inline on*= / data-pcall handlers). */
Portal.actions.register('closeSidebar', (a, el) => closeSidebar());
Portal.actions.register('resetZoom', (a, el) => resetZoom());
Portal.actions.register('toggleLayer', (a, el) => toggleLayer(a, el));
Portal.actions.register('zoom', (a) => zoom(Number(a)));
Portal.actions.register('selectService', (a, el) => selectService(a, el));

document.getElementById('fp-search').addEventListener('input', (ev) => filterServices(ev.target.value));
