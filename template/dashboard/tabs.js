/* Tabs / router: switchTab, ARIA tab keyboard navigation, dropdown menus, sidebar, fullscreen,
 * 2D/3D toggles, deep links (?tab=, ?file=, #tab=), adaptive view filtering, iframe bridges. */
(function () {
  'use strict';
  var KP = window.KP;

  var STUDIO_REDIRECT = {
    graph: 'graph',
    graph_3d: 'graph_3d',
    graph_full: 'particle-flow',
    canvas: 'canvas',
    canvas_3d: 'canvas_3d',
    tree: 'tree',
    tree_3d: 'tree_3d',
  };

  // ── Sidebar ──
  function closeMobileSidebar() {
    var sb = KP.$('sidebar');
    var bd = KP.$('mobile-sidebar-backdrop');
    if (sb) sb.classList.remove('mobile-open');
    if (bd) bd.classList.remove('active');
  }
  function toggleMobileSidebar() {
    var sb = KP.$('sidebar');
    var bd = KP.$('mobile-sidebar-backdrop');
    if (sb.classList.contains('mobile-open')) {
      closeMobileSidebar();
    } else {
      sb.classList.add('mobile-open');
      if (bd) bd.classList.add('active');
    }
  }
  KP.toggleSidebar = function () {
    closeMobileSidebar();
    document.body.classList.toggle('sidebar-collapsed');
  };

  // ── Dropdown menus ──
  function closeDropdowns(except) {
    document.querySelectorAll('.nav-dd.open').forEach(function (d) {
      if (d === except) return;
      d.classList.remove('open');
      var b = d.querySelector('.nav-dd-btn');
      if (b) b.setAttribute('aria-expanded', 'false');
    });
  }
  function toggleNavDropdown(arg, btn) {
    var wrap = btn.closest('.nav-dd');
    var wasOpen = wrap.classList.contains('open');
    closeDropdowns(wrap);
    wrap.classList.toggle('open', !wasOpen);
    btn.setAttribute('aria-expanded', wasOpen ? 'false' : 'true');
  }
  function syncNavGroupActive(tabId) {
    document.querySelectorAll('.nav-dd-btn').forEach(function (b) {
      b.classList.remove('active');
    });
    document.querySelectorAll('.nav-dd-item').forEach(function (i) {
      var on = i.getAttribute('data-tab') === tabId;
      i.classList.toggle('active', on);
      if (on) i.setAttribute('aria-current', 'page');
      else i.removeAttribute('aria-current');
    });
    var activeItem = document.querySelector('.nav-dd-item[data-tab="' + tabId + '"]');
    var grp = activeItem && activeItem.closest('.nav-dd');
    var btn = grp && grp.querySelector('.nav-dd-btn');
    if (btn) btn.classList.add('active');
  }
  function switchTabFromMenu(tabId, el) {
    var grp = el && el.closest('.nav-dd');
    closeDropdowns();
    KP.switchTab(tabId);
    syncNavGroupActive(tabId);
    var btn = grp && grp.querySelector('.nav-dd-btn');
    if (btn) btn.focus();
  }

  // ── Core router ──
  KP.switchTab = function switchTab(tabId) {
    if (STUDIO_REDIRECT[tabId]) {
      var mode = STUDIO_REDIRECT[tabId];
      switchTab('graph-studio');
      var sf = KP.$('graph-studio-iframe');
      if (sf) {
        if (sf.contentWindow && typeof sf.contentWindow.setStudioMode === 'function') {
          sf.contentWindow.setStudioMode(mode);
        } else {
          sf.dataset.src = 'views/graph-studio.html?mode=' + mode;
          sf.src = 'views/graph-studio.html?mode=' + mode;
        }
      }
      return;
    }
    var pane = KP.$('pane-' + tabId);
    if (!pane) return;

    var picker = KP.$('mobile-view-picker');
    if (picker) picker.value = tabId;
    closeMobileSidebar();
    KP.state.activeTab = tabId;

    document.querySelectorAll('.main-tablist [role="tab"]').forEach(function (t) {
      var on = t.getAttribute('data-tab') === tabId;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    // when the active view is not one of the main tabs keep the first tab reachable with Tab
    if (!document.querySelector('.main-tablist [role="tab"][aria-selected="true"]')) {
      var first = document.querySelector('.main-tablist [role="tab"]');
      if (first) first.tabIndex = 0;
    }
    syncNavGroupActive(tabId);

    document.querySelectorAll('.tab-pane').forEach(function (p) {
      p.classList.remove('active');
    });
    pane.classList.add('active');

    var iframe = pane.querySelector('iframe');
    if (iframe && iframe.dataset.src && (!iframe.getAttribute('src') || iframe.getAttribute('src') === 'about:blank')) {
      iframe.src = iframe.dataset.src;
    }
    // Auto-center / fit visual panels when tabs are shown
    if (iframe && iframe.contentWindow) {
      var triggerFit = function () {
        try {
          iframe.contentWindow.postMessage({ type: 'fitTab', tabId: tabId }, '*');
        } catch (e) {
          /* ignore */
        }
      };
      triggerFit();
      setTimeout(triggerFit, 150);
    }
  };

  // ── Fullscreen ──
  KP.toggleFullscreen = function (paneId) {
    var pane = KP.$(paneId);
    if (!pane) return;
    pane.classList.toggle('fullscreen');
    var btn = pane.querySelector('.fullscreen-btn');
    if (btn) btn.textContent = pane.classList.contains('fullscreen') ? '✕' : '⛶';
  };
  KP.exitFullscreen = function () {
    var any = false;
    document.querySelectorAll('.tab-pane.fullscreen').forEach(function (p) {
      any = true;
      p.classList.remove('fullscreen');
      var b = p.querySelector('.fullscreen-btn');
      if (b) b.textContent = '⛶';
    });
    return any;
  };

  // ── 2D / 3D switchers for the legacy graph / canvas / tree panes ──
  var DIMS = {
    graph: { iframe: 'graph-iframe', d2: 'views/graph.html', d3: 'views/graph_3d.html' },
    canvas: { iframe: 'canvas-iframe', d2: 'views/canvas.html', d3: 'views/canvas_3d.html' },
    tree: { iframe: 'tree-iframe', d2: 'views/GRAPH_TREE.html', d3: 'views/tree_3d.html' },
  };
  KP.dim = { graph: false, canvas: false, tree: false };
  KP.toggleDimension = function (name) {
    var cfg = DIMS[name];
    if (!cfg) return;
    KP.dim[name] = !KP.dim[name];
    var iframe = KP.$(cfg.iframe);
    var btn = document.querySelector('[data-dim="' + name + '"]');
    var url = KP.dim[name] ? cfg.d3 : cfg.d2;
    if (iframe) {
      iframe.dataset.src = url;
      iframe.src = url;
    }
    if (btn) btn.textContent = KP.dim[name] ? '🔗 Switch to 2D' : '🌐 Switch to 3D';
  };

  // ── Deep links: ?tab=reader&file=... / ?tab=impact-simulator&target=... / #tab=api-catalog ──
  KP.handleHashNavigation = function () {
    var params = new URLSearchParams(window.location.search);
    var qTab = params.get('tab');
    var qFile = params.get('file');
    var qTarget = params.get('target');
    if (qTab && KP.TAB_IDS.indexOf(qTab) !== -1) {
      KP.switchTab(qTab);
      if (qTab === 'reader' && qFile) KP.loadFile(qFile);
      if (qTab === 'impact-simulator' && qTarget) {
        var f = KP.$('impact-simulator-iframe');
        if (f) f.src = 'views/impact-simulator.html?target=' + encodeURIComponent(qTarget);
      }
      return;
    }
    var match = window.location.hash.match(/tab=([a-z0-9-]+)/i);
    if (match && KP.TAB_IDS.indexOf(match[1]) !== -1) KP.switchTab(match[1]);
  };

  // ── Floorplan hotspot bridge (ADR-054): clicking a labelled SVG element opens the matching tab ──
  var HOTSPOTS = [
    { match: ['redis', 'websocket', 'pubsub', 'realtime'], tab: 'async-topology' },
    { match: ['timescaledb', 'postgres', 'database', 'sql', 'lineage'], tab: 'db-lineage' },
    { match: ['celery', 'worker', 'task', 'beat', 'flower'], tab: 'worker-tasks' },
    { match: ['math', 'metrics', 'formula', 'algorithm', 'codex'], tab: 'quant-codex' },
    { match: ['fastapi', 'endpoint', 'rest', 'api catalog', 'swagger'], tab: 'api-catalog' },
    { match: ['pinia', 'frontend', 'store', 'vue'], tab: 'frontend-state' },
    { match: ['threat', 'security', 'vault', 'p4 gate'], tab: 'threat-matrix' },
    { match: ['ingestion', 'provider', 'external stream', 'feed'], tab: 'data-ingestion' },
    { match: ['adr', 'governance', 'decision'], tab: 'adr-governance' },
    { match: ['runbook', 'disaster recovery', 'ops'], tab: 'runbook-ops' },
    { match: ['constitution', 'pilastri'], tab: 'framework-constitution' },
  ];
  function setupFloorplanHotspots() {
    var iframe = KP.$('floorplan-iframe');
    if (!iframe) return;
    var hook = function () {
      try {
        var doc = iframe.contentDocument || iframe.contentWindow.document;
        if (!doc) return;
        doc.querySelectorAll('svg g, svg rect, svg text').forEach(function (el) {
          var txt = (el.textContent || '').toLowerCase().trim();
          if (txt.length < 3) return;
          for (var i = 0; i < HOTSPOTS.length; i++) {
            var m = HOTSPOTS[i];
            if (
              m.match.some(function (k) {
                return txt.indexOf(k) !== -1;
              })
            ) {
              el.style.cursor = 'pointer';
              el.setAttribute('title', 'Click to open tab: ' + m.tab);
              el.addEventListener('click', function (e) {
                e.stopPropagation();
                KP.switchTab(m.tab);
              });
              break;
            }
          }
        });
      } catch (e) {
        /* cross-origin or not loaded */
      }
    };
    iframe.addEventListener('load', hook);
    hook();
  }

  // ── Adaptive views: hide tabs/cards/options for views the scan did not produce ──
  var ALWAYS = [
    'home',
    'reader',
    'console',
    'graph-studio',
    'live-telemetry',
    'arch-health',
    'sequence-tracer',
    'impact-simulator',
    'config-matrix',
    'iac-topology',
    'ai-registry',
    'mission-control',
    'git-pr-dag',
    'adr-runbook-hub',
    'ai-mission-launcher',
    'vertical-slices',
    'test-oracle',
    'data-contracts',
    'async-topology',
    'worker-tasks',
    'frontend-state',
    'data-ingestion',
  ];
  function applyAdaptiveViews() {
    var manifestP = window.VIEWS_MANIFEST
      ? Promise.resolve(window.VIEWS_MANIFEST)
      : fetch('data/views-manifest.json')
          .then(function (r) {
            return r.ok ? r.json() : null;
          })
          .catch(function () {
            return null;
          });
    return manifestP.then(function (manifest) {
      if (!manifest || !manifest.available_views) return;
      var available = new Set(manifest.available_views.concat(ALWAYS));
      ['graph', 'graph_3d', 'canvas', 'canvas_3d', 'tree', 'tree_3d', 'graph_full'].forEach(function (k) {
        available.delete(k);
      });
      document.querySelectorAll('.tabs-left [data-tab]').forEach(function (btn) {
        var id = btn.getAttribute('data-tab');
        if (id && id !== 'home' && id !== 'reader' && id !== 'console')
          btn.style.display = available.has(id) ? '' : 'none';
      });
      document.querySelectorAll('.nav-dd').forEach(function (g) {
        var any = Array.prototype.some.call(g.querySelectorAll('.nav-dd-item'), function (i) {
          return i.style.display !== 'none';
        });
        g.style.display = any ? '' : 'none';
      });
      document.querySelectorAll('.view-hub-card[data-view-id]').forEach(function (card) {
        var id = card.getAttribute('data-view-id');
        if (id && id !== 'home' && id !== 'reader') card.style.display = available.has(id) ? '' : 'none';
      });
      var select = KP.$('mobile-view-picker');
      if (select) {
        var visible = 0;
        select.querySelectorAll('option[value]').forEach(function (opt) {
          var val = opt.getAttribute('value');
          if (!val) return;
          var ok = available.has(val) || val === 'console';
          opt.hidden = !ok;
          opt.disabled = !ok;
          if (ok) visible++;
        });
        var header = select.querySelector('option[disabled][selected]');
        if (header) header.textContent = '⚡ Views (' + visible + ') ▾';
      }
    });
  }

  // ── Actions ──
  Portal.actions.register('switchTab', function (arg) {
    KP.switchTab(arg);
  });
  Portal.actions.register('switchTabFromMenu', switchTabFromMenu);
  Portal.actions.register('toggleNavDropdown', toggleNavDropdown);
  Portal.actions.register('toggleSidebar', function () {
    KP.toggleSidebar();
  });
  Portal.actions.register('toggleMobileSidebar', toggleMobileSidebar);
  Portal.actions.register('closeMobileSidebar', closeMobileSidebar);
  Portal.actions.register('toggleFullscreen', function (arg) {
    KP.toggleFullscreen(arg);
  });
  ['graph', 'canvas', 'tree'].forEach(function (n) {
    Portal.actions.register('toggle' + n.charAt(0).toUpperCase() + n.slice(1) + 'Dimension', function () {
      KP.toggleDimension(n);
    });
  });

  Portal.onReady(function () {
    // Roving-tabindex keyboard support for the main tablist (WAI-ARIA tabs pattern, automatic activation)
    var tablist = document.querySelector('.main-tablist');
    tablist.addEventListener('keydown', function (e) {
      var tabs = Array.prototype.filter.call(tablist.querySelectorAll('[role="tab"]'), function (t) {
        return t.style.display !== 'none';
      });
      var idx = tabs.indexOf(document.activeElement);
      if (idx === -1) return;
      var next = -1;
      if (e.key === 'ArrowRight') next = (idx + 1) % tabs.length;
      else if (e.key === 'ArrowLeft') next = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = tabs.length - 1;
      if (next === -1) return;
      e.preventDefault();
      tabs[next].focus();
      KP.switchTab(tabs[next].getAttribute('data-tab'));
    });

    // Dropdown menus: Arrow keys move through the items, Escape closes and returns focus to the trigger
    document.querySelectorAll('.nav-dd').forEach(function (grp) {
      var btn = grp.querySelector('.nav-dd-btn');
      var items = function () {
        return Array.prototype.filter.call(grp.querySelectorAll('.nav-dd-item'), function (i) {
          return i.style.display !== 'none';
        });
      };
      grp.addEventListener('keydown', function (e) {
        var list = items();
        var idx = list.indexOf(document.activeElement);
        if (e.key === 'Escape' && grp.classList.contains('open')) {
          e.preventDefault();
          e.stopPropagation();
          closeDropdowns();
          btn.focus();
        } else if (e.key === 'ArrowDown') {
          e.preventDefault();
          if (!grp.classList.contains('open')) toggleNavDropdown(null, btn);
          if (list.length) list[idx === -1 ? 0 : (idx + 1) % list.length].focus();
        } else if (e.key === 'ArrowUp' && grp.classList.contains('open')) {
          e.preventDefault();
          if (list.length) list[idx <= 0 ? list.length - 1 : idx - 1].focus();
        } else if (e.key === 'Home' && idx !== -1) {
          e.preventDefault();
          list[0].focus();
        } else if (e.key === 'End' && idx !== -1) {
          e.preventDefault();
          list[list.length - 1].focus();
        }
      });
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest('.nav-dd')) closeDropdowns();
    });

    KP.$('mobile-view-picker').addEventListener('change', function () {
      var v = this.value;
      if (v) {
        KP.switchTab(v);
        this.value = '';
      }
    });

    // Same-origin portal views can ask the shell to switch tab / open a note
    window.addEventListener('message', function (e) {
      if (e.origin !== window.location.origin) return;
      var d = e.data;
      if (d && d.action === 'switchTab' && d.tab) KP.switchTab(d.tab);
      if (d && d.action === 'openFile' && d.path) KP.loadFile(d.path);
    });
    window.addEventListener('hashchange', KP.handleHashNavigation);

    setupFloorplanHotspots();
    applyAdaptiveViews();
  });
})();
