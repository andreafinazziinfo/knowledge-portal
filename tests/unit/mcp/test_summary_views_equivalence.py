"""Equivalence/structure tests for the refactored MCP modules.

The fixture was generated from the pre-refactor summary extractors (summary_part_a/b if-chains)
on trimmed real payloads; the dispatch-table implementation must reproduce it exactly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from knowledge_portal.mcp_tools.summary_views import build_summary_view
from knowledge_portal.mcp_tools.summary_views_a import _EXTRACTORS_A, summary_part_a
from knowledge_portal.mcp_tools.summary_views_b import _EXTRACTORS_B, summary_part_b

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "summary_views_expected.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", sorted(FIXTURE))
def test_summary_view_matches_pre_refactor_output(case: str) -> None:
    entry = FIXTURE[case]
    got = build_summary_view(entry["tool"], json.loads(json.dumps(entry["input"])))
    assert json.dumps(got, sort_keys=True) == json.dumps(entry["expected"], sort_keys=True)
    # key order is part of the contract (JSON text is emitted unsorted)
    assert list(got) == list(entry["expected"])


def test_dispatch_tables_are_disjoint_and_parts_return_none_for_foreign_tools() -> None:
    assert not set(_EXTRACTORS_A) & set(_EXTRACTORS_B)
    assert summary_part_a("portal_search", {}) is None
    assert summary_part_b("portal_health_audit", {}) is None
    assert summary_part_a("nope", {}) is None


def test_mcp_package_structure_and_facade() -> None:
    import knowledge_portal.mcp_server as facade
    from knowledge_portal.mcp.engine import PortalMcpEngine
    from knowledge_portal.mcp.resources import RESOURCES, _READERS
    from knowledge_portal.mcp.tool_dispatch import ARG_RULES, DISPATCH
    from knowledge_portal.mcp.tools_spec import TOOLS_SPEC

    assert facade.PortalMcpEngine is PortalMcpEngine
    with pytest.warns(DeprecationWarning, match="knowledge_portal.mcp_server.TOOLS_SPEC is deprecated"):
        assert facade.TOOLS_SPEC is TOOLS_SPEC
    names = {t["name"] for t in TOOLS_SPEC}
    assert names == set(DISPATCH)
    assert set(ARG_RULES) <= set(DISPATCH)
    assert [r["uri"] for r in RESOURCES] == list(_READERS)
    assert facade.run_mcp_stdio is not None
    with pytest.warns(DeprecationWarning):
        for attr in ("handle_jsonrpc_request", "PROTOCOL_VERSION", "SERVER_INFO", "validate_args"):
            assert hasattr(facade, attr)
