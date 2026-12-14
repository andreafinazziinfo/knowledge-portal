"""Knowledge Portal — Enterprise Audit Analyzers 3.0 (ADR-071; deprecated facade).

The implementation lives in the ``knowledge_portal.generators.audit`` package. Every name previously importable
from this module (including stdlib names that used to be module attributes) is still available but emits a
``DeprecationWarning`` (removal in 2.0): import it from the ``knowledge_portal.generators.audit.*`` module that
owns it.
"""

from __future__ import annotations

from knowledge_portal.core.facade import install_deprecated_facade

_FORWARD: dict[str, tuple[str, ...]] = {
    "knowledge_portal.generators.audit._common": (
        "_IGNORE_DIRS",
        "_TEST_SUBDIR_SKIP",
        "_domain_bucket",
        "_is_generated_asset",
        "_is_ignored_path",
        "_is_test_rel",
        "_resolve_test_domain",
    ),
    "knowledge_portal.generators.audit.clones": (
        "_AstNormalizer",
        "_count_statements",
        "_strip_docstring",
        "analyze_semantic_clones",
    ),
    "knowledge_portal.generators.audit.coverage": ("analyze_coverage_reports",),
    "knowledge_portal.generators.audit.database": ("analyze_db_health",),
    "knowledge_portal.generators.audit.git_risk": (
        "_build_direct_import_pairs",
        "_fast_file_max_mccabe",
        "_is_src_test_pair",
        "analyze_git_crime_scene",
    ),
    "knowledge_portal.generators.audit.health_v4": (
        "_CLI_PATH_HINTS",
        "_CONSOLE_LOG_RE",
        "_CORS_WILDCARD_RE",
        "_PROBE_HEALTH_RE",
        "_PROBE_READY_RE",
        "_SECRET_REGEXES",
        "_UNBOUNDED_SELECT_RE",
        "_VERIFY_FALSE_RE",
        "_XSS_HTML_RE",
        "analyze_health_v4",
    ),
    "knowledge_portal.generators.audit.js_antipatterns": (
        "_JS_ADD_LISTENER_RE",
        "_JS_SET_INTERVAL_RE",
        "_TS_FLOATING_PROMISE_RE",
        "_VUE_KEY_ATTR_RE",
        "_VUE_PROP_MUTATION_RE",
        "_VUE_TEMPLATE_RE",
        "_VUE_VFOR_TAG_RE",
        "_scan_js_vue_antipatterns",
    ),
    "knowledge_portal.generators.audit.metrics": (
        "_JS_BRANCH_RE",
        "_SELECT_STAR_RE",
        "_python_complexity",
        "analyze_code_complexity_and_ai_readiness",
    ),
    "knowledge_portal.generators.audit.project_hygiene": (
        "_LOCKFILE_NAMES",
        "_check_llms_txt_drift",
        "_check_pyproject_and_lockfiles",
    ),
    "knowledge_portal.generators.audit.reliability": (
        "_ASYNC_BLOCKING_OS",
        "_ASYNC_BLOCKING_PATH_METHODS",
        "_ASYNC_BLOCKING_SHUTIL",
        "_ASYNC_BLOCKING_SUBPROCESS",
        "_AUTH_PARAM_HINTS",
        "_DB_QUERY_METHODS",
        "_DB_RECEIVER_HINTS",
        "_HTTP_CLIENTS",
        "_HTTP_TIMEOUT_CALLS",
        "_PUBLIC_ROUTE_HINTS",
        "_SECRET_PLACEHOLDER_HINTS",
        "_SECRET_VAR_RE",
        "_SUBPROCESS_CALLS",
        "_UNCLOSED_RESOURCE_RECVS",
        "_call_name_parts",
        "_is_dynamic_sql_arg",
        "_scan_python_ast_v4",
        "_shannon_entropy",
    ),
    "knowledge_portal.generators.audit.reporting": ("build_actionable_fix_queue", "record_health_history"),
    "knowledge_portal.generators.audit.security": (
        "_JS_EVAL_RE",
        "_PY_EVAL_EXEC_FALLBACK_RE",
        "_SEC_PATTERNS",
        "_python_docstring_lines",
        "_scan_security_hygiene",
        "_strip_js_comments",
        "_strip_python_comment",
        "analyze_extended_health_checks",
    ),
}

_ALIASES: dict[str, str] = {
    "Any": "typing:Any",
    "Counter": "collections:Counter",
    "ET": "xml.etree.ElementTree:",
    "Path": "pathlib:Path",
    "ast": "ast:",
    "combinations": "itertools:combinations",
    "defaultdict": "collections:defaultdict",
    "hashlib": "hashlib:",
    "importlib": "importlib:",
    "json": "json:",
    "math": "math:",
    "os": "os:",
    "re": "re:",
    "subprocess": "subprocess:",
    "time": "time:",
    "tomllib": "tomllib:",
    "warnings": "warnings:",
}

install_deprecated_facade(__name__, _FORWARD, _ALIASES, public=())
