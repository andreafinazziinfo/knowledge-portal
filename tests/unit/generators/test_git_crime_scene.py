from __future__ import annotations

import json
import subprocess
from pathlib import Path

from knowledge_portal.generators.arch_health import generate_arch_health
from knowledge_portal.generators.audit_analyzers import analyze_git_crime_scene
from knowledge_portal.generators.mission_control import generate_mission_control


def test_codescene_risk_and_hidden_temporal_coupling(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    data = tmp_path / "data"
    proj.mkdir()
    data.mkdir()

    def _git(*args: str) -> None:
        subprocess.run(["git", "-C", str(proj), *args], check=True, capture_output=True, text=True, encoding="utf-8", errors="replace")

    _git("init")
    _git("config", "user.email", "dev@example.com")
    _git("config", "user.name", "Dev One")

    (proj / "src").mkdir()
    (proj / "tests").mkdir()

    # Create 4 commits co-changing:
    # - src/a.py & src/b.py (NO direct import -> hidden temporal coupling!)
    # - src/a.py & src/c.py (DIRECT import in graph.json -> NOT hidden)
    # - src/a.py & tests/test_a.py (src<->test pair -> NOT hidden)
    for idx in range(4):
        (proj / "src" / "a.py").write_text(
            f"def calc(x):\n"
            f"    if x > {idx}:\n"
            f"        return x + 1\n"
            f"    elif x < 0:\n"
            f"        return -x\n"
            f"    return 0\n",
            encoding="utf-8",
        )
        (proj / "src" / "b.py").write_text(f"VAL = {idx}\n", encoding="utf-8")
        (proj / "src" / "c.py").write_text(f"OTHER = {idx}\n", encoding="utf-8")
        (proj / "tests" / "test_a.py").write_text(f"def test_ok(): assert {idx} >= 0\n", encoding="utf-8")
        _git("add", ".")
        _git("commit", "-m", f"commit {idx}")

    graph = {
        "nodes": [
            {"id": "src/a.py", "path": "src/a.py"},
            {"id": "src/b.py", "path": "src/b.py"},
            {"id": "src/c.py", "path": "src/c.py"},
        ],
        "edges": [
            {"source": "src/a.py", "target": "src/c.py"},
        ],
    }
    (data / "graph.json").write_text(json.dumps(graph), encoding="utf-8")

    cs = analyze_git_crime_scene(proj, days=90, graph_data=graph)
    assert cs["available"] is True
    assert cs["hotspots"], "Expected hotspots from 4 commits"
    for h in cs["hotspots"]:
        assert h["codescene_risk"] is not None
        assert h["codescene_risk"] >= 0
        assert h["max_mccabe"] >= 1
    hot_a = next(h for h in cs["hotspots"] if h["path"] == "src/a.py")
    assert hot_a["max_mccabe"] >= 3
    assert hot_a["codescene_risk"] == round(hot_a["lines_churned"] * hot_a["max_mccabe"], 1)

    hidden_pairs = {(p["file_a"], p["file_b"]) for p in cs["hidden_temporal_coupling"]}
    assert ("src/a.py", "src/b.py") in hidden_pairs
    assert ("src/a.py", "src/c.py") not in hidden_pairs
    assert ("src/a.py", "tests/test_a.py") not in hidden_pairs

    # Verify mission-control.json surfaces CodeScene summary
    generate_arch_health(data, project_dir=proj)
    mc = generate_mission_control(proj, data)
    assert mc["codescene_summary"]["available"] is True
    assert mc["codescene_summary"]["hidden_temporal_coupling_count"] >= 1
    assert mc["kpis"]["max_codescene_risk"] > 0
