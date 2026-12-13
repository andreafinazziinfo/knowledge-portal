"""
Knowledge Portal — Symbol-Level Call Graph, Sequence Chains & Dead Code Engine (ADR-077 + ADR-080 P1.1).
100% Python stdlib zero-dependency AST & JS/TS/Vue analyzer extracting:
- Top-level functions and class methods with typed signatures & line numbers
- Import-aware internal caller -> callee edges (excluding Python builtins)
- DB table touches & exceptions raised per symbol
- End-to-end Route -> Handler -> Callees (depth 3) -> DB Table chains
- Symbol-level Dead Code:
  * Unreferenced Python functions/methods/classes (excluding routes, tests, dunders, __all__, CLI main, callbacks)
  * Unused JS/TS named exports
  * Unimported `.vue` components

Outputs `data/call-graph.json`, `data/call_graph.js`, and `data/dead-code.json`.
Strictly enforces P4 Gate (excludes frozen/, .git, node_modules, venv).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.call_graph_consts import (
    _BUILTINS as _BUILTINS,
)
from knowledge_portal.generators.call_graph_consts import (
    _ENTRY_NAMES as _ENTRY_NAMES,
)
from knowledge_portal.generators.call_graph_consts import (
    _FRAMEWORK_BASES as _FRAMEWORK_BASES,
)
from knowledge_portal.generators.call_graph_consts import (
    _FRAMEWORK_DECORATORS as _FRAMEWORK_DECORATORS,
)
from knowledge_portal.generators.call_graph_consts import (
    _IGNORE_DIRS as _IGNORE_DIRS,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_DEFAULT_IMPORT_RE as _JS_DEFAULT_IMPORT_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_DYNAMIC_IMPORT_RE as _JS_DYNAMIC_IMPORT_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_EXPORT_DECL_RE as _JS_EXPORT_DECL_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_NAMED_IMPORT_RE as _JS_NAMED_IMPORT_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_NS_IMPORT_RE as _JS_NS_IMPORT_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_REEXPORT_RE as _JS_REEXPORT_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _JS_VUE_TAG_RE as _JS_VUE_TAG_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _SQL_NOISE as _SQL_NOISE,
)
from knowledge_portal.generators.call_graph_consts import (
    _SQL_TABLE_RE as _SQL_TABLE_RE,
)
from knowledge_portal.generators.call_graph_consts import (
    _is_ignored_dir_only as _is_ignored_dir_only,
)
from knowledge_portal.generators.call_graph_consts import (
    _is_test_or_ignored_py as _is_test_or_ignored_py,
)
from knowledge_portal.generators.call_graph_js import (
    _collect_js_imports as _collect_js_imports,
)
from knowledge_portal.generators.call_graph_js import (
    _is_js_entry_or_test as _is_js_entry_or_test,
)
from knowledge_portal.generators.call_graph_js import (
    _kebab_to_pascal as _kebab_to_pascal,
)
from knowledge_portal.generators.call_graph_js import (
    _named_import_tokens as _named_import_tokens,
)
from knowledge_portal.generators.call_graph_js import (
    _scan_js_ts_vue_dead_code as _scan_js_ts_vue_dead_code,
)
from knowledge_portal.generators.call_graph_py import (
    _analyze_function_body as _analyze_function_body,
)
from knowledge_portal.generators.call_graph_py import (
    _call_target as _call_target,
)
from knowledge_portal.generators.call_graph_py import (
    _CallGraphIndex as _CallGraphIndex,
)
from knowledge_portal.generators.call_graph_py import (
    _collect_references as _collect_references,
)
from knowledge_portal.generators.call_graph_py import (
    _extract_dunder_all as _extract_dunder_all,
)
from knowledge_portal.generators.call_graph_py import (
    _extract_imports as _extract_imports,
)
from knowledge_portal.generators.call_graph_py import (
    _extract_route_decorator as _extract_route_decorator,
)
from knowledge_portal.generators.call_graph_py import (
    _format_sig as _format_sig,
)
from knowledge_portal.generators.call_graph_py import (
    _has_framework_decorator as _has_framework_decorator,
)
from knowledge_portal.generators.call_graph_py import (
    _module_candidates as _module_candidates,
)
from knowledge_portal.generators.call_graph_py import (
    _parse_python_source as _parse_python_source,
)
from knowledge_portal.generators.call_graph_py import (
    _register_file_symbols as _register_file_symbols,
)
from knowledge_portal.generators.call_graph_py import (
    _register_fn as _register_fn,
)
from knowledge_portal.generators.call_graph_py import (
    _scan_python_files as _scan_python_files,
)

logger = get_logger(__name__)


def _first_in_file(idx: _CallGraphIndex, cands: list[str], imp_rel: str | None) -> str | None:
    """First candidate symbol defined in the given file (None without a file)."""
    if not imp_rel:
        return None
    return next((c for c in cands if idx.symbols[c]["file"] == imp_rel), None)


def _resolve_import_target(
    idx: _CallGraphIndex, imports: dict[str, tuple[str, str]], obj_name: str, cname: str
) -> str | None:
    """1. Explicit import resolution (`from mod import fn as alias` or `mod.fn()`)."""
    if not obj_name and cname in imports:
        imp_mod, orig_name = imports[cname]
        cands = idx.by_name.get(orig_name or cname) or []
        return _first_in_file(idx, cands, idx.mod_to_rel.get(imp_mod))
    if obj_name and obj_name in imports:
        imp_mod, _ = imports[obj_name]
        return _first_in_file(idx, idx.by_name.get(cname) or [], idx.mod_to_rel.get(imp_mod))
    return None


def _resolve_local_target(
    idx: _CallGraphIndex, cands: list[str], obj_name: str, src_file: str, src_cls: str | None
) -> str | None:
    """2. Same class (`self.method()` / `cls.method()`) or same file match."""
    target_id: str | None = None
    if obj_name in ("self", "cls") and src_cls:
        target_id = next(
            (
                c
                for c in cands
                if idx.symbols[c]["file"] == src_file and (idx.symbol_meta.get(c) or {}).get("cls_name") == src_cls
            ),
            None,
        )
    if target_id is None:
        target_id = next((c for c in cands if idx.symbols[c]["file"] == src_file), cands[0])
    return target_id


def _build_edges(idx: _CallGraphIndex, max_edges: int) -> list[dict[str, str]]:
    """Import-aware internal symbol -> symbol edge resolution (ADR-080 P1.1)."""
    symbols = idx.symbols
    edges: list[dict[str, str]] = []
    for sid, callee_pairs in idx.raw_calls.items():
        if len(edges) >= max_edges:
            break
        src_file = symbols[sid]["file"]
        src_cls = (idx.symbol_meta.get(sid) or {}).get("cls_name")
        imports = idx.file_imports.get(src_file) or {}

        for obj_name, cname in callee_pairs:
            target_id = _resolve_import_target(idx, imports, obj_name, cname)
            if target_id is None:
                cands = idx.by_name.get(cname) or []
                if not cands:
                    continue
                target_id = _resolve_local_target(idx, cands, obj_name, src_file, src_cls)

            if target_id is None or target_id == sid:
                continue
            if target_id not in symbols[sid]["callees"]:
                symbols[sid]["callees"].append(target_id)
                symbols[target_id]["callers"].append(sid)
                edges.append({"source": sid, "target": target_id})
                if len(edges) >= max_edges:
                    break
    return edges


def _is_exempt_from_dead_code(idx: _CallGraphIndex, name: str, rel: str, meta: dict[str, Any]) -> bool:
    """True when a symbol is exempt from dead-code reporting (entry points, tests, dunders, framework hooks, ``__all__``)."""
    return bool(
        name in _ENTRY_NAMES
        or name.startswith("test_")
        or name.startswith("visit_")
        or (name.startswith("__") and name.endswith("__"))
        or meta.get("has_framework_dec")
        or meta.get("cls_is_framework")
        or name in (idx.file_dunder_all.get(rel) or set())
    )


def _find_dead_python_symbols(idx: _CallGraphIndex) -> list[dict[str, Any]]:
    """Dead Python symbols detection (ADR-080 P1.1)."""
    dead: list[dict[str, Any]] = []
    for sid, sym in idx.symbols.items():
        if sym["callers"] or sym.get("route"):
            continue
        name = sym["name"]
        rel = sym["file"]
        meta = idx.symbol_meta.get(sid) or {}
        if _is_exempt_from_dead_code(idx, name, rel, meta):
            continue
        # If referenced in any OTHER file (e.g. callback, dict registry, __init__.py re-export, test)
        if idx.external_refs.get(name, set()) - {rel}:
            continue
        kind = "method" if meta.get("cls_name") else "function"
        dead.append(
            {
                "rule": "DEAD_PYTHON_SYMBOL",
                "severity": "LOW",
                "symbol": sym["qname"],
                "kind": kind,
                "language": "python",
                "file": rel,
                "line": sym["line"],
                "signature": sym["signature"],
                "detail": f"Python {kind} `{sym['qname']}` has 0 callers and 0 cross-file references",
                "remediation": "Verify if invoked dynamically; otherwise remove dead code to reduce maintenance surface.",
            }
        )
    dead.sort(key=lambda x: (x["file"], x["line"]))
    return dead


def _build_chain(symbols: dict[str, dict[str, Any]], entry: dict[str, Any]) -> dict[str, Any]:
    """Breadth-first call chain from a route entry point."""
    steps: list[dict[str, Any]] = []
    visited: set[str] = {entry["id"]}
    frontier = [(entry["id"], 0)]
    tables_all: set[str] = set(entry["db_tables"])
    while frontier and len(steps) < 18:
        cur_id, depth = frontier.pop(0)
        cur = symbols[cur_id]
        steps.append(
            {
                "depth": depth,
                "id": cur["id"],
                "qname": cur["qname"],
                "file": cur["file"],
                "line": cur["line"],
                "signature": cur["signature"],
                "db_tables": cur["db_tables"],
            }
        )
        tables_all.update(cur["db_tables"])
        if depth < 3:
            for nxt in cur["callees"][:5]:
                if nxt not in visited:
                    visited.add(nxt)
                    frontier.append((nxt, depth + 1))
    return {
        "entry_id": entry["id"],
        "label": entry["route"] or entry["qname"],
        "file": entry["file"],
        "line": entry["line"],
        "db_tables": sorted(tables_all),
        "steps": steps,
    }


def _build_chains(symbols: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """End-to-end sequence chains starting from routes (or top callers)."""
    entries = [s for s in symbols.values() if s.get("route")]
    if not entries:
        entries = sorted(
            [s for s in symbols.values() if s["callees"]],
            key=lambda s: (-len(s["callees"]), s["id"]),
        )[:40]
    return [_build_chain(symbols, entry) for entry in entries[:80]]


def generate_call_graph(
    project_dir: Path,
    data_dir: Path,
    max_files: int = 2000,
    max_symbols: int = 8000,
    max_edges: int = 20000,
) -> dict[str, Any]:
    """Scan Python & JS/TS/Vue codebase to build import-aware call graph, sequence chains, and dead code report."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)

    idx = _CallGraphIndex()
    _scan_python_files(project_dir, idx, max_files, max_symbols)
    symbols = idx.symbols
    edges = _build_edges(idx, max_edges)
    python_dead_symbols = _find_dead_python_symbols(idx)

    # JS/TS/Vue Dead Exports & Components (ADR-080 P1.1)
    js_unused_exports, vue_unused_components = _scan_js_ts_vue_dead_code(project_dir, max_files=max_files)

    dead_code_payload: dict[str, Any] = {
        "generated_at": time.time(),
        "summary": {
            "python_count": len(python_dead_symbols),
            "js_export_count": len(js_unused_exports),
            "vue_component_count": len(vue_unused_components),
            "js_count": len(js_unused_exports) + len(vue_unused_components),
            "total": len(python_dead_symbols) + len(js_unused_exports) + len(vue_unused_components),
        },
        "python_dead_symbols": python_dead_symbols[:120],
        "js_unused_exports": js_unused_exports[:120],
        "vue_unused_components": vue_unused_components[:80],
    }

    chains = _build_chains(symbols)

    payload: dict[str, Any] = {
        "generated_at": time.time(),
        "summary": {
            "files_scanned": idx.scanned,
            "total_symbols": len(symbols),
            "total_call_edges": len(edges),
            "route_entries": sum(1 for s in symbols.values() if s.get("route")),
            "sequence_chains": len(chains),
            "dead_python_symbols": len(python_dead_symbols),
            "dead_js_exports": len(js_unused_exports),
            "dead_vue_components": len(vue_unused_components),
            "dead_code_total": dead_code_payload["summary"]["total"],
        },
        "chains": chains,
        "symbols": {k: v for k, v in list(symbols.items())[:max_symbols]},
        "dead_code": dead_code_payload,
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "call-graph.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (data_dir / "call_graph.js").write_text(
        f"window.CALL_GRAPH = {json.dumps({'summary': payload['summary'], 'chains': chains})};\n",
        encoding="utf-8",
    )
    (data_dir / "dead-code.json").write_text(json.dumps(dead_code_payload, indent=2), encoding="utf-8")
    return payload
