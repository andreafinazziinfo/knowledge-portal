from __future__ import annotations

from unit._helpers import REPO_ROOT


def test_ui_freshness_helper_and_fts5_dashboard_slimming() -> None:
    portal_ui = (REPO_ROOT / "template" / "views" / "portal-ui.js").read_text(encoding="utf-8")
    assert "checkFreshness" in portal_ui
    assert "PortalUI" in portal_ui
    assert "/api/live-status" in portal_ui
    assert "STALE" in portal_ui and "FRESH" in portal_ui

    # Dashboard code lives in template/dashboard/*.js (the HTML has no inline scripts).
    dash = (REPO_ROOT / "template" / "dashboard.html").read_text(encoding="utf-8")
    dash += "\n".join(f.read_text(encoding="utf-8") for f in sorted((REPO_ROOT / "template" / "dashboard").glob("*.js")))
    assert "isHttpPortal" in dash
    assert "if (!isHttpPortal)" in dash
    assert "/api/search?q=" in dash
    assert "150" in dash
