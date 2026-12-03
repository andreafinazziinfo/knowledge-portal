"""generate_sarif_findings: tool detection, severity normalisation and tolerance of malformed SARIF."""

from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.sarif_ingestor import generate_sarif_findings


def _sarif(tool: str, results: list, rules: list | None = None) -> str:
    return json.dumps({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": tool, "rules": rules or []}}, "results": results}]})


def _res(rule, level="", line=3, uri="./src/a.py", **props):
    r = {"ruleId": rule, "message": {"text": "m " + rule}, "level": level,
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}, "region": {"startLine": line}}}]}
    if props:
        r["properties"] = props
    return r


def test_severity_and_tool_normalisation(tmp_path):
    proj = tmp_path / "p"
    (proj / "reports").mkdir(parents=True)
    (proj / "semgrep.sarif").write_text(_sarif("Semgrep OSS", [
        _res("r.crit", "error", **{"security-severity": "9.5"}), _res("r.high", "error", **{"security-severity": "7.5"}),
        _res("r.med", "note", **{"security-severity": "5"}), _res("r.low", "error", **{"security-severity": "1"}),
        _res("r.bad", "warning", **{"security-severity": "x"}), _res("r.err", "error"), _res("r.crit2", "critical"),
        _res("r.note", "note"), _res("r.none", ""), _res("r.rule", "", line="zz"),
        {"ruleId": "r.nolocs", "message": "plain string"}, "junk"],
        rules=[{"id": "r.rule", "properties": {"security-severity": "8.0"}}, "junk"]), encoding="utf-8")
    (proj / "reports" / "scan.sarif.json").write_text(_sarif("", [_res("x.1", "warning")]), encoding="utf-8")
    (proj / "reports" / "weird.sarif").write_text(_sarif("MyCustomTool-That-Has-A-Very-Long-Name-Over-32-Chars", [_res("c.1", "note")]), encoding="utf-8")
    (proj / "broken.sarif").write_text("{nope", encoding="utf-8")
    (proj / "notruns.sarif").write_text("{}", encoding="utf-8")
    out = generate_sarif_findings(proj, tmp_path / "data")
    s = out["summary"]
    assert s["available"] is True and s["sources_count"] == 3
    sev = {f["rule_id"]: f["severity"] for f in out["findings"]}
    assert sev["r.crit"] == "CRITICAL" and sev["r.high"] == "HIGH" and sev["r.med"] == "MEDIUM" and sev["r.low"] == "LOW"
    assert sev["r.bad"] == "MEDIUM" and sev["r.err"] == "HIGH" and sev["r.crit2"] == "CRITICAL"
    assert sev["r.note"] == "LOW" and sev["r.none"] == "INFO" and sev["r.rule"] == "HIGH"
    assert [f["severity"] for f in out["findings"]] == sorted((f["severity"] for f in out["findings"]), key=["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"].index)
    assert s["by_tool"]["semgrep"] >= 10 and "scan.sarif" in s["by_tool"]
    assert any(len(t) <= 32 for t in s["by_tool"])
    first = [f for f in out["findings"] if f["rule_id"] == "r.crit"][0]
    assert first["path"] == "src/a.py" and first["line"] == 3
    assert [f for f in out["findings"] if f["rule_id"] == "r.rule"][0]["line"] == 1
    assert (tmp_path / "data" / "sarif_findings.js").is_file()


def test_no_sarif_files(tmp_path):
    out = generate_sarif_findings(tmp_path / "nothing", tmp_path / "d")
    assert out["available"] is False and out["findings"] == []
