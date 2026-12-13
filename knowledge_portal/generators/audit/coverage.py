"""Coverage report ingestion (coverage.xml / lcov.info)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import _domain_bucket, _is_ignored_path

logger = get_logger(__name__)


def _ingest_cobertura(cand: Path, files_cov: dict[str, float]) -> None:
    """Add the per-file line rates of a ``coverage.xml`` (pytest-cov / Cobertura) to ``files_cov``."""
    try:
        tree = ET.parse(cand)  # nosec B314  # noqa: S314  # local coverage report from the scanned project
        for cls in tree.getroot().findall(".//class"):
            fn = cls.attrib.get("filename", "")
            rate = cls.attrib.get("line-rate")
            if fn and rate is not None and not _is_ignored_path(fn):
                files_cov[fn.replace("\\", "/")] = round(float(rate) * 100.0, 1)
    except (OSError, ET.ParseError, ValueError) as exc:
        logger.debug("skip coverage xml %s: %s", cand, exc)


def _ingest_lcov(cand: Path, files_cov: dict[str, float]) -> None:
    """Add the per-file line coverage of an ``lcov.info`` (Vitest / Jest) to ``files_cov``."""
    try:
        cur_f = ""
        lf = lh = 0
        for line in cand.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("SF:"):
                cur_f = line[3:].strip().replace("\\", "/")
                lf = lh = 0
            elif line.startswith("LF:"):
                lf = int(line[3:] or 0)
            elif line.startswith("LH:"):
                lh = int(line[3:] or 0)
            elif line == "end_of_record" and cur_f and lf > 0 and not _is_ignored_path(cur_f):
                files_cov[cur_f] = round(100.0 * lh / lf, 1)
    except (OSError, ValueError) as exc:
        logger.debug("skip lcov file %s: %s", cand, exc)


def analyze_coverage_reports(project_dir: Path) -> dict[str, Any]:
    """Auto-detect and parse coverage.xml (pytest-cov) or lcov.info (Vitest) if present."""
    project_dir = Path(project_dir).resolve()
    files_cov: dict[str, float] = {}

    for cand in (project_dir / "coverage.xml", project_dir / "backend" / "coverage.xml"):
        if cand.exists() and cand.is_file():
            _ingest_cobertura(cand, files_cov)

    for cand in (project_dir / "coverage" / "lcov.info", project_dir / "frontend" / "coverage" / "lcov.info"):
        if cand.exists() and cand.is_file():
            _ingest_lcov(cand, files_cov)

    if not files_cov:
        return {"available": False, "overall_pct": None, "files_measured": 0, "by_domain": [], "lowest_covered": []}

    dom_vals: dict[str, list[float]] = defaultdict(list)
    for fp, pct in files_cov.items():
        dom_vals[_domain_bucket(fp)].append(pct)
    by_domain = [
        {"domain": dom, "coverage_pct": round(sum(vals) / len(vals), 1), "files_measured": len(vals)}
        for dom, vals in sorted(dom_vals.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    overall = round(sum(files_cov.values()) / len(files_cov), 1)
    lowest = [{"path": p, "coverage_pct": pct} for p, pct in sorted(files_cov.items(), key=lambda kv: kv[1])[:20]]
    return {
        "available": True,
        "overall_pct": overall,
        "files_measured": len(files_cov),
        "by_domain": by_domain[:30],
        "lowest_covered": lowest,
    }
