"""Helpers shared by several unit-test modules (moved verbatim from the old sprint-named files)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]  # tests/unit/_helpers.py -> repository root


def _git(cwd: Path, *args: str) -> None:
    git_bin = shutil.which("git")
    assert git_bin is not None, "git binary required for git_dag unit tests"
    subprocess.run(
        [git_bin, *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )


def _init_sample_git_repo(repo_dir: Path) -> Path:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.email", "dev@example.org")
    _git(repo_dir, "config", "user.name", "Test Developer")
    (repo_dir / "README.md").write_text("# Sample OSS Repo\n", encoding="utf-8")
    wf_dir = repo_dir / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "ci.yml").write_text(
        "name: Unit CI\non:\n  push:\n  pull_request:\njobs:\n  test:\n    runs-on: ubuntu-latest\n",
        encoding="utf-8",
    )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "chore: initial commit")
    _git(repo_dir, "checkout", "-b", "feat/stacked-a")
    (repo_dir / "module_a.py").write_text("def alpha() -> int:\n    return 1\n", encoding="utf-8")
    _git(repo_dir, "add", "module_a.py")
    _git(repo_dir, "commit", "-m", "feat: add module_a")
    _git(repo_dir, "checkout", "main")
    return repo_dir


def _seed_mini_project(root: Path) -> None:
    (root / "app").mkdir(parents=True, exist_ok=True)
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "frozen").mkdir(parents=True, exist_ok=True)
    (root / "app" / "main.py").write_text(
        '"""Entry module."""\nfrom app.service import compute\n\ndef run() -> int:\n    return compute(2)\n',
        encoding="utf-8",
    )
    (root / "app" / "service.py").write_text(
        '"""Service module."""\ndef compute(x: int) -> int:\n    return x * 2\n',
        encoding="utf-8",
    )
    (root / "docs" / "README.md").write_text("# Demo Architecture\nPortal freshness test.\n", encoding="utf-8")
    (root / "frozen" / "sealed.py").write_text("SECRET_SEAL = 1\n", encoding="utf-8")
    (root / ".env").write_text("DO_NOT_READ=1\n", encoding="utf-8")


def _make_sample_portal(tmp_path: Path) -> tuple[Path, Path]:
    project_dir = tmp_path / "proj"
    data_dir = tmp_path / "template" / "data"
    project_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (project_dir / "README.md").write_text("# Demo Project\nHello architecture.\n", encoding="utf-8")

    graph = {
        "nodes": [
            {"id": "ui_page", "label": "DashboardPage", "path": "frontend/views/dashboard.tsx", "type": "file", "loc": 120},
            {"id": "api_srv", "label": "ApiServer", "path": "backend/server.py", "type": "file", "loc": 620},
            {"id": "auth_mod", "label": "AuthService", "path": "backend/auth.py", "type": "file", "loc": 150},
            {"id": "db_repo", "label": "UserRepo", "path": "backend/db/users.py", "type": "file", "loc": 90},
            {"id": "orphan_util", "label": "UnusedHelper", "path": "backend/orphan.py", "type": "file", "loc": 30},
            {"id": "frozen_secret", "label": "FrozenCore", "path": "core/frozen/secret.py", "type": "file", "loc": 999},
        ],
        "edges": [
            {"source": "ui_page", "target": "api_srv", "relation": "calls"},
            {"source": "api_srv", "target": "auth_mod", "relation": "imports"},
            {"source": "auth_mod", "target": "api_srv", "relation": "imports"},  # cycle!
            {"source": "auth_mod", "target": "db_repo", "relation": "imports"},
            {"source": "ui_page", "target": "db_repo", "relation": "imports"},  # layer violation!
        ],
    }
    (data_dir / "graph.json").write_text(json.dumps(graph), encoding="utf-8")

    omni = {
        "entities": [
            {"title": "ApiServer", "category": "backend", "path": "backend/server.py", "subtitle": "Main HTTP server"},
            {"title": "AuthService", "category": "backend", "path": "backend/auth.py", "subtitle": "JWT authentication"},
            {"title": "UserRepo", "category": "db", "path": "backend/db/users.py", "subtitle": "SQLite user storage"},
        ]
    }
    (data_dir / "omni-search-index.json").write_text(json.dumps(omni), encoding="utf-8")

    flows = {
        "flows": [
            {"id": "flow_login", "name": "User Login Flow", "description": "ui_page -> api_srv -> auth_mod -> db_repo"}
        ]
    }
    (data_dir / "process-flows.json").write_text(json.dumps(flows), encoding="utf-8")
    return project_dir, data_dir


def read_view_source(path) -> str:
    """Return a view's HTML plus every local script it loads via ``<script src="js/...">``.

    Views keep no inline code (strict CSP), so content checks must look at the HTML and its scripts.
    """
    import re
    from pathlib import Path

    view = Path(path)
    html = view.read_text(encoding="utf-8")
    parts = [html]
    for src in re.findall(r'<script[^>]+src="(js/[^"?#]+)', html):
        js = view.parent / src
        if js.is_file():
            parts.append(js.read_text(encoding="utf-8"))
    return "\n".join(parts)
