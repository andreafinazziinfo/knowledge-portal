import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from knowledge_portal.http import params as server
from knowledge_portal.http.handler import PortalRequestHandler
from knowledge_portal.http.routes_api import _GET_ROUTES
from knowledge_portal.http.routes_post import _POST_ROUTES

# Routes that stream, hold the connection open, or need git/network state; covered elsewhere.
_SKIP_GET = {"/api/live-events"}


class TestDispatchTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        (root / "template" / "data").mkdir(parents=True)
        (root / "template" / "dashboard.html").write_text("<html></html>", encoding="utf-8")
        (root / "proj").mkdir()
        (root / "proj" / "a.md").write_text("# a", encoding="utf-8")
        cls._saved = (PortalRequestHandler.template_dir, PortalRequestHandler.project_dir)
        PortalRequestHandler.template_dir = root / "template"
        PortalRequestHandler.project_dir = root / "proj"
        cls._env = {k: os.environ.get(k) for k in ("PORTAL_ACCESS_LOG", "PORTAL_ENABLE_CODEMODE", "PORTAL_API_TOKEN", "PORTAL_READ_ONLY")}
        os.environ["PORTAL_ACCESS_LOG"] = "0"
        for k in ("PORTAL_ENABLE_CODEMODE", "PORTAL_API_TOKEN", "PORTAL_READ_ONLY"):
            os.environ.pop(k, None)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        PortalRequestHandler.template_dir, PortalRequestHandler.project_dir = cls._saved
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls._tmp.cleanup()

    def _req(self, path, method="GET", body=None, ctype="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_tables_are_populated_and_unique(self):
        self.assertGreaterEqual(len(_GET_ROUTES), 39)
        self.assertTrue(all(p.startswith("/api/") for p in _GET_ROUTES))
        self.assertEqual(set(_POST_ROUTES), {"/api/rebuild", "/api/sync", "/api/codemode", "/api/slice-for-task", "/api/check-diff", "/api/handoff-pack"})

    def test_every_get_route_is_registered_and_not_404(self):
        for path in sorted(_GET_ROUTES):
            if path in _SKIP_GET:
                continue
            with self.subTest(path=path):
                status, body = self._req(path)
                # /api/file with no path is a legitimate 404 ("File not found"), not an unknown route.
                if status == 404:
                    self.assertNotIn(b"API endpoint not found", body)
                self.assertNotEqual(status, 405)
                self.assertLess(status, 500, body[:200])

    def test_unknown_routes_404_json(self):
        status, body = self._req("/api/nope")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "API endpoint not found")
        status, body = self._req("/api/nope", method="POST", body={})
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "POST endpoint not found")

    def test_method_mismatch(self):
        # GET-only route via POST and POST-only route via GET are both "not found" JSON 404s.
        status, _ = self._req("/api/health-audit", method="POST", body={})
        self.assertEqual(status, 404)
        status, body = self._req("/api/slice-for-task")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))
        status, _ = self._req("/api/health-audit", method="PUT", body={})
        self.assertIn(status, (404, 501))

    def test_post_routes_validate(self):
        status, _ = self._req("/api/slice-for-task", method="POST", body={}, ctype="text/plain")
        self.assertEqual(status, 415)
        status, body = self._req("/api/slice-for-task", method="POST", body={"files": "x"})
        self.assertEqual(status, 400)
        status, body = self._req("/api/check-diff", method="POST", body={"base": "--evil"})
        self.assertEqual(status, 400)
        status, _ = self._req("/api/codemode", method="POST", body={"code": "1"})
        self.assertEqual(status, 403)
        status, _ = self._req("/api/slice-for-task", method="POST", body={"task": "x"})
        self.assertEqual(status, 200)

    def test_declarative_params_are_clamped(self):
        status, _ = self._req("/api/impact?target=a&depth=999999")
        self.assertEqual(status, 200)
        status, body = self._req("/api/impact?target=a&depth=abc")
        self.assertEqual(status, 400)
        status, body = self._req("/api/pr-context?base=--upload-pack=x")
        self.assertEqual(status, 400)


class TestEngineParamSpec(unittest.TestCase):
    def test_param_reading(self):
        self.assertEqual(server._s("q", "d").read({}), "d")
        self.assertEqual(server._s("q").read({"q": ["x"]}), "x")
        self.assertEqual(server._i("n", 5, 1, 10).read({"n": ["99"]}), 10)
        self.assertTrue(server._b("f").read({"f": ["yes"]}))
        self.assertFalse(server._b("f", frozenset({"1", "true"})).read({"f": ["yes"]}))
        self.assertFalse(server._b("f").read({}))


if __name__ == "__main__":
    unittest.main()
