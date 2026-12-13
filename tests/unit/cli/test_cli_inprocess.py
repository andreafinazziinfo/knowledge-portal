"""In-process CLI tests: call ``knowledge_portal.cli.main`` with argv so coverage sees the code."""

from __future__ import annotations

import shutil
import json
import sys
from pathlib import Path

import pytest

from knowledge_portal.cli import main
from unit._helpers import REPO_ROOT


def run_cli(monkeypatch, *argv: str) -> int:
    """Invoke main(); return the exit code (0 when it returns normally)."""
    monkeypatch.setattr(sys, "argv", ["knowledge-portal", *argv])
    try:
        main()
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    return 0


def test_no_command_prints_help(monkeypatch, capsys, isolated_template):
    assert run_cli(monkeypatch) == 0
    assert "usage: knowledge-portal" in capsys.readouterr().out


def test_unknown_command_exits_2(monkeypatch, capsys):
    assert run_cli(monkeypatch, "nope") == 2
    assert "invalid choice" in capsys.readouterr().err


def test_help_exits_zero(monkeypatch, capsys):
    assert run_cli(monkeypatch, "scan", "--help") == 0
    assert "--output" in capsys.readouterr().out


def test_scan_writes_artifacts_and_reports(scan_env):
    data = scan_env["data"]
    graph = json.loads((data / "graph.json").read_text(encoding="utf-8"))
    assert graph["nodes"] and "edges" in graph
    assert (data / "views-manifest.json").is_file()
    assert (data / "arch-health.json").is_file()


def test_scan_classic_nocache_static_js(monkeypatch, capsys, tmp_path, isolated_template):
    out = tmp_path / "out"
    code = run_cli(
        monkeypatch, "scan", str(REPO_ROOT / "sample_project"), "-o", str(out),
        "--classic", "--no-cache", "--sequential", "--static-js", "-w", "1",
    )
    assert code == 0
    text = capsys.readouterr().out
    assert "Scan complete" in text and "Data written to" in text
    assert (out / "graph.json").is_file()


def test_scan_default_output_under_project_portal_dir(monkeypatch, tmp_path, isolated_template):
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    assert run_cli(monkeypatch, "scan", str(proj)) == 0
    assert (proj / ".portal" / "data" / "graph.json").is_file()
    assert not (isolated_template / "data").exists()  # the UI dir is never written


def test_export_creates_static_bundle(monkeypatch, tmp_path, isolated_template):
    out = tmp_path / "dist"
    code = run_cli(monkeypatch, "export", str(REPO_ROOT / "sample_project"), "-o", str(out), "-n", "demo")
    assert code == 0
    assert (out / "index.html").is_file()
    assert (out / "data" / "graph.json").is_file()


def test_floorplan_generates_html(monkeypatch, capsys, tmp_path, isolated_template):
    out = tmp_path / "fp.html"
    assert run_cli(monkeypatch, "floorplan", str(REPO_ROOT / "architecture.yaml"), "-o", str(out)) == 0
    assert out.is_file() and out.stat().st_size > 100
    assert "Floorplan generated" in capsys.readouterr().out


def test_floorplan_default_output(monkeypatch, tmp_path, isolated_template):
    proj = tmp_path / "fp_project"
    proj.mkdir()
    shutil.copy(REPO_ROOT / "architecture.yaml", proj / "architecture.yaml")
    assert run_cli(monkeypatch, "floorplan", str(proj / "architecture.yaml")) == 0
    assert (proj / ".portal" / "views" / "floorplan.html").is_file()
    assert not (isolated_template / "views" / "floorplan.html").exists()


def test_audit_clean_and_dirty(monkeypatch, tmp_path, capsys):
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.txt").write_text("nothing to see\n", encoding="utf-8")
    assert run_cli(monkeypatch, "audit", str(clean)) == 0
    dirty = tmp_path / "dirty"
    dirty.mkdir()
    (dirty / "leak.txt").write_text("-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n", encoding="utf-8")
    assert run_cli(monkeypatch, "audit", str(dirty)) == 1


def test_serve_invokes_run_server(monkeypatch, tmp_path, isolated_template):
    import knowledge_portal.http.lifecycle as server_mod

    calls: dict = {}
    monkeypatch.setattr(server_mod, "run_server", lambda **kw: calls.update(kw))
    assert run_cli(monkeypatch, "serve", "--host", "127.0.0.1", "-p", "18511", "-d", str(tmp_path)) == 0
    assert calls["host"] == "127.0.0.1" and calls["port"] == 18511
    assert Path(calls["project_dir"]) == tmp_path
    assert calls["data_dir"] is None  # resolved by the server: $PORTAL_DATA_DIR or <project>/.portal/data


def test_status_static_json_and_text(monkeypatch, capsys, scan_env):
    args = ("status", "--url", "http://127.0.0.1:1", "--data-dir", str(scan_env["data"]))
    assert run_cli(monkeypatch, *args, "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["live"] is False
    assert run_cli(monkeypatch, *args) == 0
    assert "[STATIC]" in capsys.readouterr().out


@pytest.mark.parametrize("qtype", ["search", "flow", "schema", "stack", "impact", "health", "context-pack", "api-catalog", "arch-diff"])
def test_query_every_type_emits_json(monkeypatch, capsys, scan_env, qtype):
    code = run_cli(
        monkeypatch, "query", "user", "--type", qtype, "--limit", "3",
        "--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]),
    )
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert isinstance(parsed, (dict, list))


def test_query_search_finds_user(monkeypatch, capsys, scan_env):
    run_cli(monkeypatch, "query", "user", "--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]))
    assert "user" in capsys.readouterr().out.lower()


def test_report_markdown_stdout_and_file(monkeypatch, capsys, scan_env, tmp_path):
    base = ("--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]))
    assert run_cli(monkeypatch, "report", *base) == 0
    assert capsys.readouterr().out.strip()
    out = tmp_path / "r.md"
    assert run_cli(monkeypatch, "report", "-f", "md", "-o", str(out), *base) == 0
    assert out.read_text(encoding="utf-8").strip()
    assert "Report written" in capsys.readouterr().out


def test_report_sarif(monkeypatch, capsys, scan_env, tmp_path):
    out = tmp_path / "r.sarif"
    code = run_cli(
        monkeypatch, "report", "-f", "sarif", "-o", str(out),
        "--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]),
    )
    assert code == 0
    sarif = json.loads(out.read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"


def test_report_without_prebuilt_health(monkeypatch, capsys, tmp_path, isolated_template):
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    data = tmp_path / "d"
    data.mkdir()
    (data / "graph.json").write_text(json.dumps({"nodes": [], "edges": []}), encoding="utf-8")
    assert run_cli(monkeypatch, "report", "--data-dir", str(data), "--dir", str(proj)) == 0
    assert capsys.readouterr().out.strip()


def test_gate_pass_and_fail(monkeypatch, capsys, scan_env):
    base = ("--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]))
    assert run_cli(monkeypatch, "gate", "--min-score", "0", *base) == 0
    assert "QUALITY GATE PASSED" in capsys.readouterr().out
    assert run_cli(monkeypatch, "gate", "--min-score", "101", *base) == 1
    out = capsys.readouterr().out
    assert "QUALITY GATE FAILED" in out and "   - " in out


def test_gate_with_rules_file(monkeypatch, capsys, data_copy, scan_env, tmp_path):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"rules": []}), encoding="utf-8")
    code = run_cli(
        monkeypatch, "gate", "--rules", str(rules), "--max-cycles", "100", "--max-critical", "1000",
        "--data-dir", str(data_copy), "--dir", str(scan_env["project"]),
    )
    assert code in (0, 1)
    assert "QUALITY GATE" in capsys.readouterr().out


def test_gate_computes_health_when_missing(monkeypatch, capsys, data_copy, scan_env):
    (data_copy / "arch-health.json").unlink()
    code = run_cli(monkeypatch, "gate", "--data-dir", str(data_copy), "--dir", str(scan_env["project"]))
    assert code == 0
    assert "PASSED" in capsys.readouterr().out


def test_pr_comment_invalid_base_exits_2(monkeypatch, capsys, scan_env):
    code = run_cli(
        monkeypatch, "pr-comment", "--base", "--output=/tmp/x",
        "--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]),
    )
    # argparse treats the leading dash as an option -> usage error
    assert code == 2


def test_pr_comment_rejects_option_like_ref(monkeypatch, capsys, scan_env):
    code = run_cli(
        monkeypatch, "pr-comment", "--base=-bad ref",
        "--data-dir", str(scan_env["data"]), "--dir", str(scan_env["project"]),
    )
    assert code == 2
    assert "Error:" in capsys.readouterr().err


def test_pr_comment_in_git_repo(monkeypatch, capsys, scan_env, tmp_path):
    from unit._helpers import _git, _init_sample_git_repo

    repo = _init_sample_git_repo(tmp_path / "repo")
    _git(repo, "checkout", "feat/stacked-a")
    code = run_cli(
        monkeypatch, "pr-comment", "--base", "main",
        "--data-dir", str(scan_env["data"]), "--dir", str(repo),
    )
    assert code == 0
    assert capsys.readouterr().out.strip()


def test_mcp_stdio_scripted(monkeypatch, capsys, scan_env, io_stdin):
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    io_stdin("\n".join(json.dumps(r) for r in reqs) + "\n\nnot json\n")
    code = run_cli(monkeypatch, "mcp", "--dir", str(scan_env["project"]), "--data-dir", str(scan_env["data"]))
    assert code == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]
    ids = [x.get("id") for x in lines]
    assert 1 in ids and 2 in ids
    assert any(x.get("error", {}).get("code") == -32700 for x in lines)


def test_mcp_stdio_code_mode(monkeypatch, capsys, scan_env, io_stdin):
    io_stdin(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}) + "\n")
    code = run_cli(monkeypatch, "mcp", "--code-mode", "--dir", str(scan_env["project"]), "--data-dir", str(scan_env["data"]))
    assert code == 0
    resp = json.loads(capsys.readouterr().out.splitlines()[0])
    assert len(resp["result"]["tools"]) == 2


@pytest.fixture
def io_stdin(monkeypatch):
    import io

    def _set(text: str) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))

    return _set
