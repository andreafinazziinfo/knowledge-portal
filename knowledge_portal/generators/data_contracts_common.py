"""Shared constants and file-walking helpers for the data-contracts generator."""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "dev-dist",
    "build",
    "coverage",
    "vendor",
    "graphify-out",
    "knowledge_portal",
    ".next",
    ".nuxt",
    "out",
    "htmlcov",
}


TS_EXTENSIONS = {".ts", ".tsx", ".vue"}


_SQL_READ_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)",
    re.IGNORECASE,
)


_SQL_WRITE_RE = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE\s+(?:TABLE\s+)?)\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)",
    re.IGNORECASE,
)


_SQL_MIGRATION_TABLE_RE = re.compile(
    r"\b(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE(?:\s+IF\s+EXISTS)?)\s+([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)",
    re.IGNORECASE,
)


def _iter_source_files(project_dir: Path, extensions: set[str]) -> list[Path]:
    """Source files with the given extensions, skipping ignored directories."""
    out: list[Path] = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if fname.startswith(".env"):
                continue
            p = Path(root) / fname
            if p.suffix.lower() in extensions:
                out.append(p)
    return out


def _is_test_path(rel_path: str) -> bool:
    """True when the path looks like a test file."""
    low = rel_path.lower()
    parts = low.split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or "__tests__" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or ".spec." in name
        or ".test." in name
    )


def _is_migration_path(rel_path: str) -> bool:
    """True when the path looks like a database migration."""
    low = rel_path.lower()
    return "migrations/" in low or "alembic/" in low or low.endswith(".sql")


def _safe_unparse(node: ast.AST | None) -> str:
    """``ast.unparse`` of a node, or ``"Any"`` when missing or not renderable."""
    if node is None:
        return "Any"
    try:
        return ast.unparse(node)
    except (ValueError, RecursionError) as exc:
        logger.debug("ast.unparse failed: %s", exc)
        return "Any"


def _extract_base_names(cls: ast.ClassDef) -> list[str]:
    """Base class names (simple or dotted) of a class definition."""
    names: list[str] = []
    for base in cls.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
        elif isinstance(base, ast.Subscript):
            names.append(_safe_unparse(base.value).split(".")[-1])
    return names


def _extract_brace_block(text: str, open_brace_idx: int) -> str:
    """Text of the brace-delimited block starting at ``open_brace_idx`` (nested braces balanced)."""
    depth = 0
    end_idx = open_brace_idx
    n = len(text)
    while end_idx < n:
        ch = text[end_idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace_idx + 1 : end_idx]
        end_idx += 1
    return ""
