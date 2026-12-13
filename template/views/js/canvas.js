const COMMUNITY_COLORS = [
  '#4E79A7',
  '#F28E2B',
  '#E15759',
  '#76B7B2',
  '#59A14F',
  '#EDC948',
  '#B07AA1',
  '#FF9DA7',
  '#9C755F',
  '#BAB0AC',
  '#ececec',
  '#fbbf24',
  '#f87171',
  '#ececec',
  '#a78bfa',
];

function getVizData() {
  return window.GRAPH_VIZ || (window.parent && window.parent.GRAPH_VIZ) || { nodes: [] };
}

window.addEventListener('DOMContentLoaded', () => {
  const raw = getVizData();
  const nodes = raw.nodes || [];
  const labelsMap = raw.labels || window.GRAPH_LABELS || {};
  const containers = document.getElementById('containers');
  containers.innerHTML = '';

  // Group nodes by community into styled group boxes
  const groups = {};
  nodes.forEach((n) => {
    const cid = n.community || 0;
    if (!groups[cid]) groups[cid] = [];
    groups[cid].push(n);
  });

  document.getElementById('canvas-stats').textContent =
    `${nodes.length.toLocaleString()} files grouped into ${Object.keys(groups).length} Obsidian Canvas containers`;

  Object.keys(groups)
    .slice(0, 15)
    .forEach((cid) => {
      const groupNodes = groups[cid];
      const color = COMMUNITY_COLORS[cid % COMMUNITY_COLORS.length];
      const commName = labelsMap[cid] || `Community Container ${cid}`;

      const box = document.createElement('div');
      box.className = 'group-box';
      box.style.borderColor = color;

      const title = document.createElement('div');
      title.className = 'group-title';
      title.innerHTML = Portal.html`<div class="group-dot" style="background:${color};"></div><span>📦 ${commName} (${groupNodes.length} files)</span>`;
      box.appendChild(title);

      const cardsGrid = document.createElement('div');
      cardsGrid.className = 'cards-grid';

      groupNodes.slice(0, 40).forEach((n) => {
        const card = document.createElement('div');
        card.className = 'canvas-card';
        card.innerHTML = Portal.html`
        <div class="canvas-card-title">📄 ${n.label}</div>
        <div class="canvas-card-path">${n.path}</div>
      `;
        card.onclick = () => {
          if (window.parent && typeof window.parent.loadFile === 'function') {
            window.parent.loadFile(n.path);
          }
        };
        cardsGrid.appendChild(card);
      });

      box.appendChild(cardsGrid);
      containers.appendChild(box);
    });
});
