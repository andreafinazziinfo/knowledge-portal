/* Dashboard bootstrap: global keyboard shortcuts, shortcuts modal, public compatibility API, initial load. */
(function () {
  'use strict';
  var KP = window.KP;

  // Same-origin views call window.parent.loadFile / window.parent.switchTab
  window.switchTab = KP.switchTab;
  window.loadFile = KP.loadFile;

  var shortcutsOpener = null;
  function showShortcuts() {
    var m = KP.$('shortcuts-modal');
    shortcutsOpener = document.activeElement;
    m.classList.add('visible');
    m.setAttribute('aria-hidden', 'false');
    var close = m.querySelector('button');
    if (close) close.focus();
  }
  function hideShortcuts() {
    var m = KP.$('shortcuts-modal');
    if (!m.classList.contains('visible')) return false;
    m.classList.remove('visible');
    m.setAttribute('aria-hidden', 'true');
    if (shortcutsOpener && shortcutsOpener.focus) shortcutsOpener.focus();
    shortcutsOpener = null;
    return true;
  }
  Portal.actions.register('showShortcuts', showShortcuts);
  Portal.actions.register('hideShortcuts', hideShortcuts);

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      // close whatever is open, topmost first; each helper is a no-op when its widget is closed
      if (KP.isOmniOpen()) KP.closeOmniSearch();
      KP.closeMermaidLightbox();
      hideShortcuts();
      KP.exitFullscreen();
      return;
    }

    var key = (e.key || '').toLowerCase();
    // Ctrl/Cmd+K: Omni-Search (toggle)
    if ((e.ctrlKey || e.metaKey) && key === 'k') {
      e.preventDefault();
      if (KP.isOmniOpen()) KP.closeOmniSearch();
      else KP.openOmniSearch();
      return;
    }

    var tag = document.activeElement && document.activeElement.tagName;
    var inInput = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';

    if (e.ctrlKey && key === 'b' && !inInput) {
      e.preventDefault();
      KP.toggleSidebar();
      return;
    }
    if (e.ctrlKey && e.shiftKey && key === 'f') {
      e.preventDefault();
      KP.toggleFullscreen('pane-' + KP.state.activeTab);
      return;
    }
    // Alt+1..N: jump to the Nth tab of the TAB_IDS list
    if (e.altKey && !inInput) {
      var num = parseInt(e.key, 10);
      if (num >= 1 && num <= KP.TAB_IDS.length) {
        e.preventDefault();
        KP.switchTab(KP.TAB_IDS[num - 1]);
      }
    }
  });

  Portal.onReady(function () {
    KP.initProjectConfig();
    KP.renderRecentFiles();
    KP.fetchTree();
    KP.loadStats();
    KP.loadScanStatus();
    KP.handleHashNavigation();
  });
})();
