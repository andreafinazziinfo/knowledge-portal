"""Tests for the scan-scoped AST cache."""

from __future__ import annotations

import ast

import pytest

from knowledge_portal.core import astcache

SRC = "def f(a, b=[1, 2]):\n    return {k: v for k, v in zip(a, b)}\n\nclass C:\n    x = lambda: 1\n"


@pytest.fixture(autouse=True)
def _clean() -> None:
    astcache.clear()


def test_parse_is_shared_and_filename_agnostic() -> None:
    assert astcache.parse(SRC) is astcache.parse(SRC, filename="x.py")
    assert astcache.stats()["trees"] == 1


def test_syntax_error_propagates_and_is_not_cached() -> None:
    with pytest.raises(SyntaxError):
        astcache.parse("def (:\n")
    assert astcache.stats()["trees"] == 0


def test_walk_matches_ast_walk_order() -> None:
    tree = astcache.parse(SRC)
    assert astcache.walk(tree) == list(ast.walk(tree))
    assert astcache.walk(tree) is astcache.walk(tree)
    fn = tree.body[0]
    assert astcache.walk(fn) == list(ast.walk(fn))
    assert astcache.fast_walk(tree) == list(ast.walk(tree))


def test_clear_drops_everything() -> None:
    astcache.walk(astcache.parse(SRC))
    astcache.clear()
    assert astcache.stats() == {"trees": 0, "walks": 0}


def test_eviction_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(astcache, "_MAX_TREES", 2)
    for i in range(5):
        astcache.walk(astcache.parse(f"x = {i}\n"))
    assert astcache.stats() == {"trees": 2, "walks": 2}
