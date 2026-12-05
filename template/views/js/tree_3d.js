function getVizData() {
  return window.GRAPH_VIZ || (window.parent && window.parent.GRAPH_VIZ) || { nodes: [] };
}

// Build a parent->child DAG from each node's file path (deduplicated: many
// symbol-nodes share one file) — same tree source as the 2D view (GRAPH_TREE.html).
// Nodes with no source_file fall back to a bare id (no leading "/") — excluded
// here, otherwise they poison the shared-prefix computation below.
function buildDag(nodes) {
  const seen = new Set();
  const paths = [];
  const meta = {};
  for (const n of nodes) {
    if (!n.path || (!n.path.includes('/') && !n.path.includes('.')) || seen.has(n.path)) continue;
    seen.add(n.path);
    paths.push(n.path);
    meta[n.path] = { color: n.color, community: n.community };
  }
  if (paths.length === 0) return { nodes: [{ id: 'root', name: 'project', leaf: false }], links: [] };

  let prefix = paths[0];
  for (const p of paths) {
    let i = 0;
    while (i < prefix.length && i < p.length && prefix[i] === p[i]) i++;
    prefix = prefix.slice(0, i);
  }
  prefix = prefix.slice(0, prefix.lastIndexOf('/') + 1);

  const rootName = (window.PROJECT_CONFIG && window.PROJECT_CONFIG.projectName) || 'project';
  const dagNodes = new Map();
  const links = [];
  dagNodes.set('root', { id: 'root', name: rootName, leaf: false });
  for (const p of paths) {
    const rel = p.startsWith(prefix) ? p.slice(prefix.length) : p;
    const parts = rel.split('/').filter(Boolean);
    let parentId = 'root';
    let acc = '';
    parts.forEach((part, idx) => {
      acc += (acc ? '/' : '') + part;
      const id = acc;
      if (!dagNodes.has(id)) {
        const isLeaf = idx === parts.length - 1;
        dagNodes.set(id, {
          id,
          name: part,
          leaf: isLeaf,
          path: isLeaf ? p : undefined,
          color: isLeaf ? meta[p].color : undefined,
        });
        links.push({ source: parentId, target: id });
      }
      parentId = id;
    });
  }
  return { nodes: Array.from(dagNodes.values()), links };
}

window.addEventListener('DOMContentLoaded', () => {
  const raw = getVizData();
  const labelsMap = raw.labels || window.GRAPH_LABELS || {};

  const commCounts = {};
  const commColor = {};
  (raw.nodes || []).forEach((n) => {
    const cid = n.community || 0;
    commCounts[cid] = (commCounts[cid] || 0) + 1;
    if (!commColor[cid] && n.color) commColor[cid] = n.color;
  });
  const sortedCommIds = Object.keys(commCounts)
    .map(Number)
    .sort((a, b) => commCounts[b] - commCounts[a]);
  const legendList = document.getElementById('legend-list');
  legendList.innerHTML = '';
  sortedCommIds.slice(0, 20).forEach((cid) => {
    const item = document.createElement('div');
    item.className = 'legend-item';
    item.innerHTML = `<div class="legend-dot" style="background:${Portal.esc.attr(commColor[cid] || '#8b8b8b')};"></div><div class="legend-label">${Portal.esc.html(labelsMap[cid] || `Community ${cid}`)}</div>`;
    legendList.appendChild(item);
  });

  const { nodes, links } = buildDag(raw.nodes || []);
  document.getElementById('hud').textContent = `🌲 3D Directory Tree — ${nodes.length.toLocaleString()} entries`;

  window
    .__fpTransparent3D(
      ForceGraph3D({ rendererConfig: { alpha: true, antialias: true } })(document.getElementById('3d-tree')),
    )
    .graphData({ nodes, links })
    .dagMode('td')
    .dagLevelDistance(60)
    .nodeLabel((n) => Portal.esc.html(n.name))
    .nodeColor((n) => (n.leaf ? n.color || '#b4b4b4' : '#f59e0b'))
    .nodeVal((n) => (n.leaf ? 2 : 4))
    .linkColor(() => 'rgba(255, 255, 255, 0.22)')
    .onNodeClick((node) => {
      if (node.path && window.parent && typeof window.parent.loadFile === 'function') {
        window.parent.loadFile(node.path);
      }
    });
});
