"""
Knowledge Portal — Enterprise Audit Analyzers 3.0 (ADR-071).
100% Python stdlib zero-dependency analyzers covering:
1. AST McCabe Cyclomatic Complexity, Cognitive Complexity & Maintainability Index (MI)
2. Git Crime Scene (read-only git log): Hotspots (Churn x Complexity), Temporal Coupling, Bus Factor
3. Coverage Report Auto-Ingestion (coverage.xml / lcov.info)
4. Performance & SQL Bloat (large files > 500KB, SELECT * patterns)
5. DB Schema Health (tables without PK / foreign keys)
6. AI Readiness Score (docstring %, type-hint %, llms.txt freshness)
7. Historical Trend Log (data/arch-health-history.json)

Strictly enforces P4 Gate (excludes frozen/, .git, node_modules, venv, secrets).

Backward-compatible facade: the implementation now lives in the
``knowledge_portal.generators.audit`` package; every name previously importable
from this module is re-exported here.
"""

from __future__ import annotations

# Stdlib names that used to be module attributes (kept so legacy attribute access / patching still resolves).
import ast  # noqa: F401
import hashlib  # noqa: F401
import importlib
import json  # noqa: F401
import math  # noqa: F401
import os  # noqa: F401
import re  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401
import warnings  # noqa: F401
import xml.etree.ElementTree as ET  # noqa: F401
from collections import Counter, defaultdict  # noqa: F401
from itertools import combinations  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any


from knowledge_portal.generators.audit._common import (  # noqa: F401
    _IGNORE_DIRS,
    _is_ignored_path,
    _is_generated_asset,
    _is_test_rel,
    _TEST_SUBDIR_SKIP,
    _domain_bucket,
    _resolve_test_domain,
)
from knowledge_portal.generators.audit.clones import (  # noqa: F401
    _AstNormalizer,
    _strip_docstring,
    _count_statements,
    analyze_semantic_clones,
)
from knowledge_portal.generators.audit.coverage import (  # noqa: F401
    analyze_coverage_reports,
)
from knowledge_portal.generators.audit.database import (  # noqa: F401
    analyze_db_health,
)
from knowledge_portal.generators.audit.git_risk import (  # noqa: F401
    _is_src_test_pair,
    _build_direct_import_pairs,
    _fast_file_max_mccabe,
    analyze_git_crime_scene,
)
from knowledge_portal.generators.audit.health_v4 import (  # noqa: F401
    _SECRET_REGEXES,
    _VERIFY_FALSE_RE,
    _CORS_WILDCARD_RE,
    _XSS_HTML_RE,
    _CONSOLE_LOG_RE,
    _PROBE_HEALTH_RE,
    _PROBE_READY_RE,
    _UNBOUNDED_SELECT_RE,
    _CLI_PATH_HINTS,
    analyze_health_v4,
)
from knowledge_portal.generators.audit.js_antipatterns import (  # noqa: F401
    _VUE_TEMPLATE_RE,
    _VUE_VFOR_TAG_RE,
    _VUE_KEY_ATTR_RE,
    _VUE_PROP_MUTATION_RE,
    _JS_SET_INTERVAL_RE,
    _JS_ADD_LISTENER_RE,
    _TS_FLOATING_PROMISE_RE,
    _scan_js_vue_antipatterns,
)
from knowledge_portal.generators.audit.metrics import (  # noqa: F401
    _SELECT_STAR_RE,
    _JS_BRANCH_RE,
    _python_complexity,
    analyze_code_complexity_and_ai_readiness,
)
from knowledge_portal.generators.audit.project_hygiene import (  # noqa: F401
    _LOCKFILE_NAMES,
    _check_pyproject_and_lockfiles,
    _check_llms_txt_drift,
)
from knowledge_portal.generators.audit.reliability import (  # noqa: F401
    _SECRET_PLACEHOLDER_HINTS,
    _SECRET_VAR_RE,
    _PUBLIC_ROUTE_HINTS,
    _AUTH_PARAM_HINTS,
    _HTTP_TIMEOUT_CALLS,
    _HTTP_CLIENTS,
    _SUBPROCESS_CALLS,
    _DB_QUERY_METHODS,
    _DB_RECEIVER_HINTS,
    _ASYNC_BLOCKING_PATH_METHODS,
    _ASYNC_BLOCKING_SUBPROCESS,
    _ASYNC_BLOCKING_OS,
    _ASYNC_BLOCKING_SHUTIL,
    _UNCLOSED_RESOURCE_RECVS,
    _shannon_entropy,
    _call_name_parts,
    _is_dynamic_sql_arg,
    _scan_python_ast_v4,
)
from knowledge_portal.generators.audit.reporting import (  # noqa: F401
    record_health_history,
    build_actionable_fix_queue,
)
from knowledge_portal.generators.audit.security import (  # noqa: F401
    _PY_EVAL_EXEC_FALLBACK_RE,
    _JS_EVAL_RE,
    _SEC_PATTERNS,
    _python_docstring_lines,
    _strip_python_comment,
    _strip_js_comments,
    _scan_security_hygiene,
    analyze_extended_health_checks,
)


def _load_tomllib() -> Any:
    """Return the stdlib ``tomllib`` module (Python 3.11+) or None on older interpreters."""
    try:
        return importlib.import_module("tomllib")
    except ImportError:  # pragma: no cover
        return None


tomllib: Any = _load_tomllib()
