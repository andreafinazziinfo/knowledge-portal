"""Packaging guards: every sub-package is discovered and the UI package maps to template/."""

from __future__ import annotations

import ast
import importlib.util

import pytest

from unit._helpers import REPO_ROOT


def _setup_kwargs() -> dict:
    tree = ast.parse((REPO_ROOT / "setup.py").read_text(encoding="utf-8"))
    call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "setup")
    return {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords if kw.arg == "package_dir"}


def test_ui_package_is_mapped_to_template_dir():
    assert _setup_kwargs()["package_dir"] == {"knowledge_portal._ui": "template"}
    assert (REPO_ROOT / "template" / "__init__.py").is_file()
    assert (REPO_ROOT / "template" / "dashboard.html").is_file()


def test_every_python_subpackage_is_discovered_by_setup():
    find_namespace_packages = pytest.importorskip("setuptools").find_namespace_packages

    found = set(find_namespace_packages(
        where=str(REPO_ROOT),
        include=["knowledge_portal", "knowledge_portal.*"],
        exclude=["knowledge_portal.template", "knowledge_portal.template.*"],
    ))
    for py in (REPO_ROOT / "knowledge_portal").rglob("*.py"):
        pkg = ".".join(py.parent.relative_to(REPO_ROOT).parts)
        assert pkg in found, f"{pkg} would be missing from the wheel"


def test_generated_data_is_never_package_data():
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'exclude-package-data' in text and '"data/*"' in text
    assert 'license = "Apache-2.0"' in text and "setuptools>=77" in text
    assert importlib.util.find_spec("knowledge_portal._ui") is not None
