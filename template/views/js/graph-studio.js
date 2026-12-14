(function () {
  const MODES = {
    'graph':         { file: 'graph.html',      sub: null },
    'graph_3d':      { file: 'graph_3d.html',   sub: null },
    'particle-flow': { file: 'graph_full.html', sub: 'flow',     fn: 'setMode' },
    'chord':         { file: 'graph_full.html',    sub: 'chord',    fn: 'setMode' },
    'edge-bundling': { file: 'edge-bundling.html', sub: null },
    'arc-diagram':   { file: 'arc-diagram.html',   sub: null },
    'hive-plot':     { file: 'hive-plot.html',     sub: null },
    'canvas':        { file: 'canvas.html',        sub: null },
    'canvas_3d':     { file: 'canvas_3d.html',     sub: null },
    'codecity':      { file: 'codecity.html',      sub: null },
    'sankey':        { file: 'sankey-flow.html',   sub: null },
    'tree':          { file: 'GRAPH_TREE.html',    sub: 'tree',     fn: 'setTreeMode' },
    'treemap':       { file: 'GRAPH_TREE.html',    sub: 'treemap',  fn: 'setTreeMode' },
    'sunburst':      { file: 'GRAPH_TREE.html',    sub: 'sunburst', fn: 'setTreeMode' },
    'circle-pack':   { file: 'circle-pack.html',   sub: null },
    'icicle':        { file: 'icicle.html',        sub: null },
    'radial-tree':   { file: 'radial-tree.html',   sub: null },
    'tree_3d':       { file: 'tree_3d.html',       sub: null }
  };

  const ALIASES = {
    '2d-galaxy': 'graph',
    '3d-sphere': 'graph_3d',
    '2d-board': 'canvas',
    '3d-zplanes': 'canvas_3d',
    '3d-tree': 'tree_3d',
    'graph_full': 'particle-flow'
  };

  const frame = document.getElementById('gs-frame');
  let currentFile = null;
  let currentMode = null;

  function resolveMode(m) {
    const key = ALIASES[m] || m;
    return MODES[key] ? key : 'graph';
  }

  function activateMode(rawMode) {
    const mode = resolveMode(rawMode);
    const spec = MODES[mode];
    currentMode = mode;

    document.querySelectorAll('.gs-btn[data-mode]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.mode === mode);
    });

    try {
      const p = new URLSearchParams(window.location.search);
      p.set('mode', mode);
      history.replaceState(null, '', '?' + p.toString());
    } catch (_) {}

    // Instant in-place sub-mode switch if the same host page is already loaded
    if (currentFile === spec.file && spec.fn && frame.contentWindow && typeof frame.contentWindow[spec.fn] === 'function') {
      try {
        frame.contentWindow[spec.fn](spec.sub);
        return;
      } catch (_) {}
    }

    currentFile = spec.file;
    const focusParam = new URLSearchParams(window.location.search).get('focus');
    const qp = new URLSearchParams();
    if (spec.sub) { qp.set('mode', spec.sub); qp.set('embed', '1'); }
    if (focusParam) qp.set('focus', focusParam);
    const qStr = qp.toString();
    frame.src = qStr ? `${spec.file}?${qStr}` : spec.file;
  }

  window.setStudioMode = activateMode;

  const expBtn = document.getElementById('gs-export-btn');
  if (expBtn) {
    expBtn.addEventListener('click', () => {
      try {
        const doc = frame.contentDocument;
        if (!doc) return;
        const svg = doc.querySelector('svg');
        if (svg) {
          const xml = new XMLSerializer().serializeToString(svg);
          const blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = `graph-studio-${currentMode || 'view'}.svg`;
          a.click();
          return;
        }
        const canvas = doc.querySelector('canvas');
        if (canvas) {
          const a = document.createElement('a');
          a.href = canvas.toDataURL('image/png');
          a.download = `graph-studio-${currentMode || 'view'}.png`;
          a.click();
        }
      } catch (_) {}
    });
  }

  document.querySelectorAll('.gs-btn[data-mode]').forEach(btn => {
    btn.addEventListener('click', () => activateMode(btn.dataset.mode));
  });

  const initial = new URLSearchParams(window.location.search).get('mode') || 'graph';
  activateMode(initial);
})();
