from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.arch_health import generate_arch_health
from unit._helpers import _make_sample_portal


def test_arch_health_detects_cycles_orphans_violations_and_excludes_frozen(tmp_path: Path):
    _, data_dir = _make_sample_portal(tmp_path)
    report = generate_arch_health(data_dir)
    summary = report["summary"]

    assert (data_dir / "arch-health.json").exists()
    assert summary["cycle_count"] == 1
    assert report["cycles"][0] == ["backend/auth.py", "backend/server.py"]
    assert summary["orphan_count"] == 1
    assert report["orphans"][0]["id"] == "orphan_util"
    assert summary["layer_violation_count"] == 1
    assert report["layer_violations"][0]["rule"] == "UI_TO_DB_DIRECT_DEPENDENCY"
    # P4 Gate: frozen node must never appear
    all_ids = {g["id"] for g in report["god_files"]} | {o["id"] for o in report["orphans"]}
    assert "frozen_secret" not in all_ids
    assert summary["total_nodes"] == 5


def test_arch_health_v2_martin_metrics_radar_and_dsm(tmp_path: Path):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    (project_dir / "demo.py").write_text(
        'def complex_fn(x: int) -> int:\n    """Docstring."""\n    if x > 0:\n        for i in range(x):\n            if i % 2 == 0:\n                return i\n    return 0\n',
        encoding="utf-8",
    )
    report = generate_arch_health(data_dir, project_dir=project_dir)
    assert "radar" in report and len(report["radar"]) == 6
    assert "martin_metrics" in report and len(report["martin_metrics"]) >= 1
    assert "dsm" in report and len(report["dsm"]["domains"]) >= 1
    assert report["complexity"]["files_analyzed"] >= 1
    assert report["complexity"]["ai_readiness"]["docstring_coverage_pct"] == 100.0
    assert isinstance(report["history"], list) and len(report["history"]) >= 1
    assert isinstance(report["fix_queue"], list)
    for m in report["martin_metrics"]:
        assert 0.0 <= m["instability"] <= 1.0
        assert 0.0 <= m["abstractness"] <= 1.0
        assert 0.0 <= m["distance"] <= 1.0
