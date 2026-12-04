"""
Polyglot Architecture AST Scanner (Zero Dependencies)
Scans Python, TypeScript, JavaScript, Vue, Go, Rust, C/C++, Java/Kotlin, C#, and SQL source trees,
extracts structural symbols (classes, interfaces, functions, stores, structs, methods, tables),
and maps inter-file dependency edges into unified graph structures (graph.json and graph_viz.js).

Language parsers live in ``knowledge_portal.scanner.lang``; this module hosts the scanner driver
and the graph/db-schema/process-flow writers, and re-exports the historical public names.
"""

import ast  # noqa: F401
import json
import os
from pathlib import Path
import re  # noqa: F401
from typing import Any, Dict, List, Tuple

from knowledge_portal.scanner.lang.base import sanitize_id  # noqa: F401
from knowledge_portal.scanner.lang.c_cpp import CppParser
from knowledge_portal.scanner.lang.csharp import CSharpParser
from knowledge_portal.scanner.lang.go import GoParser
from knowledge_portal.scanner.lang.java_kotlin import JavaKotlinParser
from knowledge_portal.scanner.lang.js_ts import JsTsParser
from knowledge_portal.scanner.lang.python import PythonParser
from knowledge_portal.scanner.lang.registry import EXTENSION_PARSERS
from knowledge_portal.scanner.lang.rust import RustParser
from knowledge_portal.scanner.lang.sql import SqlParser
from knowledge_portal.scanner.treesitter import _try_treesitter_extract  # noqa: F401
from knowledge_portal.core.paths import resolve_ui_dir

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
    PythonParser, JsTsParser, GoParser, RustParser, CppParser, JavaKotlinParser, CSharpParser, SqlParser
):
    def __init__(self, target_dir: Path):
        self.target_dir = target_dir.resolve()
        self.nodes: List[Dict[str, Any]] = []
        self.edges: List[Dict[str, Any]] = []
        self.db_tables: Dict[str, Dict[str, Any]] = {}
        self.process_flows: List[Dict[str, Any]] = []
        self.file_count = 0
        self.word_count = 0

    def scan(self, max_files: int = 15000) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        supported_exts = set(EXTENSION_PARSERS)

        ignore_dirs = {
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

        for root, dirs, files in os.walk(self.target_dir):
            dirs[:] = [d for d in dirs if d not in ignore_dirs and not d.startswith(".")]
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

                try:
                    if fpath.stat().st_size > 1_500_000:
                        continue
                    content = fpath.read_text(encoding="utf-8", errors="replace")
                    self.word_count += len(content.split())
                    getattr(self, EXTENSION_PARSERS[ext])(content, rel)
                except Exception as e:
                    print(f"[Polyglot Scanner] Warning: could not parse {rel}: {e}")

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
    parts = [p for p in str(rel_path or "").replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[0] in ("backend", "frontend", "src", "packages"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}" if parts[1] in ("app", "src") else f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0] if parts else "root"


def scan_polyglot_codebase(target_dir: Path, output_dir: Path) -> Dict[str, Any]:
    scanner = PolyglotScanner(target_dir)
    nodes, raw_edges = scanner.scan()

    output_dir.mkdir(parents=True, exist_ok=True)

    # Resolve Python/TS import targets against actual scanned files (filtering out stdlib/external packages)
    known_stems: Dict[str, str] = {}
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
            sub = "/".join(parts[1:])
            known_stems.setdefault(sub, p)
        if len(parts) >= 3 and parts[0] == "frontend" and parts[1] == "src":
            known_stems.setdefault("/".join(parts[2:]), p)

    seen_edges: set[tuple[str, str, str]] = set()
    edges: List[Dict[str, Any]] = []
    degree_by_path: Dict[str, int] = {}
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

    # Real Domain Communities (deterministic top-K folder domains instead of round-robin)
    bucket_counts: Dict[str, int] = {}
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
        b = _domain_bucket(node.get("path", ""))
        comm = bucket_to_comm.get(b, max_comms - 1)
        deg = max(1, degree_by_path.get(node.get("path", ""), 1))
        viz_nodes.append(
            {
                "id": node["id"],
                "label": node["label"],
                "community": comm,
                "color": COMMUNITY_COLORS[comm % len(COMMUNITY_COLORS)],
                "degree": deg,
                "path": node["path"],
                "lang": node.get("lang", "unknown"),
                "x": (i % 25) * 45 - 500,
                "y": (i // 25) * 45 - 300,
                "doc": node.get("doc", ""),
            }
        )

    graph_data = {"nodes": viz_nodes, "edges": edges, "labels": labels_map}

    graph_json_path = output_dir / "graph.json"
    graph_prev_path = output_dir / "graph-prev.json"
    graph_viz_js = output_dir / "graph_viz.js"
    graph_labels_js = output_dir / "graph_labels.js"
    config_js = output_dir / "config.js"

    # Save compact file-level snapshot of previous graph.json for Architecture Diff (ADR-074)
    if graph_json_path.exists():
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
        except Exception:
            pass

    with open(graph_json_path, "w", encoding="utf-8") as f:
        json.dump(graph_data, f, indent=2)

    with open(graph_viz_js, "w", encoding="utf-8") as f:
        f.write("window.GRAPH_VIZ = " + json.dumps(graph_data) + ";\n")

    with open(graph_labels_js, "w", encoding="utf-8") as f:
        f.write("window.GRAPH_LABELS = " + json.dumps(labels_map) + ";\n")

    with open(config_js, "w", encoding="utf-8") as f:
        f.write("window.GRAPH_CONFIG = { title: 'Knowledge Portal', node_limit: 15000 };\n")

    # Write db-schema.json and db_schema.js
    total_fks = sum(len(t.get("foreign_keys", [])) for t in scanner.db_tables.values())
    hypertables_cnt = sum(1 for t in scanner.db_tables.values() if t.get("is_hypertable") and not t.get("is_cagg"))
    caggs_cnt = sum(1 for t in scanner.db_tables.values() if t.get("is_cagg"))
    compressed_cnt = sum(1 for t in scanner.db_tables.values() if t.get("compression_enabled"))
    db_schema_data = {
        "schema_version": "1.1.0",
        "summary": {
            "total_tables": len(scanner.db_tables),
            "relationships_count": total_fks,
            "hypertables_count": hypertables_cnt,
            "caggs_count": caggs_cnt,
            "compressed_count": compressed_cnt,
        },
        "tables": list(scanner.db_tables.values()),
    }

    db_json_path = output_dir / "db-schema.json"
    db_js_path = output_dir / "db_schema.js"

    with open(db_json_path, "w", encoding="utf-8") as f:
        json.dump(db_schema_data, f, indent=2)

    with open(db_js_path, "w", encoding="utf-8") as f:
        f.write("window.DB_SCHEMA = " + json.dumps(db_schema_data) + ";\n")

    # Write process-flows.json and process_flows.js
    flows_data = {
        "version": "1.0.0",
        "summary": {
            "total_flows": len(scanner.process_flows),
            "categories": sorted(list(set(f["category"] for f in scanner.process_flows))),
        },
        "flows": scanner.process_flows,
    }

    flows_json_path = output_dir / "process-flows.json"
    flows_js_path = output_dir / "process_flows.js"

    with open(flows_json_path, "w", encoding="utf-8") as f:
        json.dump(flows_data, f, indent=2)

    with open(flows_js_path, "w", encoding="utf-8") as f:
        f.write("window.PROCESS_FLOWS = " + json.dumps(flows_data) + ";\n")

    # Detect active views for Adaptive Dashboard
    views_dir = output_dir.parent / "views" if output_dir.name == "data" else output_dir / "views"
    pkg_views_dir = resolve_ui_dir() / "views"

    def has_view(view_name: str) -> bool:
        return (views_dir / f"{view_name}.html").exists() or (pkg_views_dir / f"{view_name}.html").exists()

    available_views = ["home", "reader"]
    if len(nodes) > 0:
        available_views.extend(["graph", "canvas", "tree", "graph_3d"])
    if len(scanner.db_tables) > 0 or has_view("db-lineage"):
        available_views.append("db-lineage")
    if has_view("floorplan"):
        available_views.append("floorplan")
    if has_view("api-catalog"):
        available_views.append("api-catalog")

    views_manifest = {"version": "1.0.0", "available_views": available_views}

    manifest_json_path = output_dir / "views-manifest.json"
    manifest_js_path = output_dir / "views_manifest.js"

    with open(manifest_json_path, "w", encoding="utf-8") as f:
        json.dump(views_manifest, f, indent=2)

    with open(manifest_js_path, "w", encoding="utf-8") as f:
        f.write("window.VIEWS_MANIFEST = " + json.dumps(views_manifest) + ";\n")

    report_md = output_dir / "GRAPH_REPORT.md"
    report_content = f"# Polyglot Codebase Architecture Report\n\n- Scanned Root: `{target_dir.resolve().name}`\n- Total Source Files: {scanner.file_count}\n- Total Architecture Nodes: {len(nodes)}\n- Total Edges: {len(edges)}\n- Total DB Tables: {len(scanner.db_tables)}\n- Total Process Flows: {len(scanner.process_flows)}\n"
    report_md.write_text(report_content, encoding="utf-8")

    return {
        "total_files": scanner.file_count,
        "total_words": scanner.word_count,
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "total_tables": len(scanner.db_tables),
        "total_flows": len(scanner.process_flows),
        "communities": min(len(COMMUNITY_COLORS), len(nodes)) if nodes else 0,
    }
