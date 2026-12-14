"""AST semantic clone detection (ADR-080 P2.2)."""

from __future__ import annotations

import ast
import hashlib
import os
import warnings
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import _IGNORE_DIRS, _is_ignored_path

logger = get_logger(__name__)


class _AstNormalizer(ast.NodeTransformer):
    """Normalize variable names and literals in a Python function AST for semantic clone detection (ADR-080 P2.2)."""

    def __init__(self) -> None:
        self._var_map: dict[str, str] = {}
        self._counter = 0

    def _norm_var(self, name: str) -> str:
        """Return the canonical placeholder for a variable name (stable per function)."""
        if name in ("self", "cls", "True", "False", "None"):
            return name
        if name not in self._var_map:
            self._var_map[name] = f"$V{self._counter}"
            self._counter += 1
        return self._var_map[name]

    def visit_Name(self, node: ast.Name) -> ast.AST:
        """Replace variable names by positional placeholders."""
        return ast.copy_location(ast.Name(id=self._norm_var(node.id), ctx=type(node.ctx)()), node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        """Replace argument names by positional placeholders and drop annotations."""
        return ast.copy_location(ast.arg(arg=self._norm_var(node.arg), annotation=None), node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        """Replace constants by type tokens so clones differing only in literals match."""
        val = node.value
        if isinstance(val, bool):
            tok = "$BOOL"
        elif isinstance(val, (int, float, complex)):
            tok = "$NUM"
        elif isinstance(val, str):
            tok = "$STR"
        elif val is None:
            tok = "$NONE"
        else:
            tok = "$CONST"
        return ast.copy_location(ast.Constant(value=tok), node)


def _strip_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    """Drop a leading docstring expression from a statement list."""
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _count_statements(stmts: list[ast.stmt]) -> int:
    """Count statements recursively (nested bodies included)."""
    total = 0
    for s in stmts:
        total += 1
        for child_list_name in ("body", "orelse", "finalbody"):
            sub = getattr(s, child_list_name, None)
            if isinstance(sub, list):
                total += _count_statements(sub)
        handlers = getattr(s, "handlers", None)
        if isinstance(handlers, list):
            for h in handlers:
                if hasattr(h, "body"):
                    total += _count_statements(h.body)
    return total


def _iter_clone_candidate_files(project_dir: Path, max_files: int) -> Iterator[tuple[str, Path, ast.Module]]:
    """Yield ``(rel, path, tree)`` for every parsable non-test Python file (stops after ``max_files`` per directory)."""
    scanned = 0
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if scanned >= max_files:
                break
            if not fname.endswith(".py"):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_path(rel):
                continue
            if any(h in f"/{rel.lower()}" for h in ("/tests/", "/test/", "/test_", "_test.py", "conftest.py")):
                continue
            try:
                if fpath.stat().st_size > 400_000:
                    continue
                src = fpath.read_text(encoding="utf-8", errors="replace")
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    tree = ast.parse(src)
            except (OSError, SyntaxError, ValueError, RecursionError) as exc:
                logger.debug("skip unparsable %s: %s", fpath, exc)
                continue
            scanned += 1
            yield rel, fpath, tree


def _fingerprint_body(body: list[ast.stmt]) -> str:
    """Short SHA-256 fingerprint of the identifier-normalised function body."""
    cloned = ast.Module(body=body, type_ignores=[])
    norm = _AstNormalizer().visit(cloned)
    dumped = ast.dump(norm, annotate_fields=False, include_attributes=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()[:16]


def _group_clones(buckets: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Clone groups (>= 2 distinct locations sharing a fingerprint), most duplicated first."""
    clone_groups: list[dict[str, Any]] = []
    for fp, items in buckets.items():
        if len(items) < 2:
            continue
        unique_locs = {(i["file"], i["line"]) for i in items}
        if len(unique_locs) < 2:
            continue
        clone_groups.append(
            {
                "fingerprint": fp,
                "statements": items[0]["statements"],
                "occurrences": len(items),
                "files_involved": len({i["file"] for i in items}),
                "functions": items[:8],
            }
        )

    clone_groups.sort(key=lambda g: (-int(g["occurrences"]), -int(g["statements"]), g["fingerprint"]))
    return clone_groups


def analyze_semantic_clones(
    project_dir: Path,
    max_files: int = 2000,
    min_statements: int = 8,
) -> dict[str, Any]:
    """Detect AST-normalized semantic code clones across Python functions >= min_statements (ADR-080 P2.2)."""
    project_dir = Path(project_dir).resolve()
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    funcs_analyzed = 0

    for rel, fpath, tree in _iter_clone_candidate_files(project_dir, max_files):
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith("__") and node.name.endswith("__"):
                continue
            body = _strip_docstring(list(node.body))
            stmt_cnt = _count_statements(body)
            if stmt_cnt < min_statements:
                continue
            funcs_analyzed += 1
            try:
                fp = _fingerprint_body(body)
            except (ValueError, RecursionError, TypeError) as exc:
                logger.debug("skip clone fingerprint in %s: %s", fpath, exc)
                continue
            buckets[fp].append(
                {
                    "file": rel,
                    "line": getattr(node, "lineno", 1),
                    "name": node.name,
                    "statements": stmt_cnt,
                }
            )

    clone_groups = _group_clones(buckets)
    dup_funcs = sum(int(g["occurrences"]) for g in clone_groups)
    return {
        "method": "python_ast_normalized_v1",
        "min_statements": min_statements,
        "functions_analyzed": funcs_analyzed,
        "clone_groups_count": len(clone_groups),
        "duplicated_functions_count": dup_funcs,
        "top_clones": clone_groups[:30],
    }
