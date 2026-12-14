from __future__ import annotations

from pathlib import Path

from knowledge_portal.mcp_server import PortalMcpEngine
from unit._helpers import _make_sample_portal


def test_engine_impact_and_context_pack(tmp_path: Path):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    eng = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir)

    imp = eng.impact("db_repo", max_depth=3)
    assert imp["counts"]["d1"] == 2  # auth_mod and ui_page directly import db_repo
    assert imp["counts"]["total"] >= 3
    assert imp["risk"] in ("MEDIUM", "HIGH", "CRITICAL")

    pack = eng.context_pack("AuthService", max_tokens=500)
    assert pack["estimated_tokens"] <= 600
    assert "# Context Pack: AuthService" in pack["markdown"]
    assert "## Architectural Health" in pack["markdown"]
