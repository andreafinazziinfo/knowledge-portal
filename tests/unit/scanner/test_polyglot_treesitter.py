from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.scanner.treesitter import _try_treesitter_extract


def test_treesitter_helper_graceful_fallback():
    ok, nodes = _try_treesitter_extract("function hello() { return 1; }", "app.js", "javascript")
    assert isinstance(ok, bool)
    assert isinstance(nodes, list)


def test_polyglot_python_imports_and_domain_communities(tmp_path: Path):
    from knowledge_portal.scanner.polyglot import scan_polyglot_codebase

    repo = tmp_path / "sample_repo"
    (repo / "backend" / "api").mkdir(parents=True)
    (repo / "backend" / "services").mkdir(parents=True)
    (repo / "backend" / "services" / "auth.py").write_text("class AuthService:\n    pass\n", encoding="utf-8")
    (repo / "backend" / "api" / "routes.py").write_text(
        "from backend.services.auth import AuthService\ndef login():\n    return AuthService()\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    scan_polyglot_codebase(repo, out)
    g = json.loads((out / "graph.json").read_text(encoding="utf-8"))
    assert len(g["edges"]) >= 1
    assert any("backend/services/auth.py" in e["target"] for e in g["edges"])
    assert len(g["labels"]) >= 1
    assert (out / "graph_labels.js").exists()
