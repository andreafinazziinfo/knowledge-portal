/* Dashboard theme (ADR-077 dark / light presentation mode).
 * Loaded in <head> without defer so the saved theme is applied before first paint. */
(function () {
  'use strict';
  var KEY = 'kp_theme';

  function current() {
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  }

  function paintButton() {
    var b = document.getElementById('theme-toggle-btn');
    if (b) b.textContent = current() === 'light' ? '☀️' : '🌙';
  }

  function apply(next) {
    document.documentElement.setAttribute('data-theme', next);
    try {
      localStorage.setItem(KEY, next);
    } catch (_) {
      /* storage unavailable */
    }
    paintButton();
    document.querySelectorAll('iframe').forEach(function (f) {
      try {
        if (f.contentDocument && f.contentDocument.documentElement) {
          f.contentDocument.documentElement.setAttribute('data-theme', next);
        }
      } catch (_) {
        /* cross-origin frame */
      }
    });
  }

  try {
    if (localStorage.getItem(KEY) === 'light') document.documentElement.setAttribute('data-theme', 'light');
  } catch (_) {
    /* storage unavailable */
  }

  window.KPTheme = {
    toggle: function () {
      apply(current() === 'light' ? 'dark' : 'light');
    },
    paintButton: paintButton,
  };

  Portal.onReady(function () {
    paintButton();
    Portal.actions.register('togglePortalTheme', function () {
      window.KPTheme.toggle();
    });
  });
})();
