"""Graph, search, schema and blast-radius queries."""

from __future__ import annotations

import http.client
import json
import urllib.parse
from pathlib import Path
from collections.abc import Callable
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.mcp.engine_base import EngineBase
from knowledge_portal.http.security import MAX_FILE_BYTES, safe_resolve_text_file

logger = get_logger(__name__)


class GraphQueries(EngineBase):
    """Graph, search, schema and blast-radius queries."""

    def search(self, query: str, limit: int = 15) -> dict[str, Any]:
        """Full-text search over the federated index (empty query lists the first indexed items)."""
        q = (query or "").strip()
        lim = max(1, min(int(limit or 15), 50))
        if q:
            results = self._fts.search(q, limit=lim)
            return {"query": query, "engine": "sqlite-fts5-bm25", "count": len(results), "results": results}

        omni = self._load_json("omni-search-index.json")
        items = (
            (omni.get("entities") or omni.get("items") or [])
            if isinstance(omni, dict)
            else (omni if isinstance(omni, list) else [])
        )
        results = [
            {
                "name": e.get("title") or e.get("name") or "",
                "category": e.get("category", "item"),
                "path": e.get("path", ""),
                "tab": e.get("tab", ""),
                "subtitle": e.get("subtitle", ""),
            }
            for e in items[:lim]
            if isinstance(e, dict)
        ]
        return {"query": query, "engine": "snapshot", "count": len(results), "results": results}

    @staticmethod
    def _expand_neighbors(edges: list[Any], matched_ids: list[str], hops: int) -> tuple[set[str], list[dict[str, Any]]]:
        """Expand ``matched_ids`` by ``hops`` along ``edges``; return the visited ids and the traversed edges."""
        frontier = set(matched_ids)
        visited = set(matched_ids)
        rel_edges: list[dict[str, Any]] = []
        for _ in range(hops):
            next_frontier: set[str] = set()
            for e in edges:
                if not isinstance(e, dict):
                    continue
                s = str(e.get("source", ""))
                t = str(e.get("target", ""))
                if s in frontier or t in frontier:
                    rel_edges.append(
                        {"source": s, "target": t, "relation": e.get("relation") or e.get("type") or "edge"}
                    )
                    next_frontier.update(x for x in (s, t) if x not in visited)
            visited.update(next_frontier)
            frontier = next_frontier
            if not frontier:
                break
        return visited, rel_edges

    def graph_neighbors(self, node_id: str, depth: int = 1) -> dict[str, Any]:
        """Return the 1- or 2-hop neighbourhood and edges of a graph node."""
        target_q = (node_id or "").strip().lower()
        hops = max(1, min(int(depth or 1), 2))
        graph = self._load_json("graph.json")
        if not isinstance(graph, dict):
            return {"node_id": node_id, "matches": [], "neighbors": []}
        nodes = {str(n.get("id")): n for n in graph.get("nodes", []) if isinstance(n, dict) and n.get("id") is not None}
        edges = graph.get("edges") or graph.get("links") or []

        matched_ids = [
            nid
            for nid, n in nodes.items()
            if target_q in nid.lower() or target_q in str(n.get("label") or n.get("name") or "").lower()
        ][:5]
        visited, rel_edges = self._expand_neighbors(edges, matched_ids, hops)

        neighbor_ids = [nid for nid in visited if nid not in matched_ids][:40]
        return {
            "query": node_id,
            "depth": hops,
            "matched_nodes": [nodes[i] for i in matched_ids],
            "neighbors": [nodes[i] for i in neighbor_ids if i in nodes],
            "edges": rel_edges[:60],
        }

    def process_flow(self, query: str = "", limit: int = 10) -> dict[str, Any]:
        """Return end-to-end execution traces matching ``query``."""
        q = (query or "").strip().lower()
        lim = max(1, min(int(limit or 10), 30))
        raw = self._load_json("process-flows.json")
        flows = raw.get("flows", raw) if isinstance(raw, dict) else raw
        if not isinstance(flows, list):
            return {"query": query, "count": 0, "flows": []}

        matched = []
        for f in flows:
            if not isinstance(f, dict):
                continue
            blob = json.dumps(f, ensure_ascii=False).lower()
            if not q or q in blob:
                matched.append(f)
                if len(matched) >= lim:
                    break
        return {"query": query, "count": len(matched), "flows": matched}

    def db_schema(self, table: str = "") -> dict[str, Any]:
        """Return database tables (optionally filtered by ``table``)."""
        q = (table or "").strip().lower()
        raw = self._load_json("db-schema.json")
        tables = raw.get("tables", raw) if isinstance(raw, dict) else raw
        if isinstance(tables, dict):
            table_list = [{"name": k, **(v if isinstance(v, dict) else {"raw": v})} for k, v in tables.items()]
        elif isinstance(tables, list):
            table_list = tables
        else:
            table_list = []

        if q:
            table_list = [t for t in table_list if q in json.dumps(t, ensure_ascii=False).lower()]
        return {"filter": table, "count": len(table_list), "tables": table_list[:30]}

    def stack(self, query: str = "") -> dict[str, Any]:
        """Return project dependencies and tooling (optionally filtered by ``query``)."""
        q = (query or "").strip().lower()
        raw = self._load_json("stack-ecosystem.json")
        if not isinstance(raw, dict):
            return {"query": query, "count": 0, "items": []}
        items = raw.get("items") or raw.get("dependencies") or raw.get("packages") or []
        if not isinstance(items, list):
            items = []
        if q:
            items = [i for i in items if q in json.dumps(i, ensure_ascii=False).lower()]
        return {
            "query": query,
            "summary": raw.get("summary", {}),
            "count": len(items),
            "items": items[:40],
        }

    def telemetry(self, url: str = "") -> dict[str, Any]:
        """Fetch live /api/telemetry from the portal, or fall back to a static snapshot summary."""
        target = (url or self.portal_url).rstrip("/")
        if target:
            try:
                parsed = urllib.parse.urlparse(target)
                if parsed.scheme in ("http", "https") and parsed.netloc:
                    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
                    conn = conn_cls(parsed.netloc, timeout=1.5)
                    try:
                        conn.request(
                            "GET", f"{parsed.path.rstrip('/')}/api/telemetry", headers={"Accept": "application/json"}
                        )
                        resp = conn.getresponse()
                        if resp.status == 200:
                            data = json.loads(resp.read().decode("utf-8"))
                            return {"live": True, "url": target, "telemetry": data}
                    finally:
                        conn.close()
            except (OSError, http.client.HTTPException, ValueError):
                logger.debug("live telemetry unavailable at %s", target, exc_info=True)

        graph = self._load_json("graph.json")
        manifest = self._load_json("views-manifest.json")
        return {
            "live": False,
            "url": target,
            "static_snapshot": {
                "data_dir": str(self.data_dir),
                "total_nodes": len(graph.get("nodes", [])) if isinstance(graph, dict) else 0,
                "total_edges": len(graph.get("edges", [])) if isinstance(graph, dict) else 0,
                "views": manifest if isinstance(manifest, (dict, list)) else {},
            },
        }

    def read_doc(self, rel_path: str, max_bytes: int = 65536, max_chars: int | None = None) -> dict[str, Any]:
        """Read a jailed text file; ``max_chars`` (used by the Code Mode SDK) further caps the returned text."""
        target = safe_resolve_text_file(self.project_dir, rel_path)
        if not target or not target.exists() or not target.is_file():
            return {"error": f"File not found or forbidden: {rel_path}"}
        max_bytes = max(1, min(int(max_bytes), MAX_FILE_BYTES))
        with open(target, "rb") as fh:
            raw = fh.read(max_bytes + 1)
        truncated = len(raw) > max_bytes
        text = raw[:max_bytes].decode("utf-8", errors="replace")
        if max_chars is not None:
            char_cap = max(1, min(int(max_chars), MAX_FILE_BYTES))
            if len(text) > char_cap:
                text, truncated = text[:char_cap], True
        return {"path": rel_path, "truncated": truncated, "content": text}

    @staticmethod
    def _build_impact_modules(graph: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], Callable[[str], str | None]]:
        """Collapse to file-level modules + path/stem/label resolver so file-level edges match accurately."""
        modules: dict[str, dict[str, Any]] = {}
        id_to_mod: dict[str, str] = {}
        path_to_mod: dict[str, str] = {}
        stem_to_mod: dict[str, str] = {}
        for n in graph.get("nodes", []):
            if not isinstance(n, dict) or n.get("id") is None:
                continue
            nid = str(n["id"])
            raw_p = str(n.get("path") or n.get("label") or nid).replace("\\", "/")
            if any(seg.startswith(".") or seg == "frozen" for seg in raw_p.split("/") if seg):
                continue
            mk = raw_p if ("/" in raw_p or "." in raw_p) else nid
            if mk not in modules:
                modules[mk] = {
                    "id": nid,
                    "label": n.get("label") or Path(raw_p).name or nid,
                    "path": raw_p,
                    "type": n.get("type") or "file",
                }
            id_to_mod[nid] = mk
            p_low = raw_p.lower()
            path_to_mod.setdefault(p_low, mk)
            stem = p_low.rsplit(".", 1)[0] if "." in p_low.rsplit("/", 1)[-1] else p_low
            stem_to_mod.setdefault(stem, mk)
            parts = stem.split("/")
            if len(parts) >= 2 and parts[0] in ("backend", "frontend", "src"):
                stem_to_mod.setdefault("/".join(parts[1:]), mk)

        def _res(ref: str) -> str | None:
            if ref in modules:
                return ref
            if ref in id_to_mod:
                return id_to_mod[ref]
            norm = ref.replace("\\", "/").lower()
            if norm in path_to_mod:
                return path_to_mod[norm]
            stem = norm.rsplit(".", 1)[0] if "." in norm.rsplit("/", 1)[-1] else norm
            return stem_to_mod.get(stem)

        return modules, _res

    @staticmethod
    def _reverse_adjacency(edges: list[Any], resolve: Callable[[str], str | None]) -> dict[str, set[str]]:
        """Build the reverse adjacency (target -> sources) over resolved module ids."""
        rev_adj: dict[str, set[str]] = {}
        for e in edges:
            if not isinstance(e, dict):
                continue
            s = resolve(str(e.get("source", "")))
            t = resolve(str(e.get("target", "")))
            if s and t and s != t:
                rev_adj.setdefault(t, set()).add(s)
        return rev_adj

    @staticmethod
    def _callers_by_depth(
        modules: dict[str, dict[str, Any]],
        rev_adj: dict[str, set[str]],
        matched_ids: list[str],
        hops: int,
    ) -> dict[str, list[dict[str, Any]]]:
        """Group transitive callers of the matched modules by BFS depth."""
        visited = set(matched_ids)
        frontier = set(matched_ids)
        by_depth: dict[str, list[dict[str, Any]]] = {}
        for d in range(1, hops + 1):
            next_frontier: set[str] = set()
            for mk in frontier:
                for caller in rev_adj.get(mk, ()):
                    if caller not in visited:
                        visited.add(caller)
                        next_frontier.add(caller)
            by_depth[f"d{d}"] = [
                {
                    "id": modules[cid]["id"],
                    "label": modules[cid]["label"],
                    "path": modules[cid]["path"],
                    "type": modules[cid]["type"],
                }
                for cid in sorted(next_frontier)[:40]
            ]
            frontier = next_frontier
            if not frontier:
                break
        return by_depth

    @staticmethod
    def _impact_risk(matched_ids: list[str], d1: int, total: int) -> str:
        """Classify blast radius as UNKNOWN / LOW / MEDIUM / HIGH from caller counts."""
        if not matched_ids:
            return "UNKNOWN"
        if d1 >= 10 or total >= 25:
            return "CRITICAL"
        if d1 >= 5 or total >= 12:
            return "HIGH"
        if d1 >= 2 or total >= 4:
            return "MEDIUM"
        return "LOW"

    def impact(self, target: str, max_depth: int = 3) -> dict[str, Any]:
        """Compute reverse-dependency blast radius (d=1, d=2, d=3) and affected process flows."""
        q = (target or "").strip().lower()
        hops = max(1, min(int(max_depth or 3), 5))
        if not q:
            return {"error": "Missing target symbol or file path"}

        graph = self._load_json("graph.json")
        if not isinstance(graph, dict):
            return {
                "target": target,
                "risk": "UNKNOWN",
                "counts": {"d1": 0, "d2": 0, "d3": 0, "total": 0},
                "by_depth": {},
                "affected_flows": [],
            }

        edges = graph.get("edges") or graph.get("links") or []
        modules, _res = self._build_impact_modules(graph)

        rev_adj = self._reverse_adjacency(edges, _res)

        matched_ids = [
            mk
            for mk, m in modules.items()
            if q in mk.lower() or q in m["id"].lower() or q in m["path"].lower() or q in str(m["label"]).lower()
        ][:5]
        by_depth = self._callers_by_depth(modules, rev_adj, matched_ids, hops)

        d1 = len(by_depth.get("d1", []))
        d2 = len(by_depth.get("d2", []))
        d3 = len(by_depth.get("d3", []))
        total = sum(len(v) for v in by_depth.values())
        risk = self._impact_risk(matched_ids, d1, total)

        flows_res = self.process_flow(query=target, limit=10)
        affected_flows = flows_res.get("flows", []) if isinstance(flows_res, dict) else []

        return {
            "target": target,
            "matched_nodes": [
                {"id": modules[i]["id"], "label": modules[i]["label"], "path": modules[i]["path"]} for i in matched_ids
            ],
            "risk": risk,
            "counts": {"d1": d1, "d2": d2, "d3": d3, "total": total},
            "by_depth": by_depth,
            "affected_flows": affected_flows,
        }
