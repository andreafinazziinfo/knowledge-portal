"""
Polyglot Architecture AST Scanner (Zero Dependencies)
Scans Python, TypeScript, JavaScript, Vue, Go, Rust, C/C++, Java/Kotlin, C#, and SQL source trees,
extracts structural symbols (classes, interfaces, functions, stores, structs, methods, tables),
and maps inter-file dependency edges into unified graph structures (graph.json and graph_viz.js).

Language parsers live in ``knowledge_portal.scanner.lang``; this module hosts the scanner driver
and the graph/db-schema/process-flow writers, and the historical re-exports
(parsers, ``sanitize_id``, ``EXTENSION_PARSERS``, ...) are deprecated aliases that warn (removal in 2.0).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from knowledge_portal.core.facade import install_deprecated_facade
from knowledge_portal.core.log import get_logger
from knowledge_portal.core.paths import resolve_ui_dir
from knowledge_portal.scanner.lang.c_cpp import CppParser as _CppParser
from knowledge_portal.scanner.lang.csharp import CSharpParser as _CSharpParser
from knowledge_portal.scanner.lang.go import GoParser as _GoParser
from knowledge_portal.scanner.lang.java_kotlin import JavaKotlinParser as _JavaKotlinParser
from knowledge_portal.scanner.lang.js_ts import JsTsParser as _JsTsParser
from knowledge_portal.scanner.lang.python import PythonParser as _PythonParser
from knowledge_portal.scanner.lang.registry import EXTENSION_PARSERS as _EXTENSION_PARSERS
from knowledge_portal.scanner.lang.rust import RustParser as _RustParser
from knowledge_portal.scanner.lang.sql import SqlParser as _SqlParser

logger = get_logger(__name__)

MAX_SOURCE_BYTES = 1_500_000
_IGNORE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "build",
        ".venv",
        "venv",
        "__pycache__",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        "bin",
        "obj",
        "frozen",
    }
)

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
    "#4ade80",
    "#22d3ee",
    "#f43f5e",
    "#c084fc",
    "#60a5fa",
]


class PolyglotScanner(
    _PythonParser, _JsTsParser, _GoParser, _RustParser, _CppParser, _JavaKotlinParser, _CSharpParser, _SqlParser
):
    """Walk a source tree and feed every supported file to its language parser (state lives on the instance)."""

    def __init__(self, target_dir: Path) -> None:
        self.target_dir = target_dir.resolve()
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.db_tables: dict[str, dict[str, Any]] = {}
        self.process_flows: list[dict[str, Any]] = []
        self.file_count = 0
        self.word_count = 0

    def _parse_file(self, fpath: Path, rel: str, ext: str) -> None:
        """Read and parse one file; failures are logged and never stop the scan."""
        try:
            if fpath.stat().st_size > MAX_SOURCE_BYTES:
                return
            content = fpath.read_text(encoding="utf-8", errors="replace")
            self.word_count += len(content.split())
            getattr(self, _EXTENSION_PARSERS[ext])(content, rel)
        except Exception as e:  # a broken file must not abort the whole scan
            logger.warning("[Polyglot Scanner] could not parse %s: %s", rel, e, exc_info=True)

    def scan(self, max_files: int = 15000) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Scan the tree (SQL first within each directory) and return ``(nodes, edges)``."""
        supported_exts = set(_EXTENSION_PARSERS)
        for root, dirs, files in os.walk(self.target_dir):
            dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
            files.sort(key=lambda f: (0 if f.endswith(".sql") else 1, f))

            for fname in files:
                if self.file_count >= max_files:
                    break
                ext = os.path.splitext(fname)[1].lower()
                if ext not in supported_exts:
                    continue
                fpath = Path(root) / fname
                rel = str(fpath.relative_to(self.target_dir)).replace("\\", "/")
                self.file_count += 1
                self._parse_file(fpath, rel, ext)

        self._synthesize_fallback_flows()
        return self.nodes, self.edges

    def _synthesize_fallback_flows(self) -> None:
        """If no process flows were explicitly found, expose top functions/classes as primary flows."""
        if self.process_flows or not self.nodes:
            return
        top_fns = [n for n in self.nodes if n.get("type") in ["function", "method"]][:8]
        if not top_fns:
            top_fns = self.nodes[:8]
        for n in top_fns:
            self.process_flows.append(
                {
                    "id": f"flow_auto_{n['id']}",
                    "name": f"Flow: {n['label']}",
                    "category": "service_flow",
                    "route": None,
                    "method": None,
                    "entrypoint": {
                        "file": n.get("path", ""),
                        "function": n.get("label", "").replace("()", ""),
                        "line": n.get("line", 1),
                    },
                    "call_chain": [],
                    "tables_accessed": list(self.db_tables.keys())[:3],
                    "description": n.get("doc", "") or f"Core flow {n['label']}",
                }
            )


def _domain_bucket(rel_path: str) -> str:
    """Map a file path to its domain bucket (``backend/app/x`` style, at most three segments)."""
    parts = [p for p in str(rel_path or "").replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[0] in ("backend", "frontend", "src", "packages"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}" if parts[1] in ("app", "src") else f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0] if parts else "root"


def _known_stems(nodes: list[dict[str, Any]]) -> dict[str, str]:
    """Index scanned file paths by (extension-less / suffix) stem so import targets can be resolved."""
    known_stems: dict[str, str] = {}
    for n in nodes:
        p = str(n.get("path") or "").replace("\\", "/")
        if not p:
            continue
        p_low = p.lower()
        known_stems.setdefault(p_low, p)
        no_ext = p_low.rsplit(".", 1)[0] if "." in p_low.rsplit("/", 1)[-1] else p_low
        known_stems.setdefault(no_ext, p)
        # Also allow suffix resolution for `app.services.x` -> `backend/app/services/x.py`
        parts = no_ext.split("/")
        if len(parts) >= 2 and parts[0] in ("backend", "frontend", "src"):
            known_stems.setdefault("/".join(parts[1:]), p)
        if len(parts) >= 3 and parts[0] == "frontend" and parts[1] == "src":
            known_stems.setdefault("/".join(parts[2:]), p)
    return known_stems


def _resolve_edges(
    raw_edges: list[dict[str, Any]], known_stems: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Resolve Python import targets against scanned files, drop duplicates, and count per-path degree."""
    seen_edges: set[tuple[str, str, str]] = set()
    edges: list[dict[str, Any]] = []
    degree_by_path: dict[str, int] = {}
    for e in raw_edges:
        s_raw = str(e.get("source", ""))
        t_raw = str(e.get("target", ""))
        etype = str(e.get("type", "imports"))
        if e.get("lang") == "python":
            t_norm = t_raw.replace("\\", "/").lower().strip("/")
            resolved_t = known_stems.get(t_norm) or known_stems.get(f"{t_norm}/__init__")
            if not resolved_t or resolved_t == s_raw:
                continue
            t_raw = resolved_t
        key = (s_raw, t_raw, etype)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        edges.append({"source": s_raw, "target": t_raw, "type": etype})
        degree_by_path[s_raw] = degree_by_path.get(s_raw, 0) + 1
        degree_by_path[t_raw] = degree_by_path.get(t_raw, 0) + 1
    return edges, degree_by_path


def _build_viz(
    nodes: list[dict[str, Any]], degree_by_path: dict[str, int]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Assign deterministic domain communities, colours and grid layout; return ``(viz_nodes, labels_map)``."""
    # Real Domain Communities (deterministic top-K folder domains instead of round-robin)
    bucket_counts: dict[str, int] = {}
    for node in nodes:
        b = _domain_bucket(node.get("path", ""))
        bucket_counts[b] = bucket_counts.get(b, 0) + 1

    max_comms = len(COMMUNITY_COLORS)
    ranked_buckets = sorted(bucket_counts.keys(), key=lambda b: (-bucket_counts[b], b))
    top_buckets = ranked_buckets[:max_comms]
    bucket_to_comm = {b: idx for idx, b in enumerate(top_buckets)}
    labels_map = {str(idx): b for idx, b in enumerate(top_buckets)}

    viz_nodes = []
    for i, node in enumerate(nodes):
        comm = bucket_to_comm.get(_domain_bucket(node.get("path", "")), max_comms - 1)
        viz_nodes.append(
            {
                "id": node["id"],
                "label": node["label"],
                "community": comm,
                "color": COMMUNITY_COLORS[comm % len(COMMUNITY_COLORS)],
                "degree": max(1, degree_by_path.get(node.get("path", ""), 1)),
                "path": node["path"],
                "lang": node.get("lang", "unknown"),
                "x": (i % 25) * 45 - 500,
                "y": (i // 25) * 45 - 300,
                "doc": node.get("doc", ""),
            }
        )
    return viz_nodes, labels_map


def _save_previous_graph(graph_json_path: Path, graph_prev_path: Path) -> None:
    """Save a compact file-level snapshot of the previous graph.json for the Architecture Diff (ADR-074)."""
    if not graph_json_path.exists():
        return
    try:
        prev_raw = json.loads(graph_json_path.read_text(encoding="utf-8"))
        prev_files = sorted(
            {
                str(n.get("path") or n.get("id"))
                for n in (prev_raw.get("nodes") or [])
                if isinstance(n, dict) and (n.get("path") or n.get("id"))
            }
        )
        prev_edges = prev_raw.get("edges") or prev_raw.get("links") or []
        graph_prev_path.write_text(json.dumps({"modules": prev_files, "edges": prev_edges}), encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        logger.warning("could not snapshot previous graph %s", graph_json_path, exc_info=True)


def _write_pair(output_dir: Path, json_name: str, js_name: str, variable: str, data: Any) -> None:
    """Write ``<json_name>`` (indented) and the ``window.<variable>`` JS twin for offline use."""
    with open(output_dir / json_name, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    with open(output_dir / js_name, "w", encoding="utf-8") as f:
        f.write(f"window.{variable} = " + json.dumps(data) + ";\n")


def _db_schema_data(db_tables: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Summarise the collected tables for db-schema.json."""
    tables = list(db_tables.values())
    return {
        "schema_version": "1.1.0",
        "summary": {
            "total_tables": len(db_tables),
            "relationships_count": sum(len(t.get("foreign_keys", [])) for t in tables),
            "hypertables_count": sum(1 for t in tables if t.get("is_hypertable") and not t.get("is_cagg")),
            "caggs_count": sum(1 for t in tables if t.get("is_cagg")),
            "compressed_count": sum(1 for t in tables if t.get("compression_enabled")),
        },
        "tables": tables,
    }


def _available_views(output_dir: Path, has_nodes: bool, has_tables: bool) -> list[str]:
    """Detect which dashboard views can be offered (adaptive dashboard)."""
    views_dir = output_dir.parent / "views" if output_dir.name == "data" else output_dir / "views"
    pkg_views_dir = resolve_ui_dir() / "views"

    def has_view(view_name: str) -> bool:
        return (views_dir / f"{view_name}.html").exists() or (pkg_views_dir / f"{view_name}.html").exists()

    available_views = ["home", "reader"]
    if has_nodes:
        available_views.extend(["graph", "canvas", "tree", "graph_3d"])
    if has_tables or has_view("db-lineage"):
        available_views.append("db-lineage")
    available_views.extend(v for v in ("floorplan", "api-catalog") if has_view(v))
    return available_views


def scan_polyglot_codebase(target_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Scan ``target_dir`` with the polyglot parsers and write graph / db-schema / flows / views artifacts."""
    scanner = PolyglotScanner(target_dir)
    nodes, raw_edges = scanner.scan()
    output_dir.mkdir(parents=True, exist_ok=True)

    edges, degree_by_path = _resolve_edges(raw_edges, _known_stems(nodes))
    viz_nodes, labels_map = _build_viz(nodes, degree_by_path)
    graph_data = {"nodes": viz_nodes, "edges": edges, "labels": labels_map}

    _save_previous_graph(output_dir / "graph.json", output_dir / "graph-prev.json")
    with open(output_dir / "graph.json", "w", encoding="utf-8") as f:
        json.dump(graph_data, f, indent=2)
    with open(output_dir / "graph_viz.js", "w", encoding="utf-8") as f:
        f.write("window.GRAPH_VIZ = " + json.dumps(graph_data) + ";\n")
    with open(output_dir / "graph_labels.js", "w", encoding="utf-8") as f:
        f.write("window.GRAPH_LABELS = " + json.dumps(labels_map) + ";\n")
    with open(output_dir / "config.js", "w", encoding="utf-8") as f:
        f.write("window.GRAPH_CONFIG = { title: 'Knowledge Portal', node_limit: 15000 };\n")

    _write_pair(output_dir, "db-schema.json", "db_schema.js", "DB_SCHEMA", _db_schema_data(scanner.db_tables))
    flows_data = {
        "version": "1.0.0",
        "summary": {
            "total_flows": len(scanner.process_flows),
            "categories": sorted({f["category"] for f in scanner.process_flows}),
        },
        "flows": scanner.process_flows,
    }
    _write_pair(output_dir, "process-flows.json", "process_flows.js", "PROCESS_FLOWS", flows_data)

    views_manifest = {
        "version": "1.0.0",
        "available_views": _available_views(output_dir, len(nodes) > 0, len(scanner.db_tables) > 0),
    }
    _write_pair(output_dir, "views-manifest.json", "views_manifest.js", "VIEWS_MANIFEST", views_manifest)

    report_content = f"# Polyglot Codebase Architecture Report\n\n- Scanned Root: `{target_dir.resolve().name}`\n- Total Source Files: {scanner.file_count}\n- Total Architecture Nodes: {len(nodes)}\n- Total Edges: {len(edges)}\n- Total DB Tables: {len(scanner.db_tables)}\n- Total Process Flows: {len(scanner.process_flows)}\n"
    (output_dir / "GRAPH_REPORT.md").write_text(report_content, encoding="utf-8")

    return {
        "total_files": scanner.file_count,
        "total_words": scanner.word_count,
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "total_tables": len(scanner.db_tables),
        "total_flows": len(scanner.process_flows),
        "communities": min(len(COMMUNITY_COLORS), len(nodes)) if nodes else 0,
    }


install_deprecated_facade(
    __name__,
    forward={
        "knowledge_portal.scanner.lang.c_cpp": ("CppParser",),
        "knowledge_portal.scanner.lang.csharp": ("CSharpParser",),
        "knowledge_portal.scanner.lang.go": ("GoParser",),
        "knowledge_portal.scanner.lang.java_kotlin": ("JavaKotlinParser",),
        "knowledge_portal.scanner.lang.js_ts": ("JsTsParser",),
        "knowledge_portal.scanner.lang.python": ("PythonParser",),
        "knowledge_portal.scanner.lang.registry": ("EXTENSION_PARSERS",),
        "knowledge_portal.scanner.lang.rust": ("RustParser",),
        "knowledge_portal.scanner.lang.sql": ("SqlParser",),
        "knowledge_portal.scanner.lang.base": ("sanitize_id",),
        "knowledge_portal.scanner.treesitter": ("_try_treesitter_extract",),
    },
    aliases={"ast": "ast:", "re": "re:"},
)
