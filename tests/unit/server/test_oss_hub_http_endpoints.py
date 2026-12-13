from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from knowledge_portal.http.handler import PortalRequestHandler
from unit._helpers import _init_sample_git_repo


def test_http_endpoints_git_dag_adr_graph_mission_control(tmp_path: Path) -> None:
    repo = _init_sample_git_repo(tmp_path / "repo")
    (repo / "docs" / "adr").mkdir(parents=True)
    (repo / "docs" / "adr" / "ADR-001-test.md").write_text("# ADR-001: Test\n\nStatus: Accepted\n", encoding="utf-8")

    tpl_dir = tmp_path / "tpl"
    (tpl_dir / "data").mkdir(parents=True)
    (tpl_dir / "dashboard.html").write_text("<html><body>ok</body></html>", encoding="utf-8")

    class _TestHandler(PortalRequestHandler):
        template_dir = tpl_dir
        project_dir = repo

    server = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for ep, expected_key in [
            ("/api/git-dag", "worktrees"),
            ("/api/adr-graph", "nodes"),
            ("/api/mission-control", "kpis"),
        ]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", ep)
                resp = conn.getresponse()
                body = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200, f"{ep} returned {resp.status}"
                assert expected_key in body
            finally:
                conn.close()
    finally:
        server.shutdown()
        server.server_close()
