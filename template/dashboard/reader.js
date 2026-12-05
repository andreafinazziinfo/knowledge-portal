/* Reader tab: loads a note, renders sanitized Markdown (+ Mermaid, TOC, copy buttons, lightbox), backlinks, diff.
 * Read-only by design: the server has no write endpoint, so there is no editor and no save. */
(function () {
  'use strict';
  var KP = window.KP;
  var loadSeq = 0;
  var mermaidReady = false;

  // ── Load a file ──
  KP.loadFile = function (filePath) {
    if (!filePath) return;
    var st = KP.state;
    st.currentFilePath = filePath;
    var name = KP.fileName(filePath);
    st.currentFileName = name;
    KP.$('current-filename').textContent = KP.stripMd(name);
    KP.addRecentFile(name, filePath);
    var diff = KP.$('diff-container');
    if (diff) diff.style.display = 'none';

    ['diff-btn', 'pdf-btn', 'ide-btn'].forEach(function (id) {
      var el = KP.$(id);
      if (el) el.style.display = 'inline-block';
    });

    KP.switchTab('reader');
    var seq = ++loadSeq;
    if (KP.hasApi) {
      KP.api('/api/file?path=' + encodeURIComponent(filePath))
        .then(function (data) {
          if (seq !== loadSeq) return;
          renderMarkdown((data && data.content) || '');
          loadBacklinks(filePath);
        })
        .catch(function (err) {
          if (seq !== loadSeq) return;
          if (err && err.status) {
            renderMarkdown('# ' + KP.stripMd(name) + '\n\n> Could not load this file: ' + KP.errorText(err));
            hideBacklinks();
          } else {
            loadFileFromLocalData(filePath);
          }
        });
    } else {
      loadFileFromLocalData(filePath);
    }
  };

  function loadFileFromLocalData(filePath) {
    // file:// mode without a server: show the node info from the generated graph data
    var meta = window.GRAPH_META;
    var base = KP.fileName(filePath);
    if (meta && meta.tree_sample) {
      var node = meta.tree_sample.find(function (n) {
        return n.path === filePath || n.name === base;
      });
      if (node) {
        renderMarkdown(
          '# ' +
            KP.stripMd(node.name) +
            '\n\nThis note is part of the knowledge graph.\n\n**File path**: `' +
            filePath +
            '`\n\n> To view the full content, start the portal server (`knowledge-portal serve`) and reload the page.',
        );
        return;
      }
    }
    renderMarkdown('# ' + KP.stripMd(base) + '\n\n> Start the portal server to view full content.');
  }

  KP.loadFileByName = function (name) {
    var meta = window.GRAPH_META;
    var lower = String(name).toLowerCase();
    var known = (KP.knownFiles || []).find(function (f) {
      var base = KP.stripMd(KP.fileName(f.path || f.name)).toLowerCase();
      return base === lower || base === lower.replace(/\.md$/, '');
    });
    if (known) {
      KP.loadFile(known.path || known.name);
      return;
    }
    if (meta && meta.tree_sample) {
      var node = meta.tree_sample.find(function (n) {
        var nName = n.name.replace('.md', '').toLowerCase();
        return nName === lower || nName === lower.replace('.md', '');
      });
      if (node) {
        KP.loadFile(node.path || node.name);
        return;
      }
    }
    KP.loadFile(/\.md$/.test(name) ? name : name + '.md');
  };

  // ── Markdown ──
  function renderMarkdown(content) {
    var viewer = KP.$('reader-body');
    if (!viewer) return Promise.resolve();
    var done = Promise.resolve();
    if (typeof marked !== 'undefined' && typeof DOMPurify !== 'undefined') {
      // [[wiki-links]] become anchors handled by one delegated listener (no inline handlers; target is untrusted)
      var processed = content.replace(/\[\[([^\]]+)\]\]/g, function (m, target) {
        return Portal.html`<a href="#" class="wiki-link" data-target="${target}">${target}</a>`;
      });
      // Untrusted Markdown: always sanitise before touching the DOM
      viewer.innerHTML = DOMPurify.sanitize(marked.parse(processed), {
        ADD_ATTR: ['data-target', 'target'],
        ALLOW_DATA_ATTR: false,
      });
      done = renderMermaidDiagrams(viewer).then(function () {
        buildTableOfContents(viewer);
        attachCopyCodeButtons(viewer);
        setupMermaidLightbox(viewer);
      });
    } else {
      viewer.innerHTML = Portal.html`<pre>${content}</pre>`;
      attachCopyCodeButtons(viewer);
    }
    viewer.style.display = 'block';
    viewer.scrollTop = 0;
    return done;
  }
  KP.renderMarkdown = renderMarkdown;

  // ── Mermaid (securityLevel strict) ──
  function initMermaid() {
    if (mermaidReady) return;
    mermaidReady = true;
    try {
      mermaid.initialize({
        startOnLoad: false,
        theme: 'dark',
        securityLevel: 'strict',
        themeVariables: {
          darkMode: true,
          background: '#090d16',
          primaryColor: '#232323',
          primaryTextColor: '#f8fafc',
          primaryBorderColor: '#ececec',
          lineColor: '#8b8b8b',
          secondaryColor: '#191919',
          tertiaryColor: '#232323',
        },
      });
    } catch (e) {
      console.warn('Mermaid init warning:', e);
    }
  }

  function renderMermaidDiagrams(container) {
    if (typeof mermaid === 'undefined') return Promise.resolve();
    initMermaid();
    var blocks = Array.prototype.slice.call(
      container.querySelectorAll('pre code.language-mermaid, pre code.lang-mermaid'),
    );
    return blocks.reduce(function (chain, codeEl) {
      return chain.then(function () {
        var preEl = codeEl.closest('pre');
        if (!preEl) return null;
        var rawCode = codeEl.textContent.trim();
        var diagramId = 'mermaid-diag-' + Math.random().toString(36).substring(2, 9);
        var wrapper = document.createElement('div');
        wrapper.className = 'mermaid-container';
        return mermaid
          .render(diagramId, rawCode)
          .then(function (res) {
            wrapper.innerHTML = res.svg; // generated by mermaid with securityLevel 'strict'
            preEl.parentNode.replaceChild(wrapper, preEl);
          })
          .catch(function (err) {
            console.warn('Mermaid render error:', err);
            wrapper.innerHTML = Portal.html`<div class="mermaid-error">⚠️ <strong>Mermaid diagram could not be rendered:</strong> ${(err && err.message) || String(err)}</div><pre class="mermaid-source">${rawCode}</pre>`;
            preEl.parentNode.replaceChild(wrapper, preEl);
          });
      });
    }, Promise.resolve());
  }

  // ── Table of contents ──
  function buildTableOfContents(viewer) {
    var old = KP.$('reader-toc');
    if (old) old.remove();
    var headings = viewer.querySelectorAll('h1, h2, h3');
    if (headings.length < 2) return;
    var toc = document.createElement('nav');
    toc.id = 'reader-toc';
    toc.setAttribute('aria-label', 'Table of contents');
    var title = document.createElement('div');
    title.className = 'toc-title';
    title.textContent = '📑 Contents';
    toc.appendChild(title);
    headings.forEach(function (h, idx) {
      var id = 'heading-' + idx;
      h.id = id;
      var tag = h.tagName.toLowerCase();
      var link = document.createElement('a');
      link.className = 'toc-link ' + (tag === 'h2' ? 'toc-h2' : tag === 'h3' ? 'toc-h3' : '');
      link.textContent = h.textContent;
      link.href = '#' + id;
      link.addEventListener('click', function (e) {
        e.preventDefault();
        h.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      toc.appendChild(link);
    });
    viewer.insertBefore(toc, viewer.firstChild);
  }

  // ── Copy code ──
  function attachCopyCodeButtons(viewer) {
    viewer.querySelectorAll('pre').forEach(function (pre) {
      if (
        pre.classList.contains('mermaid-wrapper') ||
        pre.querySelector('.mermaid') ||
        pre.querySelector('.copy-code-btn')
      )
        return;
      pre.style.position = 'relative';
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'copy-code-btn';
      btn.textContent = '📋 Copy';
      btn.addEventListener('click', function () {
        var codeEl = pre.querySelector('code');
        var code = codeEl ? codeEl.innerText : pre.innerText;
        navigator.clipboard
          .writeText(code)
          .then(function () {
            btn.textContent = '✓ Copied!';
            btn.classList.add('copied');
            setTimeout(function () {
              btn.textContent = '📋 Copy';
              btn.classList.remove('copied');
            }, 2000);
          })
          .catch(function () {
            KP.toast('Copy failed (clipboard unavailable)', 'error');
          });
      });
      pre.appendChild(btn);
    });
  }

  // ── Mermaid lightbox ──
  var mermaidScale = 1.0;
  var lightboxOpener = null;

  function openLightbox(svg, opener) {
    var modal = KP.$('mermaid-lightbox');
    var container = KP.$('lightbox-container');
    if (!modal || !container) return;
    container.innerHTML = svg.outerHTML; // svg produced by mermaid (strict) and already in the DOM
    mermaidScale = 1.0;
    var target = container.querySelector('svg');
    if (target) target.style.transform = 'scale(1)';
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    lightboxOpener = opener || null;
    var closeBtn = modal.querySelector('.lightbox-close');
    if (closeBtn) closeBtn.focus();
  }

  function setupMermaidLightbox(viewer) {
    viewer.querySelectorAll('.mermaid-container').forEach(function (wrap) {
      var svg = wrap.querySelector('svg');
      if (!svg || wrap.querySelector('.mermaid-zoom-btn')) return;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mermaid-zoom-btn';
      btn.textContent = '⤢ Enlarge';
      btn.setAttribute('aria-label', 'Enlarge diagram');
      btn.addEventListener('click', function () {
        openLightbox(svg, btn);
      });
      wrap.classList.add('zoomable');
      wrap.appendChild(btn);
      svg.addEventListener('click', function () {
        openLightbox(svg, btn);
      });
    });
  }

  function zoom(factor) {
    mermaidScale *= factor;
    var target = document.querySelector('#lightbox-container svg');
    if (target) target.style.transform = 'scale(' + mermaidScale + ')';
  }
  KP.closeMermaidLightbox = function () {
    var modal = KP.$('mermaid-lightbox');
    if (!modal || !modal.classList.contains('open')) return false;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    if (lightboxOpener && lightboxOpener.focus) lightboxOpener.focus();
    lightboxOpener = null;
    return true;
  };

  Portal.actions.register('zoomMermaid', function (arg) {
    zoom(parseFloat(arg) || 1);
  });
  Portal.actions.register('resetZoomMermaid', function () {
    mermaidScale = 1.0;
    var target = document.querySelector('#lightbox-container svg');
    if (target) target.style.transform = 'scale(1)';
  });
  Portal.actions.register('closeMermaidLightbox', function () {
    KP.closeMermaidLightbox();
  });

  // Delegated handler for [[wiki-links]] (no inline onclick: target is untrusted)
  document.addEventListener('click', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('#reader-body a.wiki-link[data-target]') : null;
    if (!el) return;
    e.preventDefault();
    KP.loadFileByName(el.dataset.target);
  });

  // ── Backlinks ──
  function hideBacklinks() {
    var panel = KP.$('backlinks-panel');
    if (panel) panel.classList.remove('visible');
  }

  function loadBacklinks(filePath) {
    var panel = KP.$('backlinks-panel');
    var list = KP.$('backlinks-list');
    if (!panel || !list) return;
    if (!KP.hasApi) {
      hideBacklinks();
      return;
    }
    KP.api('/api/backlinks?path=' + encodeURIComponent(filePath))
      .then(function (data) {
        // The server answers {path, count, backlinks: [{source, relation}]}; older builds returned [{name, path}]
        var rows = Array.isArray(data) ? data : (data && data.backlinks) || [];
        if (rows.length === 0) {
          hideBacklinks();
          return;
        }
        list.textContent = '';
        rows.forEach(function (bl) {
          var p = bl.path || bl.source || '';
          var item = document.createElement('button');
          item.type = 'button';
          item.className = 'backlink-item';
          item.textContent = KP.stripMd(bl.name || KP.fileName(p));
          item.setAttribute('data-action', 'openFile');
          item.setAttribute('data-arg', p);
          list.appendChild(item);
        });
        panel.classList.add('visible');
      })
      .catch(hideBacklinks);
  }

  // ── Diff / PDF / IDE (header buttons) ──
  Portal.actions.register('toggleDiff', function () {
    var box = KP.$('diff-container');
    if (!box) return;
    if (box.style.display === 'block') {
      box.style.display = 'none';
      return;
    }
    var path = KP.state.currentFilePath;
    if (!path || !KP.hasApi) return;
    KP.api('/api/diff?path=' + encodeURIComponent(path))
      .then(function (data) {
        if (!data || !data.diff) {
          KP.toast('No diff available for this file');
          return;
        }
        box.innerHTML = String(data.diff)
          .split('\n')
          .map(function (line) {
            var cls =
              line.charAt(0) === '+' ? 'diff-line-add' : line.charAt(0) === '-' ? 'diff-line-del' : 'diff-line-ctx';
            return Portal.html`<span class="${cls}">${line}</span>`;
          })
          .join('\n');
        box.style.display = 'block';
      })
      .catch(function () {
        KP.toast('Diff is not available on this server', 'error');
      });
  });

  Portal.actions.register('exportPDF', function () {
    if (KP.state.currentFilePath) window.print();
  });

  Portal.actions.register('openInEditor', function () {
    var path = KP.state.currentFilePath;
    if (!path) return;
    KP.api('/api/open-editor?path=' + encodeURIComponent(path))
      .then(function (data) {
        if (data && data.success === false)
          KP.toast('Could not open the editor: ' + (data.message || 'unknown error'), 'error');
      })
      .catch(function () {
        KP.toast('Opening in an IDE is not available on this server', 'error');
      });
  });
  KP.openInEditorFromConsole = function (path, line) {
    return KP.api('/api/open-editor?path=' + encodeURIComponent(path) + '&line=' + (parseInt(line, 10) || 1)).catch(
      function (err) {
        console.error('IDE link error:', err);
      },
    );
  };
})();
