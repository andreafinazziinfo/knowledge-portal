"""Run the whole generator suite over one polyglot full-stack fixture and assert on the key facts each finds."""

from __future__ import annotations

import json

import pytest

from knowledge_portal.cli import main as cli_main
from unit._stack_fixture import build_stack_project


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    root = tmp_path_factory.mktemp("stack_root")
    proj = build_stack_project(root / "stack")
    tpl = root / "template"
    tpl.mkdir()
    import sys

    import knowledge_portal.http.handler as server_mod

    original = server_mod.get_template_dir
    server_mod.get_template_dir = lambda: tpl
    old = sys.argv
    sys.argv = ["knowledge-portal", "scan", str(proj), "--output", str(root / "out"), "--sequential"]
    try:
        cli_main()
    finally:
        sys.argv = old
        server_mod.get_template_dir = original
    return {"project": proj, "out": root / "out"}


def _load(stack, name):
    return json.loads((stack["out"] / name).read_text(encoding="utf-8"))


def test_all_artifacts_written(stack):
    names = {p.name for p in stack["out"].glob("*.json")}
    assert {"graph.json", "async-topology.json", "vertical-slices.json", "iac-topology.json", "api-catalog.json",
            "call-graph.json", "git-dag.json", "module-cards.json", "test-oracle.json", "ownership.json"} <= names


def test_async_topology(stack):
    data = _load(stack, "async-topology.json")
    text = json.dumps(data)
    for needle in ("sync_users", "send_email", "sync-nightly", "events:user", "lock:sync", "/ws/live", "/api/stream"):
        assert needle in text, needle


def test_vertical_slices_link_frontend_to_backend(stack):
    data = _load(stack, "vertical-slices.json")
    text = json.dumps(data)
    assert "/api/users" in text and "UsersView" in text


def test_iac(stack):
    data = _load(stack, "iac-topology.json")
    text = json.dumps(data)
    for needle in ("DOCKER_ROOT_USER", "aws_s3_bucket", "Deployment", "redis"):
        assert needle in text, needle


def test_api_catalog_and_contracts(stack):
    cat = _load(stack, "api-catalog.json")
    assert {e["path"] for e in cat["endpoints"]} >= {"/api/users", "/api/orders/{order_id}"}
    contracts = _load(stack, "data-contracts.json")
    assert any(m["name"] == "UserOut" for m in contracts["pydantic_models"])


def test_git_ownership_and_adr(stack):
    dag = _load(stack, "git-dag.json")
    assert "feat/stacked-a" in json.dumps(dag)
    own = _load(stack, "ownership.json")
    assert own["codeowners_file"] == "CODEOWNERS" and own["git_available"] is True
    adr = _load(stack, "adr-graph.json")
    assert adr["total_adrs"] == 2


def test_health_and_quality(stack):
    health = _load(stack, "arch-health.json")
    assert 0 <= health["summary"]["health_score"] <= 100
    qt = _load(stack, "quality-telemetry.json")
    assert qt["available"] is True and qt["summary"]["junit_total"] == 1
    cfg = _load(stack, "config-matrix.json")
    assert "UNUSED_VAR" in json.dumps(cfg) and "SECRET_KEY" in json.dumps(cfg)
    ai = _load(stack, "agent-instructions-audit.json")
    assert "missing.py" in json.dumps(ai)


def test_cli_reads_the_scan(stack, monkeypatch, capsys):
    import sys

    for args in (["gate", "--min-score", "0"], ["report"], ["report", "-f", "sarif"], ["query", "users", "-t", "impact"],
                 ["query", "users", "-t", "context-pack"], ["query", "x", "-t", "flow"], ["pr-comment", "--base", "main"]):
        monkeypatch.setattr(sys, "argv", ["knowledge-portal", *args, "--data-dir", str(stack["out"]), "--dir", str(stack["project"])])
        try:
            cli_main()
        except SystemExit as exc:
            assert exc.code in (0, None, 2)
    assert capsys.readouterr().out.strip()
