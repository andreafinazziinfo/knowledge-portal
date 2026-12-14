"""Code-mode (sandboxed execution) tool entry points."""

from __future__ import annotations

from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.codemode.sdk_reference import get_codemode_sdk_reference
from knowledge_portal.mcp.engine_reports import ReportQueries


class CodeModeQueries(ReportQueries):
    """Code-mode (sandboxed execution) tool entry points."""

    def codemode_discover(self, topic: str = "") -> dict[str, Any]:
        """Return the Code Mode SDK reference, optionally filtered by ``topic``."""
        return get_codemode_sdk_reference(topic=topic)

    def codemode_execute(self, code: str) -> dict[str, Any]:
        """Run a sandboxed Code Mode program; security and limit violations become error results."""
        try:
            return execute_codemode(self, code)
        except (CodeModeSecurityError, CodeModeLimitError) as exc:
            return {"error": str(exc), "ok": False}
