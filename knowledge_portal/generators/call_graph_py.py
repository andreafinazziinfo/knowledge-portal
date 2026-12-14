"""Python AST extraction for the call graph: signatures, imports, symbol registration and the file scan."""

from __future__ import annotations

import ast
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge_portal.core import astcache
from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.call_graph_consts import (
    _BUILTINS,
    _FRAMEWORK_BASES,
    _FRAMEWORK_DECORATORS,
    _IGNORE_DIRS,
    _SQL_NOISE,
    _SQL_TABLE_RE,
    _is_ignored_dir_only,
    _is_test_or_ignored_py,
)

logger = get_logger(__name__)


def _format_sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """One-line ``def`` signature of a function (at most six arguments, return type truncated)."""
    args = [a.arg for a in node.args.args[:6]]
    if len(node.args.args) > 6:
        args.append("...")
    ret = ""
    if node.returns is not None and hasattr(ast, "unparse"):
        try:
            ret = f" -> {ast.unparse(node.returns)[:40]}"
        except (ValueError, RecursionError) as exc:
            logger.debug("ast.unparse failed for return annotation: %s", exc)
            ret = ""
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    return f"{prefix}{node.name}({', '.join(args)}){ret}"


def _extract_route_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """``"METHOD /path"`` for a route decorator on the function, or None."""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
            attr = dec.func.attr.lower()
            if (
                attr in ("get", "post", "put", "patch", "delete", "websocket", "route")
                and dec.args
                and isinstance(dec.args[0], ast.Constant)
                and isinstance(dec.args[0].value, str)
            ):
                m = "WS" if attr == "websocket" else ("ROUTE" if attr == "route" else attr.upper())
                return f"{m} {dec.args[0].value}"
    return None


def _has_framework_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    """True when a decorator marks the node as framework-registered (routes, tasks, fixtures, ...)."""
    for dec in node.decorator_list:
        name = ""
        if isinstance(dec, ast.Name):
            name = dec.id
        elif isinstance(dec, ast.Attribute):
            name = dec.attr
        elif isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name):
                name = dec.func.id
            elif isinstance(dec.func, ast.Attribute):
                name = dec.func.attr
        if name.lower() in _FRAMEWORK_DECORATORS:
            return True
    return False


def _extract_dunder_all(tree: ast.Module) -> set[str]:
    """Names listed in a module-level ``__all__``."""
    exported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if (
                    isinstance(tgt, ast.Name)
                    and tgt.id == "__all__"
                    and isinstance(node.value, (ast.List, ast.Tuple, ast.Set))
                ):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            exported.add(elt.value)
    return exported


def _module_candidates(rel: str) -> list[str]:
    """Dotted module names a file path can be imported as."""
    no_ext = rel[:-3] if rel.endswith(".py") else rel
    parts = [p for p in no_ext.split("/") if p]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return [".".join(parts[i:]) for i in range(len(parts))]


def _extract_imports(tree: ast.Module, rel: str) -> dict[str, tuple[str, str]]:
    """Return local_alias -> (module_dotted, original_name) for import-aware call resolution."""
    imp_map: dict[str, tuple[str, str]] = {}
    pkg_parts = rel.replace("\\", "/").split("/")[:-1]

    for node in astcache.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                imp_map[local] = (alias.name, "")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level and node.level > 0:
                base = pkg_parts[: max(0, len(pkg_parts) - (node.level - 1))]
                full_mod = ".".join(base + ([mod] if mod else []))
            else:
                full_mod = mod
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                imp_map[local] = (full_mod, alias.name)
    return imp_map


@dataclass
class _CallGraphIndex:
    """Symbol tables and raw call data collected while scanning Python files."""

    symbols: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_name: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    raw_calls: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # sid -> [(obj_or_empty, callee_name)]
    file_imports: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)
    mod_to_rel: dict[str, str] = field(default_factory=dict)
    file_dunder_all: dict[str, set[str]] = field(default_factory=dict)
    external_refs: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # name -> files referencing it
    symbol_meta: dict[str, dict[str, Any]] = field(
        default_factory=dict
    )  # sid -> extra metadata for dead-code filtering
    scanned: int = 0


def _collect_references(idx: _CallGraphIndex, tree: ast.AST, rel: str) -> None:
    """Track all name/attribute references across ALL Python files (including tests & __init__.py)."""
    for node in astcache.walk(tree):
        if isinstance(node, ast.Name):
            idx.external_refs[node.id].add(rel)
        elif isinstance(node, ast.Attribute):
            idx.external_refs[node.attr].add(rel)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                idx.external_refs[alias.name].add(rel)


def _call_target(sub: ast.Call) -> tuple[str, str]:
    """Return (receiver_name, callee_name) of a call (empty strings when not a simple name)."""
    cname = ""
    obj_name = ""
    if isinstance(sub.func, ast.Name):
        cname = sub.func.id
    elif isinstance(sub.func, ast.Attribute):
        cname = sub.func.attr
        if isinstance(sub.func.value, ast.Name):
            obj_name = sub.func.value.id
    return obj_name, cname


def _analyze_function_body(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[list[tuple[str, str]], set[str], set[str]]:
    """Callee names, DB tables and raised exception names found in a function body."""
    callees_raw: list[tuple[str, str]] = []
    tables: set[str] = set()
    raises: set[str] = set()
    for sub in astcache.walk(fn):
        if isinstance(sub, ast.Call):
            obj_name, cname = _call_target(sub)
            if cname and cname not in _BUILTINS and not cname.startswith("__"):
                callees_raw.append((obj_name, cname))
        elif isinstance(sub, ast.Raise) and sub.exc is not None:
            if isinstance(sub.exc, ast.Call) and isinstance(sub.exc.func, ast.Name):
                raises.add(sub.exc.func.id)
            elif isinstance(sub.exc, ast.Name):
                raises.add(sub.exc.id)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str) and len(sub.value) > 10:
            low_s = sub.value.lower()
            if "select " in low_s or "insert " in low_s or "update " in low_s or "delete " in low_s:
                for tm in _SQL_TABLE_RE.findall(sub.value):
                    if tm.lower() not in _SQL_NOISE:
                        tables.add(tm)
    return callees_raw, tables, raises


def _register_fn(
    idx: _CallGraphIndex,
    rel: str,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    cls_name: str | None,
    cls_is_framework: bool,
    max_symbols: int,
) -> None:
    """Register one function or method in the symbol index."""
    if len(idx.symbols) >= max_symbols:
        return
    qname = f"{cls_name}.{fn.name}" if cls_name else fn.name
    sid = f"{rel}::{qname}"
    callees_raw, tables, raises = _analyze_function_body(fn)
    idx.symbols[sid] = {
        "id": sid,
        "name": fn.name,
        "qname": qname,
        "file": rel,
        "line": getattr(fn, "lineno", 1),
        "signature": _format_sig(fn),
        "route": _extract_route_decorator(fn),
        "db_tables": sorted(tables)[:10],
        "raises": sorted(raises)[:8],
        "callees": [],
        "callers": [],
    }
    idx.symbol_meta[sid] = {
        "cls_name": cls_name,
        "cls_is_framework": cls_is_framework,
        "has_framework_dec": _has_framework_decorator(fn),
    }
    idx.by_name[fn.name].append(sid)
    idx.raw_calls[sid] = list(dict.fromkeys(callees_raw))


def _register_file_symbols(idx: _CallGraphIndex, rel: str, tree: ast.Module, max_symbols: int) -> None:
    """Register all top-level functions and class methods of a module."""
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _register_fn(idx, rel, top, None, False, max_symbols)
        elif isinstance(top, ast.ClassDef):
            base_names = set()
            for b in top.bases:
                if isinstance(b, ast.Name):
                    base_names.add(b.id)
                elif isinstance(b, ast.Attribute):
                    base_names.add(b.attr)
            is_fw_cls = bool(base_names & _FRAMEWORK_BASES) or _has_framework_decorator(top)
            for item in top.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("__"):
                    _register_fn(idx, rel, item, top.name, is_fw_cls, max_symbols)


def _parse_python_source(fpath: Path) -> ast.Module | None:
    """Parse a Python file, or None when it is too large."""
    try:
        if fpath.stat().st_size > 400_000:
            return None
        return astcache.parse(fpath.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError, RecursionError) as exc:
        logger.debug("skip unparsable %s: %s", fpath, exc)
        return None


def _scan_python_files(project_dir: Path, idx: _CallGraphIndex, max_files: int, max_symbols: int) -> None:
    """Walk the project and index every Python file."""
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if not fname.endswith(".py"):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_dir_only(rel):
                continue
            tree = _parse_python_source(fpath)
            if tree is None:
                continue
            _collect_references(idx, tree, rel)
            if _is_test_or_ignored_py(rel):
                continue
            if idx.scanned >= max_files or len(idx.symbols) >= max_symbols:
                continue
            idx.scanned += 1

            for mc in _module_candidates(rel):
                idx.mod_to_rel.setdefault(mc, rel)
            idx.file_imports[rel] = _extract_imports(tree, rel)
            idx.file_dunder_all[rel] = _extract_dunder_all(tree)
            _register_file_symbols(idx, rel, tree, max_symbols)
