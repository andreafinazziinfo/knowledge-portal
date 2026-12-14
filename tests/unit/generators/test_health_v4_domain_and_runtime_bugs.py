from __future__ import annotations

import textwrap
from pathlib import Path

from knowledge_portal.generators.audit.health_v4 import analyze_health_v4


def test_p01_domain_bucketing_and_router_level_auth(tmp_path: Path) -> None:
    svc = tmp_path / "backend" / "app" / "services"
    api = tmp_path / "backend" / "app" / "api"
    tst = tmp_path / "backend" / "tests"
    svc.mkdir(parents=True)
    api.mkdir(parents=True)
    tst.mkdir(parents=True)

    (svc / "billing.py").write_text("def compute(x: int) -> int:\n    return x * 2\n", encoding="utf-8")
    (api / "routes.py").write_text(
        textwrap.dedent("""\
            from fastapi import APIRouter, Depends

            def require_user():
                return "ok"

            protected_router = APIRouter(dependencies=[Depends(require_user)])
            open_router = APIRouter()

            @protected_router.post("/items")
            async def create_item() -> dict:
                return {"ok": True}

            @open_router.delete("/items/1")
            async def delete_item() -> dict:
                return {"ok": True}
        """),
        encoding="utf-8",
    )
    (tst / "test_billing.py").write_text("def test_ok():\n    assert 1 == 1\n", encoding="utf-8")
    (tst / "test_api_routes.py").write_text("def test_api():\n    assert True\n", encoding="utf-8")

    hv4 = analyze_health_v4(tmp_path)
    api_gov = hv4["api_governance"]
    assert api_gov["mutating_routes_scanned"] == 2
    assert api_gov["router_protected_count"] == 1
    assert api_gov["unprotected_count"] == 1
    assert api_gov["unprotected_mutating_routes"][0]["func"] == "delete_item"

    by_dom = {d["domain"]: d for d in hv4["test_quality"]["by_domain"]}
    assert by_dom["backend/app/api"]["test_files"] >= 1
    assert by_dom["backend/app/services"]["test_files"] >= 1


def test_p02_runtime_bugs_v2_python_and_vue_ts(tmp_path: Path) -> None:
    be = tmp_path / "backend" / "app"
    fe = tmp_path / "frontend" / "src"
    be.mkdir(parents=True)
    fe.mkdir(parents=True)

    (be / "worker.py").write_text(
        textwrap.dedent("""\
            import asyncio
            import sqlite3
            import subprocess
            from pathlib import Path

            def bad_defaults(items=[]):
                return items

            def leak_resource(p):
                conn = sqlite3.connect(p)
                return conn

            def swallow():
                try:
                    return 1 / 0
                except Exception:
                    return None

            def closures():
                fns = []
                for i in range(5):
                    fns.append(lambda: i)
                return fns

            async def async_handler(p: Path):
                subprocess.run(["echo", "hi"], timeout=2)
                _ = p.read_text()
                await asyncio.to_thread(p.read_text)
        """),
        encoding="utf-8",
    )

    (fe / "Widget.vue").write_text(
        textwrap.dedent("""\
            <template>
              <div>
                <span v-for="item in items">{{ item.name }}</span>
              </div>
            </template>
            <script setup lang="ts">
            const props = defineProps<{ items: any[]; count: number }>();
            function bump() {
              props.count = 10;
              fetch('/api/ping');
            }
            setInterval(() => bump(), 1000);
            </script>
        """),
        encoding="utf-8",
    )

    hv4 = analyze_health_v4(tmp_path)
    rt2 = hv4["runtime_bugs_v2"]
    rules = set(rt2["by_rule"].keys())

    # Python rules
    assert "ASYNC_BLOCKING_IO" in rules
    assert "MUTABLE_DEFAULT_ARG" in rules
    assert "UNCLOSED_RESOURCE" in rules
    assert "SWALLOWED_EXCEPTION" in rules
    assert "LATE_BINDING_CLOSURE" in rules
    # asyncio.to_thread(p.read_text) must NOT be flagged (only 2 blocking calls, not 3)
    assert hv4["reliability_ast"]["async_blocking_count"] == 2

    # Vue / TS rules
    assert "VUE_VFOR_NO_KEY" in rules
    assert "VUE_PROP_MUTATION" in rules
    assert "JS_LEAKED_LISTENER_OR_TIMER" in rules
    assert "TS_FLOATING_PROMISE" in rules
    assert rt2["frontend_count"] == 4
