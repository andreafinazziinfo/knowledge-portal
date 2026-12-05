"""Per-scan cache of parsed Python ASTs and their ``ast.walk`` node lists.

A cold scan runs a dozen generators that each used to ``ast.parse`` and
``ast.walk`` every Python file on their own.  This module lets them share one
parse per distinct source text and one BFS node list per tree.

Contract: cached trees are **read-only**.  Consumers that mutate nodes (for
example ``ast.NodeTransformer`` subclasses) must keep calling ``ast.parse``.
``walk`` yields nodes in exactly the order of :func:`ast.walk`.
"""

from __future__ import annotations

import ast
import threading
import warnings
from collections import OrderedDict
from typing import Any

_MAX_TREES = 4096
_lock = threading.Lock()
_trees: OrderedDict[str, ast.Module] = OrderedDict()
_ids: set[int] = set()
_walks: dict[int, list[ast.AST]] = {}


def parse(source: str, filename: str = "<unknown>") -> ast.Module:
    """Return a shared ``ast.parse(source, filename=filename)`` tree (read-only; SyntaxError propagates)."""
    key = source  # the filename only labels SyntaxErrors; trees are shared across names
    tree = _trees.get(key)
    if tree is not None:
        return tree
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source, filename=filename)
    with _lock:
        _trees[key] = tree
        _ids.add(id(tree))
        while len(_trees) > _MAX_TREES:
            _, old = _trees.popitem(last=False)
            _ids.discard(id(old))
            _walks.pop(id(old), None)
    return tree


def walk(tree: ast.AST) -> list[ast.AST]:
    """Return ``list(ast.walk(tree))`` for a tree obtained from :func:`parse`, memoised by identity."""
    key = id(tree)
    hit = _walks.get(key)
    if hit is not None:
        return hit
    nodes = fast_walk(tree)
    if key in _ids:  # only memoise trees this cache keeps alive (ids cannot be recycled)
        _walks[key] = nodes
    return nodes


def fast_walk(node: ast.AST) -> list[ast.AST]:
    """Return ``list(ast.walk(node))`` (same breadth-first order) without the generator overhead."""
    out: list[ast.AST] = [node]
    ast_t = ast.AST
    i = 0
    while i < len(out):
        cur = out[i]
        i += 1
        for name in cur._fields:
            try:
                val = getattr(cur, name)
            except AttributeError:
                continue
            if isinstance(val, ast_t):
                out.append(val)
            elif isinstance(val, list):
                out.extend([x for x in val if isinstance(x, ast_t)])
    return out


def clear() -> None:
    """Drop all cached trees and node lists (called at scan boundaries)."""
    with _lock:
        _trees.clear()
        _ids.clear()
        _walks.clear()


def stats() -> dict[str, Any]:
    """Return cache sizes (for tests and diagnostics)."""
    return {"trees": len(_trees), "walks": len(_walks)}
