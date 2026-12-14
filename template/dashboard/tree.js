/* Sidebar file tree (docs / source-code scope). Rows are real buttons; clicks go through Portal.actions. */
(function () {
  'use strict';
  var KP = window.KP;
  var scope = 'docs';

  function buildNode(node) {
    if (node.type === 'file') {
      var file = document.createElement('button');
      file.type = 'button';
      file.className = 'tree-file-row';
      var name = String(node.name || '');
      file.innerHTML = Portal.html`<span class="tree-ico" aria-hidden="true">📄</span><span class="tree-label" title="${name}">${name.replace('.md', '')}</span>`;
      file.setAttribute('data-action', 'openFile');
      file.setAttribute('data-arg', node.path || node.name || '');
      return file;
    }
    var wrap = document.createElement('div');
    wrap.className = 'tree-folder-wrap';
    var header = document.createElement('button');
    header.type = 'button';
    header.className = 'tree-folder-header';
    header.setAttribute('aria-expanded', 'true');
    header.setAttribute('data-action', 'toggleFolder');
    header.innerHTML = Portal.html`<span class="toggle-arrow" aria-hidden="true">▼</span><span class="tree-ico" aria-hidden="true">📁</span><span class="tree-label">${node.name}</span>`;
    var children = document.createElement('div');
    children.className = 'tree-children-container';
    (node.children || []).forEach(function (child) {
      children.appendChild(buildNode(child));
    });
    wrap.appendChild(header);
    wrap.appendChild(children);
    return wrap;
  }

  function collectFiles(node, out) {
    if (!node) return out;
    if (node.type === 'file') out.push(node);
    (node.children || []).forEach(function (c) {
      collectFiles(c, out);
    });
    return out;
  }

  function renderTree(treeData) {
    var container = KP.$('tree-root');
    if (!container) return;
    container.textContent = '';
    if (Array.isArray(treeData)) treeData = { name: 'Knowledge Base', type: 'folder', children: treeData };
    if (!treeData || (!treeData.children && treeData.type !== 'file')) {
      var empty = document.createElement('div');
      empty.className = 'tree-empty';
      empty.textContent = 'No notes found';
      container.appendChild(empty);
      return;
    }
    container.appendChild(buildNode(treeData));
    // Remember the notes of the docs scope so [[wiki-links]] can be resolved by name
    if (scope === 'docs') KP.knownFiles = collectFiles(treeData, []);
  }

  function loadTreeFromLocalFiles() {
    if (window.GRAPH_META && window.GRAPH_META.tree_sample) {
      renderTree({ name: 'obsidian', type: 'folder', children: window.GRAPH_META.tree_sample });
      return;
    }
    KP.ensureGraphDataLoaded().then(function (gdata) {
      if (!gdata || !gdata.nodes) return;
      var root = { name: 'obsidian', type: 'folder', children: [] };
      var fileSet = new Set();
      gdata.nodes.forEach(function (n) {
        var p = n.source_file || n.label || n.id;
        if (!p) return;
        var fname = KP.fileName(p);
        if (!/\.md$/.test(fname)) fname += '.md';
        if (!fileSet.has(fname)) {
          fileSet.add(fname);
          root.children.push({ name: fname, type: 'file', path: p });
        }
      });
      root.children.sort(function (a, b) {
        return a.name.localeCompare(b.name);
      });
      renderTree(root);
    });
  }

  KP.fetchTree = function () {
    if (KP.hasApi) {
      KP.api('/api/tree?scope=' + encodeURIComponent(scope))
        .then(renderTree)
        .catch(loadTreeFromLocalFiles);
    } else {
      loadTreeFromLocalFiles();
    }
  };

  KP.setTreeScope = function (s) {
    scope = s === 'code' ? 'code' : 'docs';
    ['docs', 'code'].forEach(function (k) {
      var b = KP.$('tree-scope-' + k);
      if (!b) return;
      b.classList.toggle('active', k === scope);
      b.setAttribute('aria-pressed', k === scope ? 'true' : 'false');
    });
    KP.fetchTree();
  };

  Portal.actions.register('setTreeScope', function (arg) {
    KP.setTreeScope(arg);
  });
  Portal.actions.register('toggleFolder', function (arg, el) {
    var expanded = el.getAttribute('aria-expanded') !== 'false';
    el.setAttribute('aria-expanded', expanded ? 'false' : 'true');
    var kids = el.nextElementSibling;
    if (kids) kids.style.display = expanded ? 'none' : 'block';
    var arrow = el.querySelector('.toggle-arrow');
    if (arrow) arrow.style.transform = expanded ? 'rotate(-90deg)' : 'rotate(0deg)';
  });
  Portal.actions.register('openFile', function (arg, el) {
    if (!arg) return;
    document.querySelectorAll('.tree-file-row.selected').forEach(function (r) {
      r.classList.remove('selected');
    });
    if (el.classList.contains('tree-file-row')) el.classList.add('selected');
    KP.loadFile(arg);
  });
})();
