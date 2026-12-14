const LAYERS = [
  {
    id: 4,
    name: 'Presentation / UI',
    z: 260,
    color: '#38bdf8',
    match: /frontend|vue|\.tsx?$|\.jsx?$|store|component|view|ui|dashboard/i,
  },
  {
    id: 3,
    name: 'API / Gateway / WS',
    z: 130,
    color: '#a855f7',
    match: /api|router|route|ws|websocket|endpoint|gateway|server/i,
  },
  {
    id: 2,
    name: 'Domain / Services',
    z: 0,
    color: '#10b981',
    match: /service|quant|engine|core|domain|logic|scanner|generator/i,
  },
  {
    id: 1,
    name: 'Workers / Tasks / CLI',
    z: -130,
    color: '#f59e0b',
    match: /task|worker|celery|cli|script|watcher|job|beat/i,
  },
  {
    id: 0,
    name: 'Data / DB / Infra',
    z: -260,
    color: '#ef4444',
    match: /sql|db|alembic|model|schema|redis|docker|infra|config|yaml/i,
  },
];

let fg = null;
let allNodes = [];
let allLinks = [];
let activeLayer = 'ALL';

function getVizData() {
  return window.GRAPH_VIZ || (window.parent && window.parent.GRAPH_VIZ) || { nodes: [], edges: [], links: [] };
}

function classifyLayer(node) {
  const hay = `${node.path || ''} ${node.label || node.name || ''} ${node.type || ''}`;
  for (const l of LAYERS) {
    if (l.match.test(hay)) return l;
  }
  return LAYERS[2]; // Default to Domain / Services
}

function filterLayer(lid) {
  activeLayer = lid;
  document
    .querySelectorAll('#layer-btns .btn')
    .forEach((b) => b.classList.toggle('active', b.dataset.lid === String(lid)));
  if (!fg) return;
  if (lid === 'ALL') {
    fg.graphData({ nodes: allNodes, links: allLinks });
    fg.cameraPosition({ x: 420, y: 240, z: 620 }, { x: 0, y: 0, z: 0 }, 700);
  } else {
    const targetL = LAYERS.find((l) => l.id === Number(lid));
    const subNodes = allNodes.filter((n) => n.layerId === Number(lid));
    const ids = new Set(subNodes.map((n) => n.id));
    const subLinks = allLinks.filter(
      (l) =>
        ids.has(typeof l.source === 'object' ? l.source.id : l.source) &&
        ids.has(typeof l.target === 'object' ? l.target.id : l.target),
    );
    fg.graphData({ nodes: subNodes, links: subLinks });
    if (targetL) fg.cameraPosition({ x: 0, y: 220, z: targetL.z + 360 }, { x: 0, y: 0, z: targetL.z }, 700);
  }
}

window.addEventListener('DOMContentLoaded', () => {
  const raw = getVizData();
  const nodesIn = raw.nodes || [];
  const linksIn = raw.links || raw.edges || [];

  const layerCounts = new Map(LAYERS.map((l) => [l.id, 0]));
  const layerBuckets = new Map(LAYERS.map((l) => [l.id, []]));

  // Collapse symbols into file-level module nodes so edges connect cleanly without 23k floating symbol dots
  const fileNodesMap = new Map();
  const idToFileId = new Map();
  const pathToFileId = new Map();
  const stemToFileId = new Map();
  for (const n of nodesIn) {
    const rawPath = String(n.path || n.label || n.id).replace(/\\/g, '/');
    const key = rawPath.includes('/') || rawPath.includes('.') ? rawPath : String(n.id);
    if (!fileNodesMap.has(key)) {
      const layer = classifyLayer(n);
      layerCounts.set(layer.id, (layerCounts.get(layer.id) || 0) + 1);
      const item = {
        id: key,
        name: rawPath.split('/').pop() || n.label || key,
        path: rawPath,
        layerId: layer.id,
        layerName: layer.name,
        color: layer.color,
        symbols: 1,
        val: Math.min(12, Math.max(2, (n.degree || 1) * 0.8)),
      };
      fileNodesMap.set(key, item);
      layerBuckets.get(layer.id).push(item);
    } else {
      fileNodesMap.get(key).symbols += 1;
    }
    idToFileId.set(String(n.id), key);
    const pLow = rawPath.toLowerCase();
    if (!pathToFileId.has(pLow)) pathToFileId.set(pLow, key);
    const noExt = pLow.replace(/\.[^/.]+$/, '');
    if (!stemToFileId.has(noExt)) stemToFileId.set(noExt, key);
  }
  allNodes = Array.from(fileNodesMap.values());

  // Arrange each layer as an organized 2D disc on its Z plane
  LAYERS.forEach((l) => {
    const bucket = layerBuckets.get(l.id) || [];
    const count = Math.max(1, bucket.length);
    bucket.forEach((nd, i) => {
      const angle = i * 2.3999632; // golden spiral
      const r = Math.sqrt((i + 0.5) / count) * 230;
      nd.fx = Math.cos(angle) * r;
      nd.fy = Math.sin(angle) * r;
      nd.fz = l.z + (Math.random() - 0.5) * 14;
    });
  });

  function resolveRef(ref) {
    const s = String(ref || '');
    if (fileNodesMap.has(s)) return s;
    if (idToFileId.has(s)) return idToFileId.get(s);
    const norm = s.replace(/\\/g, '/').toLowerCase();
    if (pathToFileId.has(norm)) return pathToFileId.get(norm);
    return stemToFileId.get(norm.replace(/\.[^/.]+$/, '')) || null;
  }

  const seenL = new Set();
  allLinks = [];
  for (const l of linksIn) {
    const sRaw = typeof (l.source ?? l.from) === 'object' ? (l.source ?? l.from).id : (l.source ?? l.from);
    const tRaw = typeof (l.target ?? l.to) === 'object' ? (l.target ?? l.to).id : (l.target ?? l.to);
    const s = resolveRef(sRaw);
    const t = resolveRef(tRaw);
    if (!s || !t || s === t) continue;
    const k = s + '->' + t;
    if (seenL.has(k)) continue;
    seenL.add(k);
    allLinks.push({ source: s, target: t });
    if (allLinks.length >= 2500) break;
  }

  // Prioritize cross-layer vertical links and cap animated particles for 60 FPS
  const crossLinks = [];
  const intraLinks = [];
  for (const l of allLinks) {
    const sN = fileNodesMap.get(l.source);
    const tN = fileNodesMap.get(l.target);
    if (sN && tN && sN.layerId !== tN.layerId) crossLinks.push(l);
    else intraLinks.push(l);
  }
  const fastLinks = crossLinks.concat(intraLinks).slice(0, 380);
  const fullLinks = allLinks;
  let fastMode = true;
  allLinks = fastLinks;

  window.toggleFastMode = function () {
    fastMode = !fastMode;
    allLinks = fastMode ? fastLinks : fullLinks;
    const b = document.getElementById('btn-perf');
    if (b) {
      b.classList.toggle('active', fastMode);
      b.textContent = fastMode ? `60 FPS (${fastLinks.length})` : `All Links (${fullLinks.length})`;
    }
    filterLayer(activeLayer);
  };

  document.getElementById('hud-sub').textContent =
    `${allNodes.length.toLocaleString()} modules across 5 Z-planes • ${fastLinks.length} animated / ${fullLinks.length} total links`;

  const btnWrap = document.getElementById('layer-btns');
  btnWrap.innerHTML = Portal.html`<button class="btn active" data-lid="ALL" data-action="filterLayer" data-arg="ALL">All 5 Planes</button>${Portal.html.join(
    LAYERS.map(
      (l) =>
        Portal.html`<button class="btn" data-lid="${l.id}" data-action="filterLayer" data-arg="${l.id}">${l.name.split('/')[0].trim()}</button>`,
    ),
    '',
  )}${Portal.html`<button class="btn active" id="btn-perf" data-action="toggleFastMode">60 FPS (${fastLinks.length})</button>`}`;

  document.getElementById('legend-list').innerHTML = Portal.html.join(
    LAYERS.map(
      (l) => Portal.html`
    <div class="legend-item" role="button" tabindex="0" data-action="filterLayer" data-arg="${l.id}">
      <div class="legend-dot" style="background:${l.color};"></div>
      <div class="legend-label">${l.name}</div>
      <div class="legend-count">${layerCounts.get(l.id) || 0}</div>
    </div>
  `,
    ),
    '',
  );

  const el = document.getElementById('3d-canvas');
  fg = window
    .__fpTransparent3D(
      ForceGraph3D({ rendererConfig: { alpha: true, antialias: false, powerPreference: 'high-performance' } })(el),
    )
    .graphData({ nodes: allNodes, links: allLinks })
    .nodeLabel((n) => `${Portal.esc.html(n.name)} [${Portal.esc.html(n.layerName)}]`)
    .nodeColor('color')
    .nodeVal('val')
    .nodeResolution(6)
    .cooldownTicks(0)
    .warmupTicks(0)
    .linkColor(() => 'rgba(255, 255, 255, 0.24)')
    .linkDirectionalParticles(1)
    .linkDirectionalParticleSpeed(0.008)
    .linkDirectionalParticleWidth(2.0)
    .linkDirectionalParticleResolution(4)
    .linkDirectionalParticleColor(() => '#ffffff')
    .linkOpacity(0.28);

  document.addEventListener('visibilitychange', () => {
    if (!fg) return;
    if (document.hidden && typeof fg.pauseAnimation === 'function') fg.pauseAnimation();
    else if (!document.hidden && typeof fg.resumeAnimation === 'function') fg.resumeAnimation();
  });

  fg.cameraPosition({ x: 420, y: 240, z: 620 }, { x: 0, y: 0, z: 0 });
});
Portal.actions.register('filterLayer', (a) => filterLayer(a));
Portal.actions.register('toggleFastMode', () => window.toggleFastMode());
