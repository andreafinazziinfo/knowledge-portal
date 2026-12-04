"""Release gate: when PORTAL_EXPECT_INSTALLED=1 the suite must be exercising the installed wheel."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import knowledge_portal


@pytest.mark.skipif(os.environ.get("PORTAL_EXPECT_INSTALLED") != "1", reason="only enforced by the release workflow")
def test_tests_run_against_installed_package_not_source_tree():
    pkg = Path(knowledge_portal.__file__).resolve()
    assert "site-packages" in pkg.parts, f"tests imported the source tree: {pkg}"
