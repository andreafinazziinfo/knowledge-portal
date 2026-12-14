"""Architecture diff against the previous graph snapshot (arch-diff.json)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.arch_health_paths import _is_denied

logger = get_logger(__name__)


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
