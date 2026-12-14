"""The read-only ``portal`` SDK exposed inside Code Mode scripts."""

from __future__ import annotations

from typing import Any


class PortalReadOnlySDK:
    """Explicit allowlisted read-only SDK exposed as `portal` inside Code Mode."""

    ALLOWED_METHODS = frozenset(
        {
            "search",
            "neighbors",
            "impact",
            "flows",
            "schema",
            "stack",
            "health",
            "api_catalog",
            "arch_diff",
            "call_graph",
            "ownership",
            "invariants",
            "validate_change",
            "mission_pack",
            "pr_context",
            "config_matrix",
            "iac_topology",
            "ai_registry",
            "compliance",
            "telemetry",
            "context_pack",
            "read_doc",
            "git_dag",
            "adr_graph",
            "mission_control",
        }
    )

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def search(self, query: str, limit: int = 15) -> Any:
        """Full-text search over the portal index."""
        return self._engine.search(query, limit=limit)

    def neighbors(self, node_id: str, depth: int = 1) -> Any:
        """Graph neighbours of a node up to ``depth``."""
        return self._engine.graph_neighbors(node_id, depth=depth)

    def impact(self, target: str, max_depth: int = 3) -> Any:
        """Blast radius of changing ``target``."""
        return self._engine.impact(target, max_depth=max_depth)

    def flows(self, query: str = "", limit: int = 10) -> Any:
        """Process flows matching ``query``."""
        return self._engine.process_flow(query=query, limit=limit)

    def schema(self, table: str = "") -> Any:
        """Database schema (optionally one table)."""
        return self._engine.db_schema(table=table)

    def stack(self) -> Any:
        """Technology stack inventory."""
        return self._engine.stack()

    def health(self) -> Any:
        """Architecture health audit."""
        return self._engine.health_audit()

    def api_catalog(self, query: str = "") -> Any:
        """Discovered API endpoints."""
        return self._engine.api_catalog(query=query)

    def arch_diff(self) -> Any:
        """Architecture diff against the previous snapshot."""
        return self._engine.arch_diff()

    def call_graph(self, symbol: str = "", max_depth: int = 3) -> Any:
        """Call-graph chains or symbol matches."""
        return self._engine.call_graph(symbol=symbol, max_depth=max_depth)

    def ownership(self) -> Any:
        """Code ownership and bus-factor report."""
        return self._engine.ownership()

    def invariants(self) -> Any:
        """Architecture invariants and their severities."""
        return self._engine.invariants()

    def validate_change(self, paths: list[str]) -> Any:
        """Validate a set of changed paths against the invariants."""
        return self._engine.validate_change(paths)

    def mission_pack(self, task: str, max_tokens: int = 6000) -> Any:
        """Token-budgeted context pack for a task."""
        return self._engine.mission_pack(task=task, max_tokens=max_tokens)

    def pr_context(self, base: str = "main") -> Any:
        """Pull-request context against a base ref."""
        return self._engine.pr_context(base=base)

    def config_matrix(self, drift_only: bool = False) -> Any:
        """Configuration matrix (optionally only drift)."""
        return self._engine.config_matrix(drift_only=drift_only)

    def iac_topology(self) -> Any:
        """Infrastructure-as-code topology."""
        return self._engine.iac_topology()

    def ai_registry(self) -> Any:
        """Registry of AI/LLM usage."""
        return self._engine.ai_registry()

    def compliance(self, framework: str = "all") -> Any:
        """Compliance posture for a framework."""
        return self._engine.compliance_posture(framework=framework)

    def telemetry(self) -> Any:
        """Live host and portal sync telemetry."""
        return self._engine.telemetry()

    def context_pack(self, topic: str, max_tokens: int = 4000) -> Any:
        """Token-budgeted context pack for a topic."""
        return self._engine.context_pack(topic, max_tokens=max_tokens)

    def read_doc(self, path: str, max_chars: int = 8000) -> Any:
        """Read a documentation file (allowlisted, truncated)."""
        return self._engine.read_doc(path, max_chars=max_chars)

    def git_dag(self, refresh: bool = False) -> Any:
        """Git DAG: worktrees, PRs and merge order."""
        return self._engine.git_dag(refresh=refresh)

    def adr_graph(self, domain: str = "", status: str = "") -> Any:
        """ADR graph filtered by domain/status."""
        return self._engine.adr_graph(domain=domain, status=status)

    def mission_control(self, refresh: bool = False) -> Any:
        """Mission-control KPIs and anomalies."""
        return self._engine.mission_control(refresh=refresh)
