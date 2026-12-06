"""scan/export write generated data only to the data dir, never into the UI dir or the repo tree."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from knowledge_portal.core.paths import resolve_ui_dir
from unit._helpers import REPO_ROOT


def _snapshot(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def _cli(*args: str, cwd: Path, env_extra: dict[str, str] | None = None):
    env = {k: v for k, v in os.environ.items() if k != "PORTAL_DATA_DIR"}
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "knowledge_portal.cli", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def test_scan_default_writes_to_project_dot_portal_and_not_ui(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(REPO_ROOT / "sample_project", proj, ignore=shutil.ignore_patterns(".portal"))
    before = _snapshot(resolve_ui_dir())
    res = _cli("scan", str(proj), cwd=tmp_path)
    assert res.returncode == 0, res.stderr
    assert (proj / ".portal" / "data" / "graph.json").is_file()
    assert (proj / ".portal" / "llms.txt").is_file() and (proj / ".portal" / "llms-full.txt").is_file()
    assert _snapshot(resolve_ui_dir()) == before


def test_data_dir_flag_env_and_output_alias(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(REPO_ROOT / "sample_project", proj, ignore=shutil.ignore_patterns(".portal"))
    flag = tmp_path / "flag" / "data"
    assert _cli("scan", str(proj), "--data-dir", str(flag), cwd=tmp_path).returncode == 0
    assert (flag / "graph.json").is_file() and (flag.parent / "llms.txt").is_file()
    alias = tmp_path / "alias"
    assert _cli("scan", str(proj), "--output", str(alias), cwd=tmp_path).returncode == 0
    assert (alias / "graph.json").is_file()
    envd = tmp_path / "env" / "data"
    assert _cli("scan", str(proj), cwd=tmp_path, env_extra={"PORTAL_DATA_DIR": str(envd)}).returncode == 0
    assert (envd / "graph.json").is_file()
    assert not (proj / ".portal").exists()
    bad = _cli("scan", str(proj), "--data-dir", str(flag), "--output", str(alias), cwd=tmp_path)
    assert bad.returncode != 0


def test_export_combines_ui_and_data(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(REPO_ROOT / "sample_project", proj, ignore=shutil.ignore_patterns(".portal"))
    out = tmp_path / "dist"
    assert _cli("export", str(proj), "--output", str(out), cwd=tmp_path).returncode == 0
    for rel in ("index.html", "dashboard.html", "data/graph.json", "data/graph_viz.js", "views/graph.html", ".nojekyll", "llms.txt"):
        assert (out / rel).is_file(), rel
    assert not (out / "__init__.py").exists()
    # reuse of an existing scan
    data = tmp_path / "scan" / "data"
    assert _cli("scan", str(proj), "--data-dir", str(data), "--static-js", cwd=tmp_path).returncode == 0
    out2 = tmp_path / "dist2"
    assert _cli("export", str(proj), "--output", str(out2), "--data-dir", str(data), cwd=tmp_path).returncode == 0
    assert (out2 / "data" / "graph.json").is_file() and (out2 / "dashboard.html").is_file()
