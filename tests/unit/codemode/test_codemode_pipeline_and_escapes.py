from __future__ import annotations

from pathlib import Path

import pytest

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.isolation import execute_codemode
from knowledge_portal.codemode.sdk_reference import get_codemode_sdk_reference
from knowledge_portal.mcp_server import PortalMcpEngine
from knowledge_portal.mcp.transport import handle_jsonrpc_request
from unit._helpers import _make_sample_portal


def test_codemode_multistep_pipeline_and_mcp_compact_mode(tmp_path: Path):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    eng = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir)

    code = """
hits = portal.search("auth", limit=5)["results"]
health = portal.health()["summary"]
imp = portal.impact("db_repo", max_depth=2)
result = {
    "hit_count": len(hits),
    "cycles": health["cycle_count"],
    "db_d1": imp["counts"]["d1"],
}
"""
    res = execute_codemode(eng, code)
    assert res["ok"] is True
    assert res["result"]["cycles"] == 1
    assert res["result"]["db_d1"] == 2

    # Verify --code-mode exposes exactly 2 tools
    resp_cm = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, code_mode=True)
    assert resp_cm is not None
    cm_names = [t["name"] for t in resp_cm["result"]["tools"]]
    assert cm_names == ["portal_discover", "portal_codemode"]

    # Verify standard mode exposes all tools including new ones
    resp_std = handle_jsonrpc_request(eng, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, code_mode=False)
    assert resp_std is not None
    std_names = {t["name"] for t in resp_std["result"]["tools"]}
    assert {"portal_context_pack", "portal_impact", "portal_health_audit", "portal_codemode"}.issubset(std_names)

    # Verify discover reference
    ref = get_codemode_sdk_reference("impact")
    assert any("portal.impact" in m["call"] for m in ref["methods"])


@pytest.mark.parametrize(
    "malicious_code",
    [
        "import os\nresult = os.listdir('.')",
        "from pathlib import Path\nresult = str(Path('.'))",
        "result = ().__class__.__mro__",
        "result = portal._engine",
        "portal = 123",
        "result = open('/etc/passwd').read()",
        "result = __import__('os')",
        "result = eval('1+1')",
        "x = [1]\nresult = x.__class__",
    ],
)
def test_codemode_blocks_adversarial_escapes(tmp_path: Path, malicious_code: str):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    eng = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir)
    with pytest.raises((CodeModeSecurityError, CodeModeLimitError)):
        execute_codemode(eng, malicious_code)


def test_codemode_enforces_step_limit(tmp_path: Path):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    eng = PortalMcpEngine(project_dir=project_dir, data_dir=data_dir)
    code = """
total = 0
for i in range(500):
    for j in range(500):
        total += 1
result = total
"""
    with pytest.raises(CodeModeLimitError):
        execute_codemode(eng, code, max_steps=200)
