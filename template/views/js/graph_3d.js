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
  return window.GRAPH_VIZ || (window.parent && window.parent.GRAPH_VIZ) || { nodes: [], links: [] };
}

let graphInstance = null;
let rawNodes = [];
let rawLinks = [];
let currentSelected3DNode = null;
let isEgoActive3D = false;
let analyticsMode3D = null; // 'cycles' | 'orphans' | null

window.addEventListener('DOMContentLoaded', () => {
  const raw = getVizData();
  const labelsMap = raw.labels || window.GRAPH_LABELS || {};

  const commCounts = {};
  (raw.nodes || []).forEach((n) => {
    const cid = n.community || 0;
    commCounts[cid] = (commCounts[cid] || 0) + 1;
  });

  const legendList = document.getElementById('legend-list');
  legendList.innerHTML = '';
  const sortedCommIds = Object.keys(commCounts)
    .map(Number)
    .sort((a, b) => commCounts[b] - commCounts[a]);

  sortedCommIds.slice(0, 25).forEach((cid) => {
    const color = COMMUNITY_COLORS[cid % COMMUNITY_COLORS.length];
    const name = labelsMap[cid] || `Community ${cid}`;
    const item = document.createElement('div');
    item.className = 'legend-item';
    item.innerHTML = `<div class="legend-dot" style="background:${Portal.esc.attr(color)};"></div><div class="legend-label">${Portal.esc.html(name)}</div>`;
    item.onclick = () => focusCommunity(cid);
    legendList.appendChild(item);
  });

  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const totalComms = Math.max(1, sortedCommIds.length);
  rawNodes = (raw.nodes || []).map((n) => {
    const cid = n.community || 0;
    const commIdx = Math.max(0, sortedCommIds.indexOf(cid));
    const cy = totalComms === 1 ? 0 : 1 - (commIdx / (totalComms - 1)) * 2;
    const cr = Math.sqrt(Math.max(0, 1 - cy * cy));
    const cTheta = goldenAngle * commIdx;
    const centerDist = totalComms === 1 ? 0 : 280;
    const cx = Math.cos(cTheta) * cr * centerDist;
    const cz = Math.sin(cTheta) * cr * centerDist;
    const cyPos = cy * centerDist;

    const u = Math.random() * 2 - 1;
    const phi = Math.random() * 2 * Math.PI;
    const rad = Math.cbrt(Math.random()) * 115;
    const sinT = Math.sqrt(Math.max(0, 1 - u * u));

    return {
      id: n.id,
      name: n.label,
      path: n.path,
      community: cid,
      color: n.color || COMMUNITY_COLORS[cid % COMMUNITY_COLORS.length],
      origColor: n.color || COMMUNITY_COLORS[cid % COMMUNITY_COLORS.length],
      val: Math.min(14, (n.degree || 1) * 1.2),
      origVal: Math.min(14, (n.degree || 1) * 1.2),
      fx: cx + rad * sinT * Math.cos(phi),
      fy: cyPos + rad * u,
      fz: cz + rad * sinT * Math.sin(phi),
    };
  });

  const linksData = raw.links || raw.edges || [];
  rawLinks = linksData.slice(0, 5000).map((l) => ({
    source: typeof l.source === 'object' ? l.source.id : l.source,
    target: typeof l.target === 'object' ? l.target.id : l.target,
    color: 'rgba(255, 255, 255, 0.22)',
    origColor: 'rgba(255, 255, 255, 0.22)',
  }));

  const _validNodeIds3D = new Set(rawNodes.map((n) => n.id));
  rawLinks = rawLinks.filter((l) => _validNodeIds3D.has(l.source) && _validNodeIds3D.has(l.target));

  document.getElementById('hud-stats').textContent =
    `${rawNodes.length.toLocaleString()} nodi WebGL 3D • ${sortedCommIds.length} Nebulose`;

  const elem = document.getElementById('3d-graph');
  graphInstance = window
    .__fpTransparent3D(ForceGraph3D({ rendererConfig: { alpha: true, antialias: true } })(elem))
    .graphData({ nodes: rawNodes, links: rawLinks })
    .nodeLabel((n) => Portal.esc.html(n.name))
    .nodeColor('color')
    .nodeVal('val')
    .linkColor('color')
    .linkOpacity(0.18)
    .onNodeClick((node) => {
      currentSelected3DNode = node;
      // Camera smooth fly-to
      const distance = 140;
      const distRatio = 1 + distance / Math.hypot(node.x, node.y, node.z);
      graphInstance.cameraPosition({ x: node.x * distRatio, y: node.y * distRatio, z: node.z * distRatio }, node, 1000);
      showInspector(node);
    })
    .onBackgroundClick(() => {
      closeInspector();
    });
});

function showInspector(node) {
  document.getElementById('insp-name').textContent = node.name;
  document.getElementById('insp-path').textContent = node.path || '-';
  document.getElementById('btn-3d-ego').textContent = isEgoActive3D ? '↺ Show all' : '🎯 Isolate neighbours';
  document.getElementById('inspector-card').style.display = 'block';
}

function closeInspector() {
  document.getElementById('inspector-card').style.display = 'none';
  currentSelected3DNode = null;
}

function openCurrent3DNodeInReader() {
  if (!currentSelected3DNode || !currentSelected3DNode.path) return;
  const path = currentSelected3DNode.path;
  if (window.parent && typeof window.parent.loadFile === 'function') {
    window.parent.loadFile(path);
  } else {
    window.parent.postMessage({ action: 'openFile', path: path }, '*');
  }
}

function toggle3DEgoNetwork() {
  if (!currentSelected3DNode || !graphInstance) return;

  if (isEgoActive3D) {
    // Reset
    isEgoActive3D = false;
    graphInstance.graphData({ nodes: rawNodes, links: rawLinks });
    document.getElementById('btn-3d-ego').textContent = '🎯 Isolate neighbours';
    return;
  }

  isEgoActive3D = true;
  const targetId = currentSelected3DNode.id;
  const neighborIds = new Set();
  neighborIds.add(targetId);

  const filteredLinks = rawLinks.filter((l) => {
    const srcId = typeof l.source === 'object' ? l.source.id : l.source;
    const dstId = typeof l.target === 'object' ? l.target.id : l.target;
    if (srcId === targetId) {
      neighborIds.add(dstId);
      return true;
    }
    if (dstId === targetId) {
      neighborIds.add(srcId);
      return true;
    }
    return false;
  });

  const filteredNodes = rawNodes.filter((n) => neighborIds.has(n.id));
  graphInstance.graphData({ nodes: filteredNodes, links: filteredLinks });
  document.getElementById('btn-3d-ego').textContent = '↺ Show all';
}

function reset3DCamera() {
  if (graphInstance) {
    isEgoActive3D = false;
    reset3DAnalytics();
    graphInstance.graphData({ nodes: rawNodes, links: rawLinks });
    graphInstance.cameraPosition({ x: 0, y: 0, z: 800 }, { x: 0, y: 0, z: 0 }, 1000);
    closeInspector();
  }
}

function focusCommunity(cid) {
  if (!graphInstance) return;
  const commNodes = rawNodes.filter((n) => n.community === cid);
  if (!commNodes.length) return;
  const avgX = commNodes.reduce((acc, n) => acc + n.x, 0) / commNodes.length;
  const avgY = commNodes.reduce((acc, n) => acc + n.y, 0) / commNodes.length;
  const avgZ = commNodes.reduce((acc, n) => acc + n.z, 0) / commNodes.length;
  graphInstance.cameraPosition(
    { x: avgX * 1.5, y: avgY * 1.5, z: avgZ * 1.5 + 200 },
    { x: avgX, y: avgY, z: avgZ },
    1000,
  );
}

// ── 3D Cycles & Orphans Analytics Engine ──
function toggle3DCycles() {
  if (analyticsMode3D === 'cycles') {
    reset3DAnalytics();
    return;
  }
  reset3DAnalytics();
  analyticsMode3D = 'cycles';
  document.getElementById('btn-3d-cycles').classList.add('active-cycle');

  const adj = new Map();
  rawNodes.forEach((n) => adj.set(n.id, []));
  rawLinks.forEach((l) => {
    const src = typeof l.source === 'object' ? l.source.id : l.source;
    const dst = typeof l.target === 'object' ? l.target.id : l.target;
    if (adj.has(src)) adj.get(src).push(dst);
  });

  const visited = new Map();
  const cycleNodes = new Set();
  const recStack = new Set();

  function dfs(u) {
    visited.set(u, 1);
    recStack.add(u);
    for (const v of adj.get(u) || []) {
      if (!visited.has(v)) {
        if (dfs(v)) {
          cycleNodes.add(u);
          return true;
        }
      } else if (recStack.has(v)) {
        cycleNodes.add(u);
        cycleNodes.add(v);
        return true;
      }
    }
    recStack.delete(u);
    return false;
  }

  for (const n of rawNodes) {
    if (!visited.has(n.id)) dfs(n.id);
  }

  rawNodes.forEach((n) => {
    if (cycleNodes.has(n.id)) {
      n.color = '#ef4444';
      n.val = n.origVal * 1.8;
    } else {
      n.color = 'rgba(255, 255, 255, 0.05)';
      n.val = n.origVal * 0.5;
    }
  });

  rawLinks.forEach((l) => {
    const src = typeof l.source === 'object' ? l.source.id : l.source;
    const dst = typeof l.target === 'object' ? l.target.id : l.target;
    if (cycleNodes.has(src) && cycleNodes.has(dst)) {
      l.color = '#ef4444';
    } else {
      l.color = 'rgba(255, 255, 255, 0.02)';
    }
  });

  graphInstance.nodeColor('color').linkColor('color');
  document.getElementById('hud-stats').textContent = `🔴 Rilevati ${cycleNodes.size} nodi in ciclo nel grafo 3D`;
}

function toggle3DOrphans() {
  if (analyticsMode3D === 'orphans') {
    reset3DAnalytics();
    return;
  }
  reset3DAnalytics();
  analyticsMode3D = 'orphans';
  document.getElementById('btn-3d-orphans').classList.add('active-orphan');

  const connectedNodes = new Set();
  rawLinks.forEach((l) => {
    connectedNodes.add(typeof l.source === 'object' ? l.source.id : l.source);
    connectedNodes.add(typeof l.target === 'object' ? l.target.id : l.target);
  });

  let orphanCount = 0;
  rawNodes.forEach((n) => {
    if (!connectedNodes.has(n.id)) {
      n.color = '#f59e0b';
      n.val = n.origVal * 1.5;
      orphanCount++;
    } else {
      n.color = 'rgba(255, 255, 255, 0.05)';
      n.val = n.origVal * 0.5;
    }
  });

  graphInstance.nodeColor('color');
  document.getElementById('hud-stats').textContent = `⚪ Individuati ${orphanCount} nodi orfani (isolati) in 3D`;
}

function reset3DAnalytics() {
  analyticsMode3D = null;
  document.getElementById('btn-3d-cycles').classList.remove('active-cycle');
  document.getElementById('btn-3d-orphans').classList.remove('active-orphan');
  rawNodes.forEach((n) => {
    n.color = n.origColor;
    n.val = n.origVal;
  });
  rawLinks.forEach((l) => {
    l.color = l.origColor;
  });
  if (graphInstance) {
    graphInstance.nodeColor('color').linkColor('color');
  }
}

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('closeInspector', (a, el) => closeInspector());
Portal.actions.register('openCurrent3DNodeInReader', (a, el) => openCurrent3DNodeInReader());
Portal.actions.register('reset3DCamera', (a, el) => reset3DCamera());
Portal.actions.register('toggle3DCycles', (a, el) => toggle3DCycles());
Portal.actions.register('toggle3DEgoNetwork', (a, el) => toggle3DEgoNetwork());
Portal.actions.register('toggle3DOrphans', (a, el) => toggle3DOrphans());
