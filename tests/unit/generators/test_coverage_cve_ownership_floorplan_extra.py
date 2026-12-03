"""Additional behaviour tests: coverage ingestion, CVE ingestion, ownership/CODEOWNERS and floorplan generation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from knowledge_portal.generators.audit.coverage import analyze_coverage_reports
from knowledge_portal.generators.cve_ingestor import generate_cve_report
from knowledge_portal.generators.floorplan import (
    compile_floorplan_svg,
    generate_floorplan_from_yaml,
    generate_floorplan_html,
    get_default_architecture,
    parse_yaml_zero_dep,
)
from knowledge_portal.generators.ownership import generate_ownership_map, match_owners, parse_codeowners
from unit._helpers import _git


# ------------------------------------------------------------------------------------------------ coverage ----
def test_coverage_none_available(tmp_path):
    out = analyze_coverage_reports(tmp_path)
    assert out == {"available": False, "overall_pct": None, "files_measured": 0, "by_domain": [], "lowest_covered": []}


def test_coverage_xml_and_lcov_combined(tmp_path):
    (tmp_path / "coverage.xml").write_text(
        '<coverage><packages><package><classes>'
        '<class filename="app/a.py" line-rate="0.5"/>'
        '<class filename="app\\b.py" line-rate="1.0"/>'
        '<class filename="node_modules/x.py" line-rate="0.0"/>'
        '<class filename="" line-rate="0.2"/>'
        '<class filename="app/nolr.py"/>'
        "</classes></package></packages></coverage>",
        encoding="utf-8",
    )
    cov = tmp_path / "coverage"
    cov.mkdir()
    (cov / "lcov.info").write_text(
        "SF:src/ui/x.ts\nLF:10\nLH:5\nend_of_record\nSF:src/ui/empty.ts\nLF:0\nLH:0\nend_of_record\n", encoding="utf-8"
    )
    out = analyze_coverage_reports(tmp_path)
    assert out["available"] is True
    assert out["files_measured"] == 3
    assert out["overall_pct"] == round((50.0 + 100.0 + 50.0) / 3, 1)
    assert out["lowest_covered"][0]["coverage_pct"] == 50.0
    assert {d["files_measured"] for d in out["by_domain"]} <= {1, 2}
    assert all(p["path"] != "node_modules/x.py" for p in out["lowest_covered"])


def test_coverage_corrupt_reports_are_ignored(tmp_path):
    (tmp_path / "coverage.xml").write_text("<not xml", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "coverage.xml").write_text('<c><class filename="b/m.py" line-rate="abc"/></c>', encoding="utf-8")
    (tmp_path / "coverage").mkdir()
    (tmp_path / "coverage" / "lcov.info").write_text("SF:a.ts\nLF:zz\n", encoding="utf-8")
    assert analyze_coverage_reports(tmp_path)["available"] is False


# ------------------------------------------------------------------------------------------------ CVE --------
PIP = {"dependencies": [
    {"name": "requests", "version": "2.0.0", "vulns": [
        {"id": "PYSEC-1", "aliases": ["CVE-2024-0001"], "fix_versions": ["2.1.0"], "description": "bad " * 100},
        {"id": "PYSEC-2", "aliases": [], "fix_versions": [], "severity": "low"},
        "garbage"]},
    "junk", {"name": "ok", "version": "1", "vulns": []},
]}
NPM = {"vulnerabilities": {
    "lodash": {"severity": "high", "range": "<4.17.21", "fixAvailable": {"version": "4.17.21"},
               "via": [{"source": 1234, "title": "Prototype pollution", "severity": "critical"}, "transitive"]},
    "minimist": {"severity": "moderate", "fixAvailable": True, "via": ["lodash"]},
    "bad": "notadict",
}}
OSV = {"results": [{"packages": [{"package": {"name": "Django", "version": "3.0", "ecosystem": "PyPI"},
                                  "vulnerabilities": [{"id": "GHSA-x", "aliases": ["CVE-2023-9"], "summary": "sum",
                                                       "database_specific": {"severity": "HIGH"}}, "x"]}, "x"]}, "x"]}
TRIVY = {"Results": [{"Type": "alpine", "Vulnerabilities": [
    {"VulnerabilityID": "CVE-1-1", "PkgName": "openssl", "InstalledVersion": "1", "FixedVersion": "2", "Severity": "CRITICAL",
     "Title": "t"}, {"PkgName": "zlib"}, "x"]}, "x"]}


def test_cve_all_four_formats_with_sbom_correlation(tmp_path):
    proj, data = tmp_path / "p", tmp_path / "d"
    (proj / "reports").mkdir(parents=True)
    data.mkdir()
    (proj / "pip-audit.json").write_text(json.dumps(PIP), encoding="utf-8")
    (proj / "reports" / "npm-audit.json").write_text(json.dumps(NPM), encoding="utf-8")
    (proj / "osv-scanner.json").write_text(json.dumps(OSV), encoding="utf-8")
    (data / "trivy.json").write_text(json.dumps(TRIVY), encoding="utf-8")
    (data / "sbom.cdx.json").write_text(
        json.dumps({"components": [{"name": "Requests", "purl": "pkg:pypi/requests@2.0.0"}, {"name": "lodash"}, "x"]}),
        encoding="utf-8",
    )
    rep = generate_cve_report(proj, data)
    assert rep["available"] is True
    assert {s["tool"] for s in rep["sources"]} == {"pip-audit", "npm-audit", "osv-scanner", "trivy"}
    s = rep["summary"]
    assert s["total"] == len(rep["vulnerabilities"]) == 7
    assert s["critical"] >= 2 and s["sbom_correlated"] >= 2
    sev_order = [v["severity"] for v in rep["vulnerabilities"]]
    assert sev_order == sorted(sev_order, key=["CRITICAL", "HIGH", "MEDIUM", "LOW"].index)
    by_id = {v["id"]: v for v in rep["vulnerabilities"]}
    assert by_id["CVE-2024-0001"]["fixed_version"] == "2.1.0" and by_id["CVE-2024-0001"]["severity"] == "HIGH"
    assert len(by_id["CVE-2024-0001"]["summary"]) <= 240
    assert by_id["PYSEC-2"]["severity"] == "LOW" and by_id["PYSEC-2"]["fixed_version"] is None
    assert by_id["NPM-minimist"]["fixed_version"] == "available"
    assert by_id["CVE-1-1"]["ecosystem"] == "alpine"
    sbom = json.loads((data / "sbom.cdx.json").read_text(encoding="utf-8"))
    assert sbom["vulnerabilities"] and sbom["vulnerabilities"][0]["affects"]
    assert json.loads((data / "cve-report.json").read_text(encoding="utf-8"))["summary"] == s
    assert (data / "cve_report.js").read_text(encoding="utf-8").startswith("window.CVE_REPORT = ")


def test_cve_empty_dedup_and_bad_inputs(tmp_path):
    proj, data = tmp_path / "p", tmp_path / "d"
    proj.mkdir()
    rep = generate_cve_report(proj, data)
    assert rep["available"] is False and rep["summary"]["total"] == 0
    (proj / "pip-audit.json").write_text("{not json", encoding="utf-8")
    (proj / "npm-audit.json").write_text("[]", encoding="utf-8")
    (proj / "osv-scanner.json").write_text("[]", encoding="utf-8")
    (proj / "trivy.json").write_text('"str"', encoding="utf-8")
    rep = generate_cve_report(proj, data)
    assert rep["summary"]["total"] == 0 and len(rep["sources"]) == 3
    # list-shaped pip-audit + duplicate entries collapse
    dup = [{"name": "a", "version": "1", "vulns": [{"id": "CVE-9"}, {"id": "CVE-9"}]}]
    (proj / "pip-audit.json").write_text(json.dumps(dup), encoding="utf-8")
    (data / "sbom.cdx.json").write_text("{broken", encoding="utf-8")
    rep = generate_cve_report(proj, data)
    assert rep["summary"]["total"] == 1 and rep["summary"]["sbom_correlated"] == 0
    (data / "sbom.cdx.json").write_text("[]", encoding="utf-8")
    assert generate_cve_report(proj, data)["summary"]["sbom_correlated"] == 0


# ------------------------------------------------------------------------------------------------ ownership ---
def test_parse_codeowners_search_order_and_matching(tmp_path):
    assert parse_codeowners(tmp_path) == (None, [])
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "CODEOWNERS").write_text("# c\n\n*.md @docs\nonlyone\n", encoding="utf-8")
    assert parse_codeowners(tmp_path)[0] == "docs/CODEOWNERS"
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "CODEOWNERS").write_text(
        "* @everyone\n/backend/ @be-team @lead\n*.py @pythonistas\n/docs/ @doc\n", encoding="utf-8"
    )
    rel, rules = parse_codeowners(tmp_path)
    assert rel == ".github/CODEOWNERS" and len(rules) == 4
    assert match_owners("README.txt", rules) == ["@everyone"]
    assert match_owners("backend/x.txt", rules) == ["@be-team", "@lead"]
    assert match_owners("backend/x.py", rules) == ["@pythonistas"]  # last match wins
    assert match_owners("/sub/docs/a.txt", rules) == ["@doc"]
    assert match_owners("x", []) == []


@pytest.fixture
def git_project(tmp_path):
    repo = tmp_path / "repo"
    (repo / "backend" / "api").mkdir(parents=True)
    (repo / "frozen").mkdir()
    (repo / ".github").mkdir()
    (repo / ".github" / "CODEOWNERS").write_text("/backend/ @be\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "a@example.org")
    _git(repo, "config", "user.name", "Alice")
    for i in range(6):
        (repo / "backend" / "api" / f"m{i}.py").write_text(f"x = {i}\n", encoding="utf-8")
        (repo / "frozen" / f"f{i}.py").write_text("y = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    _git(repo, "config", "user.name", "Bob")
    (repo / "backend" / "api" / "m0.py").write_text("x = 99\n", encoding="utf-8")
    _git(repo, "commit", "-am", "bob")
    return repo


def test_ownership_map_from_git_history(git_project, tmp_path):
    out = generate_ownership_map(git_project, tmp_path / "data")
    assert out["git_available"] is True and out["codeowners_rules_count"] == 1
    doms = {d["domain"]: d for d in out["domains"]}
    assert "backend/api" in doms and not any("frozen" in d for d in doms)
    d = doms["backend/api"]
    assert d["codeowners"] == ["@be"] and d["unique_authors"] == 2 and d["bus_factor"] >= 1
    assert d["top_authors"][0]["author"] == "Alice"
    assert (tmp_path / "data" / "ownership.json").is_file()


def test_ownership_without_git_and_with_git_failure(tmp_path, monkeypatch):
    out = generate_ownership_map(tmp_path, tmp_path / "d1")
    assert out["git_available"] is False and out["domains"] == []
    (tmp_path / ".git").mkdir()

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("git", 10)

    monkeypatch.setattr(subprocess, "run", boom)
    assert generate_ownership_map(tmp_path, tmp_path / "d2")["git_available"] is False


# ------------------------------------------------------------------------------------------------ floorplan ---
YAML = """# arch
title: "Demo Arch"
description: 'desc'
layers:
  - id: edge
    name: Edge
    color: "#ff0000"
    services:
      - id: gw
        name: Gateway
        desc: Routes
        status: active
      - id: cdn
        name: CDN
        status: planned
  - id: core
    services:
      - id: api
        name: API
        desc: Core API
connections:
  - from: gw
    to: api
  - from: cdn
    to: gw
"""


def test_parse_yaml_fallback_parser(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_yaml(name, *a, **k):
        if name == "yaml":
            raise ImportError
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_yaml)
    arch = parse_yaml_zero_dep(YAML)
    assert arch["title"] == "Demo Arch" and arch["description"] == "desc"
    assert [layer["id"] for layer in arch["layers"]] == ["edge", "core"]
    assert arch["layers"][0]["color"] == "#ff0000" and arch["layers"][1]["color"] == "#38bdf8"
    assert arch["layers"][0]["services"][1]["status"] == "planned"
    assert arch["connections"] == [{"from": "gw", "to": "api"}, {"from": "cdn", "to": "gw"}]


def test_svg_and_html_generation(tmp_path):
    arch = parse_yaml_zero_dep(YAML)
    svg, coords = compile_floorplan_svg(arch)
    assert svg.lstrip().startswith("<") and "Gateway" in svg
    assert coords
    html = generate_floorplan_html(arch)
    assert "<html" in html.lower() and "Demo Arch" in html
    # empty layers fall back to the default architecture
    svg2, _ = compile_floorplan_svg({"layers": []})
    assert svg2 and get_default_architecture()["layers"]


def test_generate_from_yaml_json_and_missing(tmp_path):
    y = tmp_path / "a.yaml"
    y.write_text(YAML, encoding="utf-8")
    out = generate_floorplan_from_yaml(y, tmp_path / "o" / "f.html")
    assert out.is_file()
    j = tmp_path / "a.json"
    j.write_text(json.dumps({"title": "J", "layers": [{"id": "l", "name": "L", "color": "#000", "services": []}]}), encoding="utf-8")
    assert generate_floorplan_from_yaml(j, tmp_path / "o" / "j.html").is_file()
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    assert generate_floorplan_from_yaml(bad, tmp_path / "o" / "b.html").is_file()
    assert generate_floorplan_from_yaml(tmp_path / "missing.yaml", tmp_path / "o" / "m.html").is_file()
