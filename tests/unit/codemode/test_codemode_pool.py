"""Worker-pool tests for Code Mode: recycling, timeout kill + replacement, concurrency."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from knowledge_portal.codemode import pool as cm
from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.mcp_server import PortalMcpEngine

pytestmark = pytest.mark.skipif(os.name == "nt", reason="pool pid/limit assertions are POSIX-oriented")


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    project = tmp_path / "proj"
    data = project / "data"
    data.mkdir(parents=True)
    cm.shutdown_pool()
    yield PortalMcpEngine(project, data)
    cm.shutdown_pool()


def _pids() -> set[int]:
    st = cm.pool_status()
    return {w["pid"] for w in st["workers"]} if st else set()


def test_pool_isolation_and_response_shape(engine):
    out = execute_codemode(engine, "result = {'n': len([1, 2, 3])}")
    assert out["ok"] is True and out["isolation"] == "pool"
    assert out["result"] == {"n": 3} and out["truncated"] is False
    assert cm.pool_status()["method"] in ("forkserver", "spawn")


def test_engine_is_rebuilt_in_worker_from_paths(engine):
    out = execute_codemode(engine, "result = portal.search('')")
    assert out["ok"] is True and out["isolation"] == "pool"
    assert out["result"]["count"] == 0


def test_worker_is_reused_then_recycled_after_n_executions(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "1")
    monkeypatch.setenv("PORTAL_CODEMODE_RECYCLE_AFTER", "3")
    execute_codemode(engine, "result = 1")
    first = _pids()
    assert len(first) == 1
    execute_codemode(engine, "result = 2")
    assert _pids() == first
    assert cm.pool_status()["workers"][0]["uses"] == 2
    execute_codemode(engine, "result = 3")  # third use reaches the limit: worker retired
    assert _pids() == set()
    execute_codemode(engine, "result = 4")
    second = _pids()
    assert len(second) == 1 and second != first
    assert cm.pool_status()["started"] == 2


def test_timeout_kills_worker_and_pool_recovers(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "1")
    monkeypatch.setenv("PORTAL_CODEMODE_TIMEOUT_S", "0.3")
    execute_codemode(engine, "result = 1")
    victim = next(iter(_pids()))
    code = (
        "n = 0\n"
        "for i in range(4000):\n"
        "    n += len(sorted(list(range(10000)), reverse=True))\n"
        "result = n"
    )
    t0 = time.monotonic()
    with pytest.raises(CodeModeLimitError, match="timed out"):
        execute_codemode(engine, code, max_steps=1_000_000)
    assert time.monotonic() - t0 < 10
    with pytest.raises(ProcessLookupError):
        os.kill(victim, 0)  # killed and reaped by the pool
    assert victim not in _pids()
    out = execute_codemode(engine, "result = 'alive'")
    assert out["result"] == "alive"
    assert _pids() and victim not in _pids()


def test_limit_breach_recycles_worker(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "1")
    execute_codemode(engine, "result = 1")
    before = _pids()
    with pytest.raises(CodeModeLimitError):
        execute_codemode(engine, "result = len(list(range(0, 50000000)))")
    assert _pids() == set()
    execute_codemode(engine, "result = 1")
    assert _pids() and _pids() != before


def test_security_error_keeps_worker(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "1")
    execute_codemode(engine, "result = 1")
    before = _pids()
    with pytest.raises(CodeModeSecurityError, match="private"):
        execute_codemode(engine, "result = portal._engine")
    assert _pids() == before


def test_concurrent_executions_from_threads(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "3")
    results: dict[int, object] = {}
    errors: list[BaseException] = []

    def run(i: int) -> None:
        try:
            results[i] = execute_codemode(engine, f"result = sum(range({i + 10}))")["result"]
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    assert results == {i: sum(range(i + 10)) for i in range(12)}
    st = cm.pool_status()
    assert st["started"] <= 3 and st["total"] <= 3


def test_data_change_is_visible_to_cached_worker_engine(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_WORKERS", "1")
    first = execute_codemode(engine, "result = portal.ownership()")
    (engine.data_dir / "ownership.json").write_text('{"codeowners_file": "X", "domains": []}', encoding="utf-8")
    os.utime(engine.data_dir / "ownership.json", ns=(time.time_ns() + 5_000_000_000,) * 2)
    second = execute_codemode(engine, "result = portal.ownership()")
    assert first["result"].get("codeowners_file") != "X"
    assert second["result"].get("codeowners_file") == "X"


def test_non_rebuildable_engine_falls_back_to_forked_process(monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)

    class Custom:
        def search(self, query: str, limit: int = 15) -> dict:
            return {"count": 0}

    assert execute_codemode(Custom(), "result = 1")["isolation"] == "process"


@pytest.mark.parametrize("bad", [5, None, b"result = 1", ["result = 1"], "", "   "])
def test_non_string_or_empty_code_is_rejected_in_every_mode(monkeypatch, bad):
    """Regression: the worker pool used to coerce non-string code instead of rejecting it."""
    from knowledge_portal.codemode.errors import CodeModeSecurityError
    from knowledge_portal.codemode.isolation import execute_codemode

    for mode in ("", "inline"):
        if mode:
            monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", mode)
        else:
            monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
        with pytest.raises(CodeModeSecurityError):
            execute_codemode(object(), bad)
