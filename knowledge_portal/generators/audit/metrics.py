"""Code metrics: McCabe cyclomatic / cognitive complexity, Maintainability Index, AI-readiness (ADR-071)."""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
import math
import os
import re
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import _IGNORE_DIRS, _is_generated_asset, _is_ignored_path

logger = get_logger(__name__)


_SELECT_STAR_RE = re.compile(r"\bSELECT\s+\*\s+FROM\b", re.IGNORECASE)


_JS_BRANCH_RE = re.compile(r"\b(if|else\s+if|for|while|case|catch|\?\?|\&\&|\|\|)\b")


def _python_complexity(source: str) -> dict[str, Any]:
    """Compute McCabe cyclomatic, cognitive complexity, docstring % and type-hint % via stdlib ast."""
    try:
        tree = astcache.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        logger.debug("complexity: source not parsable: %s", exc)
        return {"mccabe": 1, "cognitive": 0, "funcs": 0, "doc_funcs": 0, "typed_funcs": 0, "max_fn": None}

    branch_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp)
    total_mccabe = 1
    total_cognitive = 0
    funcs = 0
    doc_funcs = 0
    typed_funcs = 0
    worst_fn: dict[str, Any] | None = None

    def _walk_cognitive(node: ast.AST, depth: int) -> int:
        score = 0
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)):
                score += 1 + depth
                score += _walk_cognitive(child, depth + 1)
            elif isinstance(child, ast.BoolOp):
                score += max(0, len(child.values) - 1)
                score += _walk_cognitive(child, depth)
            else:
                score += _walk_cognitive(child, depth)
        return score

    for node in astcache.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs += 1
            if ast.get_docstring(node):
                doc_funcs += 1
            has_type = node.returns is not None or any(a.annotation is not None for a in node.args.args)
            if has_type:
                typed_funcs += 1
            fn_cc = 1
            for sub in astcache.walk(node):
                if isinstance(sub, branch_types):
                    fn_cc += 1
                elif isinstance(sub, ast.BoolOp):
                    fn_cc += max(0, len(sub.values) - 1)
            fn_cog = _walk_cognitive(node, 0)
            total_mccabe += fn_cc - 1
            total_cognitive += fn_cog
            if worst_fn is None or fn_cc > worst_fn["mccabe"]:
                worst_fn = {"name": node.name, "line": getattr(node, "lineno", 1), "mccabe": fn_cc, "cognitive": fn_cog}

    return {
        "mccabe": total_mccabe,
        "cognitive": total_cognitive,
        "funcs": funcs,
        "doc_funcs": doc_funcs,
        "typed_funcs": typed_funcs,
        "max_fn": worst_fn,
    }


def _file_complexity(ext: str, src: str) -> dict[str, Any] | None:
    """Complexity figures of one source file; None for extensions without a complexity model (SQL)."""
    if ext == ".py":
        return _python_complexity(src)
    if ext in (".ts", ".tsx", ".js", ".jsx", ".vue"):
        branches = len(_JS_BRANCH_RE.findall(src))
        return {
            "mccabe": 1 + branches,
            "cognitive": int(branches * 1.15),
            "max_fn": None,
            "funcs": 0,
            "doc_funcs": 0,
            "typed_funcs": 0,
        }
    return None


def _maintainability_index(loc: int, mccabe: int) -> float:
    """Standard SEI Maintainability Index approximation (clamped 0..100)."""
    vol = max(1.0, loc * 4.5)
    mi_raw = 171.0 - 5.2 * math.log(vol) - 0.23 * mccabe - 16.2 * math.log(loc)
    return round(max(0.0, min(100.0, mi_raw * 100.0 / 171.0)), 1)


def _ai_readiness_block(
    project_dir: Path, total_funcs: int, total_doc_funcs: int, total_typed_funcs: int
) -> dict[str, Any]:
    """AI readiness score from docstring %, type-hint % and llms.txt presence."""
    doc_pct = round(100.0 * total_doc_funcs / total_funcs, 1) if total_funcs > 0 else 0.0
    type_pct = round(100.0 * total_typed_funcs / total_funcs, 1) if total_funcs > 0 else 0.0
    ai_score = round(
        min(100.0, doc_pct * 0.45 + type_pct * 0.45 + (10.0 if (project_dir / "llms.txt").exists() else 5.0)), 1
    )
    return {
        "score": ai_score,
        "docstring_coverage_pct": doc_pct,
        "type_hint_coverage_pct": type_pct,
        "python_functions_analyzed": total_funcs,
    }


def analyze_code_complexity_and_ai_readiness(project_dir: Path, max_files: int = 3000) -> dict[str, Any]:
    """Scan Python/TS/JS files for McCabe, Cognitive Complexity, Maintainability Index, SQL bloat, and AI readiness."""
    project_dir = Path(project_dir).resolve()
    file_metrics: list[dict[str, Any]] = []
    large_files: list[dict[str, Any]] = []
    sql_smells: list[dict[str, Any]] = []

    total_funcs = 0
    total_doc_funcs = 0
    total_typed_funcs = 0
    scanned = 0

    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in files:
            if scanned >= max_files:
                break
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".sql"):
                continue
            if _is_generated_asset(fname):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_path(rel):
                continue
            try:
                size_bytes = fpath.stat().st_size
            except OSError:
                continue
            if size_bytes > 500_000:
                large_files.append({"path": rel, "size_kb": round(size_bytes / 1024, 1)})
                continue
            scanned += 1
            try:
                src = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                logger.debug("skip unreadable %s: %s", fpath, exc)
                continue

            loc = max(1, src.count("\n") + 1)
            select_stars = len(_SELECT_STAR_RE.findall(src))
            if select_stars > 0:
                sql_smells.append({"path": rel, "select_star_count": select_stars})

            c = _file_complexity(ext, src)
            if c is None:
                continue
            total_funcs += c["funcs"]
            total_doc_funcs += c["doc_funcs"]
            total_typed_funcs += c["typed_funcs"]

            file_metrics.append(
                {
                    "path": rel,
                    "loc": loc,
                    "mccabe": c["mccabe"],
                    "cognitive": c["cognitive"],
                    "maintainability_index": _maintainability_index(loc, c["mccabe"]),
                    "worst_fn": c["max_fn"],
                }
            )

    file_metrics.sort(key=lambda x: (-x["mccabe"], -x["loc"]))
    large_files.sort(key=lambda x: -x["size_kb"])
    sql_smells.sort(key=lambda x: -x["select_star_count"])

    avg_mi = (
        round(sum(f["maintainability_index"] for f in file_metrics) / len(file_metrics), 1) if file_metrics else 100.0
    )
    avg_cc = round(sum(f["mccabe"] for f in file_metrics) / len(file_metrics), 1) if file_metrics else 0.0

    return {
        "files_analyzed": len(file_metrics),
        "avg_maintainability_index": avg_mi,
        "avg_mccabe": avg_cc,
        "top_complex_files": file_metrics[:25],
        "perf_bloat": {
            "large_files_count": len(large_files),
            "large_files": large_files[:20],
            "sql_select_star_files": len(sql_smells),
            "sql_smells": sql_smells[:20],
        },
        "ai_readiness": _ai_readiness_block(project_dir, total_funcs, total_doc_funcs, total_typed_funcs),
    }
