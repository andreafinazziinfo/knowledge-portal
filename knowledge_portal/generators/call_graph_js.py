"""JS/TS/Vue dead-code detection for the call graph (regex based, no parser dependency)."""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from knowledge_portal.generators.call_graph_consts import (
    _IGNORE_DIRS,
    _JS_DEFAULT_IMPORT_RE,
    _JS_DYNAMIC_IMPORT_RE,
    _JS_EXPORT_DECL_RE,
    _JS_NAMED_IMPORT_RE,
    _JS_NS_IMPORT_RE,
    _JS_REEXPORT_RE,
    _JS_VUE_TAG_RE,
    _is_ignored_dir_only,
)


def _kebab_to_pascal(name: str) -> str:
    """Convert ``kebab-case`` to ``PascalCase``."""
    return "".join(p.capitalize() for p in name.split("-") if p)


def _named_import_tokens(group: str) -> list[str]:
    """Imported/re-exported symbol names of an ``{ a, b as c, type D }`` clause."""
    tokens: list[str] = []
    for part in group.split(","):
        tok = part.strip().split(" as ")[0].strip()
        tok = re.sub(r"^type\s+", "", tok)
        if tok:
            tokens.append(tok)
    return tokens


def _collect_js_imports(
    src: str,
    rel: str,
    ext: str,
    names_by_other: dict[str, set[str]],
    paths_by_other: dict[str, set[str]],
) -> None:
    """Record imported symbol names / module stems / Vue template tags referenced by one file."""

    def add_path(spec: str) -> None:
        imp_stem = Path(spec).stem
        if imp_stem:
            paths_by_other[imp_stem.lower()].add(rel)

    for regex in (_JS_NAMED_IMPORT_RE, _JS_REEXPORT_RE):
        for m in regex.finditer(src):
            for tok in _named_import_tokens(m.group(1)):
                names_by_other[tok].add(rel)
            add_path(m.group(2))
    for m in _JS_DEFAULT_IMPORT_RE.finditer(src):
        names_by_other[m.group(1)].add(rel)
        add_path(m.group(2))
    for m in _JS_NS_IMPORT_RE.finditer(src):
        add_path(m.group(2))
    for m in _JS_DYNAMIC_IMPORT_RE.finditer(src):
        add_path(m.group(1))

    if ext == ".vue":
        for tm in _JS_VUE_TAG_RE.finditer(src):
            tag = tm.group(1)
            if "-" in tag:
                paths_by_other[_kebab_to_pascal(tag).lower()].add(rel)
            paths_by_other[tag.lower()].add(rel)


def _is_js_entry_or_test(fname: str, low_rel: str) -> bool:
    """Entrypoints, routers/views and tests are never reported as dead candidates."""
    is_test = any(h in f"/{low_rel}" for h in ("/tests/", "/test/", "/__tests__/", ".spec.", ".test."))
    return (
        is_test
        or fname.lower() in ("main.ts", "main.js", "index.ts", "index.js", "app.vue")
        or ".config." in fname.lower()
        or any(h in f"/{low_rel}" for h in ("/router/", "/views/", "/pages/", "/layouts/", "/public/"))
    )


def _unused_js_exports(
    exported_symbols: list[dict[str, Any]], imported_names_by_other: dict[str, set[str]]
) -> list[dict[str, Any]]:
    """Exported JS/TS symbols never imported by another file."""
    unused_exports: list[dict[str, Any]] = []
    for item in exported_symbols:
        importers = imported_names_by_other.get(item["symbol"], set()) - {item["file"]}
        if not importers:
            unused_exports.append(
                {
                    "rule": "DEAD_JS_EXPORT",
                    "severity": "LOW",
                    "symbol": item["symbol"],
                    "kind": item["kind"],
                    "language": item["language"],
                    "file": item["file"],
                    "line": item["line"],
                    "detail": f"Exported symbol `{item['symbol']}` is never imported by any other module",
                    "remediation": "Remove `export` keyword or delete dead symbol if no longer required.",
                }
            )
    return unused_exports


def _unused_vue_components(
    vue_components: list[dict[str, Any]], imported_paths_by_other: dict[str, set[str]]
) -> list[dict[str, Any]]:
    """``.vue`` components never imported or referenced by another file."""
    unused_vue: list[dict[str, Any]] = []
    for comp in vue_components:
        importers = imported_paths_by_other.get(comp["stem_lower"], set()) - {comp["file"]}
        if not importers:
            unused_vue.append(
                {
                    "rule": "DEAD_VUE_COMPONENT",
                    "severity": "MEDIUM",
                    "symbol": comp["symbol"],
                    "kind": comp["kind"],
                    "language": "vue",
                    "file": comp["file"],
                    "line": 1,
                    "detail": f"Vue component `{comp['symbol']}.vue` is never imported or referenced in templates",
                    "remediation": "Wire into parent view/router or archive unused component.",
                }
            )
    return unused_vue


def _scan_js_ts_vue_dead_code(
    project_dir: Path, max_files: int = 2000
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build JS/TS/Vue export/import graph and detect unused exports & unimported .vue components."""
    exported_symbols: list[dict[str, Any]] = []
    vue_components: list[dict[str, Any]] = []
    imported_names_by_other: dict[str, set[str]] = defaultdict(set)  # symbol_name -> set of importing files
    imported_paths_by_other: dict[str, set[str]] = defaultdict(set)  # normalized stem -> set of importing files
    scanned = 0

    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if scanned >= max_files:
                break
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".ts", ".tsx", ".js", ".jsx", ".vue"):
                continue
            if fname.endswith(".d.ts") or fname.endswith(".min.js"):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_dir_only(rel):
                continue
            try:
                if fpath.stat().st_size > 400_000:
                    continue
                src = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            scanned += 1

            # Collect imports from ALL files (including tests, views, router, main.ts)
            _collect_js_imports(src, rel, ext, imported_names_by_other, imported_paths_by_other)

            # Skip entrypoints & tests when registering candidate dead exports/components
            if _is_js_entry_or_test(fname, rel.lower()):
                continue

            if ext == ".vue":
                stem = Path(fname).stem
                vue_components.append(
                    {
                        "symbol": stem,
                        "kind": "vue_component",
                        "language": "vue",
                        "file": rel,
                        "line": 1,
                        "stem_lower": stem.lower(),
                    }
                )
            elif ext in (".ts", ".tsx", ".js", ".jsx"):
                for m in _JS_EXPORT_DECL_RE.finditer(src):
                    lineno = src.count("\n", 0, m.start()) + 1
                    exported_symbols.append(
                        {
                            "symbol": m.group(1),
                            "kind": "js_export",
                            "language": "typescript" if ext in (".ts", ".tsx") else "javascript",
                            "file": rel,
                            "line": lineno,
                        }
                    )

    unused_exports = _unused_js_exports(exported_symbols, imported_names_by_other)
    unused_vue = _unused_vue_components(vue_components, imported_paths_by_other)

    unused_exports.sort(key=lambda x: (x["file"], x["line"]))
    unused_vue.sort(key=lambda x: x["file"])
    return unused_exports, unused_vue
