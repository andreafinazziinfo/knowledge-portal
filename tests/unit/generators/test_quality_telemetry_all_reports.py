"""analyze_quality_telemetry ingesting every supported local report format (and tolerating broken ones)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from knowledge_portal.generators.quality_telemetry import analyze_quality_telemetry


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


JUNIT = (
    '<testsuites><testsuite name="s">'
    '<testcase classname="tests.test_a" name="ok" time="0.5"/>'
    '<testcase classname="tests.test_a" name="bad" time="1.5" file="tests/test_a.py"><failure message="boom">trace</failure></testcase>'
    '<testcase classname="tests.test_b" name="err" time="x"><error>kaboom</error></testcase>'
    '<testcase classname="tests.test_b" name="skip"><skipped/></testcase>'
    "</testsuite></testsuites>"
)


def _everything(root: Path) -> None:
    _w(root, "backend/coverage.xml", '<c><class filename="app/a.py" line-rate="0.8"/><class filename="node_modules/x.py" line-rate="0"/></c>')
    _w(root, "reports/coverage.xml", '<c><class filename="app/b.py" line-rate="0.4"/></c>')
    _w(root, "frontend/coverage/lcov.info", "SF:./src/x.ts\nLF:4\nLH:3\nend_of_record\n")
    _w(root, "junit.xml", JUNIT)
    _w(root, "reports/junit-extra.xml", "<testsuite><testcase name='a' classname='c'/></testsuite>")
    _w(root, "reports/test-results-bad.xml", "<not-xml")
    _w(root, "reports/test-results-empty.xml", "<other/>")
    _w(root, "ruff.json", json.dumps([
        {"code": "E501", "filename": "app/a.py", "location": {"row": 3}, "message": "long"},
        {"code": "F401", "filename": str(root).replace("\\", "/") + "/app/b.py", "location": {"row": 1}, "message": "unused"},
        {"filename": "", "message": "nocode"}, "junk"]))
    _w(root, "mypy.json", json.dumps([{"severity": "error", "file": "backend/a.py", "line": 2, "code": "attr-defined", "message": "m"},
                                       {"severity": "note", "file": "x", "message": "n"}]))
    _w(root, "backend/mypy.txt", "backend/a.py:10:5: error: Bad thing  [arg-type]\nb.py:1: error: no code\nb.py:2: note: skip\nSuccess: no issues found\n")
    _w(root, "reports/mypy-report.json", '{"severity": "error", "file": "z.py", "line": 1, "message": "jsonl"}\nnot json\n')
    _w(root, "frontend/vue-tsc.log", "src/a.ts(3,4): error TS2322: bad type\nsrc/b.vue:7:1 - error TS1005: expected\nsrc/c.ts(1,1): warning TS9999: w\nnoise\n")
    _w(root, "eslint.json", json.dumps([{"filePath": str(root) + "/src/a.js", "errorCount": 1, "warningCount": 1,
                                         "messages": [{"ruleId": "no-var", "severity": 2, "line": 3, "message": "m"},
                                                      {"ruleId": None, "severity": 1, "message": "w"}, "x"]}, "y"]))
    _w(root, "knip.json", json.dumps({"files": ["src/dead.ts", 3], "issues": [{"exports": [1, 2], "types": [3], "dependencies": [1], "devDependencies": [2]}, "x"]}))
    _w(root, "frontend/knip-report.json", json.dumps({"compilerOptions": {}}))
    _w(root, "vulture.json", json.dumps([{"filename": "app/a.py", "first_lineno": 4, "name": "unused", "confidence": 90, "message": "m"}, "x"]))
    _w(root, "deptry.json", json.dumps([{"error": {"code": "DEP001", "message": "missing"}, "module": "foo", "location": {"file": "app/a.py"}},
                                         {"code": "DEP002", "message": "unused", "file": "pyproject.toml"}, "x"]))


def test_all_report_types_parsed(tmp_path):
    proj = tmp_path / "p"
    _everything(proj)
    out = analyze_quality_telemetry(proj, tmp_path / "data")
    assert out["available"] is True
    s = out["summary"]
    assert s["coverage_pct"] is not None and s["coverage_domains"] >= 1
    j = out["junit"]
    assert (j["tests_total"], j["failures"], j["errors"], j["skipped"]) == (5, 1, 1, 1)
    assert j["slowest_tests"][0]["name"] == "bad" and {f["kind"] for f in j["failed_tests"]} == {"failure", "error"}
    assert s["junit_failed"] == 2
    assert out["ruff"]["total"] == 3 and out["ruff"]["by_code"]["E"] == 1
    assert all(not f["path"].startswith("/") for f in out["ruff"]["findings"])
    assert out["typecheck"]["mypy"]["total"] >= 3
    assert out["typecheck"]["tsc"]["total"] == 2 and out["typecheck"]["total_errors"] == out["typecheck"]["mypy"]["total"] + 2
    assert out["eslint"]["errors"] == 1 and out["eslint"]["warnings"] == 1 and out["eslint"]["by_rule"]["no-var"] == 1
    assert out["knip"]["unused_files"] == 1 and out["knip"]["unused_exports"] == 3 and out["knip"]["unused_deps"] == 2
    assert out["vulture"]["total"] == 1 and out["deptry"]["by_code"]["DEP001"] == 1 and out["deptry"]["total"] == 2
    assert len(out["sources_found"]) == s["sources_count"]
    assert json.loads((tmp_path / "data" / "quality-telemetry.json").read_text(encoding="utf-8"))["summary"] == s


@pytest.mark.xfail(
    strict=True,
    reason="BUG: _parse_deptry reports flat-format items ({'code': ..., 'message': ...}) with code 'None' because "
    "`err = item.get('error') or {}` is always a dict, so the flat fallback branch is unreachable.",
)
def test_deptry_flat_format_keeps_its_code(tmp_path):
    _w(tmp_path, "deptry.json", json.dumps([{"code": "DEP002", "message": "unused", "file": "pyproject.toml"}]))
    assert analyze_quality_telemetry(tmp_path)["deptry"]["by_code"] == {"DEP002": 1}


def test_nothing_available(tmp_path):
    out = analyze_quality_telemetry(tmp_path)
    assert out["available"] is False and out["summary"]["sources_count"] == 0
    assert out["coverage"]["available"] is False and out["junit"]["pass_rate_pct"] is None
    assert not (tmp_path / "quality-telemetry.json").exists()


def test_corrupt_reports_do_not_break(tmp_path):
    for name in ("ruff.json", "eslint.json", "knip.json", "vulture.json", "deptry.json", "mypy.json"):
        _w(tmp_path, name, "{broken")
    _w(tmp_path, "coverage.xml", "<bad")
    _w(tmp_path, "coverage/lcov.info", "SF:a.ts\nLF:x\n")
    _w(tmp_path, "tsc-report.txt", "garbage only")
    out = analyze_quality_telemetry(tmp_path)
    assert out["summary"]["ruff_issues"] == 0 and out["summary"]["mypy_errors"] == 0
    assert out["typecheck"]["tsc"]["available"] is True and out["typecheck"]["tsc"]["total"] == 0
