from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.quality_telemetry import analyze_quality_telemetry


# ── P1.2: Unified Quality Telemetry ──────────────────────────────────────────
def test_p1_2_quality_telemetry_ingestion(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    data = tmp_path / "data"
    (proj / "backend").mkdir(parents=True)
    (proj / "frontend" / "coverage").mkdir(parents=True)
    (proj / "reports").mkdir(parents=True)

    # coverage.xml
    (proj / "backend" / "coverage.xml").write_text(
        """<?xml version="1.0" ?>
<coverage><packages><package name="app"><classes>
  <class filename="app/services/orders.py" line-rate="0.80"/>
  <class filename="app/services/billing.py" line-rate="0.60"/>
</classes></package></packages></coverage>
""",
        encoding="utf-8",
    )
    # lcov.info
    (proj / "frontend" / "coverage" / "lcov.info").write_text(
        "SF:src/stores/auth.ts\nLF:20\nLH:15\nend_of_record\n",
        encoding="utf-8",
    )
    # JUnit XML
    (proj / "reports" / "junit-backend.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuite tests="3" failures="1" errors="0" skipped="1">
  <testcase classname="tests.test_a" name="test_fast" time="0.05"/>
  <testcase classname="tests.test_b" name="test_slow" time="2.40"><failure message="boom">trace</failure></testcase>
  <testcase classname="tests.test_c" name="test_skip" time="0.00"><skipped/></testcase>
</testsuite>
""",
        encoding="utf-8",
    )
    # Ruff JSON
    (proj / "reports" / "ruff-report.json").write_text(
        json.dumps([{"code": "F401", "filename": "backend/app/foo.py", "location": {"row": 3}, "message": "unused import"}]),
        encoding="utf-8",
    )
    # Mypy text
    (proj / "reports" / "mypy.txt").write_text(
        "backend/app/services/orders.py:12: error: Incompatible types [assignment]\n",
        encoding="utf-8",
    )
    # TSC output
    (proj / "reports" / "tsc-report.txt").write_text(
        "frontend/src/views/Home.vue(14,5): error TS2322: Type 'string' is not assignable to type 'number'.\n",
        encoding="utf-8",
    )

    qt = analyze_quality_telemetry(proj, data_dir=data)
    assert (data / "quality-telemetry.json").exists()
    assert qt["available"] is True
    assert qt["coverage"]["available"] is True
    assert len(qt["coverage"]["by_domain"]) >= 2
    assert qt["junit"]["tests_total"] == 3
    assert qt["junit"]["failures"] == 1
    assert qt["junit"]["skipped"] == 1
    assert qt["junit"]["slowest_tests"][0]["name"] == "test_slow"
    assert qt["ruff"]["total"] == 1
    assert qt["typecheck"]["mypy"]["total"] == 1
    assert qt["typecheck"]["tsc"]["total"] == 1


def test_p1_2_quality_telemetry_zero_crash_when_absent(tmp_path: Path) -> None:
    proj = tmp_path / "empty"
    proj.mkdir()
    qt = analyze_quality_telemetry(proj)
    assert qt["available"] is False
    assert qt["summary"]["sources_count"] == 0
