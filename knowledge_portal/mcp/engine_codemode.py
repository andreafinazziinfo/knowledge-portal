"""Code-mode (sandboxed execution) tool entry points."""

from __future__ import annotations

from typing import Any

from knowledge_portal.codemode_sandbox import (
    CodeModeLimitError,
    CodeModeSecurityError,
    execute_codemode,
    get_codemode_sdk_reference,
)
from knowledge_portal.mcp.engine_reports import ReportQueries


class CodeModeQueries(ReportQueries):
    """Code-mode (sandboxed execution) tool entry points."""

    def codemode_discover(self, topic: str = "") -> dict[str, Any]:
        return get_codemode_sdk_reference(topic=topic)

    def codemode_execute(self, code: str) -> dict[str, Any]:
        try:
            return execute_codemode(self, code)
        except (CodeModeSecurityError, CodeModeLimitError) as exc:
            return {"error": str(exc), "ok": False}
