/* Empty state: generated data lives in <project>/.portal/data and is served at /data/*.
   Show a hint when it does not exist yet (HTTP mode only; static exports always ship data). */
(function () {
  if (location.protocol === 'file:' || (window.PROJECT_CONFIG && window.PROJECT_CONFIG.isStaticExport)) return;
  fetch('data/graph.json', { method: 'HEAD', cache: 'no-store' })
    .then(function (r) {
      if (r.ok) return;
      var b = document.createElement('div');
      b.id = 'portal-empty-state';
      b.setAttribute('role', 'status');
      b.style.cssText =
        'position:fixed;top:0;left:0;right:0;z-index:99999;padding:10px 16px;background:#78350f;color:#fef3c7;font:13px/1.4 system-ui,sans-serif;text-align:center;';
      b.textContent =
        'No portal data yet. Run `knowledge-portal scan <project>` (data is written to <project>/.portal/) and reload this page.';
      document.body.appendChild(b);
    })
    .catch(function () {});
})();
