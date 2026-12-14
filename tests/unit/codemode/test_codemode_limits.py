"""Resource-limit and process-isolation tests for the Code Mode sandbox."""

from __future__ import annotations

import sys
import time

import pytest

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.codemode.sdk_reference import get_codemode_sdk_reference


# Per-call process isolation needs fork() and the POSIX `resource` module: it does not exist on Windows,
# where execute_codemode() deliberately falls back to inline execution.
requires_process_isolation = pytest.mark.skipif(
    sys.platform == "win32", reason="process isolation (fork + rlimits) is POSIX-only; Windows runs inline by design"
)
# RLIMIT_AS is only applied where the current VM size is readable (/proc, i.e. Linux); macOS applies the CPU limit only.
requires_address_space_limit = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="RLIMIT_AS memory cap is only applied on Linux (needs /proc/self/statm)",
)


class FakeEngine:
    def search(self, query: str, limit: int = 15) -> dict:
        rows = [{"name": f"{query}-{i}", "category": "c", "score": i} for i in range(limit)]
        return {"query": query, "count": len(rows), "results": rows}


@pytest.fixture(params=["process", "inline"])
def mode(request, monkeypatch):
    if request.param == "process" and sys.platform == "win32":
        pytest.skip("process isolation is POSIX-only; Windows runs inline by design")
    if request.param == "inline":
        monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    else:
        monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    return request.param


LIMIT_POCS = [
    "result = len(list(range(0, 50000000)))",
    "result = len(range(0, 1000000000000))",
    's = "x"\nfor i in range(28):\n    s = s + s\nresult = len(s)',
    'result = len("x" * 1000000000)',
    "result = len([0] * 1000000000)",
    "result = sum(range(0, 1000000000000))",
    "result = sum(range(10000)) * 100000000000000000000000000000000000000000000000000000000000000000000000000000000",
    's = "ab"\nfor i in range(30):\n    s += s',
    'result = ("x" * 900000) + ("y" * 900000)',
    'result = "x".join(["a" * 500000] * 3)',
    'result = ("a" * 400000).replace("a", "bbb")',
    "result = [x for x in range(10000) for y in range(100)]",
    "f = lambda n: f(n + 1)\nresult = f(0)",
]


@pytest.mark.parametrize("code", LIMIT_POCS)
def test_resource_pocs_raise_limit_error_quickly(mode, code):
    t0 = time.monotonic()
    with pytest.raises(CodeModeLimitError):
        execute_codemode(FakeEngine(), code)
    assert time.monotonic() - t0 < 10


def test_str_percent_formatting_is_blocked(mode):
    t0 = time.monotonic()
    with pytest.raises(CodeModeSecurityError):
        execute_codemode(FakeEngine(), 'result = "%0999999999d" % 1')
    assert time.monotonic() - t0 < 10


def test_range_rejects_non_int_args(mode):
    with pytest.raises(CodeModeSecurityError):
        execute_codemode(FakeEngine(), "result = list(range(2.5))")


@requires_process_isolation
def test_process_timeout_kills_runaway(monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    monkeypatch.setenv("PORTAL_CODEMODE_TIMEOUT_S", "0.3")
    code = (
        "n = 0\n"
        "for i in range(4000):\n"
        "    n += len(sorted(list(range(10000)), reverse=True))\n"
        "result = n"
    )
    t0 = time.monotonic()
    with pytest.raises(CodeModeLimitError, match="timed out"):
        execute_codemode(FakeEngine(), code, max_steps=1_000_000)
    assert time.monotonic() - t0 < 10


@requires_process_isolation
@requires_address_space_limit
def test_process_memory_limit_is_enforced(monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    monkeypatch.setenv("PORTAL_CODEMODE_MAX_MEM_MB", "64")

    class Hog(FakeEngine):
        def search(self, query: str, limit: int = 15) -> dict:
            return {"blob": bytearray(400 * 1024 * 1024).hex()[:10]}

    with pytest.raises(CodeModeLimitError):
        execute_codemode(Hog(), "result = portal.search('x')")


@requires_process_isolation
def test_exception_types_preserved_across_process_boundary(monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    with pytest.raises(CodeModeSecurityError, match="private"):
        execute_codemode(FakeEngine(), "result = portal._engine")
    with pytest.raises(CodeModeLimitError, match="step budget"):
        execute_codemode(FakeEngine(), "for i in range(100):\n    pass", max_steps=10)

    class Boom(FakeEngine):
        def search(self, query: str, limit: int = 15) -> dict:
            raise KeyError("boom")

    with pytest.raises(RuntimeError, match="KeyError") as ei:
        execute_codemode(Boom(), "result = portal.search('x')")
    assert not isinstance(ei.value, (CodeModeLimitError, CodeModeSecurityError))


@requires_process_isolation
def test_isolation_flag_reported(monkeypatch):
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    assert execute_codemode(FakeEngine(), "result = 1")["isolation"] == "process"
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    assert execute_codemode(FakeEngine(), "result = 1")["isolation"] == "inline"


def test_normal_pipelines_still_work(mode):
    code = (
        "res = portal.search('abc', limit=5)['results']\n"
        "top = sorted(res, key=lambda r: r['score'], reverse=True)[:3]\n"
        "names = [r['name'].upper() for r in top if r['score'] > 0]\n"
        "d = {r['name']: r['score'] for r in res}\n"
        "total = sum(d.values()) + max(1, 2) + min([4, 5])\n"
        "pairs = list(zip(names, range(10)))\n"
        "result = {'msg': f\"{len(names)} hits, total={total}\", 'names': ', '.join(names),\n"
        "          'keys': list(d.keys())[:2], 'pairs': pairs, 'idx': list(enumerate(names)),\n"
        "          'rep': 'ab' * 3, 'cat': [1] + [2], 'any': any(x > 3 for x in [1, 5]) if False else any([1, 0]),\n"
        "          'rep2': 'a-b'.replace('-', '+'), 'n': 7 % 4}"
    )
    out = execute_codemode(FakeEngine(), code)
    assert out["ok"] is True and out["isolation"] == mode and out["truncated"] is False
    r = out["result"]
    assert r["names"] == "ABC-4, ABC-3, ABC-2"
    assert r["msg"] == "3 hits, total=16"
    assert r["rep"] == "ababab" and r["cat"] == [1, 2] and r["rep2"] == "a+b" and r["n"] == 3
    assert r["pairs"] == [["ABC-4", 0], ["ABC-3", 1], ["ABC-2", 2]]


def test_large_output_truncated_in_both_modes(mode):
    out = execute_codemode(FakeEngine(), "result = ['abcdefgh' * 10] * 2000")
    assert out["truncated"] is True and "result_preview" in out


def test_sdk_reference_still_available():
    ref = get_codemode_sdk_reference("search")
    assert ref["methods"] and "range" in ref["builtins"]
