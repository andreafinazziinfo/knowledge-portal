"""Layout/back-compat tests for the audit analyzers package split."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

import knowledge_portal.generators.audit_analyzers as facade

from unit._helpers import REPO_ROOT as ROOT

pytestmark = pytest.mark.filterwarnings("ignore:.*is deprecated and will be removed in 2.0:DeprecationWarning")

LEGACY_PUBLIC = [
    "analyze_code_complexity_and_ai_readiness",
    "analyze_coverage_reports",
    "analyze_db_health",
    "analyze_extended_health_checks",
    "analyze_git_crime_scene",
    "analyze_health_v4",
    "analyze_semantic_clones",
    "build_actionable_fix_queue",
    "record_health_history",
]

LEGACY_PRIVATE = [
    "_AstNormalizer", "_IGNORE_DIRS", "_SEC_PATTERNS", "_SECRET_REGEXES", "_SELECT_STAR_RE",
    "_build_direct_import_pairs", "_call_name_parts", "_check_llms_txt_drift",
    "_check_pyproject_and_lockfiles", "_count_statements", "_domain_bucket",
    "_fast_file_max_mccabe", "_is_dynamic_sql_arg", "_is_generated_asset", "_is_ignored_path",
    "_is_src_test_pair", "_is_test_rel", "_python_complexity", "_python_docstring_lines",
    "_resolve_test_domain", "_scan_js_vue_antipatterns", "_scan_python_ast_v4",
    "_scan_security_hygiene", "_shannon_entropy", "_strip_docstring", "_strip_js_comments",
    "_strip_python_comment",
]

MODULES = [
    "_common", "metrics", "git_risk", "coverage", "database", "reporting", "security",
    "js_antipatterns", "reliability", "project_hygiene", "clones", "health_v4",
]


@pytest.mark.parametrize("name", LEGACY_PUBLIC + LEGACY_PRIVATE)
def test_legacy_name_importable_from_facade(name):
    assert hasattr(facade, name)


@pytest.mark.parametrize("name", LEGACY_PUBLIC)
def test_public_function_defined_in_package_module(name):
    obj = getattr(facade, name)
    assert callable(obj)
    assert obj.__module__.startswith("knowledge_portal.generators.audit.")


@pytest.mark.parametrize("mod", MODULES)
def test_package_module_imports_and_is_small(mod):
    m = importlib.import_module(f"knowledge_portal.generators.audit.{mod}")
    assert m.__doc__
    assert len(Path(m.__file__).read_text(encoding="utf-8").splitlines()) < 500


def test_facade_is_thin():
    assert len((ROOT / "knowledge_portal/generators/audit_analyzers.py").read_text(encoding="utf-8").splitlines()) < 250


def _run(mod_funcs, proj: Path) -> str:
    cx = mod_funcs.analyze_code_complexity_and_ai_readiness(proj)
    res = {
        "complexity": cx,
        "extended": mod_funcs.analyze_extended_health_checks(proj),
        "coverage": mod_funcs.analyze_coverage_reports(proj),
        "clones": mod_funcs.analyze_semantic_clones(proj),
        "health_v4": mod_funcs.analyze_health_v4(proj, None, cx),
    }
    return json.dumps(res, sort_keys=True, default=str)


def test_facade_and_package_modules_agree_on_sample_project():
    from knowledge_portal.generators.audit import clones, coverage, health_v4, metrics, security

    proj = ROOT / "sample_project"
    cx = metrics.analyze_code_complexity_and_ai_readiness(proj)
    direct = json.dumps(
        {
            "complexity": cx,
            "extended": security.analyze_extended_health_checks(proj),
            "coverage": coverage.analyze_coverage_reports(proj),
            "clones": clones.analyze_semantic_clones(proj),
            "health_v4": health_v4.analyze_health_v4(proj, None, cx),
        },
        sort_keys=True,
        default=str,
    )
    assert direct == _run(facade, proj)
    out = json.loads(direct)
    assert {"complexity", "extended", "coverage", "clones", "health_v4"} <= set(out)


def test_importing_a_legacy_name_warns_with_removal_version() -> None:
    import importlib
    import warnings

    module = importlib.import_module("knowledge_portal.generators.audit_analyzers")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        importlib.reload(module)  # importing the facade itself never warns
    with pytest.warns(DeprecationWarning, match='knowledge_portal.generators.audit_analyzers.analyze_health_v4 is deprecated' + ".*2[.]0") as rec:
        getattr(module, 'analyze_health_v4')
    assert rec[0].filename == __file__
