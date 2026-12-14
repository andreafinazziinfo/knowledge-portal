"""Regression tests: concurrent /api/search + /api/mission-pack never 500; serve_file tolerates client disconnects."""

from __future__ import annotations

import http.client
import logging
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from knowledge_portal.http import static
from knowledge_portal.http.engine_cache import invalidate_engine_cache
from knowledge_portal.http.handler import PortalRequestHandler


@pytest.fixture
def live(scan_env, tmp_path, monkeypatch):
    template = tmp_path / "template"
    shutil.copytree(scan_env["data"], template / "data")
    (template / "dashboard.html").write_text("<html></html>", encoding="utf-8")
    project = tmp_path / "project"
    shutil.copytree(scan_env["project"], project)
    monkeypatch.setattr(PortalRequestHandler, "template_dir", template)
    monkeypatch.setattr(PortalRequestHandler, "project_dir", project, raising=False)
    monkeypatch.setenv("PORTAL_ACCESS_LOG", "0")
    monkeypatch.setenv("PORTAL_RATE_LIMIT", "0")
    invalidate_engine_cache()
    server = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    invalidate_engine_cache()


def _get(port: int, path: str) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        r.read()
        return r.status
    finally:
        conn.close()


def test_concurrent_search_and_mission_pack_all_200(live: int) -> None:
    paths = ["/api/search?q=user", "/api/mission-pack?task=add+user", "/api/search?q=app&limit=5"] * 14
    with ThreadPoolExecutor(12) as pool:
        statuses = list(pool.map(lambda p: _get(live, p), paths))
    assert statuses == [200] * len(paths)


def test_concurrent_requests_after_source_touch_all_200(live: int, scan_env) -> None:
    omni = Path(PortalRequestHandler.template_dir) / "data" / "omni-search-index.json"
    assert omni.is_file()
    st = omni.stat()
    os.utime(omni, (st.st_atime + 7, st.st_mtime + 7))  # forces one shared rebuild under load
    with ThreadPoolExecutor(12) as pool:
        statuses = list(pool.map(lambda p: _get(live, p), ["/api/search?q=user"] * 24))
    assert statuses == [200] * 24



@pytest.mark.parametrize("exc", [BrokenPipeError, ConnectionResetError])
def test_serve_file_client_disconnect_is_silent(tmp_path, caplog, monkeypatch, exc) -> None:
    f = tmp_path / "a.txt"
    f.write_text("hello", encoding="utf-8")
    h = MagicMock()
    h.guess_type.return_value = "text/plain"
    h.wfile.write.side_effect = exc()
    logged = MagicMock()
    monkeypatch.setattr(static, "log_error", logged)
    with caplog.at_level(logging.DEBUG):
        static.serve_file(h, f)  # must not raise
    h.send_error.assert_not_called()
    logged.assert_not_called()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert h.close_connection is True


def test_serve_file_read_error_still_sends_500(tmp_path, monkeypatch) -> None:
    h = MagicMock()
    h.guess_type.return_value = "text/plain"
    monkeypatch.setattr(static, "log_error", MagicMock())
    static.serve_file(h, tmp_path / "missing.txt")
    h.send_error.assert_called_once_with(500, "Error reading file")
