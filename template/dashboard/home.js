/* Home tab: stats grid, top connected nodes, recently modified files, scan status, sidebar recent files. */
(function () {
  'use strict';
  var KP = window.KP;

  // ── Recent files (sidebar) ──
  function getRecentFiles() {
    try {
      return JSON.parse(localStorage.getItem(KP.storageKey('recentFiles')) || '[]');
    } catch (e) {
      return [];
    }
  }

  KP.addRecentFile = function (name, path) {
    var recent = getRecentFiles().filter(function (r) {
      return r.path !== path;
    });
    recent.unshift({ name: name, path: path, ts: Date.now() });
    if (recent.length > 15) recent = recent.slice(0, 15);
    try {
      localStorage.setItem(KP.storageKey('recentFiles'), JSON.stringify(recent));
    } catch (e) {
      /* storage unavailable */
    }
    KP.renderRecentFiles();
  };

  KP.renderRecentFiles = function () {
    var recent = getRecentFiles();
    var section = KP.$('recent-files-section');
    var list = KP.$('recent-files-list');
    if (!section || !list) return;
    if (recent.length === 0) {
      section.style.display = 'none';
      return;
    }
    section.style.display = 'block';
    list.textContent = '';
    recent.slice(0, 8).forEach(function (r) {
      var el = document.createElement('button');
      el.type = 'button';
      el.className = 'recent-item';
      el.textContent = KP.stripMd(r.name);
      el.setAttribute('data-action', 'openFile');
      el.setAttribute('data-arg', r.path);
      list.appendChild(el);
    });
  };

  // ── Stats ──
  function fmt(n) {
    return typeof n === 'number' ? (n >= 1000 ? (n / 1000).toFixed(1) + 'K' : n) : n || '—';
  }

  function setText(id, value) {
    var el = KP.$(id);
    if (el) el.textContent = value;
  }

  function renderStatsData(data) {
    if (!data) return;
    setText('sv-files', fmt(data.total_files));
    setText('sv-words', fmt(data.total_words));
    setText('sv-nodes', fmt(data.total_nodes));
    setText('sv-edges', fmt(data.total_edges));
    setText('sv-communities', fmt(data.communities));
    setText('sv-orphans', fmt(data.orphan_count));
    setText('stat-file-count', fmt(data.total_files) + ' files');

    var topList = KP.$('top-nodes-list');
    if (topList) {
      topList.textContent = '';
      (data.top_connected || []).forEach(function (n) {
        var row = document.createElement('div');
        row.className = 'top-node-item';
        row.innerHTML = Portal.html`<span class="top-node-name">${n.name}</span><span class="top-node-degree">${n.degree}</span>`;
        topList.appendChild(row);
      });
    }

    var recentList = KP.$('home-recent-list');
    if (recentList) {
      recentList.textContent = '';
      (data.recent_files || []).forEach(function (f) {
        var item = document.createElement('button');
        item.type = 'button';
        item.className = 'recent-list-item';
        var when = f.modified ? new Date(f.modified).toLocaleDateString() : '';
        item.innerHTML = Portal.html`<span>${KP.stripMd(f.name)}</span><span class="time">${when}</span>`;
        item.setAttribute('data-action', 'openFile');
        item.setAttribute('data-arg', f.path || '');
        recentList.appendChild(item);
      });
    }
  }

  function loadStatsFromLocalFiles() {
    if (window.GRAPH_META) {
      renderStatsData(window.GRAPH_META);
      return;
    }
    KP.ensureGraphDataLoaded().then(function (gdata) {
      var nodes = gdata.nodes || [];
      var edges = gdata.links || gdata.edges || [];
      var det = gdata.detect || gdata || {};
      var deg = {};
      edges.forEach(function (l) {
        var s = l.source || l.from,
          t = l.target || l.to;
        if (s) deg[s] = (deg[s] || 0) + 1;
        if (t) deg[t] = (deg[t] || 0) + 1;
      });
      var cset = new Set(
        nodes
          .map(function (n) {
            return n.community;
          })
          .filter(function (c) {
            return c !== undefined && c !== null;
          }),
      );
      var orphans = 0;
      var topList = [];
      nodes.forEach(function (n) {
        var d = deg[n.id] || 0;
        if (d === 0) orphans++;
        topList.push({ name: n.label || n.id, degree: d, path: n.source_file || '' });
      });
      topList.sort(function (a, b) {
        return b.degree - a.degree;
      });
      renderStatsData({
        total_files: det.total_files || nodes.length,
        total_words: det.total_words || 0,
        total_nodes: nodes.length,
        total_edges: edges.length,
        communities: cset.size,
        orphan_count: orphans,
        top_connected: topList.slice(0, 8),
        recent_files: topList.slice(0, 8).map(function (n) {
          return { name: n.name + '.md', path: n.path };
        }),
        loading: false,
      });
    });
  }

  KP.loadStats = function () {
    if (KP.hasApi) {
      KP.api('/api/stats').then(renderStatsData).catch(loadStatsFromLocalFiles);
    } else {
      loadStatsFromLocalFiles();
    }
  };

  // ── Scan status (AST / LLM) from /api/live-status ──
  function fmtTime(epochSec) {
    if (!epochSec) return 'n/a';
    try {
      return new Date(epochSec * 1000).toLocaleString();
    } catch (e) {
      return 'n/a';
    }
  }

  KP.loadScanStatus = function () {
    if (!KP.hasApi) {
      setText('ast-scan-time', 'n/a');
      setText('llm-scan-time', 'n/a');
      return;
    }
    KP.api('/api/live-status')
      .then(function (s) {
        var domains = s.domains || {};
        var llmKey = Object.keys(domains).filter(function (k) {
          return /llm|semantic/i.test(k);
        })[0];
        setText('ast-scan-time', fmtTime(s.last_sync));
        setText('llm-scan-time', llmKey ? fmtTime(domains[llmKey]) : 'n/a');
      })
      .catch(function () {
        setText('ast-scan-time', 'n/a');
        setText('llm-scan-time', 'n/a');
      });
  };
})();
