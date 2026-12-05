function getVizData() {
  return window.GRAPH_VIZ || (window.parent && window.parent.GRAPH_VIZ) || { nodes: [] };
}

// graph_viz.js has no "tree" field — build a directory hierarchy client-side
// from each node's file path (deduplicated: many symbol-nodes share one file).
// Nodes with no source_file fall back to a bare id (no leading "/") — those
// aren't real files and must be excluded here, otherwise they poison the
// shared-prefix computation below and the whole absolute path leaks into the tree.
function buildTree(nodes) {
  const seen = new Set();
  const paths = [];
  const meta = {};
  for (const n of nodes) {
    if (!n.path || (!n.path.includes('/') && !n.path.includes('.')) || seen.has(n.path)) continue;
    seen.add(n.path);
    paths.push(n.path);
    meta[n.path] = { color: n.color, community: n.community };
  }
  if (paths.length === 0) return { name: 'project', children: [] };

  let prefix = paths[0];
  for (const p of paths) {
    let i = 0;
    while (i < prefix.length && i < p.length && prefix[i] === p[i]) i++;
    prefix = prefix.slice(0, i);
  }
  prefix = prefix.slice(0, prefix.lastIndexOf('/') + 1);

  const rootName = (window.PROJECT_CONFIG && window.PROJECT_CONFIG.projectName) || 'project';
  const root = { name: rootName, children: [], _map: {} };
  for (const p of paths) {
    const rel = p.startsWith(prefix) ? p.slice(prefix.length) : p;
    const parts = rel.split('/').filter(Boolean);
    let cur = root;
    parts.forEach((part, idx) => {
      const isLeaf = idx === parts.length - 1;
      if (!cur._map[part]) {
        const node = isLeaf
          ? { name: part, path: p, color: meta[p].color, community: meta[p].community }
          : { name: part, children: [], _map: {} };
        cur._map[part] = node;
        cur.children.push(node);
      }
      cur = cur._map[part];
    });
  }
  return root;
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

  const treeData = raw.nodes && raw.nodes.length ? buildTree(raw.nodes) : { name: 'vault_root', children: [] };

  const svg = d3.select('#tree-svg');
  const container = d3.select('#container-group');

  // Add D3 Zoom & Pan capability (up to 20x zoom for deep Sunburst/Tree inspection)!
  const zoom = d3
    .zoom()
    .scaleExtent([0.1, 20])
    .on('zoom', (event) => {
      container.attr('transform', event.transform);
    });
  svg.call(zoom);

  const BRANCH_PALETTE = [
    '#3b82f6',
    '#10b981',
    '#f59e0b',
    '#a855f7',
    '#06b6d4',
    '#ec4899',
    '#ef4444',
    '#84cc16',
    '#f97316',
    '#6366f1',
  ];
  function getBranchColor(d) {
    if (d.data && d.data.color) return d.data.color;
    if (d._branchColor) return d._branchColor;
    let cur = d;
    while (cur.depth > 1 && cur.parent) cur = cur.parent;
    const idx = cur.parent && cur.parent.children ? cur.parent.children.indexOf(cur) : 0;
    const leaf = d.leaves ? d.leaves().find((l) => l.data && l.data.color) : null;
    const c = (leaf && leaf.data.color) || BRANCH_PALETTE[Math.abs(idx) % BRANCH_PALETTE.length];
    d._branchColor = c;
    return c;
  }

  const width = window.innerWidth;
  const height = window.innerHeight;

  let treeVertical = false;
  window.toggleTreeOrientation = function () {
    treeVertical = !treeVertical;
    const b = document.getElementById('btn-orient');
    if (b) b.textContent = treeVertical ? 'Horizontal' : 'Vertical';
    renderTreeMode();
  };

  function renderTreeMode() {
    container.selectAll('*').remove();
    document.getElementById('hud-label').textContent = treeVertical
      ? '🌳 D3 Directory Tree (Vertical)'
      : '🌳 D3 Directory Tree (Horizontal)';
    const bOrient = document.getElementById('btn-orient');
    if (bOrient) bOrient.style.display = 'inline-flex';
    const treeLayout = treeVertical ? d3.tree().nodeSize([34, 150]) : d3.tree().nodeSize([22, 220]);
    const root = d3.hierarchy(treeData);
    treeLayout(root);

    if (treeVertical) {
      svg.call(zoom.transform, d3.zoomIdentity.translate(width / 2, 70).scale(0.65));
    } else {
      svg.call(zoom.transform, d3.zoomIdentity.translate(80, height / 2).scale(0.8));
    }

    container
      .selectAll('.link')
      .data(root.links())
      .enter()
      .append('path')
      .attr('class', 'link')
      .attr('stroke', (d) => getBranchColor(d.target))
      .attr('stroke-opacity', 0.45)
      .attr(
        'd',
        treeVertical
          ? d3
              .linkVertical()
              .x((d) => d.x)
              .y((d) => d.y)
          : d3
              .linkHorizontal()
              .x((d) => d.y)
              .y((d) => d.x),
      );

    const node = container
      .selectAll('.node')
      .data(root.descendants())
      .enter()
      .append('g')
      .attr('class', (d) => 'node ' + (d.children ? 'folder' : 'leaf'))
      .attr('transform', (d) => (treeVertical ? `translate(${d.x},${d.y})` : `translate(${d.y},${d.x})`));

    node
      .append('circle')
      .attr('r', (d) => (d.children ? 5.5 : 3.8))
      .attr('fill', (d) => getBranchColor(d))
      .attr('stroke', 'rgba(255,255,255,0.45)')
      .on('click', (e, d) => {
        if (d.data.path && window.parent && typeof window.parent.loadFile === 'function') {
          window.parent.loadFile(d.data.path);
        }
      });

    node
      .append('text')
      .attr('dy', treeVertical ? (d) => (d.children ? '-0.8em' : '1.1em') : '0.32em')
      .attr('x', treeVertical ? 0 : (d) => (d.children ? -8 : 8))
      .attr('text-anchor', treeVertical ? 'middle' : (d) => (d.children ? 'end' : 'start'))
      .attr('fill', (d) => (d.children ? '#ffffff' : getBranchColor(d)))
      .text((d) => d.data.name.replace('.md', ''))
      .on('click', (e, d) => {
        if (d.data.path && window.parent && typeof window.parent.loadFile === 'function') {
          window.parent.loadFile(d.data.path);
        }
      });
  }

  function renderTreemapMode() {
    container.selectAll('*').remove();
    document.getElementById('hud-label').textContent = '🧱 D3 Module Weight Treemap (area = files)';
    svg.call(zoom.transform, d3.zoomIdentity);
    const padTop = 96,
      padSide = 24,
      padRight = 230;
    const w = Math.max(400, width - padSide - padRight);
    const h = Math.max(300, height - padTop - 24);

    const root = d3
      .hierarchy(treeData)
      .sum((d) => (d.children && d.children.length ? 0 : 1))
      .sort((a, b) => b.value - a.value);
    d3.treemap().size([w, h]).paddingOuter(4).paddingTop(18).paddingInner(2)(root);

    const g = container.append('g').attr('transform', `translate(${padSide},${padTop})`);
    const cell = g
      .selectAll('g')
      .data(root.descendants().filter((d) => d.depth > 0 && d.x1 - d.x0 > 6 && d.y1 - d.y0 > 6))
      .enter()
      .append('g')
      .attr('transform', (d) => `translate(${d.x0},${d.y0})`);

    cell
      .append('rect')
      .attr('width', (d) => Math.max(1, d.x1 - d.x0))
      .attr('height', (d) => Math.max(1, d.y1 - d.y0))
      .attr('rx', 4)
      .attr('fill', (d) => (d.children ? 'rgba(255,255,255,0.03)' : d.data.color || '#232323'))
      .attr('fill-opacity', (d) => (d.children ? 1 : 0.42))
      .attr('stroke', 'rgba(255,255,255,0.14)');

    cell.append('title').text((d) => `${d.data.name} (${d.value} files)`);
    cell
      .filter((d) => d.x1 - d.x0 > 48 && d.y1 - d.y0 > 16)
      .append('text')
      .attr('x', 5)
      .attr('y', 13)
      .attr('fill', '#ececec')
      .attr('font-size', '10.5px')
      .text((d) => d.data.name.slice(0, Math.floor((d.x1 - d.x0 - 8) / 6)));
  }

  function renderSunburstMode() {
    container.selectAll('*').remove();
    document.getElementById('hud-label').textContent =
      '☀️ D3 Zoomable Sunburst (Click arc to drill-down, center to go up, scroll/pinch to zoom 20x)';
    svg.call(zoom.transform, d3.zoomIdentity);
    const isNarrow = width < 768;
    const radius = Math.max(120, Math.min(isNarrow ? width - 24 : width - 260, height - 100) / 2);
    const root = d3.hierarchy(treeData).sum((d) => (d.children && d.children.length ? 0 : 1));
    d3.partition().size([2 * Math.PI, root.height + 1])(root);
    root.each((d) => {
      d.current = d;
    });

    const cx = isNarrow ? width / 2 : (width - 210) / 2;
    const cy = height / 2 + 10;
    const ringStep = radius / Math.max(2, Math.min(6, root.height + 1));

    const arc = d3
      .arc()
      .startAngle((d) => d.x0)
      .endAngle((d) => d.x1)
      .padAngle((d) => Math.min((d.x1 - d.x0) / 2, 0.005))
      .padRadius(ringStep * 1.5)
      .innerRadius((d) => Math.max(0, d.y0 * ringStep))
      .outerRadius((d) => Math.max(d.y0 * ringStep, d.y1 * ringStep - 1.5));

    const g = container.append('g').attr('transform', `translate(${cx},${cy})`);

    const path = g
      .append('g')
      .selectAll('path')
      .data(root.descendants().slice(1))
      .join('path')
      .attr('fill', (d) => getBranchColor(d))
      .attr('fill-opacity', (d) => (d.children ? 0.78 : 0.92))
      .attr('stroke', '#0f0f0f')
      .attr('stroke-width', 0.9)
      .style('cursor', 'pointer')
      .attr('d', (d) => arc(d.current))
      .on('mouseenter', (_, d) => {
        document.getElementById('hud-label').textContent = `☀️ ${d
          .ancestors()
          .map((a) => a.data.name)
          .reverse()
          .slice(1)
          .join(' / ')} (${d.value} files)`;
      })
      .on('click', (_, p) => {
        if (p.children) clicked(p);
        else if (p.data.path && window.parent && typeof window.parent.loadFile === 'function') {
          window.parent.loadFile(p.data.path);
        }
      });

    path.append('title').text(
      (d) =>
        `${d
          .ancestors()
          .map((a) => a.data.name)
          .reverse()
          .slice(1)
          .join('/')} (${d.value})`,
    );

    const label = g
      .append('g')
      .attr('pointer-events', 'none')
      .attr('text-anchor', 'middle')
      .style('user-select', 'none')
      .selectAll('text')
      .data(root.descendants().slice(1))
      .join('text')
      .attr('dy', '0.35em')
      .attr('fill', '#ececec')
      .attr('font-size', '10px')
      .attr('fill-opacity', (d) => (labelVisible(d.current) ? 0.95 : 0))
      .attr('transform', (d) => labelTransform(d.current))
      .text((d) => {
        const nm = d.data.name.replace('.md', '');
        return nm.length > 14 ? nm.slice(0, 13) + '…' : nm;
      });

    const parentCircle = g
      .append('circle')
      .datum(root)
      .attr('r', ringStep)
      .attr('fill', 'rgba(255,255,255,0.04)')
      .attr('stroke', 'rgba(255,255,255,0.16)')
      .attr('pointer-events', 'all')
      .style('cursor', 'pointer')
      .on('click', (_, p) => clicked(p));

    const centerText = g
      .append('text')
      .attr('text-anchor', 'middle')
      .attr('dy', '0.35em')
      .attr('fill', '#ececec')
      .attr('font-size', '11px')
      .attr('pointer-events', 'none')
      .text('ROOT');

    function labelVisible(d) {
      return d.y1 <= 6 && d.y0 >= 1 && (d.y1 - d.y0) * (d.x1 - d.x0) > 0.06;
    }

    function labelTransform(d) {
      const x = (((d.x0 + d.x1) / 2) * 180) / Math.PI;
      const y = ((d.y0 + d.y1) / 2) * ringStep;
      return `rotate(${x - 90}) translate(${y},0) rotate(${x < 180 ? 0 : 180})`;
    }

    function clicked(p) {
      parentCircle.datum(p.parent || root);
      centerText.text(p === root ? 'ROOT' : `↑ ${p.data.name.slice(0, 10)}`);
      root.each((d) => {
        d.target = {
          x0: Math.max(0, Math.min(1, (d.x0 - p.x0) / (p.x1 - p.x0))) * 2 * Math.PI,
          x1: Math.max(0, Math.min(1, (d.x1 - p.x0) / (p.x1 - p.x0))) * 2 * Math.PI,
          y0: Math.max(0, d.y0 - p.depth),
          y1: Math.max(0, d.y1 - p.depth),
        };
      });
      const t = g.transition().duration(500);
      path
        .transition(t)
        .tween('data', (d) => {
          const i = d3.interpolate(d.current, d.target);
          return (tt) => {
            d.current = i(tt);
          };
        })
        .attr('fill-opacity', (d) => (d.target.x1 > d.target.x0 ? (d.children ? 0.78 : 0.92) : 0))
        .attr('pointer-events', (d) => (d.target.x1 > d.target.x0 ? 'auto' : 'none'))
        .attrTween('d', (d) => () => arc(d.current));

      label
        .transition(t)
        .attr('fill-opacity', (d) => +labelVisible(d.target))
        .attrTween('transform', (d) => () => labelTransform(d.current));
    }
  }

  window.setTreeMode = function (mode) {
    ['tree', 'treemap', 'sunburst'].forEach((m) => {
      document.getElementById('mode-' + m).classList.toggle('active', m === mode);
    });
    if (mode === 'treemap') renderTreemapMode();
    else if (mode === 'sunburst') renderSunburstMode();
    else renderTreeMode();
  };

  renderTreeMode();
});

(function () {
  const _qs = new URLSearchParams(window.location.search);
  if (_qs.get('embed') === '1') {
    ['mode-tree', 'mode-treemap', 'mode-sunburst'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'none';
    });
  }
  const m = _qs.get('mode');
  if ((m === 'treemap' || m === 'sunburst' || m === 'tree') && typeof window.setTreeMode === 'function') {
    setTimeout(() => window.setTreeMode(m), 120);
  }
})();

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('setTreeMode', (a) => window.setTreeMode(a));
Portal.actions.register('toggleTreeOrientation', () => window.toggleTreeOrientation());
