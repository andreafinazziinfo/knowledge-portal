from __future__ import annotations

from pathlib import Path

from knowledge_portal.exporter.static_export import export_static_portal


def test_static_export_generates_all_adr076_artifacts(tmp_path: Path):
    src = tmp_path / "sample_proj"
    dist = tmp_path / "dist"
    src.mkdir()
    (src / "app.py").write_text('@app.get("/hello")\ndef hello():\n    """Say hi."""\n    return "hi"\n', encoding="utf-8")
    (src / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")

    export_static_portal(src, dist, project_name="SampleProj")
    for fname in ("arch-health.json", "arch-diff.json", "api-catalog.json", "stack-ecosystem.json", "sbom.cdx.json"):
        assert (dist / "data" / fname).exists(), f"Missing exported artifact: {fname}"
    assert (dist / "llms.txt").exists()
