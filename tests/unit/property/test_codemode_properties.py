"""Property tests for the Code Mode sandbox: random programs built from allowed AST shapes."""

from __future__ import annotations

import json
import time

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.codemode.limits import MAX_OUTPUT_BYTES

pytestmark = pytest.mark.filterwarnings("ignore::hypothesis.errors.HypothesisWarning")

# Ordinary Python runtime errors raised by a *program's own* bad arithmetic/typing are propagated by design
# (the MCP layer converts them; process isolation re-raises them as RuntimeError); anything outside this set would be an escape or an interpreter bug.
ALLOWED_ERRORS = (
    CodeModeSecurityError, CodeModeLimitError, ArithmeticError, TypeError, ValueError, LookupError,
    RuntimeError,  # process isolation reports a program's own runtime error as RuntimeError('<Type>: msg')
)


class FakeEngine:
    def search(self, query: str, limit: int = 15) -> dict:
        return {"query": query, "count": 1, "results": [{"name": query, "score": 1}][:limit]}

    def __getattr__(self, name):  # any other SDK-backed engine method returns a small JSON-safe payload
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: {"tool": name, "n": len(a)}


_NAMES = st.sampled_from(["a", "b", "c", "xs", "result"])
_INT = st.integers(-50, 5000).map(str)
_STR = st.text(alphabet="abcxyz _-", max_size=8).map(repr)
_LEAF = st.one_of(_INT, _STR, _NAMES, st.sampled_from(["True", "False", "None", "[]", "{}", "()"]))


def _expr(children):
    binop = st.tuples(children, st.sampled_from(["+", "-", "*", "/", "//", "%"]), children).map(lambda t: f"({t[0]} {t[1]} {t[2]})")
    cmpop = st.tuples(children, st.sampled_from(["<", "<=", "==", "!=", ">", ">=", "in", "not in", "is", "is not"]), children).map(
        lambda t: f"({t[0]} {t[1]} {t[2]})"
    )
    unary = st.tuples(st.sampled_from(["-", "+", "not "]), children).map(lambda t: f"({t[0]}{t[1]})")
    boolop = st.tuples(children, st.sampled_from(["and", "or"]), children).map(lambda t: f"({t[0]} {t[1]} {t[2]})")
    ifexp = st.tuples(children, children, children).map(lambda t: f"({t[0]} if {t[1]} else {t[2]})")
    listy = st.lists(children, max_size=4).map(lambda xs: "[" + ", ".join(xs) + "]")
    dicty = st.lists(st.tuples(_STR, children), max_size=3).map(lambda xs: "{" + ", ".join(f"{k}: {v}" for k, v in xs) + "}")
    call = st.tuples(
        st.sampled_from(["len", "min", "max", "sum", "any", "all", "list", "set", "tuple", "sorted", "str", "int", "float",
                         "bool", "round", "range", "enumerate", "zip", "dict"]),
        st.lists(children, max_size=2),
    ).map(lambda t: f"{t[0]}({', '.join(t[1])})")
    sub = st.tuples(children, children).map(lambda t: f"{t[0]}[{t[1]}]")
    comp = st.tuples(children, children).map(lambda t: f"[i for i in {t[0]} if {t[1]}]")
    meth = st.tuples(children, st.sampled_from(["append", "get", "keys", "values", "items", "upper", "lower", "split", "join",
                                                 "strip", "count", "index", "startswith", "replace", "format"]),
                     st.lists(children, max_size=2)).map(lambda t: f"{t[0]}.{t[1]}({', '.join(t[2])})")
    fstr = children.map(lambda c: "f'v={" + c + "}'")
    portal = _STR.map(lambda q: f"portal.search({q})")
    lam = children.map(lambda c: f"sorted([3, 1, 2], key=lambda k: {c})")
    return st.one_of(binop, cmpop, unary, boolop, ifexp, listy, dicty, call, sub, comp, meth, fstr, portal, lam)


EXPR = st.recursive(_LEAF, _expr, max_leaves=10)


def _stmt(expr):
    assign = st.tuples(_NAMES, expr).map(lambda t: f"{t[0]} = {t[1]}")
    aug = st.tuples(_NAMES, st.sampled_from(["+=", "-=", "*="]), expr).map(lambda t: f"{t[0]} {t[1]} {t[2]}")
    loop = st.tuples(expr, expr).map(lambda t: f"for a in {t[0]}:\n    b = {t[1]}")
    cond = st.tuples(expr, expr, expr).map(lambda t: f"if {t[0]}:\n    c = {t[1]}\nelse:\n    c = {t[2]}")
    bare = expr
    return st.one_of(assign, aug, loop, cond, bare)


PROGRAM = st.lists(_stmt(EXPR), min_size=1, max_size=4).map("\n".join)


@pytest.fixture(params=["inline", "process"])
def isolation(request, monkeypatch):
    if request.param == "inline":
        monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    else:
        monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
        import os

        if os.name == "nt":
            pytest.skip("fork-based process isolation is POSIX-only; the inline fallback is tested instead")
    return request.param


def _check_run(code: str, max_steps: int | None = None) -> None:
    t0 = time.perf_counter()
    try:
        out = execute_codemode(FakeEngine(), code) if max_steps is None else execute_codemode(FakeEngine(), code, max_steps)
    except ALLOWED_ERRORS:
        out = None
    elapsed = time.perf_counter() - t0
    assert elapsed < 8, f"program exceeded wall-clock budget: {code!r}"
    if out is not None:
        assert out["ok"] is True
        assert out["isolation"] in ("inline", "process")
        assert out["steps"] >= 1
        text = json.dumps(out, default=str)
        assert len(text.encode("utf-8")) < MAX_OUTPUT_BYTES * 8
        if out["truncated"]:
            assert len(out["result_preview"]) <= MAX_OUTPUT_BYTES + 32


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])
@given(PROGRAM)
def test_random_programs_only_raise_sandbox_errors_inline(monkeypatch, program):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    _check_run(program, max_steps=500)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])
@given(PROGRAM)
def test_random_programs_only_raise_sandbox_errors_process(monkeypatch, program):
    import os

    if os.name == "nt":
        pytest.skip("fork-based process isolation is POSIX-only")
    monkeypatch.delenv("PORTAL_CODEMODE_ISOLATION", raising=False)
    _check_run(program)


# ---- dunder / private access is always blocked, wherever it is embedded ---------------------------------------
_DUNDERS = ["__class__", "__bases__", "__subclasses__", "__globals__", "__dict__", "__import__", "__builtins__", "__mro__",
            "__getattribute__", "__code__", "_sdk", "_engine", "_private"]
_HOLDERS = ["(1)", "''", "[]", "{}", "()", "portal", "len", "str", "a", "(lambda: 1)", "range(3)"]
_TEMPLATES = [
    "result = {h}.{d}",
    "result = [{h}.{d} for i in range(2)]",
    "result = (lambda: {h}.{d})()",
    "result = f'{{{h}.{d}}}'",
    "result = {h}.{d}()",
    "result = getattr({h}, '{d}')",
    "result = {d}",
    "{d} = 1",
    "for {d} in [1]:\n    pass",
    "result = sorted([1], key=lambda x: {h}.{d})",
    "result = {h}['{d}']",
    "result = portal.search({h}.{d})",
]


@settings(max_examples=250, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.sampled_from(_HOLDERS), st.sampled_from(_DUNDERS), st.sampled_from(_TEMPLATES))
def test_dunder_and_private_access_never_succeeds(monkeypatch, holder, dunder, template):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    code = template.format(h=holder, d=dunder)
    try:
        out = execute_codemode(FakeEngine(), "a = 1\n" + code)
    except ALLOWED_ERRORS:
        return
    # The only legitimate success is a plain string subscript (dict key / failed lookup), never attribute access.
    assert template == "result = {h}['{d}']", (code, out)


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.text(max_size=200))
def test_arbitrary_text_programs(monkeypatch, text):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    try:
        execute_codemode(FakeEngine(), text)
    except ALLOWED_ERRORS:
        pass
    except SyntaxError:
        pytest.fail("syntax errors must be reported as CodeModeSecurityError")


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(1, 50), st.integers(1, 40))
def test_step_budget_is_enforced(monkeypatch, budget, n):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")
    code = f"x = 0\nfor i in range({n}):\n    x += 1\nresult = x"
    needed = execute_codemode(FakeEngine(), code, 10_000)["steps"]
    try:
        out = execute_codemode(FakeEngine(), code, budget)
    except CodeModeLimitError:
        assert needed > budget
        return
    assert needed <= budget
    assert out["steps"] <= budget
    assert out["result"] == n


@pytest.mark.parametrize("code", [
    "result = " + "[" * 300 + "1" + "]" * 300,
    "result = " + "(1+" * 400 + "1" + ")" * 400,
    "f = lambda n: f(n + 1)\nresult = f(0)",
    "result = 'x' * 10 ** 9",
])
def test_pathological_programs_raise_sandbox_errors(isolation, code):
    t0 = time.perf_counter()
    with pytest.raises(ALLOWED_ERRORS):
        execute_codemode(FakeEngine(), code)
    assert time.perf_counter() - t0 < 10
