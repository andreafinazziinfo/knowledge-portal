"""GET /api routes with bespoke logic, and the ``_GET_ROUTES`` dispatch table."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from knowledge_portal.core.gitsafe import safe_git_ref
from knowledge_portal.core.log import get_logger
from knowledge_portal.http.engine_cache import _engine
from knowledge_portal.http.graph_stats import _compute_graph_stats
from knowledge_portal.http.params import _TRUE, BadRequest, _csv, _qint
from knowledge_portal.http.routes_engine import _ENGINE_GET, _make_engine_route
from knowledge_portal.http.security import _DENY_PARTS, MAX_FILE_BYTES, safe_resolve_text_file
from knowledge_portal.http.sse import _api_live_events
from knowledge_portal.http.telemetry import _api_live_status, _api_meta_head, _api_rebuild_status, _api_telemetry

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

_log = get_logger(__name__)


def _api_stats(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/stats: graph totals, orphans and the most-connected nodes (zeros without data)."""
    data_file = h._data_dir() / "graph.json"
    empty_stats: dict[str, object] = {
        "total_files": 0,
        "total_words": 0,
        "total_nodes": 0,
        "total_edges": 0,
        "communities": 0,
        "orphan_count": 0,
        "top_connected": [],
    }
    if data_file.exists():
        try:
            h.send_json(_compute_graph_stats(json.loads(data_file.read_text(encoding="utf-8"))))
            return
        except (OSError, ValueError, AttributeError, TypeError):
            _log.warning("could not compute graph stats from %s", data_file, exc_info=True)
    h.send_json(empty_stats)


def _api_tree(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/tree: project directory tree filtered by scope (docs or code)."""
    scope = query.get("scope", ["docs"])[0]
    allowed_exts = (
        {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql", ".yml", ".yaml", ".json", ".md"}
        if scope == "code"
        else {".md"}
    )
    tree = []
    for item in sorted(h.project_dir.iterdir(), key=lambda x: x.name):
        if item.name.startswith(".") or item.name in ("venv", "__pycache__", "node_modules", "dist", "build", "frozen"):
            continue
        if item.is_dir():
            children = []
            for child in sorted(item.rglob("*")):
                if not child.is_file() or child.suffix.lower() not in allowed_exts:
                    continue
                if any(p in _DENY_PARTS or p.startswith(".") for p in child.parts):
                    continue
                children.append(
                    {
                        "name": str(child.relative_to(item)).replace("\\", "/") if scope == "code" else child.name,
                        "type": "file",
                        "path": str(child.relative_to(h.project_dir)).replace("\\", "/"),
                    }
                )
                if len(children) >= 300:
                    break
            if children:
                tree.append({"name": item.name, "type": "directory", "children": children})
    h.send_json(tree)


def _api_search(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/search: full-text search over the generated index."""
    from knowledge_portal.indexer.fts_engine import FtsSearchEngine

    q = query.get("q", [""])[0]
    expand = query.get("expand", ["0"])[0] in ("1", "true", "yes")
    lim = _qint(query, "limit", 30, 1, 50)
    engine = FtsSearchEngine(h._data_dir())
    h.send_json(engine.search(q, limit=lim, expand_graph=expand))


def _api_arch_diff(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/arch-diff: the stored architecture diff, generated on demand."""
    from knowledge_portal.generators.arch_health import generate_arch_diff

    diff_file = h._data_dir() / "arch-diff.json"
    if diff_file.exists():
        h.send_json(json.loads(diff_file.read_text(encoding="utf-8")))
    else:
        h.send_json(generate_arch_diff(h._data_dir()))


def _api_endpoints(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/endpoints: the discovered API catalog, generated on demand."""
    from knowledge_portal.generators.api_catalog import generate_api_catalog

    ep_file = h._data_dir() / "api-catalog.json"
    if ep_file.exists():
        h.send_json(json.loads(ep_file.read_text(encoding="utf-8")))
    else:
        h.send_json(generate_api_catalog(h.project_dir, h._data_dir()))


def _api_backlinks(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/backlinks: files whose graph edges point at ``path``."""
    target_p = query.get("path", [""])[0].replace("\\", "/").lower()
    backlinks: list[dict[str, str]] = []
    graph_file = h._data_dir() / "graph.json"
    if target_p and graph_file.exists():
        try:
            g = json.loads(graph_file.read_text(encoding="utf-8"))
            stem = target_p.rsplit(".", 1)[0]
            seen_src: set[str] = set()
            for e in g.get("edges") or g.get("links") or []:
                if not isinstance(e, dict):
                    continue
                t = str(e.get("target", "")).replace("\\", "/").lower()
                s = str(e.get("source", "")).replace("\\", "/")
                if s and s not in seen_src and (t == target_p or t.endswith(target_p) or stem in t):
                    seen_src.add(s)
                    backlinks.append({"source": s, "relation": str(e.get("relation") or e.get("type") or "imports")})
        except (OSError, ValueError, AttributeError, TypeError):
            _log.warning("could not read backlinks from %s", graph_file, exc_info=True)
    h.send_json({"path": target_p, "count": len(backlinks), "backlinks": backlinks[:50]})


def _api_audit_report(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/audit-report: the health audit as Markdown (default) or SARIF."""
    from knowledge_portal.generators.audit_report import render_markdown_report, render_sarif_report

    fmt = query.get("format", ["md"])[0].lower()
    eng = _engine(h)
    rep = eng.health_audit()
    if fmt == "sarif":
        h.send_json(render_sarif_report(rep, iac_topology=eng.iac_topology(), cve_report=eng.cve_report()))
        return
    md_bytes = render_markdown_report(rep, project_name=h.project_dir.name).encode("utf-8")
    h.send_response(200)
    h.send_cors_headers()
    h.send_header("Content-Type", "text/markdown; charset=utf-8")
    h.send_header("Content-Length", str(len(md_bytes)))
    h.end_headers()
    h.wfile.write(md_bytes)


def _api_mission_pack(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/mission-pack: a token-budgeted context pack for a task."""
    task = query.get("task", query.get("q", [""]))[0]
    max_tok = _qint(query, "max_tokens", 6000, 1, 20000)
    h.send_json(_engine(h).mission_pack(task=task, max_tokens=max_tok))


def _api_pr_context(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/pr-context: pull-request context against a validated git base ref."""
    try:
        base = safe_git_ref(query.get("base", ["main"])[0], "main")
    except ValueError as exc:
        raise BadRequest(str(exc)) from None
    h.send_json(_engine(h).pr_context(base=base))


def _api_test_oracle(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/test-oracle: tests likely affected by the given files/symbols."""
    max_t = _qint(query, "max_tests", 8, 1, 50)
    inc_slow = query.get("include_slow", ["0"])[0] in _TRUE
    h.send_json(
        _engine(h).test_oracle(
            files=_csv(query, "files"), symbols=_csv(query, "symbols"), max_tests=max_t, include_slow=inc_slow
        )
    )


def _api_data_contracts(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/data-contracts: all contracts, or one kind filtered by query."""
    kind_q = query.get("kind", [""])[0]
    q_str = query.get("query", [""])[0]
    detail = query.get("detail", ["full"])[0]
    eng = _engine(h)
    if kind_q:
        h.send_json(eng.contract(kind=kind_q, query=q_str, detail=detail))
    else:
        h.send_json(eng.data_contracts_full())


def _api_runtime_modes(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/runtime-modes: the runtime-modes contract, optionally filtered."""
    q_str = query.get("query", [""])[0]
    detail = query.get("detail", ["full"])[0]
    eng = _engine(h)
    if q_str or detail != "full":
        h.send_json(eng.contract(kind="runtime_modes", query=q_str, detail=detail))
    else:
        h.send_json(eng.runtime_modes_full())


def _api_file(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
    """GET /api/file: a text file from the project (allowlisted, size-capped, traversal-safe)."""
    filepath = query.get("path", [""])[0]
    target = safe_resolve_text_file(h.project_dir, filepath)
    if target and target.exists() and target.is_file():
        try:
            if target.stat().st_size > MAX_FILE_BYTES:
                h.send_json({"ok": False, "error": f"File too large (max {MAX_FILE_BYTES} bytes)"}, status=413)
                return
            text = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            h._internal_error(exc)
            return
        h.send_json({"content": text, "path": filepath})
        return
    h.send_json({"ok": False, "error": "File not found"}, status=404)


_GET_ROUTES: dict[str, Callable[[PortalRequestHandler, dict[str, list[str]]], None]] = {
    **{p: _make_engine_route(m, ps) for p, (m, ps) in _ENGINE_GET.items()},
    "/api/stats": _api_stats,
    "/api/tree": _api_tree,
    "/api/live-events": _api_live_events,
    "/api/telemetry": _api_telemetry,
    "/api/rebuild/status": _api_rebuild_status,
    "/api/live-status": _api_live_status,
    "/api/meta/head": _api_meta_head,
    "/api/search": _api_search,
    "/api/arch-diff": _api_arch_diff,
    "/api/endpoints": _api_endpoints,
    "/api/backlinks": _api_backlinks,
    "/api/audit-report": _api_audit_report,
    "/api/mission-pack": _api_mission_pack,
    "/api/pr-context": _api_pr_context,
    "/api/test-oracle": _api_test_oracle,
    "/api/data-contracts": _api_data_contracts,
    "/api/runtime-modes": _api_runtime_modes,
    "/api/file": _api_file,
}
