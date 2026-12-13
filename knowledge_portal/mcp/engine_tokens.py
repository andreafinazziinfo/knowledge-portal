"""ADR-082 AI-native token-efficiency query methods."""

from __future__ import annotations

import json
from typing import Any

from knowledge_portal.mcp.engine_codemode import CodeModeQueries
from knowledge_portal.mcp_tools.budget_core import apply_detail_budget
from knowledge_portal.mcp_tools.diff_check import check_diff as _budget_check_diff
from knowledge_portal.mcp_tools.handoff import build_handoff_pack
from knowledge_portal.mcp_tools.queries import (
    query_async_topology as _budget_query_async_topology,
)
from knowledge_portal.mcp_tools.queries import (
    query_contract as _budget_query_contract,
)
from knowledge_portal.mcp_tools.queries import (
    query_test_oracle as _budget_query_test_oracle,
)
from knowledge_portal.mcp_tools.queries import (
    query_vertical_slice as _budget_query_vertical_slice,
)
from knowledge_portal.mcp_tools.slicing import slice_for_task as _budget_slice_for_task


class TokenEfficientQueries(CodeModeQueries):
    """ADR-082 AI-native token-efficiency query methods."""

    def module_cards(self) -> dict[str, Any]:
        """Return the compact per-file module cards (cached or generated)."""
        from knowledge_portal.generators.module_cards import generate_module_cards

        f = self.data_dir / "module-cards.json"
        if f.exists():
            try:
                return self._read_json_object(f)
            except (OSError, json.JSONDecodeError):
                pass
        return generate_module_cards(self.project_dir, self.data_dir)

    def slice_for_task(self, task: str, max_tokens: int = 2000, focus_paths: list[str] | None = None) -> dict[str, Any]:
        """Return the smallest set of module cards relevant to ``task`` within ``max_tokens``."""
        from knowledge_portal.generators.module_cards import generate_module_cards
        from knowledge_portal.generators.test_oracle import generate_test_oracle

        return _budget_slice_for_task(
            self,
            task=task,
            max_tokens=max_tokens,
            focus_paths=focus_paths,
            module_cards_gen=generate_module_cards,
            test_oracle_gen=generate_test_oracle,
        )

    def check_diff(self, files: list[str] | None = None, base: str = "HEAD", max_tokens: int = 1500) -> dict[str, Any]:
        """Run the pre-commit diff guard (slop, risk score, recommended tests)."""
        from knowledge_portal.generators.test_oracle import generate_test_oracle

        return _budget_check_diff(
            self,
            files=files,
            base=base,
            max_tokens=max_tokens,
            test_oracle_gen=generate_test_oracle,
        )

    def agent_instructions_audit(self, detail: str = "summary") -> dict[str, Any]:
        """Return the CLAUDE.md / AGENTS.md hygiene audit at the requested detail level."""
        from knowledge_portal.generators.agent_instructions_audit import generate_agent_instructions_audit

        f = self.data_dir / "agent-instructions-audit.json"
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = generate_agent_instructions_audit(self.project_dir, self.data_dir)
        else:
            data = generate_agent_instructions_audit(self.project_dir, self.data_dir)
        return apply_detail_budget("portal_agent_instructions_audit", data, detail=detail)

    def handoff_pack(self, task: str = "", files: list[str] | None = None, max_tokens: int = 1500) -> dict[str, Any]:
        """Build a portable cross-agent handoff snapshot."""
        from knowledge_portal.generators.test_oracle import generate_test_oracle

        return build_handoff_pack(
            self,
            task=task,
            files=files,
            max_tokens=max_tokens,
            test_oracle_gen=generate_test_oracle,
        )

    def test_oracle(
        self,
        files: list[str] | None = None,
        symbols: list[str] | None = None,
        max_tests: int = 8,
        include_slow: bool = False,
    ) -> dict[str, Any]:
        """Select the fastest tests covering the given files or symbols."""
        from knowledge_portal.generators.test_oracle import generate_test_oracle

        return _budget_query_test_oracle(
            self,
            files=files,
            symbols=symbols,
            max_tests=max_tests,
            include_slow=include_slow,
            test_oracle_gen=generate_test_oracle,
        )

    def sarif_findings(self, tool: str = "", severity: str = "", detail: str = "summary") -> dict[str, Any]:
        """Return normalised SARIF findings filtered by tool and severity."""
        from knowledge_portal.generators.sarif_ingestor import generate_sarif_findings

        f = self.data_dir / "sarif-findings.json"
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = generate_sarif_findings(self.project_dir, self.data_dir)
        else:
            data = generate_sarif_findings(self.project_dir, self.data_dir)
        t_q = (tool or "").strip().lower()
        s_q = (severity or "").strip().upper()
        if t_q or s_q:
            filtered = [
                item
                for item in (data.get("findings") or [])
                if isinstance(item, dict)
                and (not t_q or str(item.get("tool", "")).lower() == t_q)
                and (not s_q or str(item.get("severity", "")).upper() == s_q)
            ]
            data = {**data, "findings": filtered, "filtered_count": len(filtered)}
        return apply_detail_budget("portal_sarif_findings", data, detail=detail)

    def vertical_slice(self, query: str = "", layer: str = "all", detail: str = "summary") -> dict[str, Any]:
        """Trace cross-stack vertical slices matching ``query``."""
        from knowledge_portal.generators.vertical_slices import generate_vertical_slices

        return _budget_query_vertical_slice(
            self,
            query=query,
            layer=layer,
            detail=detail,
            vertical_slices_gen=generate_vertical_slices,
        )

    def async_topology(self, kind: str = "all", query: str = "", detail: str = "summary") -> dict[str, Any]:
        """Inspect Celery / Redis / Pub-Sub / WebSocket topology."""
        from knowledge_portal.generators.async_topology import generate_async_topology

        return _budget_query_async_topology(
            self,
            kind=kind,
            query=query,
            detail=detail,
            async_topology_gen=generate_async_topology,
        )

    def contract(self, kind: str = "schemas", query: str = "", detail: str = "summary") -> dict[str, Any]:
        """Query data contracts, schema drift, error taxonomy or runtime modes."""
        from knowledge_portal.generators.data_contracts import generate_data_contracts
        from knowledge_portal.generators.runtime_modes import generate_runtime_modes

        return _budget_query_contract(
            self,
            kind=kind,
            query=query,
            detail=detail,
            data_contracts_gen=generate_data_contracts,
            runtime_modes_gen=generate_runtime_modes,
        )

    def data_contracts_full(self) -> dict[str, Any]:
        """Return the complete data-contracts artifact (cached or generated)."""
        from knowledge_portal.generators.data_contracts import generate_data_contracts

        loaded = self._load_json("data-contracts.json")
        if isinstance(loaded, dict):
            return loaded
        return generate_data_contracts(self.project_dir, self.data_dir)

    def runtime_modes_full(self) -> dict[str, Any]:
        """Return the complete runtime-modes artifact (cached or generated)."""
        from knowledge_portal.generators.runtime_modes import generate_runtime_modes

        loaded = self._load_json("runtime-modes.json")
        if isinstance(loaded, dict):
            return loaded
        return generate_runtime_modes(self.project_dir, self.data_dir)
