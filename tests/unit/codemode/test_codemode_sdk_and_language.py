"""Code Mode: every SDK method against a real engine, plus the supported language surface."""

from __future__ import annotations

import os
import shutil

import pytest

from knowledge_portal.codemode_sandbox import (
    PortalReadOnlySDK,
    CodeModeLimitError,
    CodeModeSecurityError,
    execute_codemode,
    get_codemode_sdk_reference,
)
from knowledge_portal.mcp_server import PortalMcpEngine


@pytest.fixture(scope="module")
def engine(scan_env, tmp_path_factory):
    data = tmp_path_factory.mktemp("cm_sdk") / "data"
    shutil.copytree(scan_env["data"], data)
    return PortalMcpEngine(project_dir=scan_env["project"], data_dir=data, portal_url="http://127.0.0.1:18549")


@pytest.fixture(params=["inline", "process"])
def iso(request, monkeypatch):
    if request.param == "inline":
        monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    else:
        if os.name == "nt":
            pytest.skip("fork-based process isolation is POSIX-only; the inline fallback is covered on Windows")
        monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    return request.param


SDK_CALLS = [
    "portal.search('user', 3)", "portal.neighbors('app/models/user.py', 2)", "portal.impact('app/models/user.py', 2)",
    "portal.flows('', 2)", "portal.schema('')", "portal.stack()", "portal.health()", "portal.api_catalog('')",
    "portal.arch_diff()", "portal.call_graph('', 2)", "portal.ownership()", "portal.invariants()",
    "portal.validate_change(['app/models/user.py'])", "portal.mission_pack('user', 500)", "portal.pr_context('main')",
    "portal.config_matrix(False)", "portal.iac_topology()", "portal.ai_registry()", "portal.compliance('all')",
    "portal.telemetry()", "portal.context_pack('user', 300)", "portal.read_doc('docs/architecture.md', 100)",
    "portal.git_dag(False)", "portal.adr_graph('', '')", "portal.mission_control(False)",
]


def test_sdk_method_list_matches_calls():
    assert {c.split("(")[0].split(".")[1] for c in SDK_CALLS} == set(PortalReadOnlySDK.ALLOWED_METHODS)


READ_DOC_BUG = pytest.mark.xfail(
    strict=True,
    reason="BUG: PortalReadOnlySDK.read_doc passes max_chars= to PortalMcpEngine.read_doc, which does not accept it, "
    "so portal.read_doc() always fails in Code Mode (fix: accept max_chars in the engine or drop it in the SDK).",
)
_PARAMS = [pytest.param(c, marks=READ_DOC_BUG) if c.startswith("portal.read_doc") else c for c in SDK_CALLS]


@pytest.mark.parametrize("call", _PARAMS)
def test_each_sdk_method_returns_json(engine, iso, call):
    out = execute_codemode(engine, f"result = {call}")
    # A real PortalMcpEngine runs on the worker pool when process isolation is available.
    expected = {"pool", "process"} if iso == "process" else {iso}
    assert out["ok"] is True and out["isolation"] in expected and out["steps"] >= 1
    assert "result" in out or out["truncated"] is True


def test_sdk_reference_topic_filter():
    full = get_codemode_sdk_reference()
    assert len(full["methods"]) >= 20 and full["mode"].startswith("cloudflare")
    filtered = get_codemode_sdk_reference("impact")
    assert 0 < len(filtered["methods"]) < len(full["methods"])
    assert get_codemode_sdk_reference("zzzznomatch")["methods"] == full["methods"]


LANGUAGE_OK = [
    ("result = [x * 2 for x in range(5) if x % 2 == 0]", [0, 4, 8]),
    ("result = {k: v for k, v in zip(['a', 'b'], [1, 2])}", {"a": 1, "b": 2}),
    ("result = sorted([3, 1, 2], key=lambda x: -x, reverse=True)", [1, 2, 3]),
    ("result = sorted({'b': 1, 'a': 2}.items())", [["a", 2], ["b", 1]]),
    ("a, b = [1, 2]\nresult = a + b", 3),
    ("x = 5\nx += 2\nx -= 1\nx *= 3\nresult = x", 18),
    ("result = 7 // 2 + 7 % 4 + (7 / 2 > 3)", 7),
    ("result = 'a-b'.split('-') + ['c']", ["a", "b", "c"]),
    ("result = ','.join(['x', 'y'])", "x,y"),
    ("result = 'aXb'.replace('X', '-').upper().lower().strip()", "a-b"),
    ("result = f'{1 + 1}:{\"s\"}'", "2:s"),
    ("result = 1 if [] else 2", 2),
    ("result = (1, 2) + (3,)", [1, 2, 3]),
    ("result = sorted(list({1, 2, 2}))", [1, 2]),
    ("result = [1, 2, 3][1:]", [2, 3]),
    ("result = [1, 2, 3][::2]", [1, 3]),
    ("result = 'abc'[0]", "a"),
    ("result = not 0", True),
    ("result = -(-3) + +2", 5),
    ("result = 1 < 2 < 3 and 'a' in 'abc' and 'z' not in 'abc' and None is None and 1 is not None", True),
    ("result = (0 or 'x', 1 and 'y')", ["x", "y"]),
    ("result = min([3, 1]) + max(2, 5) + sum([1, 2]) + len('ab') + round(2.6) + int('3') + int(2.2)", 19),
    ("result = [any([0, 1]), all([1, 1]), bool(0), str(5), float('1.5')]", [True, True, False, "5", 1.5]),
    ("result = list(enumerate(['a', 'b'], 1))", [[1, "a"], [2, "b"]]),
    ("result = dict(a=1)", {"a": 1}),
    ("result = tuple([1])", [1]),
    ("result = set([1, 1])", "{1}"),  # sets are not JSON: they are rendered with str()
    ("d = {}\nd['k'] = 1\nl = [0]\nl[0] = 5\nl.append(6)\nresult = [d, l, l.count(5), l.index(6)]", [{"k": 1}, [5, 6], 1, 1]),
    ("result = {'a': 1}.get('a') + len({'a': 1}.keys()) + len({'a': 1}.values()) + len({'a': 1}.items())", 4),
    ("for i in range(3):\n    pass\nif i == 2:\n    result = 'done'\nelse:\n    result = 'no'", "done"),
    ("result = [[i, j] for i in range(2) for j in range(2) if i != j]", [[0, 1], [1, 0]]),
    ("result = {x for x in [1, 1, 2]}", "{1, 2}"),
    ("1 + 1", 2),
    ("result = 2\nignored = 3", 2),
]


@pytest.mark.parametrize("code,expected", LANGUAGE_OK)
def test_language_surface(engine, monkeypatch, code, expected):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    out = execute_codemode(engine, code)
    got = out["result"]
    assert got == expected


LANGUAGE_BLOCKED = [
    "import os", "from os import path", "def f():\n    pass", "class A:\n    pass", "while True:\n    pass", "with x:\n    pass",
    "try:\n    pass\nexcept Exception:\n    pass", "raise ValueError()", "assert 1", "del x", "global x",
    "result = [i async for i in x]", "result = (x := 1)", "result = 2 ** 2", "result = 1 << 3", "result = 1 & 2", "result = ~1",
    "result = 'a' % 1", "result = open('x')", "result = eval('1')", "result = exec('1')", "result = print(1)",
    "result = getattr(portal, 'x')", "result = type(1)", "result = portal.nope()", "result = portal._engine",
    "result = (1).real", "result = [].sort()", "result = 'x'.format()", "result = unknown", "x.y = 1", "portal = 1", "_a = 1",
    "result = lambda _a: 1", "result = f(**{'a': 1})", "result = len(*[[1]])", "result = [*[1]]",
    "result = 1 +", "\n\n", "   ", "result = b'x' @ 1", "result = {1: 2}[1](3)", "for x in range(2):\n    break",
    "for x in range(2):\n    continue", "if 1:\n    return 1", "x: int = 1", "result = sorted([1], key=5)",
    "result = len(x for x in [1])", "a, b = [1]", "x[0] = 1", "(a, b) += 1",
]


@pytest.mark.parametrize("code", LANGUAGE_BLOCKED)
def test_language_blocked_or_error(engine, monkeypatch, code):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    with pytest.raises((CodeModeSecurityError, CodeModeLimitError, TypeError, ValueError, LookupError, ArithmeticError)):
        execute_codemode(engine, code)


def test_limits_and_truncation(engine, monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    big = execute_codemode(engine, "result = ['x' * 1000 for i in range(100)]")
    assert big["truncated"] is True and big["result_preview"].endswith("[TRUNCATED]")
    with pytest.raises(CodeModeLimitError):
        execute_codemode(engine, "x = 0\nfor i in range(100):\n    x += 1", max_steps=20)
    with pytest.raises(CodeModeLimitError):
        execute_codemode(engine, "# " + "a" * 9000 + "\nresult = 1")
    with pytest.raises(CodeModeSecurityError):
        execute_codemode(engine, 123)  # type: ignore[arg-type]
    with pytest.raises(CodeModeSecurityError):  # the parser's own nesting limit surfaces as a sandbox error
        execute_codemode(engine, "result = (" + "[" * 200 + "1" + "]" * 200 + ")")
    with pytest.raises(CodeModeLimitError):  # integers beyond MAX_INT_BITS
        execute_codemode(engine, "result = " + " * ".join(["99999999999"] * 40))


def test_process_isolation_timeout_and_inline_fallback(engine, monkeypatch):
    if os.name == "nt":
        pytest.skip("fork-based process isolation is POSIX-only")
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    monkeypatch.setenv("PORTAL_CODEMODE_TIMEOUT_S", "1")
    with pytest.raises(CodeModeLimitError):
        execute_codemode(engine, "x = [i for i in range(10000) for j in range(10000)]")
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    assert execute_codemode(engine, "result = 1")["isolation"] == "inline"
