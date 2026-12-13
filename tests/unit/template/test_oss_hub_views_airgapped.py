from __future__ import annotations

import re

import pytest

from knowledge_portal.http.handler import get_template_dir


@pytest.mark.parametrize(
    "view_name",
    [
        "mission-control.html",
        "git-pr-dag.html",
        "adr-runbook-hub.html",
        "ai-mission-launcher.html",
    ],
)
def test_new_views_are_airgapped_zero_cdn_and_wired(view_name: str) -> None:
    tpl_dir = get_template_dir()
    html_path = tpl_dir / "views" / view_name
    assert html_path.is_file(), f"Missing view: {html_path}"
    content = html_path.read_text(encoding="utf-8")

    # Zero external CDN links in script/link/img tags
    external_refs = re.findall(r"""(?:src|href)\s*=\s*["']https?://""", content, re.IGNORECASE)
    assert external_refs == [], f"External CDN reference found in {view_name}: {external_refs}"
    assert "portal-theme.css" in content
    assert "portal-ui.js" in content

    # Wired in dashboard.html
    # The dashboard shell is dashboard.html plus its scripts under template/dashboard/ (no inline JS).
    dash = (tpl_dir / "dashboard.html").read_text(encoding="utf-8")
    dash += "\n".join(f.read_text(encoding="utf-8") for f in sorted((tpl_dir / "dashboard").glob("*.js")))
    tab_id = view_name.replace(".html", "")
    assert f"views/{view_name}" in dash
    assert f"'{tab_id}'" in dash
