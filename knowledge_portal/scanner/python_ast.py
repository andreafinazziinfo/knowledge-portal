"""
Generic Python AST Scanner (Zero Dependencies)
Scans Python source trees, extracts classes, functions, calls, and imports,
and generates standard graph visualization structures (graph.json and graph_viz.js).
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.core.paths import resolve_ui_dir

logger = get_logger(__name__)

COMMUNITY_COLORS = [
    "#38bdf8",
    "#818cf8",
    "#34d399",
    "#f472b6",
    "#fbbf24",
    "#a78bfa",
    "#f87171",
    "#2dd4bf",
    "#fb923c",
    "#e879f9",
]

_SKIPPED_PATH_PARTS = [".git", "venv", ".venv", "__pycache__", "node_modules", "dist", "build"]


class CodeVisitor(ast.NodeVisitor):
    """Collect class and function nodes (and ``method_of`` edges) from one module."""

    def __init__(self, file_path: str, rel_path: str) -> None:
        self.file_path = file_path
        self.rel_path = rel_path
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.current_class: str | None = None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """Record a class and visit its body with the class as the current owner."""
        class_id = f"class_{self.rel_path}_{node.name}".replace("/", "_").replace(".", "_")
        self.nodes.append(
            {
                "id": class_id,
                "label": node.name,
                "type": "class",
                "path": self.rel_path,
                "line": node.lineno,
                "doc": ast.get_docstring(node) or "",
            }
        )
        prev_class = self.current_class
        self.current_class = class_id
        self.generic_visit(node)
        self.current_class = prev_class

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Record a function (linked to the enclosing class, if any)."""
        func_id = f"func_{self.rel_path}_{node.name}".replace("/", "_").replace(".", "_")
        self.nodes.append(
            {
                "id": func_id,
                "label": f"{node.name}()",
                "type": "function",
                "path": self.rel_path,
                "line": node.lineno,
                "doc": ast.get_docstring(node) or "",
            }
        )
        if self.current_class:
            self.edges.append({"source": self.current_class, "target": func_id, "type": "method_of"})
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """Treat ``async def`` like ``def``."""
        self.visit_FunctionDef(node)


def _collect(target_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int]:
    """Parse every ``.py`` file; return ``(nodes, edges, file_count, word_count)``."""
    all_nodes: list[dict[str, Any]] = []
    all_edges: list[dict[str, Any]] = []
    file_count = 0
    word_count = 0
    for root, _, files in os.walk(target_dir):
        if any(p in root for p in _SKIPPED_PATH_PARTS):
            continue
        for file in files:
            if not file.endswith(".py"):
                continue
            fpath = Path(root) / file
            rel = str(fpath.relative_to(target_dir)).replace("\\", "/")
            file_count += 1
            try:
                content = fpath.read_text(encoding="utf-8", errors="replace")
                word_count += len(content.split())
                tree = ast.parse(content, filename=str(fpath))
                visitor = CodeVisitor(str(fpath), rel)
                visitor.visit(tree)
                all_nodes.extend(visitor.nodes)
                all_edges.extend(visitor.edges)
            except (OSError, SyntaxError, ValueError, RecursionError, MemoryError) as e:
                logger.warning("[AST Scanner] could not parse %s: %s", rel, e)
    return all_nodes, all_edges, file_count, word_count


def _write_js(path: Path, variable: str, data: Any) -> None:
    """Write ``window.<variable> = <json>;`` for offline (file://) consumption."""
    path.write_text(f"window.{variable} = " + json.dumps(data) + ";\n", encoding="utf-8")


def _write_json(path: Path, data: Any) -> None:
    """Write indented JSON."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _available_views(output_dir: Path, has_nodes: bool) -> list[str]:
    """Detect which dashboard views can be offered for this output directory."""
    views_dir = output_dir.parent / "views" if output_dir.name == "data" else output_dir / "views"
    pkg_views_dir = resolve_ui_dir() / "views"

    def has_view(view_name: str) -> bool:
        return (views_dir / f"{view_name}.html").exists() or (pkg_views_dir / f"{view_name}.html").exists()

    available_views = ["home", "reader"]
    if has_nodes:
        available_views.extend(["graph", "canvas", "tree", "graph_3d"])
    available_views.extend(v for v in ("db-lineage", "floorplan", "api-catalog") if has_view(v))
    return available_views


def scan_codebase(target_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Classic Python-only scan: write graph/db-schema/views artifacts into ``output_dir`` and return stats."""
    target_dir = target_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    all_nodes, all_edges, file_count, word_count = _collect(target_dir)

    # Assign layout coordinates and communities
    viz_nodes = []
    for i, node in enumerate(all_nodes):
        comm = i % len(COMMUNITY_COLORS)
        viz_nodes.append(
            {
                "id": node["id"],
                "label": node["label"],
                "community": comm,
                "color": COMMUNITY_COLORS[comm],
                "degree": 1,
                "path": node["path"],
                "x": (i % 20) * 40 - 400,
                "y": (i // 20) * 40 - 200,
                "doc": node.get("doc", ""),
            }
        )

    graph_data = {"nodes": viz_nodes, "edges": all_edges, "labels": {}}
    _write_json(output_dir / "graph.json", graph_data)
    _write_js(output_dir / "graph_viz.js", "GRAPH_VIZ", graph_data)
    (output_dir / "config.js").write_text(
        "window.GRAPH_CONFIG = { title: 'Knowledge Portal', node_limit: 5000 };\n", encoding="utf-8"
    )

    # Write default db-schema files
    db_schema_data = {"schema_version": "1.0.0", "summary": {"total_tables": 0, "relationships_count": 0}, "tables": []}
    _write_json(output_dir / "db-schema.json", db_schema_data)
    _write_js(output_dir / "db_schema.js", "DB_SCHEMA", db_schema_data)

    views_manifest = {"version": "1.0.0", "available_views": _available_views(output_dir, bool(all_nodes))}
    _write_json(output_dir / "views-manifest.json", views_manifest)
    _write_js(output_dir / "views_manifest.js", "VIEWS_MANIFEST", views_manifest)

    report_content = f"# Codebase Architecture Report\n\n- Scanned Root: `{target_dir.name}`\n- Total Files: {file_count}\n- Total AST Nodes: {len(all_nodes)}\n- Total Edges: {len(all_edges)}\n"
    (output_dir / "GRAPH_REPORT.md").write_text(report_content, encoding="utf-8")

    return {
        "total_files": file_count,
        "total_words": word_count,
        "total_nodes": len(all_nodes),
        "total_edges": len(all_edges),
        "communities": min(len(COMMUNITY_COLORS), len(all_nodes)) if all_nodes else 0,
    }
