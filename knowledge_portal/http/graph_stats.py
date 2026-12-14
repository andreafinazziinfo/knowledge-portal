"""Graph statistics for /api/stats (orphans, degree ranking, totals)."""

from __future__ import annotations

from typing import Any

_TOP_N = 10


def _degrees(edges: list[dict[str, Any]]) -> dict[str, int]:
    """Count, per node id, how many edge endpoints reference it."""
    degree: dict[str, int] = {}
    for e in edges:
        for end in (e.get("source"), e.get("target")):
            if end is not None:
                degree[str(end)] = degree.get(str(end), 0) + 1
    return degree


def _top_connected(degree: dict[str, int], labels: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The most-connected known nodes, ranked by degree then id."""
    top: list[dict[str, Any]] = []
    for nid, deg in sorted(degree.items(), key=lambda kv: (-kv[1], kv[0])):
        n = labels.get(nid)
        if n is None:
            continue
        name = n.get("label") or n.get("name") or nid
        top.append({"id": nid, "name": name, "label": name, "path": n.get("path"), "degree": deg})
        if len(top) >= _TOP_N:
            break
    return top


def _compute_graph_stats(gdata: dict[str, Any]) -> dict[str, object]:
    """Real graph statistics: orphans are nodes without edges; top_connected ranks nodes by degree."""
    nodes = [n for n in gdata.get("nodes", []) if isinstance(n, dict)]
    edges = [e for e in (gdata.get("edges") or gdata.get("links") or []) if isinstance(e, dict)]
    degree = _degrees(edges)
    labels = {str(n.get("id")): n for n in nodes if n.get("id") is not None}
    orphans = sum(1 for n in nodes if degree.get(str(n.get("id")), 0) == 0)
    return {
        "total_files": len({n.get("path") for n in nodes}),
        "total_words": sum(int(n["words"]) for n in nodes if isinstance(n.get("words"), (int, float))),
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "communities": len({n.get("community") for n in nodes}),
        "orphan_count": orphans,
        "top_connected": _top_connected(degree, labels),
    }
