/* Dev-console tab: streams a server-side command over SSE into a log region. Output is built with DOM nodes. */
(function () {
  'use strict';
  var KP = window.KP;
  var source = null;

  var REL_PATH = /((?:backend|frontend|docs)[a-zA-Z0-9_\-\/\\.]+\.py):(\d+)/g;
  var FILE_LINE = /File "([^"]+)", line (\d+)/g;

  function span(text, cls) {
    var s = document.createElement('span');
    s.className = cls;
    s.textContent = text;
    return s;
  }

  function sourceLink(text, path, line) {
    var a = document.createElement('a');
    a.href = '#';
    a.className = 'console-src-link';
    a.textContent = text;
    a.setAttribute('data-action', 'openConsoleSource');
    a.setAttribute('data-arg', path.replace(/\\/g, '/') + ':' + line);
    return a;
  }

  /** Splits a log line into text nodes and source-location links (no HTML parsing of the line). */
  function appendLine(term, line) {
    var matches = [];
    var m;
    REL_PATH.lastIndex = 0;
    FILE_LINE.lastIndex = 0;
    while ((m = REL_PATH.exec(line)))
      matches.push({ i: m.index, len: m[0].length, text: m[0], path: m[1], line: m[2] });
    while ((m = FILE_LINE.exec(line)))
      matches.push({ i: m.index, len: m[0].length, text: m[1], path: m[1], line: m[2], file: true, full: m[0] });
    matches.sort(function (a, b) {
      return a.i - b.i;
    });
    var pos = 0;
    matches.forEach(function (x) {
      if (x.i < pos) return;
      term.appendChild(document.createTextNode(line.slice(pos, x.i)));
      if (x.file) {
        term.appendChild(document.createTextNode('File "'));
        term.appendChild(sourceLink(x.text, x.path, x.line));
        term.appendChild(document.createTextNode('", line ' + x.line));
      } else {
        term.appendChild(sourceLink(x.text, x.path, x.line));
      }
      pos = x.i + x.len;
    });
    term.appendChild(document.createTextNode(line.slice(pos) + '\n'));
  }

  function stop() {
    if (source) {
      source.close();
      source = null;
    }
  }

  function runConsoleCommand(cmdId) {
    stop();
    var term = KP.$('console-terminal');
    term.textContent = '';
    term.appendChild(span('> Launching ' + cmdId + '...', 'console-launch'));
    term.appendChild(document.createTextNode('\n'));
    source = new EventSource('/api/console/run?cmd=' + encodeURIComponent(cmdId));
    source.onmessage = function (event) {
      var line = String(event.data);
      if (line.indexOf('[PROCESS_COMPLETED_WITH_EXIT_CODE:') === 0) {
        var code = String(line.split(':')[1] || '').replace(/[^0-9-]/g, '');
        term.appendChild(document.createTextNode('\n'));
        term.appendChild(
          span('> Process completed with exit code: ' + code, code === '0' ? 'console-ok' : 'console-err'),
        );
        term.appendChild(document.createTextNode('\n'));
        stop();
      } else {
        appendLine(term, line);
      }
      term.scrollTop = term.scrollHeight;
    };
    source.onerror = function () {
      term.appendChild(span('\n> Connection error or process interrupted.', 'console-err'));
      term.appendChild(document.createTextNode('\n'));
      stop();
      term.scrollTop = term.scrollHeight;
    };
  }

  Portal.actions.register('runConsoleCommand', function (arg) {
    runConsoleCommand(arg);
  });
  Portal.actions.register('clearConsole', function () {
    var term = KP.$('console-terminal');
    term.textContent = '';
    term.appendChild(span('Console cleared.', 'console-muted'));
    term.appendChild(document.createTextNode('\n'));
  });
  Portal.actions.register('openConsoleSource', function (arg) {
    var i = String(arg).lastIndexOf(':');
    KP.openInEditorFromConsole(String(arg).slice(0, i), String(arg).slice(i + 1));
  });
})();
