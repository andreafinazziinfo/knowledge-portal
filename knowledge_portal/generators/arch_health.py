"""
Knowledge Portal — Architectural Health Auditor 2.0 (ADR-070).
File-level module aggregation + Tarjan SCC dependency cycles + orphan files +
god-files / hubs + UI->DB layer violations + Robert C. Martin metrics
(Ca, Ce, Instability I, Abstractness A, Distance from Main Sequence D) +
Domain-level DSM (Dependency Structure Matrix) + 6-axis Health Radar.
100% Python stdlib zero-dependency; respects P4 Gate (excludes frozen/).
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.arch_health_diff import (
    _load_current_graph as _load_current_graph,
)
from knowledge_portal.generators.arch_health_diff import (
    _load_history as _load_history,
)
from knowledge_portal.generators.arch_health_diff import (
    _load_previous_snapshot as _load_previous_snapshot,
)
from knowledge_portal.generators.arch_health_diff import (
    generate_arch_diff as generate_arch_diff,
)
from knowledge_portal.generators.arch_health_paths import (
    _DENY_SEGMENTS as _DENY_SEGMENTS,
)
from knowledge_portal.generators.arch_health_paths import (
    _is_denied as _is_denied,
)
from knowledge_portal.generators.arch_health_rules import (
    _fan_out_violations as _fan_out_violations,
)
from knowledge_portal.generators.arch_health_rules import (
    _forbidden_edge_violations as _forbidden_edge_violations,
)
from knowledge_portal.generators.arch_health_rules import (
    _locate_rules_file as _locate_rules_file,
)
from knowledge_portal.generators.arch_health_rules import (
    _match_arch_pattern as _match_arch_pattern,
)
from knowledge_portal.generators.arch_health_rules import (
    _path_edges as _path_edges,
)
from knowledge_portal.generators.arch_health_rules import (
    _rules_invalid as _rules_invalid,
)
from knowledge_portal.generators.arch_health_rules import (
    _rules_unavailable as _rules_unavailable,
)
from knowledge_portal.generators.arch_health_rules import (
    evaluate_arch_rules as evaluate_arch_rules,
)

from .arch_health_scc import _tarjan_scc
from .arch_health_sections import (
    fill_empty_sections,
    fill_empty_security_reports,
    fill_project_sections,
    fill_security_reports,
)

logger = get_logger(__name__)

_ENTRY_HINTS = (
    "main",
    "index",
    "app",
    "cli",
    "server",
    "dashboard",
    "__init__",
    "manage",
    "wsgi",
    "asgi",
    "conftest",
    "setup",
    "vite.config",
)
_TEST_HINTS = ("/tests/", "/test/", "test_", ".spec.", ".test.")
_UI_HINTS = ("ui/", "frontend/", "views/", "components/", "template/", "pages/")
_DB_HINTS = ("db/", "database/", "migrations/", "storage/", "models/", "repository/", "sql")


def _domain_of(path_str: str) -> str:
    """Domain bucket (first two or three path segments) of a module path."""
    parts = [p for p in str(path_str or "").replace("\\", "/").split("/") if p]
    if len(parts) >= 3 and parts[0] in ("backend", "frontend", "src", "packages"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}" if parts[1] in ("app", "src") else f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0] if parts else "root"


@dataclass
class _ModuleIndex:
    """File-level modules plus ID/path/stem/label lookup tables."""

    modules: dict[str, dict[str, Any]] = field(default_factory=dict)
    id_to_mod: dict[str, str] = field(default_factory=dict)
    path_to_mod: dict[str, str] = field(default_factory=dict)
    stem_to_mod: dict[str, str] = field(default_factory=dict)
    label_to_mod: dict[str, str] = field(default_factory=dict)
    symbol_count_total: int = 0

    def resolve(self, ref: str) -> str | None:
        """Resolve a graph reference (module key, node id or path) to a module key."""
        if ref in self.modules:
            return ref
        if ref in self.id_to_mod:
            return self.id_to_mod[ref]
        norm = ref.replace("\\", "/").lower()
        if norm in self.path_to_mod:
            return self.path_to_mod[norm]
        stem = norm.rsplit(".", 1)[0] if "." in norm.rsplit("/", 1)[-1] else norm
        if stem in self.stem_to_mod:
            return self.stem_to_mod[stem]
        return self.label_to_mod.get(norm)


def _update_module_types(m: dict[str, Any], n: dict[str, Any], lbl_low: str) -> None:
    """Update module LOC and type flags (interface/class/function counts) from a graph node."""
    m["symbols"] += 1
    m["loc"] = max(m["loc"], int(n.get("loc") or n.get("lines") or n.get("size") or 0))
    ntype = str(n.get("type") or "").lower()
    if ntype in ("interface", "protocol", "abstract", "type") or lbl_low.startswith(("base", "abstract", "i_")):
        m["abstract_types"] += 1
        m["total_types"] += 1
    elif ntype in ("class", "struct", "table"):
        m["total_types"] += 1


def _index_node(idx: _ModuleIndex, n: dict[str, Any]) -> None:
    """Add one graph node to the module index (skips denied paths)."""
    nid = str(n["id"])
    raw_path = str(n.get("path") or n.get("label") or nid).replace("\\", "/")
    if _is_denied(raw_path) or _is_denied(nid):
        return
    idx.symbol_count_total += 1
    # Use file path as canonical module key when present, else node ID
    mod_key = raw_path if ("/" in raw_path or "." in raw_path) else nid
    if mod_key not in idx.modules:
        idx.modules[mod_key] = {
            "id": nid,
            "path": raw_path,
            "label": n.get("label") or Path(raw_path).name or nid,
            "domain": _domain_of(raw_path),
            "loc": 0,
            "symbols": 0,
            "abstract_types": 0,
            "total_types": 0,
        }
    lbl_low = str(n.get("label") or "").lower()
    _update_module_types(idx.modules[mod_key], n, lbl_low)

    idx.id_to_mod[nid] = mod_key
    p_low = raw_path.lower()
    idx.path_to_mod.setdefault(p_low, mod_key)
    stem = p_low.rsplit(".", 1)[0] if "." in p_low.rsplit("/", 1)[-1] else p_low
    idx.stem_to_mod.setdefault(stem, mod_key)
    parts = stem.split("/")
    if len(parts) >= 2 and parts[0] in ("backend", "frontend", "src"):
        idx.stem_to_mod.setdefault("/".join(parts[1:]), mod_key)
    if lbl_low:
        idx.label_to_mod.setdefault(lbl_low.rstrip("()"), mod_key)


def _build_module_index(raw_nodes: list[Any]) -> _ModuleIndex:
    """Collapse symbol nodes into file-level modules while keeping ID/path/stem lookup tables."""
    idx = _ModuleIndex()
    for n in raw_nodes:
        if not isinstance(n, dict) or n.get("id") is None:
            continue
        _index_node(idx, n)
    return idx


def _build_module_edges(
    idx: _ModuleIndex, raw_edges: list[Any]
) -> tuple[dict[str, set[str]], dict[str, int], dict[str, int], list[dict[str, str]], dict[tuple[str, str], int]]:
    """Build module adjacency, degree counts, layer violations and domain-to-domain edge counts."""
    modules = idx.modules
    adj: dict[str, set[str]] = {mk: set() for mk in modules}
    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    layer_violations: list[dict[str, str]] = []
    domain_edges: dict[tuple[str, str], int] = defaultdict(int)

    for e in raw_edges:
        if not isinstance(e, dict):
            continue
        s = idx.resolve(str(e.get("source", "")))
        t = idx.resolve(str(e.get("target", "")))
        if not s or not t or s == t:
            continue
        if t not in adj[s]:
            adj[s].add(t)
            out_deg[s] += 1
            in_deg[t] += 1
            domain_edges[(modules[s]["domain"], modules[t]["domain"])] += 1

            s_path = modules[s]["path"].lower()
            t_path = modules[t]["path"].lower()
            if any(h in s_path for h in _UI_HINTS) and any(h in t_path for h in _DB_HINTS):
                layer_violations.append(
                    {
                        "source": modules[s]["id"],
                        "target": modules[t]["id"],
                        "rule": "UI_TO_DB_DIRECT_DEPENDENCY",
                        "detail": f"{s_path} -> {t_path}",
                    }
                )
    return adj, in_deg, out_deg, layer_violations, domain_edges


def _classify_modules(
    modules: dict[str, dict[str, Any]], in_deg: dict[str, int], out_deg: dict[str, int]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, list[str]]]:
    """Split modules into orphans, hubs and files per domain."""
    orphans: list[dict[str, Any]] = []
    hubs: list[dict[str, Any]] = []
    domain_files: dict[str, list[str]] = defaultdict(list)

    for mk, m in modules.items():
        domain_files[m["domain"]].append(mk)
        ind = in_deg.get(mk, 0)
        outd = out_deg.get(mk, 0)
        total_deg = ind + outd
        p_low = f"/{m['path'].lower()}"
        stem = Path(m["path"]).stem.lower()
        is_entry = any(h in stem for h in _ENTRY_HINTS) or any(h in p_low for h in _TEST_HINTS)

        if total_deg == 0 and not is_entry:
            orphans.append({"id": m["id"], "label": m["label"], "path": m["path"]})
        if total_deg >= 5 or m["loc"] >= 500 or m["symbols"] >= 25:
            hubs.append(
                {
                    "id": m["id"],
                    "label": m["label"],
                    "path": m["path"],
                    "domain": m["domain"],
                    "in_degree": ind,
                    "out_degree": outd,
                    "total_degree": total_deg,
                    "symbols": m["symbols"],
                    "loc": m["loc"],
                }
            )

    hubs.sort(key=lambda h: (-h["total_degree"], -h["symbols"], -h["loc"], h["path"]))
    orphans.sort(key=lambda o: o["path"])
    return orphans, hubs, domain_files


def _martin_zone(instability: float, abstractness: float, distance: float) -> str:
    """Classify a module on Martin's main-sequence chart from instability, abstractness and distance."""
    if distance <= 0.35:
        return "Balanced"
    if instability < 0.5 and abstractness < 0.5:
        return "Zone of Pain"
    return "Zone of Uselessness"


def _martin_metrics(
    top_domains: list[str],
    domain_files: dict[str, list[str]],
    domain_edges: dict[tuple[str, str], int],
    modules: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Robert C. Martin metrics per domain."""
    martin_metrics: list[dict[str, Any]] = []
    for dom in top_domains:
        fkeys = domain_files[dom]
        ca = sum(cnt for (sd, td), cnt in domain_edges.items() if td == dom and sd != dom)
        ce = sum(cnt for (sd, td), cnt in domain_edges.items() if sd == dom and td != dom)
        instability = round(ce / (ca + ce), 3) if (ca + ce) > 0 else 0.5
        abs_t = sum(modules[k]["abstract_types"] for k in fkeys)
        tot_t = sum(modules[k]["total_types"] for k in fkeys)
        abstractness = round(abs_t / tot_t, 3) if tot_t > 0 else 0.0
        distance = round(abs(abstractness + instability - 1.0), 3)
        martin_metrics.append(
            {
                "domain": dom,
                "files": len(fkeys),
                "ca": ca,
                "ce": ce,
                "instability": instability,
                "abstractness": abstractness,
                "distance": distance,
                "zone": _martin_zone(instability, abstractness, distance),
            }
        )
    return martin_metrics


def _radar_scores(
    cycles: list[Any],
    layer_violations: list[Any],
    orphans: list[Any],
    hubs: list[dict[str, Any]],
    martin_metrics: list[dict[str, Any]],
    total_modules: int,
) -> tuple[dict[str, int], int, str, float]:
    """6-Axis Radar Scores (0..100) -> (radar, score, grade, avg_distance)."""
    orphan_ratio = (len(orphans) / total_modules) if total_modules > 0 else 0.0
    avg_dist = (sum(m["distance"] for m in martin_metrics) / len(martin_metrics)) if martin_metrics else 0.0

    s_cycles = max(0, 100 - len(cycles) * 15)
    s_layers = max(0, 100 - len(layer_violations) * 12)
    s_orphans = max(0, round(100 * (1.0 - min(1.0, orphan_ratio))))
    s_main_seq = max(0, round(100 * (1.0 - min(1.0, avg_dist))))
    # Scale-aware Modularity: penalize proportion of true God-Files (symbols >= 40 or loc >= 800 or total_degree >= 25)
    severe_gods = sum(
        1 for h in hubs if h.get("symbols", 0) >= 40 or h.get("loc", 0) >= 800 or h.get("total_degree", 0) >= 25
    )
    god_ratio = (severe_gods / max(1, total_modules)) if total_modules > 0 else 0.0
    s_modularity = max(0, min(100, round(100 - god_ratio * 1800)))
    # ADR-074: Distinguish Stable Core (high in, low out <= 2) from true High Fan-Out / God-Objects
    bad_coupling_count = sum(1 for h in hubs if h["out_degree"] >= 15 or (h["in_degree"] >= 8 and h["out_degree"] >= 8))
    s_coupling = max(0, min(100, round(100 - bad_coupling_count * 8)))

    score = round(
        s_cycles * 0.28
        + s_layers * 0.22
        + s_orphans * 0.15
        + s_main_seq * 0.15
        + s_modularity * 0.10
        + s_coupling * 0.10
    )
    grade = "A" if score >= 88 else ("B" if score >= 74 else ("C" if score >= 58 else "D"))
    radar = {
        "Zero Cycles": s_cycles,
        "Layer Purity": s_layers,
        "Low Orphans": s_orphans,
        "Main Sequence": s_main_seq,
        "Modularity": s_modularity,
        "Coupling Balance": s_coupling,
    }
    return radar, score, grade, avg_dist


def compute_arch_health(graph_data: dict[str, Any]) -> dict[str, Any]:
    """Compute file-level architectural health, Martin metrics, DSM, and 6-axis radar."""
    raw_nodes = graph_data.get("nodes") or []
    raw_edges = graph_data.get("edges") or graph_data.get("links") or []

    idx = _build_module_index(raw_nodes)
    modules = idx.modules
    adj, in_deg, out_deg, layer_violations, domain_edges = _build_module_edges(idx, raw_edges)

    cycles_mod = _tarjan_scc(adj)
    # Map cycle entries back to node id when single-node module, or path for file-level clarity
    cycles = [
        [modules[mk]["id"] if modules[mk]["symbols"] == 1 and "/" not in mk else mk for mk in comp]
        for comp in cycles_mod
    ]

    orphans, hubs, domain_files = _classify_modules(modules, in_deg, out_deg)
    layer_violations.sort(key=lambda v: (v["source"], v["target"]))

    top_domains = sorted(domain_files.keys(), key=lambda d: (-len(domain_files[d]), d))[:20]
    martin_metrics = _martin_metrics(top_domains, domain_files, domain_edges, modules)

    # Domain-level DSM (Dependency Structure Matrix) for top 15 domains
    dsm_domains = top_domains[:15]
    dsm_matrix = [[domain_edges.get((sd, td), 0) for td in dsm_domains] for sd in dsm_domains]

    total_modules = len(modules)
    radar, score, grade, avg_dist = _radar_scores(
        cycles, layer_violations, orphans, hubs, martin_metrics, total_modules
    )

    return {
        "generated_at": time.time(),
        "summary": {
            "health_score": score,
            "grade": grade,
            "total_nodes": idx.symbol_count_total,
            "total_modules": total_modules,
            "total_edges": sum(out_deg.values()),
            "cycle_count": len(cycles),
            "orphan_count": len(orphans),
            "god_file_count": len(hubs[:25]),
            "layer_violation_count": len(layer_violations),
            "avg_main_sequence_distance": round(avg_dist, 3),
        },
        "radar": radar,
        "martin_metrics": martin_metrics,
        "dsm": {"domains": dsm_domains, "matrix": dsm_matrix},
        "cycles": cycles[:30],
        "orphans": orphans[:50],
        "god_files": hubs[:25],
        "layer_violations": layer_violations[:30],
    }


def generate_arch_health(
    data_dir: Path, project_dir: Path | None = None, rules_file: Path | None = None
) -> dict[str, Any]:
    """Read graph.json from data_dir, run 8-pillar audit analyzers, and write arch-health.json."""
    from knowledge_portal.generators.audit.database import analyze_db_health
    from knowledge_portal.generators.audit.reporting import build_actionable_fix_queue, record_health_history

    data_dir = Path(data_dir)
    graph_file = data_dir / "graph.json"
    graph_data: dict[str, Any] = {}
    if graph_file.exists():
        try:
            graph_data = json.loads(graph_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.debug("ignore unreadable %s: %s", graph_file, exc)
            graph_data = {}

    report = compute_arch_health(graph_data)
    report["fitness_gate"] = evaluate_arch_rules(graph_data, project_dir=project_dir, rules_file=rules_file)
    if project_dir is not None and Path(project_dir).exists():
        fill_project_sections(report, data_dir, Path(project_dir).resolve(), graph_data)
    else:
        fill_empty_sections(report)

    report["db_health"] = analyze_db_health(data_dir)
    if project_dir is not None and Path(project_dir).exists():
        fill_security_reports(report, data_dir, Path(project_dir).resolve())
    else:
        fill_empty_security_reports(report)
    report["history"] = record_health_history(data_dir, report["summary"])
    report["fix_queue"] = build_actionable_fix_queue(report)

    data_dir.mkdir(parents=True, exist_ok=True)
    out_file = data_dir / "arch-health.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    generate_arch_diff(data_dir)
    return report
