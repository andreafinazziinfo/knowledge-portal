"""generate_stack_inventory over a multi-ecosystem project: deps, licences, compose, CI tooling, git remotes, mobile."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from knowledge_portal.generators.stack_inventory import generate_stack_inventory
from unit._helpers import _git


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _build(tmp_path) -> Path:
    p = tmp_path / "kitchen"
    _w(p, "LICENSE", "Apache License\nVersion 2.0")
    _w(p, "requirements.txt", "requests>=2.0  # http\nflask==2.0\n-r other.txt\ngit+https://x/y.git\n# only comment\n\nbad line here!\n")
    _w(p, "requirements-dev.txt", "pytest>=7\nrequests>=2.0\n")
    _w(p, "requirements-live.txt", "uvicorn~=0.20\n")
    _w(p, "node_modules/skipme/requirements.txt", "nope==1\n")
    _w(p, "pyproject.toml", '[project]\nname="x"\ndependencies = [\n  "httpx>=0.2",\n  "requests>=2.0",\n  "",\n  [x]\n]\n\n[tool.ruff]\n[tool.pytest.ini_options]\n[tool.coverage.run]\n')
    _w(p, "frontend/package.json", json.dumps({
        "license": "MIT", "dependencies": {"vue": "^3.0.0", "gpl-lib": "1.0.0", "weak": "1", "dict-lic": "1", "nolic": "1"},
        "devDependencies": {"vitest": "^1", "vite": "^5", "eslint": "^9", "playwright": "^1"}}))
    for name, lic in (("vue", "MIT"), ("gpl-lib", "GPL-3.0-only"), ("weak", "LGPL-2.1"), ("dict-lic", {"type": "BSD-3-Clause"})):
        _w(p, f"frontend/node_modules/{name}/package.json", json.dumps({"license": lic}))
    _w(p, "frontend/node_modules/nolic/package.json", "{broken")
    _w(p, "broken/package.json", "{nope")
    _w(p, "docker-compose.yml", "version: '3'\nservices:\n  web:\n    image: nginx:1\n  db:\n    build: .\n  # c\n  cache:\n    image: \"redis:7\"\n")
    _w(p, "docker-compose.prod.yaml", "services:\n  worker:\n    build: .\n")
    _w(p, ".github/workflows/ci.yml", "name: ci\n")
    _w(p, ".github/workflows/release.yaml", "name: rel\n")
    _w(p, ".pre-commit-config.yaml", "repos:\n- repo: gitleaks\n")
    _w(p, ".gitnexus/index", "x")
    _w(p, "alembic/env.py", "")
    _w(p, ".gitmodules", '[submodule "a"]\n\tpath = a\n\turl = https://example.org/a.git\n')
    _w(p, "app/src/main/AndroidManifest.xml",
       '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.example.app">'
       '<uses-permission android:name="android.permission.INTERNET"/>'
       '<uses-permission android:name="android.permission.INTERNET"/>'
       '<application android:usesCleartextTraffic="true" android:allowBackup="false">'
       '<activity android:name=".Main" android:exported="true"/><service android:name=".S"/></application></manifest>')
    _w(p, "app/build.gradle", 'android {\n namespace "org.example.ns"\n defaultConfig {\n applicationId "org.example.app"\n versionName "1.2"\n versionCode 7\n }\n'
                              ' buildTypes { release { minifyEnabled true } }\n}\ndependencies {\n  implementation "a:b:1"\n  api "c:d:2"\n  testImplementation "e:f:3"\n}\n')
    _git(p, "init", "-b", "main")
    _git(p, "remote", "add", "origin", "https://example.org/kitchen.git")
    return p


def test_inventory_all_sections(tmp_path):
    proj = _build(tmp_path)
    out = generate_stack_inventory(proj, tmp_path / "out")
    s = out["summary"]
    assert out["project_license"] == "Apache-2.0"
    py = {(d["name"], d["scope"]) for d in out["dependencies"] if d["ecosystem"].startswith("Python")}
    assert {("requests", "runtime"), ("flask", "runtime"), ("pytest", "dev"), ("requests", "dev"), ("uvicorn", "live"), ("httpx", "runtime")} <= py
    assert all(n != "nope" for n, _ in py) and not any(n.startswith("git") for n, _ in py)
    node = {d["name"]: d for d in out["dependencies"] if d["ecosystem"].startswith("Node")}
    assert node["gpl-lib"]["license_risk"] == "Copyleft" and node["weak"]["license_risk"] == "Weak-Copyleft"
    assert node["vue"]["license_risk"] == "Permissive" and node["dict-lic"]["license"] == "BSD-3-Clause"
    assert node["nolic"]["license"] == "Unknown" and node["vitest"]["scope"] == "dev"
    assert s["copyleft_count"] == 1 and s["licenses_detected"] >= 4
    svcs = {(d["name"], d["image"]) for d in out["docker_services"]}
    assert {("web", "nginx:1"), ("db", "custom-build"), ("cache", "redis:7"), ("worker", "custom-build")} <= svcs
    tools = {t["name"] for t in out["tools"]}
    assert {"GitHub Actions (ci)", "GitHub Actions (release)", "Ruff Linter/Formatter", "Pytest Runner", "Coverage.py",
            "Pre-Commit & Secret Hooks", "GitNexus MCP Index", "Alembic Migrations"} <= tools
    kinds = {(r["type"]) for r in out["repositories"]}
    assert kinds == {"git-remote", "submodule"}
    mm = out["mobile_manifest"]
    assert mm["package"] == "org.example.app" and mm["usesCleartextTraffic"] is True and mm["allowBackup"] is False
    assert mm["permissions"] == ["android.permission.INTERNET"] and mm["exported_components"] == ["activity:.Main"]
    assert mm["versionCode"] == 7 and mm["minifyEnabled"] is True and mm["dependencies_count"] == 3
    assert mm["security_findings"][0]["rule"] == "ANDROID_CLEARTEXT_TRAFFIC"
    sbom = json.loads((tmp_path / "out" / "sbom.cdx.json").read_text(encoding="utf-8"))
    assert sbom["specVersion"] == "1.5" and len(sbom["components"]) == s["total_dependencies"]
    assert any(c["purl"].startswith("pkg:npm/vue@3") for c in sbom["components"])
    assert any(c["scope"] == "optional" for c in sbom["components"])
    assert (tmp_path / "out" / "stack_ecosystem.js").is_file()


@pytest.mark.xfail(
    strict=True,
    reason="BUG: _scan_docker_services drops the last service when a top-level key (e.g. 'volumes:') follows it; "
    "the top-level branch resets current_svc without flushing it (knowledge_portal/generators/stack_inventory.py).",
)
def test_last_compose_service_before_top_level_key_is_kept(tmp_path):
    proj = tmp_path / "c"
    _w(proj, "docker-compose.yml", "services:\n  web:\n    image: nginx:1\n  cache:\n    image: redis:7\nvolumes:\n  data:\n")
    names = {d["name"] for d in generate_stack_inventory(proj, tmp_path / "o")["docker_services"]}
    assert names == {"web", "cache"}


def test_license_detection_variants(tmp_path):
    cases = {
        "MIT License\nPermission": "MIT", "GNU Affero General Public License": "AGPL-3.0", "GNU General Public License v3": "GPL-3.0",
        "BSD 3-clause": "BSD", "Something else": "Unknown",
    }
    for i, (text, want) in enumerate(cases.items()):
        proj = tmp_path / f"p{i}"
        _w(proj, "LICENSE", text)
        assert generate_stack_inventory(proj, tmp_path / f"o{i}")["project_license"] == want
    proj = tmp_path / "py"
    _w(proj, "pyproject.toml", 'license = { text = "MPL-2.0" }\n')
    assert generate_stack_inventory(proj, tmp_path / "o_py")["project_license"] == "MPL-2.0"
    proj = tmp_path / "js"
    _w(proj, "package.json", json.dumps({"license": "ISC"}))
    assert generate_stack_inventory(proj, tmp_path / "o_js")["project_license"] == "ISC"
    proj = tmp_path / "jsbad"
    _w(proj, "package.json", "{")
    assert generate_stack_inventory(proj, tmp_path / "o_jb")["project_license"] == "Unknown"


def test_gradle_only_and_bad_manifest(tmp_path):
    proj = tmp_path / "g"
    _w(proj, "build.gradle.kts", 'android { namespace = "org.x"\n versionName = "2" }\n')
    out = generate_stack_inventory(proj, tmp_path / "o")
    assert out["mobile_manifest"]["package"] == "org.x" and out["mobile_manifest"]["manifest_path"] is None
    proj2 = tmp_path / "g2"
    _w(proj2, "AndroidManifest.xml", "<broken")
    out2 = generate_stack_inventory(proj2, tmp_path / "o2")
    assert out2["summary"]["mobile_manifests_count"] == 1
    assert generate_stack_inventory(tmp_path / "empty_proj_dir_missing_ok", tmp_path / "o3")["mobile_manifest"] is None
