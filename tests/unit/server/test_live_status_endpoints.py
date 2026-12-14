from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from knowledge_portal.core.freshness import (
    get_git_head_sha,
)
from knowledge_portal.http.handler import PortalRequestHandler
from unit._helpers import REPO_ROOT


def test_live_status_and_meta_head_endpoints(tmp_path: Path) -> None:
    tpl = tmp_path / "tpl"
    (tpl / "data").mkdir(parents=True)
    (tpl / "data" / "graph.json").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")

    class _Handler(PortalRequestHandler):
        template_dir = tpl
        project_dir = REPO_ROOT

        def log_message(self, format: str, *args: object) -> None:
            return None

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        expected_sha = get_git_head_sha(REPO_ROOT)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/live-status", timeout=5) as resp:
            assert resp.status == 200
            ls = json.loads(resp.read().decode("utf-8"))
            assert ls["git_head_sha"] == expected_sha
            assert "server_time" in ls
            assert "graph" in ls["domains"]

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta/head", timeout=5) as resp:
            assert resp.status == 200
            mh = json.loads(resp.read().decode("utf-8"))
            assert mh["git_head_sha"] == expected_sha
            assert "git_branch" in mh

        # Missing optional offline data/*.js wrapper returns 200 JS stub in HTTP mode (no 404 noise)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/data/mission_control.js", timeout=5) as resp:
            assert resp.status == 200
            assert "javascript" in (resp.headers.get("Content-Type") or "")
            assert b"optional offline wrapper" in resp.read()
    finally:
        srv.shutdown()
        srv.server_close()
