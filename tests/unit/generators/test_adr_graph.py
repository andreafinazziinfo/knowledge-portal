from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.adr_graph import generate_adr_graph


def test_adr_graph_generator_parses_adrs_edges_and_runbooks(tmp_path: Path) -> None:
    adr_dir = tmp_path / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "ADR-001-initial-auth.md").write_text(
        "# ADR-001: Initial Auth Architecture\n\n**Status**: Superseded\n**Date**: 2025-01-10\n\nUses session tokens.\n",
        encoding="utf-8",
    )
    (adr_dir / "ADR-002-jwt-auth.md").write_text(
        "# ADR-002: Stateless JWT Security\n\nStatus: Accepted\nDate: 2025-04-15\n\nSupersedes: ADR-001\n\nIntroduces short-lived JWT tokens.\n",
        encoding="utf-8",
    )
    (adr_dir / "ADR-003-mcp-copilot.md").write_text(
        "# ADR-003: AI MCP Copilot Integration\n\nStatus: Proposed\nDate: 2026-01-20\n\nBuilds on ADR-002 for agent auth.\n",
        encoding="utf-8",
    )

    rb_dir = tmp_path / "docs" / "runbooks"
    rb_dir.mkdir(parents=True)
    (rb_dir / "INCIDENT_RECOVERY.md").write_text(
        "# Incident Recovery Runbook\n\n- [ ] Check service health\n- [x] Verify DB connectivity\n\n```bash\ncurl -sf http://127.0.0.1:8000/health\n```\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "data"
    data = generate_adr_graph(tmp_path, out_dir)

    assert data["total_adrs"] == 3
    assert data["summary"]["accepted_count"] == 1
    assert data["summary"]["proposed_count"] == 1
    assert data["summary"]["superseded_count"] == 1
    assert any(e["source"] == "ADR-002" and e["target"] == "ADR-001" and e["type"] == "supersedes" for e in data["edges"])
    assert any(e["source"] == "ADR-003" and e["target"] == "ADR-002" and e["type"] == "references" for e in data["edges"])
    assert len(data["runbooks"]) == 1
    assert data["runbooks"][0]["step_count"] == 2
    assert "curl -sf" in data["runbooks"][0]["commands"][0]
    assert (out_dir / "adr-graph.json").is_file()
    assert (out_dir / "adr_graph.js").is_file()
