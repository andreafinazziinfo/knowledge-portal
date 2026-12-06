"""Tests for the forked background pre-computation helper."""

from __future__ import annotations

import sys
import threading

import pytest

from knowledge_portal.core import prefetch

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="fork only")


@pytest.fixture(autouse=True)
def _fork_ok(monkeypatch: pytest.MonkeyPatch) -> object:
    monkeypatch.setattr(threading, "active_count", lambda: 1)
    monkeypatch.delenv("KP_NO_PREFETCH", raising=False)
    yield None
    prefetch.shutdown()


def test_take_returns_child_result_in_any_order() -> None:
    assert prefetch.start({"a": lambda: {"x": (1, 2)}, "b": lambda: [3, {4}]})
    assert prefetch.take("b", lambda: "inline") == [3, {4}]
    assert prefetch.take("a", lambda: "inline") == {"x": (1, 2)}


def test_take_without_prefetch_runs_inline() -> None:
    assert prefetch.take("missing", lambda: 41 + 1) == 42


def test_failed_task_falls_back_inline() -> None:
    def boom() -> int:
        raise RuntimeError("child only")

    calls: list[int] = []
    assert prefetch.start({"bad": boom, "good": lambda: 7})
    assert prefetch.take("bad", lambda: calls.append(1) or 9) == 9
    assert prefetch.take("good", lambda: 0) == 7
    assert calls == [1]


def test_disabled_by_env_and_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KP_NO_PREFETCH", "1")
    assert not prefetch.start({"a": lambda: 1})
    monkeypatch.delenv("KP_NO_PREFETCH")
    monkeypatch.setattr(threading, "active_count", lambda: 2)
    assert not prefetch.start({"a": lambda: 1})
    assert not prefetch.start({})


def test_shutdown_kills_slow_child() -> None:
    import time

    assert prefetch.start({"slow": lambda: time.sleep(60)})
    prefetch.shutdown()
    assert prefetch.take("slow", lambda: "inline") == "inline"


def test_dead_child_means_inline() -> None:
    import os

    assert prefetch.start({"die": lambda: os._exit(3)})
    assert prefetch.take("die", lambda: "inline") == "inline"


def _strip(obj: object) -> object:
    if isinstance(obj, dict):
        return {
            k: _strip(v)
            for k, v in obj.items()
            if not (k.endswith("_at") or k == "timestamp" or "elapsed" in k or "duration" in k)
        }
    if isinstance(obj, list):
        return [_strip(v) for v in obj]
    return obj


def test_rebuild_output_identical_with_and_without_prefetch(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    from pathlib import Path

    from knowledge_portal.orchestrator import run_portal_rebuild

    from unit._helpers import REPO_ROOT

    root = REPO_ROOT / "knowledge_portal" / "core"
    assert root.is_dir()
    out = Path(str(tmp_path))
    run_portal_rebuild(root, out / "a", use_cache=False)
    monkeypatch.setenv("KP_NO_PREFETCH", "1")
    run_portal_rebuild(root, out / "b", use_cache=False)
    for name in ("arch-health.json", "api-catalog.json"):
        a = json.loads((out / "a" / name).read_text())
        b = json.loads((out / "b" / name).read_text())
        assert _strip(a) == _strip(b), name
    assert "semantic_clones" in json.loads((out / "a" / "arch-health.json").read_text())["health_v4"]
