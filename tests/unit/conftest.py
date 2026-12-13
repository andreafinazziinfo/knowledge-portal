"""Shared fixtures: a scanned copy of sample_project and an isolated template dir.

Everything is written below pytest tmp dirs; the repository's own ``template/`` is never touched.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from unit._helpers import REPO_ROOT


@pytest.fixture(scope="session")
def scan_env(tmp_path_factory) -> dict:
    """Run a real ``scan`` once per session against a private copy of sample_project."""
    from knowledge_portal.cli import main

    root = tmp_path_factory.mktemp("scan_env")
    project = root / "sample_project"
    shutil.copytree(REPO_ROOT / "sample_project", project)
    template = root / "template"
    template.mkdir()
    out = root / "data"

    import knowledge_portal.http.handler as server_mod

    original = server_mod.get_template_dir
    server_mod.get_template_dir = lambda: template
    try:
        import sys

        old_argv = sys.argv
        sys.argv = ["knowledge-portal", "scan", str(project), "--output", str(out), "--sequential"]
        try:
            main()
        finally:
            sys.argv = old_argv
    finally:
        server_mod.get_template_dir = original
    return {"project": project, "data": out, "template": template}


@pytest.fixture
def isolated_template(tmp_path, monkeypatch) -> Path:
    """Point the UI directory at a tiny tmp copy so CLI commands never touch the packaged UI.

    Generated data goes to ``<project>/.portal/`` (see knowledge_portal.core.paths), so this
    fixture only isolates the read-only UI side; PORTAL_DATA_DIR is cleared for determinism.
    """
    import knowledge_portal.http.handler as server_mod

    import knowledge_portal.exporter.static_export as export_mod

    template = tmp_path / "template"
    (template / "views").mkdir(parents=True)
    (template / "dashboard.html").write_text("<html><body>portal</body></html>", encoding="utf-8")
    monkeypatch.delenv("PORTAL_DATA_DIR", raising=False)
    monkeypatch.setattr(server_mod, "get_template_dir", lambda: template)
    monkeypatch.setattr(export_mod, "resolve_ui_dir", lambda: template)
    return template


@pytest.fixture
def data_copy(scan_env, tmp_path) -> Path:
    """A private copy of the scanned data dir that a test may mutate."""
    dst = tmp_path / "data"
    shutil.copytree(scan_env["data"], dst)
    return dst
