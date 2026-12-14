"""Fixtures: an in-process portal server on an ephemeral port with a throwaway git project."""

from __future__ import annotations

import http.client
import json
import subprocess
import threading
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from knowledge_portal.http.handler import PortalRequestHandler

_PORTAL_ENV = (
    "PORTAL_READ_ONLY", "PORTAL_API_TOKEN", "PORTAL_CORS_ORIGINS", "PORTAL_ALLOWED_HOSTS",
    "PORTAL_ENABLE_CODEMODE", "PORTAL_CSP",
)


@dataclass
class Portal:
    port: int
    project: Path
    template: Path

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
        finally:
            conn.close()

    def get_json(self, path: str, headers: dict[str, str] | None = None):
        status, hdrs, data = self.request("GET", path, headers=headers)
        return status, json.loads(data.decode("utf-8")) if data else None

    def post_json(self, path: str, payload: object, headers: dict[str, str] | None = None):
        h = {"Content-Type": "application/json", **(headers or {})}
        status, _h, data = self.request("POST", path, json.dumps(payload).encode("utf-8"), h)
        return status, json.loads(data.decode("utf-8")) if data else None


@pytest.fixture()
def portal(tmp_path, monkeypatch):
    for name in _PORTAL_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PORTAL_ACCESS_LOG", "0")
    project = tmp_path / "project"
    template = tmp_path / "template"
    (template / "data").mkdir(parents=True)
    (template / "dashboard.html").write_text("<html>ok</html>", encoding="utf-8")
    (project / "docs").mkdir(parents=True)
    (project / "docs" / "readme.md").write_text("# hello", encoding="utf-8")
    (project / "src.py").write_text("print('x')\n", encoding="utf-8")
    (project / ".npmrc").write_text("//registry/:_authToken=SECRET", encoding="utf-8")
    (project / ".ssh").mkdir()
    (project / ".ssh" / "id_rsa").write_text("PRIVATE", encoding="utf-8")
    (project / ".aws").mkdir()
    (project / ".aws" / "credentials").write_text("aws_secret", encoding="utf-8")
    (project / "blob.bin").write_bytes(b"\x00\x01")
    for cmd in (
        ["git", "init", "-q"],
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A"],
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"],
    ):
        subprocess.run(cmd, cwd=project, check=True, capture_output=True)

    monkeypatch.setattr(PortalRequestHandler, "template_dir", template)
    monkeypatch.setattr(PortalRequestHandler, "project_dir", project)
    server = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Portal(port=server.server_address[1], project=project, template=template)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
