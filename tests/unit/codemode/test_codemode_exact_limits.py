"""Exact boundary and message tests for Code Mode limits (kills off-by-one and message mutants)."""

from __future__ import annotations

import pytest

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.codemode.limits import MAX_COLLECTION_LEN, MAX_INT_BITS, MAX_RANGE, MAX_STR_LEN


class _Eng:
    pass


@pytest.fixture(autouse=True)
def _inline(monkeypatch):
    monkeypatch.setenv("PORTAL_CODEMODE_ISOLATION", "inline")


def run(code, max_steps=5000):
    return execute_codemode(_Eng(), code, max_steps)


def ok(code):
    return run(code)["result"]


def limit(code, match):
    with pytest.raises(CodeModeLimitError, match=match):
        run(code)


def sec(code, match):
    with pytest.raises(CodeModeSecurityError, match=match):
        run(code)


# ---- repetition / concatenation caps ---------------------------------------------------------------------------
def test_string_repeat_boundary():
    assert ok(f"s = 'x' * {MAX_STR_LEN}\nresult = len(s)") == MAX_STR_LEN
    assert ok(f"s = {MAX_STR_LEN} * 'x'\nresult = len(s)") == MAX_STR_LEN
    limit(f"s = 'x' * {MAX_STR_LEN + 1}", "Sequence repetition result too large")
    limit(f"s = {MAX_STR_LEN + 1} * 'x'", "Sequence repetition result too large")


def test_list_repeat_boundary():
    assert ok(f"result = len([0] * {MAX_COLLECTION_LEN})") == MAX_COLLECTION_LEN
    limit(f"x = [0] * {MAX_COLLECTION_LEN + 1}", "Sequence repetition result too large")
    assert ok("result = len([0] * 0) + len([0] * -3)") == 0
    assert ok("result = len([1] * 1)") == 1
    assert ok("result = [2] * 2") == [2, 2]


def test_repeat_ignores_non_sequences():
    assert ok("result = 3 * 4") == 12
    assert ok("result = 2.5 * 2") == 5.0


def test_concat_boundary():
    half = MAX_STR_LEN // 2
    assert ok(f"result = len('a' * {half} + 'b' * {half})") == MAX_STR_LEN
    limit(f"x = 'a' * {half} + 'b' * {half + 1}", "Sequence concatenation result too large")
    c = MAX_COLLECTION_LEN // 2
    assert ok(f"result = len([0] * {c} + [1] * {c})") == MAX_COLLECTION_LEN
    limit(f"x = [0] * {c} + [1] * {c + 1}", "Sequence concatenation result too large")
    assert ok("result = [1] + [2]") == [1, 2]
    assert ok("result = 'a' + 'b'") == "ab"
    assert ok("result = 1 + 2") == 3 and ok("result = 5 - 2") == 3


def test_concat_cap_uses_sequence_kind_of_left_operand():
    # a str on the left allows up to MAX_STR_LEN; a short list is far below its own cap
    assert ok("result = len([1] * 5 + [2] * 5)") == 10
    with pytest.raises((CodeModeLimitError, TypeError)):
        run(f"x = 'a' * {MAX_STR_LEN} + [1]")


# ---- _check_value on call results ------------------------------------------------------------------------------
def test_collection_result_boundary_via_append():
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN - 1}\nx.append(1)\nresult = len(x)") == MAX_COLLECTION_LEN
    limit(f"x = [0] * {MAX_COLLECTION_LEN}\nx.append(1)", f"Collection result exceeds {MAX_COLLECTION_LEN} items")


def test_int_bit_boundary():
    big_ok = (1 << MAX_INT_BITS) - 1
    assert big_ok.bit_length() == MAX_INT_BITS
    assert ok(f"result = str(int('{big_ok}'))") == str(big_ok)
    limit(f"x = int('{1 << MAX_INT_BITS}')", f"Integer result exceeds {MAX_INT_BITS} bits")
    assert ok("result = int('0') + True") == 1


def test_string_result_boundary_via_join_and_replace():
    half = MAX_STR_LEN // 2
    assert ok(f"result = len(','.join(['a' * {half - 1}, 'b' * {half}]))") == MAX_STR_LEN
    limit(f"x = ','.join(['a' * {half}, 'b' * {half}])", f"String result exceeds {MAX_STR_LEN} characters")
    # sep length counted: n items -> (n-1) separators
    assert ok("result = len('--'.join(['a', 'b', 'c']))") == 7
    assert ok("result = ''.join([])") == ""
    assert ok("result = len('xy'.join(['a']))") == 1
    limit(f"x = '{'a' * 3}'.join(['b' * {MAX_STR_LEN // 2}] * 3)", f"String result exceeds {MAX_STR_LEN} characters")
    # separators alone push over the cap (many tiny items)
    limit("x = ('x' * 600000).join(['a', 'b', 'c'])", f"String result exceeds {MAX_STR_LEN} characters")


def test_replace_boundary_and_count():
    n = MAX_STR_LEN // 2
    assert ok(f"result = len(('a' * {n}).replace('a', 'bb'))") == MAX_STR_LEN
    limit(f"x = ('a' * {n + 1}).replace('a', 'bb')", f"String result exceeds {MAX_STR_LEN} characters")
    assert ok(f"result = len(('a' * {n + 1}).replace('a', 'bb', 1))") == n + 2
    assert ok(f"result = len(('a' * {n + 1}).replace('a', 'bb', 0))") == n + 1
    limit(f"x = ('a' * {n + 1}).replace('a', 'bb', -1)", f"String result exceeds {MAX_STR_LEN} characters")
    limit("x = ('a' * 600000).replace('', 'zz')", f"String result exceeds {MAX_STR_LEN} characters")
    assert ok("result = 'abc'.replace('', '-')") == "-a-b-c-"
    assert ok("result = 'abc'.replace('b', 'XYZ', 1)") == "aXYZc"
    assert ok("result = 'aaa'.replace('a', 'b', 2)") == "bba"
    with pytest.raises(TypeError):
        run("result = 'abc'.replace(1, 2)")
    with pytest.raises(TypeError):
        run("result = 'abc'.replace('a', 'b', 'x')")


# ---- helpers: range / dict / sum / min / max / list / enumerate / zip -----------------------------------------------
def test_range_rules():
    assert ok(f"result = len(range({MAX_RANGE}))") == MAX_RANGE
    limit(f"x = range({MAX_RANGE + 1})", "range limit exceeded")
    limit(f"x = range(0, {10 ** 30})", "range limit exceeded")
    assert ok("result = list(range(1, 10, 3))") == [1, 4, 7]
    assert ok("result = list(range(2, 4))") == [2, 3]
    sec("x = range()", r"^range\(\) takes 1 to 3 arguments$")
    sec("x = range(1, 2, 3, 4)", r"^range\(\) takes 1 to 3 arguments$")
    sec("x = range(1.5)", r"^range\(\) arguments must be integers$")
    sec("x = range(True)", r"^range\(\) arguments must be integers$")


def test_dict_rules():
    assert ok("result = dict([['a', 1]])") == {"a": 1}
    assert ok("result = dict({'a': 1}, b=2)") == {"a": 1, "b": 2}
    assert ok("result = dict(a=1)") == {"a": 1}
    assert ok("result = dict()") == {}
    assert ok("result = dict([['a', 1]], b=2)") == {"a": 1, "b": 2}
    with pytest.raises(TypeError, match=r"^dict expected at most 1 argument$"):
        run("x = dict({}, {})")


def test_sum_rules():
    assert ok("result = sum([1, 2], 10)") == 13
    assert ok("result = sum([1.5, 2])") == 3.5
    assert ok("result = sum([])") == 0
    sec("x = sum([1], True)", r"^sum\(\) start must be a number$")
    sec("x = sum([1], 'a')", r"^sum\(\) start must be a number$")
    sec("x = sum([[1]], [])", r"^sum\(\) start must be a number$")


def test_min_max_rules():
    assert ok("result = [min([3, 1, 2]), max([3, 1, 2]), min(5, 2), max(5, 2)]") == [1, 3, 2, 5]
    assert ok("result = min([], default=7)") == 7
    assert ok("result = max([1, -3], key=lambda v: -v)") == -3
    assert ok("result = min([1, -3], key=lambda v: -v)") == 1
    sec("x = min([1], bogus=1)", r"^min\(\) got unsupported keyword arguments$")
    sec("x = max([1], reverse=True)", r"^max\(\) got unsupported keyword arguments$")


def test_collection_builders_and_iteration():
    assert ok("result = list()") == []
    assert ok("result = tuple()") == []
    assert ok("result = len(set())") == 0
    assert ok("result = list(enumerate(['a', 'b'], 5))") == [[5, "a"], [6, "b"]]
    assert ok("result = list(enumerate('ab'))") == [[0, "a"], [1, "b"]]
    assert ok("result = list(zip([1, 2], 'ab', [True, False]))") == [[1, "a", True], [2, "b", False]]
    assert ok("result = list(zip())") == []
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN}\nresult = len(list(x))") == MAX_COLLECTION_LEN
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN}\nresult = len(tuple(x))") == MAX_COLLECTION_LEN
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN}\nresult = len(set(x))") == 1
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN}\nresult = len(sorted(x))") == MAX_COLLECTION_LEN
    assert ok(f"x = [1] * {MAX_COLLECTION_LEN}\nresult = [any(x), all(x), sum(x)]") == [True, True, MAX_COLLECTION_LEN]
    assert ok(f"x = [0] * {MAX_COLLECTION_LEN}\nresult = [min(x), max(x), len(dict(enumerate(x)))]")[:2] == [0, 0]


def test_oversized_inputs_to_builtins_are_rejected():
    big = f"x = [0] * {MAX_COLLECTION_LEN - 1}\nx.append(1)\nx.append(2)\n"
    limit(big, "Collection result exceeds")
    # a collection at the cap passed to helpers never fails; one above the cap cannot even be built
    limit(f"x = [0] * {MAX_COLLECTION_LEN}\nx.extend([1])", "Collection result exceeds")


def test_sorted_key_must_be_callable_and_reverse_works():
    assert ok("result = sorted([2, 1, 3], reverse=True)") == [3, 2, 1]
    assert ok("result = sorted([2, 1, 3], reverse=False)") == [1, 2, 3]
    assert ok("result = sorted(['bb', 'a'], key=len)") == ["a", "bb"]
    sec("x = sorted([1], key=5)", r"^sorted\(\) key must be a safe lambda$")


# ---- step budget ----------------------------------------------------------------------------------------------------
def test_step_accounting_is_exact():
    steps = run("x = 1")["steps"]
    assert steps == 2  # one statement tick + one expression tick
    assert run("x = 1\ny = 2")["steps"] == 4
    exact = run("x = 1\ny = 2", max_steps=4)
    assert exact["steps"] == 4
    with pytest.raises(CodeModeLimitError, match=r"^Execution exceeded max step budget \(3\)$"):
        run("x = 1\ny = 2", max_steps=3)


# ---- names, attributes, comprehensions --------------------------------------------------------------------------------
def test_private_names_and_attributes_blocked():
    sec("result = _x", r"^Access to private identifier '_x' is blocked$")
    sec("_x = 1", r"^Cannot assign to protected identifier '_x'$")
    sec("portal = 1", r"^Cannot assign to protected identifier 'portal'$")
    sec("result = unknown_name", r"^Unknown identifier 'unknown_name'$")
    sec("result = 'a'._x", r"^Access to private/dunder attribute '_x' is blocked$")
    sec("result = [].sort", r"^Disallowed attribute access 'sort' on list$")
    sec("result = portal.not_a_method", r"^Unknown portal method 'not_a_method'$")
    sec("result = (1).real", r"^Disallowed attribute access 'real' on int$")
    # attribute 'join' / 'replace' on non-str receivers are not the guarded ones
    sec("result = [].join", r"Disallowed attribute access 'join' on list")
    sec("result = {}.replace", r"Disallowed attribute access 'replace' on dict")
    assert ok("result = 'a b'.split()") == ["a", "b"]


def test_comprehension_cap():
    code = "result = len([1 for i in range({a}) for j in range({b})])"
    assert run(code.format(a=MAX_RANGE, b=10), max_steps=10**7)["result"] == MAX_COLLECTION_LEN
    with pytest.raises(CodeModeLimitError, match=f"Collection result exceeds {MAX_COLLECTION_LEN} items"):
        run(code.format(a=MAX_RANGE, b=11), max_steps=10**7)
