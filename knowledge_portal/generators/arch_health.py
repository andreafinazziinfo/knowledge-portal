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
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .arch_health_scc import _tarjan_scc
from knowledge_portal.core.log import get_logger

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
_DENY_SEGMENTS = ("frozen", ".git", "node_modules", "__pycache__")


def _is_denied(path_str: str) -> bool:
    """True when any path segment is in the deny list (vendor, build, test output, ...)."""
    parts = [p.lower() for p in path_str.replace("\\", "/").split("/")]
    return any(seg in _DENY_SEGMENTS for seg in parts)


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


def _match_arch_pattern(path_str: str, pattern: str) -> bool:
    """Match a relative path against either a glob (supporting `**`) or regex pattern."""
    norm = path_str.replace("\\", "/").lstrip("./")
    pat = (pattern or "").strip()
    if not pat:
        return False
    # Regex mode when anchored or using regex operators
    if pat.startswith("^") or pat.endswith("$") or any(tok in pat for tok in (".*", "(", "|", "\\")):
        try:
            return bool(re.search(pat, norm))
        except re.error:
            return False
    # Glob mode: convert `**`, `*`, `?` to regex
    g = pat.replace("\\", "/").lstrip("./")
    out: list[str] = []
    i = 0
    n = len(g)
    while i < n:
        if g[i : i + 3] == "**/":
            out.append("(?:.*/)?")
            i += 3
        elif g[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif g[i] == "*":
            out.append("[^/]*")
            i += 1
        elif g[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(g[i]))
            i += 1
    regex = "^" + "".join(out) + "$"
    return bool(re.search(regex, norm))


def _locate_rules_file(project_dir: Path | None, rules_file: Path | None) -> Path | None:
    """Locate the architecture rules file (explicit path or ``.arch-rules.json`` in the project)."""
    if rules_file is not None and Path(rules_file).is_file():
        return Path(rules_file).resolve()
    if project_dir is not None:
        cand = Path(project_dir).resolve() / ".arch-rules.json"
        if cand.is_file():
            return cand
    return None


def _rules_unavailable() -> dict[str, Any]:
    """Fitness-gate result used when no rules file exists."""
    return {
        "available": False,
        "rules_file": None,
        "rules_count": 0,
        "violations_count": 0,
        "errors_count": 0,
        "warnings_count": 0,
        "violations": [],
        "passed": True,
    }


def _rules_invalid(rpath: Path, exc: Exception) -> dict[str, Any]:
    """Fitness-gate result used when the rules file cannot be read or parsed."""
    return {
        "available": True,
        "rules_file": str(rpath.name),
        "rules_count": 0,
        "violations_count": 1,
        "errors_count": 1,
        "warnings_count": 0,
        "violations": [
            {
                "rule_id": "invalid-arch-rules-json",
                "severity": "ERROR",
                "source": str(rpath.name),
                "target": "",
                "message": f"Failed to parse .arch-rules.json: {exc}",
            }
        ],
        "passed": False,
    }


def _path_edges(graph_data: dict[str, Any]) -> tuple[set[str], set[tuple[str, str]], dict[str, set[str]]]:
    """Normalized node paths, deduplicated directed file-level edges, and per-file fan-out."""
    raw_nodes = graph_data.get("nodes") or []
    raw_edges = graph_data.get("edges") or graph_data.get("links") or []

    id_to_path: dict[str, str] = {}
    all_paths: set[str] = set()
    for n in raw_nodes:
        if not isinstance(n, dict) or n.get("id") is None:
            continue
        nid = str(n["id"])
        p = str(n.get("path") or n.get("label") or nid).replace("\\", "/").lstrip("./")
        id_to_path[nid] = p
        all_paths.add(p)

    dir_edges: set[tuple[str, str]] = set()
    fan_out: dict[str, set[str]] = defaultdict(set)
    for e in raw_edges:
        if not isinstance(e, dict):
            continue
        s_raw = str(e.get("source", ""))
        t_raw = str(e.get("target", ""))
        sp = id_to_path.get(s_raw, s_raw.replace("\\", "/").lstrip("./"))
        tp = id_to_path.get(t_raw, t_raw.replace("\\", "/").lstrip("./"))
        if not sp or not tp or sp == tp:
            continue
        dir_edges.add((sp, tp))
        fan_out[sp].add(tp)
    return all_paths, dir_edges, fan_out


def _forbidden_edge_violations(
    rule: dict[str, Any], rule_id: str, severity: str, msg: str, dir_edges: set[tuple[str, str]]
) -> list[dict[str, str]]:
    """Mode A: forbidden edge rule (`from` -> `forbid` / `to_forbidden`)."""
    from_pat = str(rule.get("from") or "")
    forbid_pat = str(rule.get("forbid") or rule.get("to_forbidden") or "")
    allow_from = [str(p) for p in (rule.get("allow_from") or []) if p]
    out: list[dict[str, str]] = []
    if not (from_pat and forbid_pat):
        return out
    for sp, tp in sorted(dir_edges):
        if not _match_arch_pattern(sp, from_pat):
            continue
        if any(_match_arch_pattern(sp, ap) for ap in allow_from):
            continue
        if _match_arch_pattern(tp, forbid_pat):
            out.append({"rule_id": rule_id, "severity": severity, "source": sp, "target": tp, "message": msg})
    return out


def _fan_out_violations(
    rule: dict[str, Any], rule_id: str, severity: str, msg: str, all_paths: set[str], fan_out: dict[str, set[str]]
) -> list[dict[str, str]]:
    """Mode B: fan-out ceiling rule (`match` + `max_fan_out`)."""
    match_pat = str(rule.get("match") or "")
    max_fo = rule.get("max_fan_out")
    out: list[dict[str, str]] = []
    if not (match_pat and isinstance(max_fo, int)):
        return out
    for sp in sorted(all_paths):
        if not _match_arch_pattern(sp, match_pat):
            continue
        fo = len(fan_out.get(sp, set()))
        if fo > max_fo:
            out.append(
                {
                    "rule_id": rule_id,
                    "severity": severity,
                    "source": sp,
                    "target": f"fan_out={fo} (max {max_fo})",
                    "message": msg,
                }
            )
    return out


def evaluate_arch_rules(
    graph_data: dict[str, Any],
    project_dir: Path | None = None,
    rules_file: Path | None = None,
) -> dict[str, Any]:
    """Evaluate declarative `.arch-rules.json` boundaries against graph.json edges."""
    rpath = _locate_rules_file(project_dir, rules_file)
    if rpath is None:
        return _rules_unavailable()

    try:
        raw_cfg = json.loads(rpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _rules_invalid(rpath, exc)

    rules = [r for r in (raw_cfg.get("rules") or []) if isinstance(r, dict)]
    all_paths, dir_edges, fan_out = _path_edges(graph_data)

    violations: list[dict[str, str]] = []
    for idx, rule in enumerate(rules):
        rule_id = str(rule.get("id") or f"rule-{idx + 1}")
        severity = str(rule.get("severity") or "ERROR").strip().upper()
        if severity not in ("ERROR", "WARN"):
            severity = "ERROR"
        msg = str(rule.get("message") or f"Architecture rule `{rule_id}` violated")
        violations.extend(_forbidden_edge_violations(rule, rule_id, severity, msg, dir_edges))
        violations.extend(_fan_out_violations(rule, rule_id, severity, msg, all_paths, fan_out))

    errors_cnt = sum(1 for v in violations if v["severity"] == "ERROR")
    warns_cnt = sum(1 for v in violations if v["severity"] == "WARN")
    rel_file = (
        str(rpath.relative_to(Path(project_dir).resolve())).replace("\\", "/")
        if (project_dir and rpath.is_relative_to(Path(project_dir).resolve()))
        else rpath.name
    )
    return {
        "available": True,
        "rules_file": rel_file,
        "rules_count": len(rules),
        "violations_count": len(violations),
        "errors_count": errors_cnt,
        "warnings_count": warns_cnt,
        "violations": violations[:100],
        "passed": errors_cnt == 0,
    }


def generate_arch_health(
    data_dir: Path, project_dir: Path | None = None, rules_file: Path | None = None
) -> dict[str, Any]:
    """Read graph.json from data_dir, run 8-pillar audit analyzers, and write arch-health.json."""
    from knowledge_portal.core import prefetch
    from knowledge_portal.generators.audit.coverage import analyze_coverage_reports
    from knowledge_portal.generators.audit.database import analyze_db_health
    from knowledge_portal.generators.audit.git_risk import analyze_git_crime_scene
    from knowledge_portal.generators.audit.health_v4 import analyze_health_v4
    from knowledge_portal.generators.audit.metrics import analyze_code_complexity_and_ai_readiness
    from knowledge_portal.generators.audit.reporting import build_actionable_fix_queue, record_health_history
    from knowledge_portal.generators.audit.security import analyze_extended_health_checks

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
        pdir = Path(project_dir).resolve()
        report["complexity"] = prefetch.take(
            f"complexity:{pdir}", lambda: analyze_code_complexity_and_ai_readiness(pdir)
        )
        report["git_crime_scene"] = analyze_git_crime_scene(
            pdir, days=90, complexity=report["complexity"], graph_data=graph_data
        )
        report["coverage"] = analyze_coverage_reports(pdir)
        report["extended_checks"] = prefetch.take(f"extended:{pdir}", lambda: analyze_extended_health_checks(pdir))
        from knowledge_portal.generators.call_graph import generate_call_graph
        from knowledge_portal.generators.frontend_hygiene import analyze_frontend_hygiene
        from knowledge_portal.generators.migration_sre import analyze_migration_and_sre
        from knowledge_portal.generators.quality_telemetry import analyze_quality_telemetry

        quality_telemetry = analyze_quality_telemetry(pdir, data_dir=data_dir)
        if quality_telemetry.get("coverage", {}).get("available"):
            report["coverage"] = quality_telemetry["coverage"]
        migration_sre = prefetch.take(f"migration_sre:{pdir}", lambda: analyze_migration_and_sre(pdir))
        frontend_hygiene = analyze_frontend_hygiene(pdir)

        dead_code_file = data_dir / "dead-code.json"
        dead_code_data: dict[str, Any]
        if dead_code_file.exists():
            try:
                dead_code_data = json.loads(dead_code_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.debug("dead-code.json unreadable, regenerating: %s", exc)
                dead_code_data = generate_call_graph(pdir, data_dir).get("dead_code") or {}
        else:
            dead_code_data = generate_call_graph(pdir, data_dir).get("dead_code") or {}

        hv4 = analyze_health_v4(
            pdir,
            data_dir=data_dir,
            complexity=report["complexity"],
            git_crime_scene=report["git_crime_scene"],
            coverage=report["coverage"],
        )
        hv4["dead_code_symbols"] = dead_code_data
        hv4["quality_telemetry"] = quality_telemetry
        hv4["migration_sre"] = migration_sre
        hv4["frontend_hygiene"] = frontend_hygiene

        mig_sev = (migration_sre.get("migration_safety") or {}).get("by_severity") or {}
        sre_gaps = (migration_sre.get("sre_resilience") or {}).get("gaps") or []
        fe_findings = frontend_hygiene.get("findings") or []
        hv4["severity_summary"].extend(
            [
                {
                    "category": "Migration & SRE",
                    "critical": int(mig_sev.get("CRITICAL", 0)),
                    "high": int(mig_sev.get("HIGH", 0)) + sum(1 for g in sre_gaps if g.get("severity") == "HIGH"),
                    "medium": int(mig_sev.get("MEDIUM", 0)) + sum(1 for g in sre_gaps if g.get("severity") == "MEDIUM"),
                },
                {
                    "category": "Frontend & a11y",
                    "critical": sum(1 for f in fe_findings if f.get("severity") == "CRITICAL"),
                    "high": sum(1 for f in fe_findings if f.get("severity") == "HIGH"),
                    "medium": sum(1 for f in fe_findings if f.get("severity") == "MEDIUM"),
                },
                {
                    "category": "Dead Code",
                    "critical": 0,
                    "high": 0,
                    "medium": int((dead_code_data.get("summary") or {}).get("vue_component_count", 0)),
                },
            ]
        )
        report["health_v4"] = hv4
    else:
        report["complexity"] = {
            "files_analyzed": 0,
            "avg_maintainability_index": None,
            "avg_mccabe": None,
            "top_complex_files": [],
            "perf_bloat": {"large_files_count": 0, "large_files": [], "sql_select_star_files": 0, "sql_smells": []},
            "ai_readiness": {
                "score": None,
                "docstring_coverage_pct": 0.0,
                "type_hint_coverage_pct": 0.0,
                "python_functions_analyzed": 0,
            },
        }
        report["git_crime_scene"] = {
            "available": False,
            "hotspots": [],
            "temporal_coupling": [],
            "bus_factor_risks": [],
        }
        report["coverage"] = {"available": False, "overall_pct": None, "files_measured": 0, "lowest_covered": []}
        report["extended_checks"] = {
            "code_clones": {"count": 0, "top_clones": []},
            "dependency_hygiene": {"unpinned_count": 0, "unpinned": []},
            "security_hygiene": {"findings_count": 0, "findings": []},
            "test_ratio": {"prod_files": 0, "test_files": 0, "ratio_pct": 0.0},
        }
        report["health_v4"] = {
            "codescene_risk": {"top_risks": [], "temporal_coupling_enriched": [], "bus_factor_by_domain": []},
            "owasp_audit": {
                "findings_count": 0,
                "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
                "findings": [],
            },
            "reliability_ast": {
                "total_issues": 0,
                "silent_except_count": 0,
                "missing_timeout_count": 0,
                "async_blocking_count": 0,
                "mutable_default_count": 0,
                "unclosed_resource_count": 0,
                "swallowed_exception_count": 0,
                "late_binding_closure_count": 0,
                "silent_except": [],
                "missing_timeout": [],
                "async_blocking": [],
                "mutable_defaults": [],
                "unclosed_resources": [],
                "swallowed_exceptions": [],
                "late_binding_closures": [],
            },
            "frontend_runtime_bugs": {
                "total_issues": 0,
                "by_rule": {},
                "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
                "findings": [],
            },
            "runtime_bugs_v2": {
                "total_issues": 0,
                "python_count": 0,
                "frontend_count": 0,
                "by_rule": {},
                "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0},
                "findings": [],
            },
            "observability": {
                "prod_print_count": 0,
                "prod_console_log_count": 0,
                "has_health_probe": False,
                "has_ready_probe": False,
                "probe_files": [],
                "samples": [],
            },
            "db_governance": {
                "n_plus_one_count": 0,
                "n_plus_one_loops": [],
                "unbounded_select_count": 0,
                "unbounded_selects": [],
                "unreferenced_tables_count": 0,
                "unreferenced_tables": [],
            },
            "api_governance": {
                "mutating_routes_scanned": 0,
                "unprotected_count": 0,
                "unprotected_mutating_routes": [],
                "missing_response_model_count": 0,
                "missing_response_model": [],
                "openapi_spec": {"present": False, "path": None, "age_days": None},
            },
            "test_quality": {"by_domain": [], "test_smells_count": 0, "test_smells": []},
            "supply_chain_and_ai": {
                "pyproject_unpinned_count": 0,
                "pyproject_unpinned": [],
                "lockfiles_present": [],
                "has_lockfile": False,
                "context_bombs_count": 0,
                "context_bombs": [],
                "llms_txt_drift": {"status": "missing", "path": None, "drift_hours": None},
            },
            "dead_code_symbols": {
                "summary": {
                    "python_count": 0,
                    "js_export_count": 0,
                    "vue_component_count": 0,
                    "js_count": 0,
                    "total": 0,
                },
                "python_dead_symbols": [],
                "js_unused_exports": [],
                "vue_unused_components": [],
            },
            "quality_telemetry": {
                "available": False,
                "sources_found": [],
                "summary": {
                    "sources_count": 0,
                    "coverage_pct": None,
                    "coverage_domains": 0,
                    "junit_total": 0,
                    "junit_failed": 0,
                    "ruff_issues": 0,
                    "mypy_errors": 0,
                    "tsc_errors": 0,
                },
            },
            "migration_sre": {
                "migration_safety": {
                    "files_scanned": 0,
                    "total_issues": 0,
                    "by_rule": {},
                    "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0},
                    "findings": [],
                },
                "sre_resilience": {"score_pct": 0, "gaps": [], "fstring_logging_count": 0},
                "findings": [],
            },
            "frontend_hygiene": {
                "summary": {
                    "fe_files_scanned": 0,
                    "lazy_route_coverage_pct": 100.0,
                    "god_stores_count": 0,
                    "has_error_boundary": False,
                    "a11y_issues_count": 0,
                    "total_issues": 0,
                },
                "findings": [],
            },
            "semantic_clones": {
                "method": "python_ast_normalized_v1",
                "functions_analyzed": 0,
                "clone_groups_count": 0,
                "duplicated_functions_count": 0,
                "top_clones": [],
            },
            "severity_summary": [],
        }

    report["db_health"] = analyze_db_health(data_dir)
    if project_dir is not None and Path(project_dir).exists():
        from knowledge_portal.generators.cve_ingestor import generate_cve_report
        from knowledge_portal.generators.sarif_ingestor import generate_sarif_findings

        p_res = Path(project_dir).resolve()
        report["cve_report"] = generate_cve_report(p_res, data_dir)
        report["sarif_findings"] = generate_sarif_findings(p_res, data_dir)
    else:
        report["cve_report"] = {
            "available": False,
            "sources": [],
            "summary": {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "sbom_correlated": 0},
            "vulnerabilities": [],
        }
        report["sarif_findings"] = {
            "available": False,
            "summary": {
                "available": False,
                "sources_count": 0,
                "sources": [],
                "total": 0,
                "critical": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "by_tool": {},
                "by_severity": {},
            },
            "findings": [],
        }
    report["history"] = record_health_history(data_dir, report["summary"])
    report["fix_queue"] = build_actionable_fix_queue(report)

    data_dir.mkdir(parents=True, exist_ok=True)
    out_file = data_dir / "arch-health.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    generate_arch_diff(data_dir)
    return report


def _load_current_graph(curr_path: Path) -> tuple[set[str], set[tuple[str, str]]]:
    """Load module ids and edges from the current graph.json (empty when missing or invalid)."""
    curr_mods: set[str] = set()
    curr_edges: set[tuple[str, str]] = set()
    if curr_path.exists():
        try:
            g = json.loads(curr_path.read_text(encoding="utf-8"))
            for n in g.get("nodes") or []:
                if isinstance(n, dict):
                    p = str(n.get("path") or n.get("id") or "").replace("\\", "/")
                    if p and not _is_denied(p):
                        curr_mods.add(p)
            for e in g.get("edges") or g.get("links") or []:
                if isinstance(e, dict):
                    s = str(e.get("source", "")).replace("\\", "/")
                    t = str(e.get("target", "")).replace("\\", "/")
                    if s and t and s != t and not _is_denied(s) and not _is_denied(t):
                        curr_edges.add((s, t))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("ignore malformed current graph: %s", exc)
    return curr_mods, curr_edges


def _load_previous_snapshot(prev_path: Path) -> tuple[bool, set[str], set[tuple[str, str]]]:
    """Load the previous graph snapshot: (has_previous, modules, edges)."""
    has_prev = prev_path.exists()
    prev_mods: set[str] = set()
    prev_edges: set[tuple[str, str]] = set()
    if has_prev:
        try:
            pg = json.loads(prev_path.read_text(encoding="utf-8"))
            prev_mods = {str(m).replace("\\", "/") for m in (pg.get("modules") or []) if m and not _is_denied(str(m))}
            for e in pg.get("edges") or []:
                if isinstance(e, dict):
                    s = str(e.get("source", "")).replace("\\", "/")
                    t = str(e.get("target", "")).replace("\\", "/")
                    if s and t and s != t:
                        prev_edges.add((s, t))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("ignore malformed previous graph: %s", exc)
            has_prev = False
    return has_prev, prev_mods, prev_edges


def _load_history(hist_path: Path) -> list[dict[str, Any]]:
    """Load the health history list (empty when missing or invalid)."""
    history: list[dict[str, Any]] = []
    if hist_path.exists():
        try:
            loaded = json.loads(hist_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except (OSError, ValueError) as exc:
            logger.debug("ignore unreadable health history %s: %s", hist_path, exc)
    return history


def generate_arch_diff(data_dir: Path) -> dict[str, Any]:
    """Compare graph-prev.json vs graph.json + arch-health-history.json and write arch-diff.json (ADR-074)."""
    data_dir = Path(data_dir)
    curr_mods, curr_edges = _load_current_graph(data_dir / "graph.json")
    has_prev, prev_mods, prev_edges = _load_previous_snapshot(data_dir / "graph-prev.json")
    history = _load_history(data_dir / "arch-health-history.json")

    score_delta = 0
    cycle_delta = 0
    if len(history) >= 2:
        score_delta = int(history[-1].get("health_score", 0)) - int(history[-2].get("health_score", 0))
        cycle_delta = int(history[-1].get("cycle_count", 0)) - int(history[-2].get("cycle_count", 0))

    added_mods = sorted(curr_mods - prev_mods)[:80] if has_prev else []
    removed_mods = sorted(prev_mods - curr_mods)[:80] if has_prev else []
    added_edges = [{"source": s, "target": t} for s, t in sorted(curr_edges - prev_edges)[:80]] if has_prev else []
    removed_edges = [{"source": s, "target": t} for s, t in sorted(prev_edges - curr_edges)[:80]] if has_prev else []

    diff_data = {
        "generated_at": time.time(),
        "has_previous_snapshot": has_prev,
        "summary": {
            "current_modules": len(curr_mods),
            "current_edges": len(curr_edges),
            "added_modules": len(curr_mods - prev_mods) if has_prev else 0,
            "removed_modules": len(prev_mods - curr_mods) if has_prev else 0,
            "added_edges": len(curr_edges - prev_edges) if has_prev else 0,
            "removed_edges": len(prev_edges - curr_edges) if has_prev else 0,
            "score_delta": score_delta,
            "cycle_delta": cycle_delta,
        },
        "added_modules": added_mods,
        "removed_modules": removed_mods,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
        "history": history,
    }
    out_diff = data_dir / "arch-diff.json"
    out_diff.write_text(json.dumps(diff_data, indent=2), encoding="utf-8")
    return diff_data
