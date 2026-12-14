/* Rebuild the knowledge graph: POST /api/rebuild, then poll /api/rebuild/status until it finishes. */
(function () {
  'use strict';
  var KP = window.KP;
  var IDLE_LABEL = '🔄 Rebuild';
  var pollTimer = null;
  var pollCount = 0;
  var sawRebuilding = false;

  function button() {
    return KP.$('rebuild-btn');
  }

  function setIdle() {
    var btn = button();
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    if (btn) {
      btn.disabled = false;
      btn.textContent = IDLE_LABEL;
    }
  }

  function refreshAfterRebuild() {
    KP.loadStats();
    KP.loadScanStatus();
    KP.fetchTree();
    // Reload every iframe that has already been opened (graph, canvas, views...)
    document.querySelectorAll('iframe').forEach(function (f) {
      if (f.getAttribute('src')) f.src = f.getAttribute('src');
    });
  }

  function poll() {
    pollTimer = null;
    pollCount++;
    KP.api('/api/rebuild/status')
      .then(function (s) {
        var btn = button();
        if (s.rebuilding) {
          sawRebuilding = true;
          if (btn) btn.textContent = '🔄 ' + (s.percent || 0) + '%';
        }
        var finished = !s.rebuilding && (sawRebuilding || s.phase === 'done' || s.phase === 'error' || pollCount >= 10);
        if (finished) {
          setIdle();
          if (s.phase === 'error') {
            KP.toast(s.message || 'Rebuild failed', 'error');
          } else {
            KP.toast('Rebuild complete');
            refreshAfterRebuild();
          }
          return;
        }
        pollTimer = setTimeout(poll, pollCount < 3 ? 500 : 1500);
      })
      .catch(function () {
        setIdle();
        KP.toast('Lost contact with the server while rebuilding', 'error');
      });
  }

  function startPolling() {
    pollCount = 0;
    sawRebuilding = false;
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(poll, 400);
  }

  KP.rebuildKnowledge = function () {
    var btn = button();
    if (!btn || btn.disabled) return;
    var useLlm = KP.$('rebuild-llm-toggle').checked;
    btn.disabled = true;
    btn.textContent = '🔄 Rebuilding...';
    // POST (never GET): mutating requests carry the API token and ask for it once on 401 (Portal.api)
    KP.api('/api/rebuild', { method: 'POST', json: { llm: useLlm } })
      .then(function () {
        startPolling();
      })
      .catch(function (err) {
        if (err && err.status === 409) {
          // a rebuild is already running: just follow it
          KP.toast('A rebuild is already in progress');
          startPolling();
          return;
        }
        setIdle();
        KP.toast('Could not start the rebuild: ' + KP.errorText(err), 'error');
      });
  };

  Portal.actions.register('rebuildKnowledge', function () {
    KP.rebuildKnowledge();
  });
})();
