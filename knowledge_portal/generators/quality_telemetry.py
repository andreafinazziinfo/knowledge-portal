"""
Knowledge Portal — Unified Quality Telemetry Ingestor (ADR-080 P1.2).
100% Python stdlib zero-dependency, 100% air-gapped local artifact ingestor:
- Coverage aggregation per domain from coverage.xml (pytest-cov) and lcov.info (Vitest/Jest)
- Optional local CI artifact ingestion (zero-crash if absent):
  * JUnit XML (junit*.xml, test-results*.xml, pytest-junit*.xml)
  * Ruff JSON (ruff-report.json, ruff.json)
  * Mypy JSON / text (mypy-report.json, mypy.txt)
  * Vue-TSC / TSC output (tsc-report.txt, typecheck.log, vue-tsc.log)

Outputs `data/quality-telemetry.json` and embeds into `arch-health.json` (`health_v4.quality_telemetry`).
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)

_IGNORE_PARTS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "dev-dist",
        "build",
        ".venv",
        "venv",
        "__pycache__",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        "frozen",
    }
)

_MYPY_LINE_RE = re.compile(r"^([^:\s][^:]*):(\d+)(?::(\d+))?:\s*(error|warning|note):\s*(.+?)(?:\s+\[([^\]]+)\])?$")
_TSC_PAREN_RE = re.compile(r"^([^\s(][^(]*)\((\d+),(\d+)\):\s*(error|warning)\s+(TS\d+):\s*(.+)$")
_TSC_COLON_RE = re.compile(r"^([^\s:][^:]*):(\d+):(\d+)\s*-\s*(error|warning)\s+(TS\d+):\s*(.+)$")


def _is_ignored(rel: str) -> bool:
    """True when the path should be ignored by telemetry parsing."""
    parts = [p.lower() for p in rel.replace("\\", "/").split("/") if p]
    return any(p in _IGNORE_PARTS for p in parts)


def _domain_bucket(rel: str) -> str:
    """Domain bucket (first two or three path segments) of a path."""
    parts = [p for p in rel.replace("\\", "/").lstrip("./").split("/") if p]
    if not parts:
        return "root"
    if len(parts) >= 3 and parts[0] in ("backend", "frontend", "src", "packages"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}" if parts[1] in ("app", "src") else f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _ingest_cobertura_xml(cand: Path, project_dir: Path, files_cov: dict[str, float], sources: list[str]) -> None:
    """Add per-file line rates of a Cobertura ``coverage.xml`` to ``files_cov`` (and record it in ``sources``)."""
    try:
        tree = ET.parse(cand)  # nosec B314  # noqa: S314  # local report file from the scanned project
        matched = 0
        for cls in tree.getroot().findall(".//class"):
            fn = cls.attrib.get("filename", "")
            rate = cls.attrib.get("line-rate")
            if fn and rate is not None and not _is_ignored(fn):
                norm_fn = fn.replace("\\", "/").lstrip("./")
                if cand.parent.name == "backend" and not norm_fn.startswith("backend/"):
                    norm_fn = f"backend/{norm_fn}"
                files_cov[norm_fn] = round(float(rate) * 100.0, 1)
                matched += 1
        if matched > 0:
            sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
    except (OSError, ET.ParseError, ValueError) as exc:
        logger.debug("skip coverage xml %s: %s", cand, exc)


def _ingest_lcov_file(cand: Path, project_dir: Path, files_cov: dict[str, float], sources: list[str]) -> None:
    """Add per-file line coverage of an ``lcov.info`` to ``files_cov`` (and record it in ``sources``)."""
    try:
        cur_f = ""
        lf = lh = 0
        matched = 0
        for line in cand.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("SF:"):
                cur_f = line[3:].strip().replace("\\", "/").lstrip("./")
                lf = lh = 0
            elif line.startswith("LF:"):
                lf = int(line[3:] or 0)
            elif line.startswith("LH:"):
                lh = int(line[3:] or 0)
            elif line == "end_of_record" and cur_f and lf > 0 and not _is_ignored(cur_f):
                norm_fn = cur_f
                if "frontend" in cand.parts and not norm_fn.startswith("frontend/"):
                    norm_fn = f"frontend/{norm_fn}"
                files_cov[norm_fn] = round(100.0 * lh / lf, 1)
                matched += 1
        if matched > 0:
            sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
    except (OSError, ValueError) as exc:
        logger.debug("skip lcov file %s: %s", cand, exc)


def _parse_coverage_by_domain(project_dir: Path) -> dict[str, Any]:
    """Parse coverage XML/lcov reports into per-domain and per-file coverage."""
    files_cov: dict[str, float] = {}
    sources: list[str] = []

    cov_xml_cands = [
        project_dir / "coverage.xml",
        project_dir / "backend" / "coverage.xml",
        project_dir / "reports" / "coverage.xml",
    ]
    for cand in cov_xml_cands:
        if cand.exists() and cand.is_file():
            _ingest_cobertura_xml(cand, project_dir, files_cov, sources)

    lcov_cands = [
        project_dir / "coverage" / "lcov.info",
        project_dir / "frontend" / "coverage" / "lcov.info",
        project_dir / "reports" / "lcov.info",
    ]
    for cand in lcov_cands:
        if cand.exists() and cand.is_file():
            _ingest_lcov_file(cand, project_dir, files_cov, sources)

    if not files_cov:
        return {
            "available": False,
            "overall_pct": None,
            "files_measured": 0,
            "sources": [],
            "by_domain": [],
            "lowest_covered": [],
        }

    dom_vals: dict[str, list[float]] = defaultdict(list)
    for fpath, pct in files_cov.items():
        dom_vals[_domain_bucket(fpath)].append(pct)

    by_domain = [
        {
            "domain": dom,
            "coverage_pct": round(sum(vals) / len(vals), 1),
            "files_measured": len(vals),
        }
        for dom, vals in sorted(dom_vals.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    overall = round(sum(files_cov.values()) / len(files_cov), 1)
    lowest = [{"path": p, "coverage_pct": pct} for p, pct in sorted(files_cov.items(), key=lambda kv: kv[1])[:20]]
    return {
        "available": True,
        "overall_pct": overall,
        "files_measured": len(files_cov),
        "sources": sorted(set(sources)),
        "by_domain": by_domain[:30],
        "lowest_covered": lowest,
    }


def _find_candidate_files(project_dir: Path, patterns: tuple[str, ...]) -> list[Path]:
    """Report files matching the patterns in the usual report directories."""
    found: list[Path] = []
    seen: set[Path] = set()
    search_dirs = [
        project_dir,
        project_dir / "reports",
        project_dir / "test-results",
        project_dir / "backend",
        project_dir / "backend" / "reports",
        project_dir / "frontend",
        project_dir / "frontend" / "reports",
    ]
    for sdir in search_dirs:
        if not sdir.exists() or not sdir.is_dir():
            continue
        for pat in patterns:
            for p in sorted(sdir.glob(pat)):
                if p.is_file() and p not in seen:
                    seen.add(p)
                    found.append(p)
    return found


def _parse_junit_reports(project_dir: Path) -> dict[str, Any]:
    """Parse JUnit XML reports into test counts, durations and failures."""
    cands = _find_candidate_files(project_dir, ("junit*.xml", "test-results*.xml", "pytest-junit*.xml"))
    sources: list[str] = []
    tests_total = 0
    failures = 0
    errors = 0
    skipped = 0
    duration_sec = 0.0
    all_cases: list[dict[str, Any]] = []
    failed_cases: list[dict[str, Any]] = []

    for cand in cands:
        try:
            tree = ET.parse(cand)  # nosec B314  # noqa: S314  # local report file from the scanned project
            root = tree.getroot()
        except (OSError, ET.ParseError) as exc:
            logger.debug("skip junit xml %s: %s", cand, exc)
            continue
        testcases = root.findall(".//testcase")
        if not testcases and root.tag not in ("testsuite", "testsuites"):
            continue
        rel = str(cand.relative_to(project_dir)).replace("\\", "/")
        sources.append(rel)

        for tc in testcases:
            tests_total += 1
            t_sec = 0.0
            try:
                t_sec = float(tc.attrib.get("time", "0") or 0.0)
            except ValueError:
                t_sec = 0.0
            duration_sec += t_sec
            name = tc.attrib.get("name", "unknown")
            cls = tc.attrib.get("classname", "")
            tfile = tc.attrib.get("file", "") or cls.replace(".", "/")
            all_cases.append(
                {
                    "name": name,
                    "classname": cls,
                    "file": tfile,
                    "time_sec": round(t_sec, 3),
                    "source": rel,
                }
            )
            fail_el = tc.find("failure")
            err_el = tc.find("error")
            skip_el = tc.find("skipped")
            if fail_el is not None:
                failures += 1
                failed_cases.append(
                    {
                        "name": name,
                        "classname": cls,
                        "file": tfile,
                        "kind": "failure",
                        "message": (fail_el.attrib.get("message") or (fail_el.text or ""))[:180].strip(),
                    }
                )
            elif err_el is not None:
                errors += 1
                failed_cases.append(
                    {
                        "name": name,
                        "classname": cls,
                        "file": tfile,
                        "kind": "error",
                        "message": (err_el.attrib.get("message") or (err_el.text or ""))[:180].strip(),
                    }
                )
            elif skip_el is not None:
                skipped += 1

    if not sources:
        return {
            "available": False,
            "sources": [],
            "tests_total": 0,
            "passed": 0,
            "failures": 0,
            "errors": 0,
            "skipped": 0,
            "pass_rate_pct": None,
            "duration_sec": 0.0,
            "slowest_tests": [],
            "failed_tests": [],
        }

    passed = max(0, tests_total - failures - errors - skipped)
    pass_rate = round(100.0 * passed / tests_total, 1) if tests_total > 0 else 100.0
    all_cases.sort(key=lambda c: -float(c["time_sec"]))
    return {
        "available": True,
        "sources": sources,
        "tests_total": tests_total,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "pass_rate_pct": pass_rate,
        "duration_sec": round(duration_sec, 2),
        "slowest_tests": all_cases[:10],
        "failed_tests": failed_cases[:25],
    }


def _parse_ruff_reports(project_dir: Path) -> dict[str, Any]:
    """Parse ruff JSON reports into counts by rule and file."""
    cands = _find_candidate_files(project_dir, ("ruff-report.json", "ruff.json"))
    sources: list[str] = []
    by_code: Counter[str] = Counter()
    by_file: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []

    for cand in cands:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        if not isinstance(raw, list):
            continue
        sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
        for item in raw:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "RUFF")
            fname = str(item.get("filename") or "").replace("\\", "/")
            if str(project_dir).replace("\\", "/") in fname:
                fname = fname.split(str(project_dir).replace("\\", "/"), 1)[-1].lstrip("/")
            loc = item.get("location") or {}
            line = int(loc.get("row", 1) or 1)
            msg = str(item.get("message") or "")[:180]
            prefix = re.match(r"([A-Z]+)", code)
            by_code[prefix.group(1) if prefix else code] += 1
            if fname:
                by_file[fname] += 1
            if len(findings) < 50:
                findings.append(
                    {
                        "code": code,
                        "path": fname,
                        "line": line,
                        "message": msg,
                    }
                )

    if not sources:
        return {"available": False, "sources": [], "total": 0, "by_code": {}, "top_files": [], "findings": []}
    return {
        "available": True,
        "sources": sources,
        "total": sum(by_code.values()),
        "by_code": dict(by_code.most_common(15)),
        "top_files": [{"path": p, "count": c} for p, c in by_file.most_common(10)],
        "findings": findings,
    }


@dataclass
class _MypyAcc:
    """Accumulates mypy errors across report files."""

    total: int = 0
    by_domain: Counter[str] = field(default_factory=Counter)
    by_code: Counter[str] = field(default_factory=Counter)
    findings: list[dict[str, Any]] = field(default_factory=list)

    def add(self, path: str, line: int, code: str, message: str) -> None:
        """Count one error and keep the first 50 as findings."""
        self.total += 1
        self.by_domain[_domain_bucket(path)] += 1
        self.by_code[code] += 1
        if len(self.findings) < 50:
            self.findings.append({"path": path, "line": line, "code": code, "message": message[:180]})


def _mypy_json_items(text: str, rel: str) -> list[dict[str, Any]]:
    """Objects of a mypy JSON report (array) or JSON-lines output."""
    try:
        loaded = json.loads(text)
    except ValueError as exc:
        logger.debug("%s is not a JSON array, trying JSON lines: %s", rel, exc)
    else:
        return [x for x in loaded if isinstance(x, dict)] if isinstance(loaded, list) else []
    items: list[dict[str, Any]] = []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                obj = json.loads(ln)
            except ValueError as line_exc:
                logger.debug("skip invalid JSON line in %s: %s", rel, line_exc)
                continue
            if isinstance(obj, dict):
                items.append(obj)
    return items


def _parse_mypy_json(text: str, rel: str, acc: _MypyAcc) -> bool:
    """Feed a JSON mypy report into ``acc``; True when the file is a recognizable report."""
    items = _mypy_json_items(text, rel)
    for item in items:
        if str(item.get("severity", "error")).lower() != "error":
            continue
        acc.add(
            str(item.get("file", "")).replace("\\", "/"),
            int(item.get("line", 1) or 1),
            str(item.get("code") or "mypy"),
            str(item.get("message", "")),
        )
    return bool(items) or text.strip() in ("[]", "")


def _parse_mypy_text(text: str, acc: _MypyAcc) -> bool:
    """Feed plain-text mypy output into ``acc``; True when it contains errors or the success line."""
    parsed_any = False
    for ln in text.splitlines():
        m = _MYPY_LINE_RE.match(ln.strip())
        if not m:
            continue
        fp, line_s, _col, sev, msg, code = m.groups()
        if sev != "error":
            continue
        parsed_any = True
        acc.add(fp.replace("\\", "/"), int(line_s), code or "mypy", msg.strip())
    return parsed_any or "Success: no issues found" in text


def _parse_mypy_reports(project_dir: Path) -> dict[str, Any]:
    """Parse mypy JSON or text reports into error counts by domain and code."""
    cands = _find_candidate_files(project_dir, ("mypy-report.json", "mypy.json", "mypy-report.txt", "mypy.txt"))
    sources: list[str] = []
    acc = _MypyAcc()

    for cand in cands:
        try:
            text = cand.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        rel = str(cand.relative_to(project_dir)).replace("\\", "/")
        parsed_any = _parse_mypy_json(text, rel, acc) if cand.suffix == ".json" else _parse_mypy_text(text, acc)
        if parsed_any:
            sources.append(rel)

    if not sources:
        return {"available": False, "sources": [], "total": 0, "by_domain": {}, "by_code": {}, "findings": []}
    return {
        "available": True,
        "sources": sources,
        "total": acc.total,
        "by_domain": dict(acc.by_domain.most_common(15)),
        "by_code": dict(acc.by_code.most_common(15)),
        "findings": acc.findings,
    }


def _parse_tsc_reports(project_dir: Path) -> dict[str, Any]:
    """Parse tsc text reports into error counts by domain and code."""
    cands = _find_candidate_files(project_dir, ("tsc-report.txt", "typecheck.log", "vue-tsc.log", "vue-tsc-report.txt"))
    sources: list[str] = []
    by_code: Counter[str] = Counter()
    by_domain: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []
    total = 0

    for cand in cands:
        try:
            text = cand.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        rel = str(cand.relative_to(project_dir)).replace("\\", "/")
        sources.append(rel)
        for ln in text.splitlines():
            s = ln.strip()
            m = _TSC_PAREN_RE.match(s) or _TSC_COLON_RE.match(s)
            if not m:
                continue
            fp, line_s, _col, sev, code, msg = m.groups()
            if sev != "error":
                continue
            total += 1
            fp_norm = fp.replace("\\", "/")
            by_code[code] += 1
            by_domain[_domain_bucket(fp_norm)] += 1
            if len(findings) < 50:
                findings.append(
                    {
                        "path": fp_norm,
                        "line": int(line_s),
                        "code": code,
                        "message": msg.strip()[:180],
                    }
                )

    if not sources:
        return {"available": False, "sources": [], "total": 0, "by_domain": {}, "by_code": {}, "findings": []}
    return {
        "available": True,
        "sources": sources,
        "total": total,
        "by_domain": dict(by_domain.most_common(15)),
        "by_code": dict(by_code.most_common(15)),
        "findings": findings,
    }


def _parse_eslint(project_dir: Path) -> dict[str, Any]:
    """Parse optional ESLint JSON reports (eslint-report.json / eslint.json)."""
    cands = _find_candidate_files(project_dir, ("eslint-report.json", "eslint.json"))
    sources: list[str] = []
    errors = 0
    warnings = 0
    by_rule: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []

    for cand in cands:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        if not isinstance(raw, list):
            continue
        sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            fp = str(entry.get("filePath") or "").replace("\\", "/")
            pstr = str(project_dir).replace("\\", "/")
            if pstr in fp:
                fp = fp.split(pstr, 1)[-1].lstrip("/")
            errors += int(entry.get("errorCount", 0) or 0)
            warnings += int(entry.get("warningCount", 0) or 0)
            for msg in entry.get("messages") or []:
                if not isinstance(msg, dict):
                    continue
                rule = str(msg.get("ruleId") or "eslint")
                sev = "error" if int(msg.get("severity", 1) or 1) >= 2 else "warning"
                by_rule[rule] += 1
                if len(findings) < 50:
                    findings.append(
                        {
                            "path": fp,
                            "line": int(msg.get("line", 1) or 1),
                            "severity": sev,
                            "rule": rule,
                            "message": str(msg.get("message") or "")[:180],
                        }
                    )

    if not sources:
        return {
            "available": False,
            "sources": [],
            "total": 0,
            "errors": 0,
            "warnings": 0,
            "by_rule": {},
            "findings": [],
        }
    return {
        "available": True,
        "sources": sources,
        "total": errors + warnings,
        "errors": errors,
        "warnings": warnings,
        "by_rule": dict(by_rule.most_common(15)),
        "findings": findings,
    }


def _parse_knip(project_dir: Path) -> dict[str, Any]:
    """Parse optional Knip JSON reports (knip-report.json / knip.json) for unused TS/Vue files/exports/deps."""
    cands = _find_candidate_files(project_dir, ("knip-report.json", "knip.json"))
    sources: list[str] = []
    unused_files: list[str] = []
    unused_exports = 0
    unused_deps = 0

    for cand in cands:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        if not isinstance(raw, dict):
            continue
        # Skip knip config files that lack report keys
        if "files" not in raw and "issues" not in raw:
            continue
        sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
        unused_files.extend(f for f in raw.get("files") or [] if isinstance(f, str))
        for issue in raw.get("issues") or []:
            if not isinstance(issue, dict):
                continue
            unused_exports += len(issue.get("exports") or []) + len(issue.get("types") or [])
            unused_deps += len(issue.get("dependencies") or []) + len(issue.get("devDependencies") or [])

    if not sources:
        return {
            "available": False,
            "sources": [],
            "total": 0,
            "unused_files": 0,
            "unused_exports": 0,
            "unused_deps": 0,
            "sample_files": [],
        }
    return {
        "available": True,
        "sources": sources,
        "total": len(unused_files) + unused_exports + unused_deps,
        "unused_files": len(unused_files),
        "unused_exports": unused_exports,
        "unused_deps": unused_deps,
        "sample_files": unused_files[:20],
    }


def _parse_vulture(project_dir: Path) -> dict[str, Any]:
    """Parse optional Vulture JSON reports (vulture-report.json / vulture.json)."""
    cands = _find_candidate_files(project_dir, ("vulture-report.json", "vulture.json"))
    sources: list[str] = []
    findings: list[dict[str, Any]] = []
    total = 0

    for cand in cands:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        if not isinstance(raw, list):
            continue
        sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
        for item in raw:
            if not isinstance(item, dict):
                continue
            total += 1
            if len(findings) < 50:
                findings.append(
                    {
                        "path": str(item.get("filename") or item.get("file") or "").replace("\\", "/"),
                        "line": int(item.get("first_lineno") or item.get("line") or 1),
                        "name": str(item.get("name") or ""),
                        "confidence": int(item.get("confidence", 60) or 60),
                        "message": str(item.get("message") or "")[:180],
                    }
                )

    if not sources:
        return {"available": False, "sources": [], "total": 0, "findings": []}
    return {"available": True, "sources": sources, "total": total, "findings": findings}


def _parse_deptry(project_dir: Path) -> dict[str, Any]:
    """Parse optional Deptry JSON reports (deptry-report.json / deptry.json)."""
    cands = _find_candidate_files(project_dir, ("deptry-report.json", "deptry.json"))
    sources: list[str] = []
    by_code: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []
    total = 0

    for cand in cands:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            logger.debug("skip unreadable %s: %s", cand, exc)
            continue
        if not isinstance(raw, list):
            continue
        sources.append(str(cand.relative_to(project_dir)).replace("\\", "/"))
        for item in raw:
            if not isinstance(item, dict):
                continue
            err = item.get("error")
            if isinstance(err, dict):  # nested format: {"error": {"code": ..., "message": ...}, "location": ...}
                code = str(err.get("code"))
                msg = str(err.get("message"))[:180]
            else:  # flat format: {"code": ..., "message": ..., "file": ...}
                code = str(item.get("code") or "DEP")
                msg = str(item.get("message") or "")[:180]
            mod = str(item.get("module") or "")
            loc = item.get("location") or {}
            fp = str(loc.get("file") if isinstance(loc, dict) else item.get("file") or "").replace("\\", "/")
            by_code[code] += 1
            total += 1
            if len(findings) < 50:
                findings.append({"code": code, "module": mod, "path": fp, "message": msg})

    if not sources:
        return {"available": False, "sources": [], "total": 0, "by_code": {}, "findings": []}
    return {"available": True, "sources": sources, "total": total, "by_code": dict(by_code), "findings": findings}


def analyze_quality_telemetry(
    project_dir: Path,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Ingest local air-gapped coverage, JUnit, Ruff, Mypy, Vue-TSC/TSC, ESLint, Knip, Vulture, and Deptry artifacts."""
    project_dir = Path(project_dir).resolve()
    cov = _parse_coverage_by_domain(project_dir)
    junit = _parse_junit_reports(project_dir)
    ruff = _parse_ruff_reports(project_dir)
    mypy = _parse_mypy_reports(project_dir)
    tsc = _parse_tsc_reports(project_dir)
    eslint = _parse_eslint(project_dir)
    knip = _parse_knip(project_dir)
    vulture = _parse_vulture(project_dir)
    deptry = _parse_deptry(project_dir)

    sources_found = (
        cov["sources"]
        + junit["sources"]
        + ruff["sources"]
        + mypy["sources"]
        + tsc["sources"]
        + eslint["sources"]
        + knip["sources"]
        + vulture["sources"]
        + deptry["sources"]
    )
    payload: dict[str, Any] = {
        "generated_at": time.time(),
        "available": bool(sources_found),
        "sources_found": sorted(set(sources_found)),
        "coverage": cov,
        "junit": junit,
        "ruff": ruff,
        "eslint": eslint,
        "knip": knip,
        "vulture": vulture,
        "deptry": deptry,
        "typecheck": {
            "mypy": mypy,
            "tsc": tsc,
            "total_errors": int(mypy["total"]) + int(tsc["total"]),
        },
        "summary": {
            "sources_count": len(set(sources_found)),
            "coverage_pct": cov["overall_pct"],
            "coverage_domains": len(cov["by_domain"]),
            "junit_total": junit["tests_total"],
            "junit_failed": int(junit["failures"]) + int(junit["errors"]),
            "ruff_issues": ruff["total"],
            "mypy_errors": mypy["total"],
            "tsc_errors": tsc["total"],
            "eslint_issues": eslint["total"],
            "knip_issues": knip["total"],
            "vulture_issues": vulture["total"],
            "deptry_issues": deptry["total"],
        },
    }

    if data_dir is not None:
        d = Path(data_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / "quality-telemetry.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
