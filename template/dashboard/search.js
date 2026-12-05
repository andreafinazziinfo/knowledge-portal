/* Search: sidebar search box (results list) and the Omni-Search modal (Ctrl+K). */
(function () {
  'use strict';
  var KP = window.KP;

  // ───────────────────────── Sidebar search ─────────────────────────
  function highlightMatch(text, query) {
    // Escape first, then wrap case-insensitive matches of the (literal) query in <mark>
    var src = String(text == null ? '' : text);
    var q = String(query || '').toLowerCase();
    if (!q) return Portal.esc.html(src);
    var low = src.toLowerCase();
    var out = '',
      i = 0,
      j;
    while ((j = low.indexOf(q, i)) !== -1) {
      out += Portal.esc.html(src.slice(i, j)) + '<mark>' + Portal.esc.html(src.slice(j, j + q.length)) + '</mark>';
      i = j + q.length;
    }
    return out + Portal.esc.html(src.slice(i));
  }

  function performSearch(query) {
    var treeRoot = KP.$('tree-root');
    var results = KP.$('search-results');
    if (!query || query.length < 2) {
      if (treeRoot) treeRoot.style.display = 'block';
      if (results) {
        results.style.display = 'none';
        results.textContent = '';
      }
      return;
    }
    if (treeRoot) treeRoot.style.display = 'none';
    if (results) results.style.display = 'block';
    if (KP.hasApi) {
      KP.api('/api/search?q=' + encodeURIComponent(query))
        .then(function (rows) {
          renderSearchResults(rows, query);
        })
        .catch(function () {
          searchLocalData(query);
        });
    } else {
      searchLocalData(query);
    }
  }
  KP.performSearch = performSearch;

  function searchLocalData(query) {
    var meta = window.GRAPH_META;
    if (!meta || !meta.tree_sample) return;
    var q = query.toLowerCase();
    var rows = meta.tree_sample
      .filter(function (n) {
        return n.name.toLowerCase().indexOf(q) !== -1;
      })
      .slice(0, 30)
      .map(function (n) {
        return { name: n.name, path: n.path, snippet: '' };
      });
    renderSearchResults(rows, query);
  }

  function pickSearchResult(r) {
    var input = KP.$('search-input');
    if (input) input.value = '';
    performSearch('');

    if (r.action === 'switch3d') {
      KP.switchTab(r.tab);
      if (r.tab === 'graph' && !KP.dim.graph) KP.toggleDimension('graph');
      if (r.tab === 'canvas' && !KP.dim.canvas) KP.toggleDimension('canvas');
      if (r.tab === 'tree' && !KP.dim.tree) KP.toggleDimension('tree');
      return;
    }
    if (r.tab && r.tab !== 'reader') {
      KP.switchTab(r.tab);
      if (r.hash) {
        setTimeout(function () {
          var pane = KP.$('pane-' + r.tab);
          var iframe = pane && pane.querySelector('iframe');
          if (iframe && iframe.contentWindow) {
            try {
              iframe.contentWindow.location.hash = r.hash;
            } catch (e) {
              /* cross-origin */
            }
          }
        }, 120);
      }
    } else if (r.path) {
      KP.loadFile(r.path);
    }
  }

  function renderSearchResults(rows, query) {
    var container = KP.$('search-results');
    if (!container) return;
    container.textContent = '';
    if (!rows || rows.length === 0) {
      var none = document.createElement('div');
      none.className = 'search-empty';
      none.textContent = 'No results found';
      container.appendChild(none);
      return;
    }
    rows.forEach(function (r) {
      var item = document.createElement('button');
      item.type = 'button';
      item.className = 'search-item';
      var name = r.name || (r.path ? KP.fileName(r.path) : 'Result');
      var badge = r.badge ? Portal.html`<span class="search-badge">${r.badge}</span>` : '';
      var subtitle = r.subtitle ? Portal.html`<div class="search-subtitle">${r.subtitle}</div>` : '';
      var snippet = r.snippet
        ? Portal.html`<div class="search-item-snippet">${String(r.snippet).substring(0, 120)}</div>`
        : '';
      item.innerHTML =
        '<div class="search-item-head"><div class="search-item-title">' +
        highlightMatch(name, query) +
        '</div>' +
        badge +
        '</div>' +
        subtitle +
        snippet;
      item.addEventListener('click', function () {
        pickSearchResult(r);
      });
      container.appendChild(item);
    });
  }

  // ───────────────────────── Omni-Search (Ctrl+K) ─────────────────────────
  var dynamicItems = [];
  var dynamicLoaded = false;
  var activeIdx = 0;
  var serverResults = [];
  var searchTimer = null;
  var searchSeq = 0;
  var opener = null;
  var isHttpPortal = KP.isHttpPortal;

  function ensureDynamicData() {
    if (dynamicLoaded) return Promise.resolve();
    dynamicLoaded = true;
    // 1. Live API endpoints (lightweight JSON)
    var step1 = ['/api/endpoints', 'data/api-catalog.json'].reduce(function (chain, url) {
      return chain.then(function (done) {
        if (done) return true;
        return fetch(url)
          .then(function (r) {
            if (!r.ok) return false;
            return r.json().then(function (j) {
              (j.endpoints || []).slice(0, 200).forEach(function (ep) {
                dynamicItems.push({
                  kind: 'api',
                  id: 'api-catalog',
                  filePath: ep.file || '',
                  title: ep.method + ' ' + ep.path,
                  desc:
                    (ep.summary || '') +
                    ' · ' +
                    (ep.file || '') +
                    ':' +
                    (ep.line || 1) +
                    ' (' +
                    (ep.auth || 'Public') +
                    ')',
                  icon: '🔌',
                  tags: 'api endpoint ' + ep.method + ' ' + (ep.tag || '') + ' ' + (ep.handler || ''),
                });
              });
              return true;
            });
          })
          .catch(function () {
            return false;
          });
      });
    }, Promise.resolve(false));
    // 2. In HTTP mode the server-side FTS5 /api/search is used (no big client download);
    //    the local index is only fetched in offline file:// mode.
    return step1.then(function () {
      if (!isHttpPortal) return loadLocalIndex();
      return null;
    });
  }

  function loadLocalIndex() {
    {
      return ['views/data/omni-search-index.json', 'data/omni-search-index.json'].reduce(function (chain, url) {
        return chain.then(function (done) {
          if (done) return true;
          return fetch(url)
            .then(function (r) {
              if (!r.ok) return false;
              return r.json().then(function (raw) {
                var arr = Array.isArray(raw) ? raw : raw.entities || raw.items || [];
                arr.slice(0, 250).forEach(function (doc) {
                  var p = doc.path || doc.file || '';
                  if (!p) return;
                  dynamicItems.push({
                    kind: 'doc',
                    id: 'reader',
                    filePath: p,
                    title: doc.title || KP.fileName(p),
                    desc: p,
                    icon: '📄',
                    tags: 'doc file ' + p + ' ' + ((doc.tags || []).join ? (doc.tags || []).join(' ') : ''),
                  });
                });
                return true;
              });
            })
            .catch(function () {
              return false;
            });
        });
      }, Promise.resolve(false));
    }
  }

  function omniOpen() {
    var m = KP.$('omniModal');
    return m && m.classList.contains('open');
  }

  function openOmniSearch() {
    var modal = KP.$('omniModal');
    var input = KP.$('omniInput');
    opener = document.activeElement;
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    input.value = '';
    activeIdx = 0;
    serverResults = [];
    input.focus();
    ensureDynamicData().then(renderOmniResults);
    renderOmniResults();
  }

  function closeOmniSearch() {
    var modal = KP.$('omniModal');
    if (!modal || !modal.classList.contains('open')) return;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    if (searchTimer) {
      clearTimeout(searchTimer);
      searchTimer = null;
    }
    if (opener && opener.focus && document.contains(opener)) opener.focus();
    opener = null;
  }
  KP.openOmniSearch = openOmniSearch;
  KP.closeOmniSearch = closeOmniSearch;
  KP.isOmniOpen = omniOpen;

  function highlightActive() {
    var input = KP.$('omniInput');
    var rows = document.querySelectorAll('#omniResults > [data-omni-row]');
    rows.forEach(function (el, idx) {
      var active = idx === activeIdx;
      el.classList.toggle('active', active);
      el.setAttribute('aria-selected', active ? 'true' : 'false');
      if (active) {
        el.scrollIntoView({ block: 'nearest' });
        input.setAttribute('aria-activedescendant', el.id);
      }
    });
  }

  function filterOmniResults() {
    var query = KP.$('omniInput').value.trim();
    if (!isHttpPortal || query.length < 2) {
      serverResults = [];
      renderOmniResults();
      return;
    }
    renderOmniResults();
    if (searchTimer) clearTimeout(searchTimer);
    var seq = ++searchSeq;
    searchTimer = setTimeout(function () {
      Portal.api('/api/search?q=' + encodeURIComponent(query) + '&limit=30')
        .then(function (rows) {
          if (seq !== searchSeq || !Array.isArray(rows)) return;
          serverResults = rows.map(function (row) {
            return {
              kind: row.category === 'documentation' ? 'doc' : 'fts',
              id: row.tab || 'reader',
              filePath: row.path || '',
              title: row.name || row.title || (row.path ? KP.fileName(row.path) : 'Result'),
              desc: row.subtitle || row.path || '',
              icon: row.badge || '🔎',
              tags: (row.category || '') + ' ' + (row.path || ''),
            };
          });
          renderOmniResults();
        })
        .catch(function () {
          /* keep the local results */
        });
    }, 150);
  }

  function pickOmni(item) {
    closeOmniSearch();
    if ((item.kind === 'doc' || item.kind === 'fts' || item.kind === 'api') && item.filePath) {
      KP.switchTab('reader');
      KP.loadFile(item.filePath);
    } else {
      KP.switchTab(item.id);
      window.location.hash = 'tab=' + item.id;
    }
  }

  function renderOmniResults() {
    var query = KP.$('omniInput').value.toLowerCase().trim();
    var container = KP.$('omniResults');
    container.textContent = '';
    activeIdx = 0;

    var combined = KP.OMNI_ITEMS.concat(dynamicItems);
    var localFiltered = combined.filter(function (item) {
      if (!query) return !item.kind; // default: curated views first
      return (
        (item.title || '').toLowerCase().indexOf(query) !== -1 ||
        (item.desc || '').toLowerCase().indexOf(query) !== -1 ||
        (item.tags || '').toLowerCase().indexOf(query) !== -1
      );
    });
    var seen = new Set(
      localFiltered.map(function (x) {
        return x.id + ':' + (x.filePath || x.title);
      }),
    );
    var merged = localFiltered.slice(0, 20);
    for (var i = 0; i < serverResults.length; i++) {
      var sr = serverResults[i];
      var k = sr.id + ':' + (sr.filePath || sr.title);
      if (!seen.has(k)) {
        seen.add(k);
        merged.push(sr);
      }
      if (merged.length >= 35) break;
    }
    var filtered = merged.slice(0, 35);

    if (filtered.length === 0) {
      var none = document.createElement('div');
      none.className = 'omni-empty';
      none.textContent = 'No matching views, files, or API endpoints';
      container.appendChild(none);
      return;
    }
    filtered.forEach(function (item, index) {
      var row = document.createElement('div');
      row.id = 'omni-row-' + index;
      row.className = 'omni-row';
      row.setAttribute('role', 'option');
      row.setAttribute('data-omni-row', '1');
      row.innerHTML = Portal.html`<span class="omni-row-icon" aria-hidden="true">${item.icon}</span><div class="omni-row-main"><div class="omni-row-title">${item.title}</div><div class="omni-row-desc">${item.desc}</div></div><span class="omni-row-kind">${item.kind ? item.kind.toUpperCase() : item.id}</span>`;
      row.addEventListener('mousemove', function () {
        if (activeIdx !== index) {
          activeIdx = index;
          highlightActive();
        }
      });
      row.addEventListener('click', function () {
        pickOmni(item);
      });
      container.appendChild(row);
    });
    highlightActive();
  }

  function handleOmniKey(e) {
    var rows = document.querySelectorAll('#omniResults > [data-omni-row]');
    if (e.key === 'Escape') {
      e.preventDefault();
      closeOmniSearch();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (rows.length) {
        activeIdx = (activeIdx + 1) % rows.length;
        highlightActive();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (rows.length) {
        activeIdx = (activeIdx - 1 + rows.length) % rows.length;
        highlightActive();
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (rows[activeIdx]) rows[activeIdx].click();
    } else if (e.key === 'Tab') {
      e.preventDefault(); // simple focus trap: the dialog has a single focus target
    }
  }

  Portal.onReady(function () {
    var sidebarInput = KP.$('search-input');
    if (sidebarInput)
      sidebarInput.addEventListener('input', function () {
        performSearch(sidebarInput.value);
      });
    var omniInput = KP.$('omniInput');
    omniInput.addEventListener('input', filterOmniResults);
    omniInput.addEventListener('keydown', handleOmniKey);
    // clicking the dimmed backdrop closes the dialog
    KP.$('omniModal').addEventListener('mousedown', function (e) {
      if (e.target === this) closeOmniSearch();
    });
  });
})();
