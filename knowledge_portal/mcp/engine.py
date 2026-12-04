"""The composed PortalMcpEngine (read-only query engine over portal JSON artifacts)."""

from __future__ import annotations

from knowledge_portal.mcp.engine_tokens import TokenEfficientQueries


class PortalMcpEngine(TokenEfficientQueries):
    """Shared read-only query engine over portal JSON artifacts and live /api/telemetry.

    Behaviour is split by domain across the mixin chain:
    EngineBase -> GraphQueries -> ArchQueries -> ReportQueries -> CodeModeQueries -> TokenEfficientQueries.
    """
