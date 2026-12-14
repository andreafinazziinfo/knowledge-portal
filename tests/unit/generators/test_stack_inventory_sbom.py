from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.stack_inventory import generate_stack_inventory


def test_stack_inventory_cyclonedx_sbom_and_licenses(tmp_path: Path):
    repo = tmp_path / "sbom_repo"
    out = tmp_path / "out" / "data"
    (repo / "node_modules" / "demo-pkg").mkdir(parents=True)
    (repo / "LICENSE").write_text("MIT License\nPermission is hereby granted, free of charge...", encoding="utf-8")
    (repo / "requirements.txt").write_text("fastapi==0.110.0\n", encoding="utf-8")
    (repo / "package.json").write_text(
        json.dumps({"name": "web", "license": "MIT", "dependencies": {"demo-pkg": "^1.2.3"}}),
        encoding="utf-8",
    )
    (repo / "node_modules" / "demo-pkg" / "package.json").write_text(
        json.dumps({"name": "demo-pkg", "version": "1.2.3", "license": "GPL-3.0"}),
        encoding="utf-8",
    )

    inv = generate_stack_inventory(repo, out)
    assert inv["project_license"] == "MIT"
    assert inv["summary"]["copyleft_count"] == 1
    assert inv["sbom_summary"]["bom_format"] == "CycloneDX"
    assert inv["sbom_summary"]["spec_version"] == "1.5"

    sbom_path = out / "sbom.cdx.json"
    assert sbom_path.exists()
    sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert len(sbom["components"]) == 2
