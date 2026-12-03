from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.doc_drift import detect_doc_drift, render_pr_comment_markdown


def test_doc_drift_detector_and_pr_comment(tmp_path: Path):
    repo = tmp_path / "drift_repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "billing_engine.py").write_text("def charge(): pass\n", encoding="utf-8")
    (repo / "docs" / "BILLING.md").write_text("# Billing\nHandled by `billing_engine.py`.\n", encoding="utf-8")
    (repo / "tests" / "test_billing_engine.py").write_text("def test_charge(): assert True\n", encoding="utf-8")

    drift = detect_doc_drift(repo, base="main", changed_files=["billing_engine.py"])
    assert drift["stale_docs_count"] == 1
    assert drift["stale_docs"][0]["doc"] == "docs/BILLING.md"
    assert "tests/test_billing_engine.py" in drift["impacted_tests"]

    md = render_pr_comment_markdown(drift)
    assert "docs/BILLING.md" in md
    assert "pytest tests/test_billing_engine.py" in md
