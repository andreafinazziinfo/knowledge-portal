import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from knowledge_portal.http import engine_cache as server
from knowledge_portal.http.engine_cache import get_engine, invalidate_engine_cache
from knowledge_portal.http.handler import PortalRequestHandler


class TestEngineCache(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data = self.root / "template" / "data"
        self.data.mkdir(parents=True)
        (self.data / "graph.json").write_text('{"nodes": [], "edges": []}', encoding="utf-8")
        self.proj = self.root / "proj"
        self.proj.mkdir()
        invalidate_engine_cache()
        self._ttl = server._ENGINE_TTL_SEC

    def tearDown(self):
        server._ENGINE_TTL_SEC = self._ttl
        invalidate_engine_cache()
        self._tmp.cleanup()

    def test_same_instance_reused(self):
        a = get_engine(self.proj, self.data)
        b = get_engine(self.proj, self.data)
        self.assertIs(a, b)

    def test_distinct_dirs_get_distinct_engines(self):
        other = self.root / "other"
        other.mkdir()
        self.assertIsNot(get_engine(self.proj, self.data), get_engine(self.proj, other))

    def test_invalidated_when_data_file_changes(self):
        server._ENGINE_TTL_SEC = 0.0
        a = get_engine(self.proj, self.data)
        self.assertIs(a, get_engine(self.proj, self.data))
        f = self.data / "graph.json"
        f.write_text('{"nodes": [{"id": "x"}], "edges": []}', encoding="utf-8")
        os.utime(f, ns=(time.time_ns() + 5_000_000_000,) * 2)
        self.assertIsNot(a, get_engine(self.proj, self.data))

    def test_invalidated_when_file_added(self):
        server._ENGINE_TTL_SEC = 0.0
        a = get_engine(self.proj, self.data)
        (self.data / "new.json").write_text("{}", encoding="utf-8")
        self.assertIsNot(a, get_engine(self.proj, self.data))

    def test_ttl_limits_stat_calls(self):
        server._ENGINE_TTL_SEC = 60.0
        get_engine(self.proj, self.data)
        with mock.patch.object(server, "_data_fingerprint") as fp:
            for _ in range(20):
                get_engine(self.proj, self.data)
            fp.assert_not_called()

    def test_explicit_invalidation(self):
        a = get_engine(self.proj, self.data)
        invalidate_engine_cache()
        self.assertIsNot(a, get_engine(self.proj, self.data))

    def test_invalidated_after_background_rebuild(self):
        PortalRequestHandler.template_dir = self.root / "template"
        PortalRequestHandler.project_dir = self.proj
        a = get_engine(self.proj, self.data)
        handler = PortalRequestHandler.__new__(PortalRequestHandler)
        with mock.patch("knowledge_portal.orchestrator.run_portal_rebuild", return_value={"elapsed_sec": 0}):
            handler._run_background_rebuild()
        self.assertIsNot(a, get_engine(self.proj, self.data))
        self.assertEqual(PortalRequestHandler._rebuild_state["phase"], "done")

    def test_concurrent_get_engine_returns_single_instance(self):
        with ThreadPoolExecutor(16) as ex:
            engines = list(ex.map(lambda _: get_engine(self.proj, self.data), range(200)))
        self.assertEqual(len({id(e) for e in engines}), 1)

    def test_concurrent_http_requests(self):
        (self.data / "ownership.json").write_text(json.dumps({"owners": []}), encoding="utf-8")
        saved = (PortalRequestHandler.template_dir, PortalRequestHandler.project_dir)
        PortalRequestHandler.template_dir = self.root / "template"
        PortalRequestHandler.project_dir = self.proj
        prev = os.environ.get("PORTAL_ACCESS_LOG")
        os.environ["PORTAL_ACCESS_LOG"] = "0"
        srv = ThreadingHTTPServer(("127.0.0.1", 0), PortalRequestHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]

            def hit(i):
                ep = ("/api/health-audit", "/api/module-cards", "/api/ownership")[i % 3]
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=15) as r:
                    json.loads(r.read())
                    return r.status

            with ThreadPoolExecutor(12) as ex:
                self.assertEqual(set(ex.map(hit, range(90))), {200})
        finally:
            srv.shutdown()
            srv.server_close()
            PortalRequestHandler.template_dir, PortalRequestHandler.project_dir = saved
            if prev is None:
                os.environ.pop("PORTAL_ACCESS_LOG", None)
            else:
                os.environ["PORTAL_ACCESS_LOG"] = prev


if __name__ == "__main__":
    unittest.main()
