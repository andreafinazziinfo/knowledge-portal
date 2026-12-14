from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.arch_health import generate_arch_health
from knowledge_portal.generators.llms_txt import generate_llms_manifests
from unit._helpers import _make_sample_portal


def test_llms_txt_generation(tmp_path: Path):
    project_dir, data_dir = _make_sample_portal(tmp_path)
    generate_arch_health(data_dir)
    out_dir = tmp_path / "template"
    paths = generate_llms_manifests(project_dir, data_dir, out_dir, project_name="DemoPortal")

    llms_txt = paths["llms.txt"].read_text(encoding="utf-8")
    llms_full = paths["llms-full.txt"].read_text(encoding="utf-8")
    assert "# DemoPortal — Knowledge Portal" in llms_txt
    assert "/views/graph-studio.html" in llms_txt
    assert "--code-mode" in llms_txt
    assert "User Login Flow" in llms_full
    assert "Dependency Cycles" in llms_full
