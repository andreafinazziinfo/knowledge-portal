"""Property-based tests for git argument validation (knowledge_portal.core.gitsafe)."""

from __future__ import annotations

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from knowledge_portal.core.gitsafe import MAX_PATHSPECS, safe_git_paths, safe_git_ref

_VALID_REFS = [
    "main", "HEAD", "HEAD~1", "HEAD^", "HEAD~3", "v1.2.3", "release/2024.1", "feature/foo-bar_baz",
    "origin/main", "a1b2c3d", "refs/heads/main", "HEAD@{1}", "stash@{0}", "0" * 40, "x",
]


@pytest.mark.parametrize("ref", _VALID_REFS)
def test_common_valid_refs_are_accepted(ref):
    assert safe_git_ref(ref) == ref


@pytest.mark.parametrize("ref", [None, "", "   ", "\t"])
def test_empty_falls_back_to_default(ref):
    assert safe_git_ref(ref) == "HEAD"
    assert safe_git_ref(ref, default="main") == "main"


@pytest.mark.parametrize("ref", [
    "-x", "--output=/tmp/x", "--upload-pack=sh", "a b", "a\tb", "a\nb", "a\x00b", "a..b", "..", "a:b", "a\\b",
    "main/", "x.lock", "refs/x.lock", " lead", "a" * 202, "é", "a;rm", "a$(x)", "a`x`", "a|b", "a&b", "a*b", "a?b",
    "a[b", "a'b", 'a"b',
])
def test_known_bad_refs_rejected(ref):
    with pytest.raises(ValueError):
        safe_git_ref(ref)


@pytest.mark.parametrize("ref", [1, 1.5, b"main", ["main"], {"a": 1}, object()])
def test_non_string_refs_rejected(ref):
    with pytest.raises(ValueError):
        safe_git_ref(ref)


@settings(max_examples=400, deadline=None)
@given(st.text(max_size=300))
def test_accepted_ref_invariants(ref):
    assume(not ref.endswith("\n"))  # known bug, see test_trailing_newline_rejected
    try:
        out = safe_git_ref(ref)
    except ValueError:
        return
    if ref.strip():
        assert out == ref
    assert out
    assert not out.startswith("-")
    assert ".." not in out
    assert not any(c.isspace() for c in out)
    assert "\x00" not in out and ":" not in out and "\\" not in out
    assert not out.endswith("/") and not out.endswith(".lock")
    assert len(out) <= 201


@settings(max_examples=200, deadline=None)
@given(st.text(alphabet=st.characters(min_codepoint=0, max_codepoint=0x2FF), max_size=60), st.sampled_from(["-", "--"]))
def test_option_prefix_always_rejected(tail, prefix):
    with pytest.raises(ValueError):
        safe_git_ref(prefix + tail)


@settings(max_examples=300, deadline=None)
@given(st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._/~^@{}-]{0,60}", fullmatch=True))
def test_conservative_alphabet_accepted_unless_traversal(ref):
    if ".." in ref or ref.endswith("/") or ref.endswith(".lock"):
        with pytest.raises(ValueError):
            safe_git_ref(ref)
    else:
        assert safe_git_ref(ref) == ref


def test_paths_basic_and_defaults():
    assert safe_git_paths(None) == []
    assert safe_git_paths([]) == []
    assert safe_git_paths(["src/a.py", "  docs/x.md  ", "", "   "]) == ["src/a.py", "docs/x.md"]
    assert safe_git_paths(iter(["a"])) == ["a"]


@pytest.mark.parametrize("p", ["-x", "--output=x", "a\x00b", "a\nb", "a\rb", "x" * 1025, " -lead"])
def test_paths_bad_rejected(p):
    with pytest.raises(ValueError):
        safe_git_paths([p])


def test_paths_non_string_and_count_limits():
    with pytest.raises(ValueError):
        safe_git_paths([1])
    assert len(safe_git_paths([f"f{i}" for i in range(MAX_PATHSPECS)])) == MAX_PATHSPECS
    with pytest.raises(ValueError):
        safe_git_paths([f"f{i}" for i in range(MAX_PATHSPECS + 1)])
    assert safe_git_paths(["x" * 1024]) == ["x" * 1024]


@settings(max_examples=300, deadline=None)
@given(st.lists(st.text(max_size=80), max_size=20))
def test_accepted_paths_invariants(paths):
    try:
        out = safe_git_paths(paths)
    except ValueError:
        return
    for s in out:
        assert s and not s.startswith("-")
        assert "\x00" not in s and "\n" not in s and "\r" not in s
        assert s == s.strip()
    assert len(out) <= len(paths)


@pytest.mark.xfail(
    strict=True,
    reason="BUG: _REF_RE uses '$' which also matches before a trailing newline, so 'main\\n' is accepted. "
    "Fix: use re.fullmatch / '\\Z' in knowledge_portal/core/gitsafe.py.",
)
@pytest.mark.parametrize("ref", ["main\n", "HEAD~1\n", "a\n"])
def test_trailing_newline_rejected(ref):
    with pytest.raises(ValueError):
        safe_git_ref(ref)
