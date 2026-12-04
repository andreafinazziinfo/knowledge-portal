"""MCP resources: catalogue and readers."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from knowledge_portal.core.paths import portal_dir_for
from knowledge_portal.mcp.engine import PortalMcpEngine
from knowledge_portal.mcp.protocol import INVALID_PARAMS, RpcResponse, rpc_error, rpc_result

RESOURCES: list[dict[str, str]] = [
    {
        "uri": "portal://llms.txt",
        "name": "llms.txt",
        "description": "AI-ready project manifest",
        "mimeType": "text/markdown",
    },
    {
        "uri": "portal://health",
        "name": "Health Engine 4.0 Report",
        "description": "16-pillar architectural & security health audit",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://api-catalog",
        "name": "Live API Catalog",
        "description": "Auto-discovered HTTP/WS endpoints & OpenAPI 3.1",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://arch-diff",
        "name": "Architecture Diff",
        "description": "Snapshot delta & historical trend",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://sbom",
        "name": "CycloneDX 1.5 SBOM",
        "description": "Software Bill of Materials & licenses",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://invariants",
        "name": "Architecture Invariants",
        "description": "Machine-readable architectural rules & P4 gates",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://ownership",
        "name": "Ownership & Conway Map",
        "description": "CODEOWNERS and contributor bus-factor map",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://compliance",
        "name": "Compliance & Audit Evidence Pack",
        "description": "SOC2, ISO 27001 & EU AI Act controls",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://cve-report",
        "name": "CVE & SBOM Vulnerability Report",
        "description": "Local CVE reports correlated with CycloneDX 1.5 SBOM",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://dead-code",
        "name": "Symbol-Level Dead Code Report",
        "description": "Python dead symbols, unused JS/TS exports, and unimported Vue components",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://quality-telemetry",
        "name": "Unified Quality Telemetry",
        "description": "Domain coverage, JUnit XML, Ruff, Mypy, and Vue-TSC/TSC local CI reports",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://git-dag",
        "name": "Git & Stacked-PR DAG",
        "description": "Worktree hygiene matrix, stacked PR chains, and recommended merge order",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://adr-graph",
        "name": "ADR Decision Graph & Runbooks",
        "description": "Chronological ADR dependency graph and interactive runbook checklists",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://mission-control",
        "name": "Executive Mission Control",
        "description": "Bento Command Center KPIs, subsystem traffic lights, and prioritized anomalies",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://module-cards",
        "name": "Compact Module Cards",
        "description": "<= 180 token/file module cards for AI slicing",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://test-oracle",
        "name": "Test-to-Code Reverse Oracle",
        "description": "AST reverse test map and blind spots",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://agent-instructions-audit",
        "name": "Agent Instructions Hygiene",
        "description": "CLAUDE.md / AGENTS.md dead paths and token bloat audit",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://sarif-findings",
        "name": "Universal SARIF 2.1.0 Findings",
        "description": "Normalized Semgrep/Gitleaks/CodeQL/Trivy/Ruff/Hadolint findings",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://vertical-slices",
        "name": "Cross-Stack Vertical Slices",
        "description": "6-layer UI -> Store -> API -> Backend -> Task -> DB vertical slices and FE_CALLS_API edges",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://async-topology",
        "name": "Async / WS / Redis / Celery Topology",
        "description": "Celery tasks, Beat schedules, Redis keys/locks, Pub/Sub channels, and WebSocket/SSE streams",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://data-contracts",
        "name": "Data Contracts & Drift Registry",
        "description": "Pydantic<->TypeScript schema drift, Error Taxonomy, and DB table readers/writers matrix",
        "mimeType": "application/json",
    },
    {
        "uri": "portal://runtime-modes",
        "name": "Runtime Modes & Feature Flags Matrix",
        "description": "Operational mode matrix (offline/dev/paper/shadow/live), required services, safety guards, and feature flags",
        "mimeType": "application/json",
    },
]


def _json_text(value: Any) -> str:
    """Serialise a payload as indented JSON."""
    return json.dumps(value, indent=2)


def _read_llms(engine: PortalMcpEngine) -> tuple[str, str]:
    """Read the generated llms.txt manifest (or a placeholder)."""
    cand = portal_dir_for(engine.data_dir) / "llms.txt"
    return "text/markdown", cand.read_text(encoding="utf-8") if cand.exists() else "# llms.txt not generated yet"


def _read_sbom(engine: PortalMcpEngine) -> tuple[str, str]:
    """Read the CycloneDX SBOM (or an empty skeleton)."""
    sb = engine.data_dir / "sbom.cdx.json"
    fallback = json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "components": []})
    return "application/json", sb.read_text(encoding="utf-8") if sb.exists() else fallback


def _engine_json(method: str, **kwargs: Any) -> Callable[[PortalMcpEngine], tuple[str, str]]:
    """Build a reader that serialises the result of ``engine.<method>(**kwargs)``."""

    def _read(engine: PortalMcpEngine) -> tuple[str, str]:
        return "application/json", _json_text(getattr(engine, method)(**kwargs))

    return _read


_READERS: dict[str, Callable[[PortalMcpEngine], tuple[str, str]]] = {
    "portal://llms.txt": _read_llms,
    "portal://health": _engine_json("health_audit"),
    "portal://api-catalog": _engine_json("api_catalog"),
    "portal://arch-diff": _engine_json("arch_diff"),
    "portal://sbom": _read_sbom,
    "portal://invariants": _engine_json("invariants"),
    "portal://ownership": _engine_json("ownership"),
    "portal://compliance": _engine_json("compliance_posture"),
    "portal://cve-report": _engine_json("cve_report"),
    "portal://dead-code": _engine_json("dead_code"),
    "portal://quality-telemetry": _engine_json("quality_telemetry"),
    "portal://git-dag": _engine_json("git_dag"),
    "portal://adr-graph": _engine_json("adr_graph"),
    "portal://mission-control": _engine_json("mission_control"),
    "portal://module-cards": _engine_json("module_cards"),
    "portal://test-oracle": _engine_json("test_oracle"),
    "portal://agent-instructions-audit": _engine_json("agent_instructions_audit", detail="full"),
    "portal://sarif-findings": _engine_json("sarif_findings", detail="full"),
    "portal://vertical-slices": _engine_json("vertical_slice", detail="full"),
    "portal://async-topology": _engine_json("async_topology", detail="full"),
    "portal://data-contracts": _engine_json("data_contracts_full"),
    "portal://runtime-modes": _engine_json("runtime_modes_full"),
}


def handle_resources_list(req_id: Any) -> RpcResponse:
    """Answer ``resources/list``."""
    return rpc_result(req_id, {"resources": RESOURCES})


def handle_resources_read(engine: PortalMcpEngine, req_id: Any, params: dict[str, Any]) -> RpcResponse:
    """Answer ``resources/read``; unknown URIs get -32602."""
    uri = str(params.get("uri", ""))
    reader = _READERS.get(uri)
    if reader is None:
        return rpc_error(req_id, INVALID_PARAMS, f"Unknown resource URI: {uri}")
    mime, text = reader(engine)
    return rpc_result(req_id, {"contents": [{"uri": uri, "mimeType": mime, "text": text}]})
