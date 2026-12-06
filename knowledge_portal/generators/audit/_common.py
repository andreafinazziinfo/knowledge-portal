"""Shared path filters, ignore lists and domain-bucketing helpers for the audit analyzers."""

from __future__ import annotations

import re
from pathlib import Path

_IGNORE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "dev-dist",
        "build",
        ".venv",
        "venv",
        "__pycache__",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        "bin",
        "obj",
        "frozen",
    }
)


def _is_ignored_path(rel_path: str) -> bool:
    """True when any directory of the path is ignored, hidden or ``frozen``."""
    parts = [p.lower() for p in rel_path.replace("\\", "/").split("/")]
    return any(p in _IGNORE_DIRS or p.startswith(".") for p in parts[:-1]) or "frozen" in parts


def _is_generated_asset(fname: str) -> bool:
    """True for generated or minified assets (``.min.js``, bundles, type stubs, workbox)."""
    low = fname.lower()
    return low.endswith((".min.js", ".min.css", ".bundle.js", ".d.ts")) or (
        low.startswith("workbox-") and low.endswith(".js")
    )


def _is_test_rel(rel: str) -> bool:
    """True when the relative path looks like a test file."""
    low = f"/{rel.lower()}"
    return any(
        h in low for h in ("/tests/", "/test/", "/test_", "test_", "_test.py", ".spec.", ".test.", "conftest.py")
    )


_TEST_SUBDIR_SKIP = frozenset({"unit", "integration", "e2e", "functional", "fixtures", "helpers", "mocks", "__tests__"})


def _domain_bucket(rel: str) -> str:
    """Domain bucket of a relative path (maps test folders to their production domain)."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p]
    if not parts:
        return "root"
    # ADR-080 P0.1: Map centralized test folders to production domain structure
    if len(parts) >= 3 and parts[0] == "backend" and parts[1] in ("tests", "test"):
        sub = [p for p in parts[2:-1] if p.lower() not in _TEST_SUBDIR_SKIP]
        if sub:
            return f"backend/app/{sub[0]}"
        return "backend/app"
    if len(parts) >= 3 and parts[0] == "frontend" and parts[1] in ("tests", "test", "__tests__"):
        sub = [p for p in parts[2:-1] if p.lower() not in _TEST_SUBDIR_SKIP]
        if sub:
            return f"frontend/src/{sub[0]}"
        return "frontend/src"
    if len(parts) >= 3 and parts[0] in ("backend", "frontend", "src", "packages"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}" if parts[1] in ("app", "src") else f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _match_domain_leaf(tokens: list[str], scoped: list[str]) -> str | None:
    """First domain (sorted) whose leaf folder equals a token (or its singular/plural form)."""
    for tok in tokens:
        for d in sorted(scoped):
            leaf = d.rsplit("/", 1)[-1].lower()
            if tok == leaf or tok == leaf.rstrip("s") or leaf == f"{tok}s":
                return d
    return None


def _backend_fallback(fallback: str, stem_tokens: list[str], prod_domains: set[str]) -> str:
    """Pick api/core backend domains for api-ish or core-ish test names, else the given fallback."""
    if any(t in stem_tokens for t in ("api", "route", "endpoint")) and "backend/app/api" in prod_domains:
        return "backend/app/api"
    if any(t in stem_tokens for t in ("core", "config", "auth")) and "backend/app/core" in prod_domains:
        return "backend/app/core"
    return fallback


def _test_stem_tokens(parts: list[str]) -> list[str]:
    """Name tokens (>= 2 chars) of a test file stem with ``test_`` / ``_test`` / ``.spec`` / ``.test`` removed."""
    stem = Path(parts[-1]).stem if parts else ""
    stem_clean = re.sub(r"^(?:test_)|(?:_test|\.spec|\.test)$", "", stem)
    return [t for t in re.split(r"[_\-.]+", stem_clean) if len(t) >= 2]


def _prefix_fallback_domain(
    root_prefix: str, stem_tokens: list[str], prod_domains: set[str], scoped: list[str], base: str
) -> str:
    """Domain-specific prefix heuristics (e.g., backend/tests/test_x.py -> backend/app/services or backend/app)."""
    if root_prefix == "backend":
        for fallback in ("backend/app/services", "backend/app/api", "backend/app/core", "backend/app"):
            if fallback in prod_domains:
                return _backend_fallback(fallback, stem_tokens, prod_domains)
    elif root_prefix == "frontend":
        for fallback in ("frontend/src/components", "frontend/src/stores", "frontend/src/views", "frontend/src"):
            if fallback in prod_domains:
                return fallback
    elif scoped:
        # Generic repo (e.g. tests/unit/test_foo.py -> pkg/generators etc.)
        for tok in stem_tokens:
            for d in sorted(prod_domains):
                if tok in d.lower():
                    return d
        return sorted(prod_domains)[0]
    return base


def _resolve_test_domain(rel: str, prod_domains: set[str]) -> str:
    """Resolve a test file path to the best matching production domain bucket (ADR-080 P0.1)."""
    base = _domain_bucket(rel)
    if base in prod_domains:
        return base

    low_rel = rel.replace("\\", "/").lower()
    parts = [p for p in low_rel.split("/") if p]
    stem_tokens = _test_stem_tokens(parts)

    # Prefer domains sharing the same top-level root (backend/frontend/etc.)
    root_prefix = parts[0] if parts else ""
    scoped = [d for d in prod_domains if d.startswith(f"{root_prefix}/")] or list(prod_domains)

    # 1. Exact folder token match in test path against prod domain leaf, then 2. filename stem token match
    folder_tokens = [
        p for p in parts[:-1] if p not in _TEST_SUBDIR_SKIP and p not in ("tests", "test", "backend", "frontend")
    ]
    for tokens in (folder_tokens, stem_tokens):
        matched = _match_domain_leaf(tokens, scoped)
        if matched:
            return matched

    # 3. Prefix heuristics
    return _prefix_fallback_domain(root_prefix, stem_tokens, prod_domains, scoped, base)
