/* Knowledge Portal — shared frontend core (load it WITHOUT defer, before any page script).
 *
 * Contract used by dashboard.html and every view:
 *   Portal.esc.html(v) / Portal.esc.attr(v)   escape untrusted values for text / attribute context
 *   Portal.html`...${v}...`                    tagged template: every ${v} is escaped with esc.html
 *   Portal.api(path, {method, json, signal})   fetch wrapper: JSON body + Content-Type, auth token,
 *                                              throws Portal.ApiError on non-2xx, returns parsed JSON
 *   Portal.token.get() / set(t) / clear()      token kept in sessionStorage (asked once on 401)
 *   Portal.actions.register(name, fn)          delegated handlers: <el data-action="name" data-arg="..">
 *                                              calls fn(arg, el, event) on click (and Enter/Space
 *                                              for role="button"); never fires inside rendered Markdown
 *   Portal.onReady(fn)                         run fn after DOMContentLoaded
 *
 * Rules: no inline <script> blocks and no on*= attributes in markup (the CSP forbids them);
 * data from the scanned repository is untrusted and must always go through Portal.esc / Portal.html. */
(function () {
  'use strict';
  if (window.Portal) return;

  var MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;' };
  function escHtml(v) {
    if (v === null || v === undefined) return '';
    return String(v).replace(/[&<>"'`]/g, function (c) { return MAP[c]; });
  }
  function htmlTag(strings) {
    var out = strings[0];
    for (var i = 1; i < arguments.length; i++) out += escHtml(arguments[i]) + strings[i];
    return out;
  }

  var TOKEN_KEY = 'portal.apiToken';
  var token = {
    get: function () { try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } },
    set: function (t) { try { sessionStorage.setItem(TOKEN_KEY, String(t || '')); } catch (e) { /* storage unavailable */ } },
    clear: function () { try { sessionStorage.removeItem(TOKEN_KEY); } catch (e) { /* storage unavailable */ } },
  };

  function ApiError(status, body) {
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
    this.message = (body && body.error) || ('HTTP ' + status);
  }
  ApiError.prototype = Object.create(Error.prototype);

  function api(path, opts) {
    opts = opts || {};
    var method = (opts.method || (opts.json !== undefined ? 'POST' : 'GET')).toUpperCase();
    var headers = { Accept: 'application/json' };
    var init = { method: method, headers: headers, signal: opts.signal, credentials: 'same-origin' };
    if (opts.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.json);
    }
    var t = token.get();
    if (t) headers['X-Portal-Token'] = t;
    return fetch(path, init).then(function (r) {
      return r.text().then(function (txt) {
        var body = null;
        try { body = txt ? JSON.parse(txt) : null; } catch (e) { body = { raw: txt }; }
        if (r.status === 401 && !opts._retried && method !== 'GET') {
          var entered = window.prompt('This action needs the portal API token (printed by "knowledge-portal serve" at startup):');
          if (entered) {
            token.set(entered.trim());
            return api(path, Object.assign({}, opts, { _retried: true }));
          }
        }
        if (!r.ok) throw new ApiError(r.status, body);
        return body;
      });
    });
  }

  var registry = Object.create(null);
  var UNTRUSTED = '#reader-body, .markdown-body, [data-untrusted]';
  function dispatch(e) {
    var t = e.target;
    var el = t && t.closest ? t.closest('[data-action]') : null;
    if (!el || el.closest(UNTRUSTED)) return;
    var fn = registry[el.getAttribute('data-action')];
    if (typeof fn !== 'function') return;
    e.preventDefault();
    fn(el.getAttribute('data-arg'), el, e);
  }
  document.addEventListener('click', dispatch);
  document.addEventListener('keydown', function (e) {
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute &&
        e.target.getAttribute('role') === 'button' && e.target.hasAttribute('data-action')) {
      dispatch(e);
    }
  });

  window.Portal = Object.freeze({
    esc: Object.freeze({ html: escHtml, attr: escHtml }),
    html: htmlTag,
    api: api,
    ApiError: ApiError,
    token: Object.freeze(token),
    actions: Object.freeze({
      register: function (name, fn) {
        if (!/^[A-Za-z_$][\w$.-]*$/.test(name)) throw new Error('bad action name: ' + name);
        registry[name] = fn;
      },
    }),
    onReady: function (fn) {
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
      else fn();
    },
  });
  // Back-compat for code written against the previous helper.
  if (!window.PortalEsc) window.PortalEsc = window.Portal.esc;
})();
