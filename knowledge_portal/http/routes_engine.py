"""Declarative GET routes: query parameters mapped onto one ``PortalMcpEngine`` method call."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from knowledge_portal.http.engine_cache import _engine
from knowledge_portal.http.params import _b, _i, _P, _s

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler

_DETAIL = _s("detail", "full")
_ENGINE_GET: dict[str, tuple[str, tuple[_P, ...]]] = {
    "/api/context-pack": ("context_pack", (_s("q", "", "topic"), _i("max_tokens", 4000, 1, 20000))),
    "/api/impact": ("impact", (_s("target"), _i("depth", 3, 1, 5, "max_depth"))),
    "/api/health-audit": ("health_audit", ()),
    "/api/call-graph": ("call_graph", (_s("symbol"),)),
    "/api/ownership": ("ownership", ()),
    "/api/invariants": ("invariants", ()),
    "/api/config-matrix": ("config_matrix", (_b("drift_only", frozenset({"1", "true"})),)),
    "/api/iac-topology": ("iac_topology", ()),
    "/api/ai-registry": ("ai_registry", ()),
    "/api/compliance": ("compliance_posture", (_s("framework", "all"),)),
    "/api/cve-report": ("cve_report", ()),
    "/api/dead-code": ("dead_code", ()),
    "/api/quality-telemetry": ("quality_telemetry", ()),
    "/api/git-dag": ("git_dag", (_b("refresh"),)),
    "/api/adr-graph": ("adr_graph", (_s("domain"), _s("status"))),
    "/api/mission-control": ("mission_control", (_b("refresh"),)),
    "/api/module-cards": ("module_cards", ()),
    "/api/agent-instructions-audit": ("agent_instructions_audit", (_DETAIL,)),
    "/api/sarif-findings": ("sarif_findings", (_s("tool"), _s("severity"), _DETAIL)),
    "/api/vertical-slices": ("vertical_slice", (_s("query"), _s("layer", "all"), _DETAIL)),
    "/api/async-topology": ("async_topology", (_s("kind", "all"), _s("query"), _DETAIL)),
}


def _make_engine_route(
    method: str, params: tuple[_P, ...]
) -> Callable[[PortalRequestHandler, dict[str, list[str]]], None]:
    """Build a GET route that calls one engine method with parameters parsed from the query."""

    def route(h: PortalRequestHandler, query: dict[str, list[str]]) -> None:
        kwargs = {p.kwarg: p.read(query) for p in params}
        h.send_json(getattr(_engine(h), method)(**kwargs))

    return route
