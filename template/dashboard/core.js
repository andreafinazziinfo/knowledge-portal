/* Dashboard core: shared namespace, state and small helpers.
 * Every other dashboard/*.js file hangs its public functions off window.KP.
 * Requires views/portal-core.js (Portal.esc / Portal.html / Portal.api / Portal.actions). */
(function () {
  'use strict';
  var KP = (window.KP = window.KP || {});

  // Purge legacy un-namespaced storage keys to prevent cross-project contamination
  try {
    localStorage.removeItem('wikiRecentFiles');
    localStorage.removeItem('wiki_Knowledge_Base_recentFiles');
  } catch (e) {
    /* storage unavailable */
  }

  if (!window.PROJECT_CONFIG) {
    window.PROJECT_CONFIG = { projectName: 'Knowledge Base', apiPort: 18115 };
  }

  KP.TAB_IDS = [
    'home',
    'mission-control',
    'git-pr-dag',
    'adr-runbook-hub',
    'ai-mission-launcher',
    'vertical-slices',
    'test-oracle',
    'data-contracts',
    'reader',
    'graph',
    'canvas',
    'tree',
    'graph-studio',
    'arch-health',
    'sequence-tracer',
    'impact-simulator',
    'config-matrix',
    'iac-topology',
    'ai-registry',
    'floorplan',
    'stack-ecosystem',
    'data-explorer',
    'db-lineage',
    'async-topology',
    'visual-explainer',
    'api-catalog',
    'adr-governance',
    'quant-codex',
    'runbook-ops',
    'framework-constitution',
    'frontend-state',
    'worker-tasks',
    'threat-matrix',
    'data-ingestion',
    'live-telemetry',
    'console',
  ];

  KP.state = { currentFilePath: null, currentFileName: null, activeTab: 'home' };

  // The REST API exists only when served over http(s); on file:// the dashboard works from the generated data/*.js files.
  KP.hasApi = window.location.protocol !== 'file:';
  KP.isHttpPortal = window.location.protocol === 'http:' || window.location.protocol === 'https:';

  /** GET/POST helper that goes through Portal.api (token header, JSON, 401 -> asks for the token once). */
  KP.api = function (path, opts) {
    if (!KP.hasApi) return Promise.reject(new Error('API unavailable (file:// mode)'));
    return Portal.api(path, opts);
  };

  KP.$ = function (id) {
    return document.getElementById(id);
  };

  KP.fileName = function (p) {
    return String(p || '')
      .split('/')
      .pop()
      .split('\\')
      .pop();
  };
  KP.stripMd = function (n) {
    return String(n || '').replace(/\.md$/i, '');
  };

  /** Polite screen-reader announcement + short visible toast. */
  KP.toast = function (message, kind) {
    var live = KP.$('kp-live');
    if (live) live.textContent = message;
    var t = KP.$('kp-toast');
    if (!t) {
      t = document.createElement('div');
      t.id = 'kp-toast';
      t.setAttribute('role', 'status');
      document.body.appendChild(t);
    }
    t.className = 'kp-toast show' + (kind === 'error' ? ' error' : '');
    t.textContent = message;
    clearTimeout(KP._toastTimer);
    KP._toastTimer = setTimeout(function () {
      t.className = 'kp-toast';
    }, 5000);
  };

  KP.errorText = function (err) {
    if (err && err.body && err.body.error) return String(err.body.error);
    if (err && err.message) return String(err.message);
    return String(err);
  };

  KP.storageKey = function (key) {
    var pName =
      window.PROJECT_CONFIG && window.PROJECT_CONFIG.projectName ? window.PROJECT_CONFIG.projectName : 'default';
    return 'wiki_' + pName.replace(/[^a-zA-Z0-9]/g, '_') + '_' + key;
  };

  KP.initProjectConfig = function () {
    var cfg = window.PROJECT_CONFIG;
    if (cfg && cfg.projectName) {
      var h = KP.$('header-logo-name');
      var w = KP.$('welcome-logo-name');
      if (h) h.textContent = cfg.projectName;
      if (w) w.textContent = cfg.projectName;
      document.title = cfg.projectName + ' Wiki Portal';
    }
  };

  /** Loads data/graph_data.js lazily (offline fallback), then graph.json. */
  KP.ensureGraphDataLoaded = function () {
    if (window.GRAPH_DATA) return Promise.resolve(window.GRAPH_DATA);
    return new Promise(function (resolve) {
      var s = document.createElement('script');
      s.src = 'data/graph_data.js';
      s.onload = function () {
        resolve(window.GRAPH_DATA || {});
      };
      s.onerror = function () {
        fetch('data/graph.json')
          .then(function (r) {
            return r.json();
          })
          .then(resolve)
          .catch(function () {
            resolve({});
          });
      };
      document.head.appendChild(s);
    });
  };
})();
