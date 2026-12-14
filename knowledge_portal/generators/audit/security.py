"""Security hygiene quick-scan (extended health checks): comment stripping and risky-pattern detection."""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
import json
import os
import re
import warnings
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.generators.audit._common import _IGNORE_DIRS, _is_generated_asset, _is_ignored_path

logger = get_logger(__name__)


_PY_EVAL_EXEC_FALLBACK_RE = re.compile(r"(?<![.\w])(?:(?:builtins|__builtins__)\.)?(?:eval|exec)\s*\(")


_JS_EVAL_RE = re.compile(r"(?<![.\w$])(?:(?:window|globalThis)\.)?eval\s*\(")


_SEC_PATTERNS = [
    ("PICKLE_LOADS", re.compile(r"\bpickle\.loads?\s*\(")),
    ("SHELL_TRUE", re.compile(r"shell\s*=\s*True")),
    ("UNSAFE_YAML", re.compile(r"\byaml\.load\s*\([^)]*\)(?!.*SafeLoader)")),
]


def _python_docstring_lines(tree: ast.AST) -> set[int]:
    """Return 1-based line numbers belonging to module, class, or function docstrings."""
    doc_lines: set[int] = set()
    for node in astcache.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
        ):
            val = node.body[0].value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                start = getattr(node.body[0], "lineno", 0)
                end = getattr(node.body[0], "end_lineno", start) or start
                if start > 0:
                    doc_lines.update(range(start, end + 1))
    return doc_lines


def _strip_python_comment(line: str) -> str:
    """Strip trailing # comment outside string literals on a single Python line."""
    in_quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_quote is not None:
            if ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
        elif ch == "#":
            return line[:idx]
    return line


def _strip_js_comments(src: str) -> list[tuple[int, str]]:
    """Strip /* ... */ block comments and // line comments from JS/TS/Vue source, preserving 1-based line numbers."""
    out: list[tuple[int, str]] = []
    in_block = False
    in_template = False
    for lineno, line in enumerate(src.splitlines(), 1):
        buf: list[str] = []
        in_quote: str | None = None
        escaped = False
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            nxt = line[i + 1] if i + 1 < n else ""
            if in_block:
                if ch == "*" and nxt == "/":
                    in_block = False
                    i += 2
                else:
                    i += 1
                continue
            if escaped:
                buf.append(ch)
                escaped = False
                i += 1
                continue
            if in_template:
                buf.append(ch)
                if ch == "\\":
                    escaped = True
                elif ch == "`":
                    in_template = False
                i += 1
                continue
            if in_quote is not None:
                buf.append(ch)
                if ch == "\\":
                    escaped = True
                elif ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch == "/" and nxt == "*":
                in_block = True
                i += 2
                continue
            if ch == "/" and nxt == "/":
                break
            if ch == "`":
                in_template = True
                buf.append(ch)
                i += 1
                continue
            if ch in ("'", '"'):
                in_quote = ch
                buf.append(ch)
                i += 1
                continue
            buf.append(ch)
            i += 1
        out.append((lineno, "".join(buf)))
    return out


def _first_sec_pattern(code: str) -> str | None:
    """Name of the first generic security pattern matching ``code`` (None when clean)."""
    for rule_name, rx in _SEC_PATTERNS:
        if rx.search(code):
            return rule_name
    return None


def _scan_python_syntax_error_fallback(raw_lines: list[str], rel: str) -> list[dict[str, Any]]:
    """Line-based scan for Python files that do not parse."""
    findings: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw_lines, 1):
        if "nosec" in line:
            continue
        code = _strip_python_comment(line).strip()
        if not code:
            continue
        if _PY_EVAL_EXEC_FALLBACK_RE.search(code):
            findings.append({"rule": "EVAL_EXEC", "path": rel, "line": lineno})
            continue
        rule_name = _first_sec_pattern(code)
        if rule_name:
            findings.append({"rule": rule_name, "path": rel, "line": lineno})
    return findings


def _eval_exec_lines(tree: ast.AST, raw_lines: list[str]) -> set[int]:
    """1-based lines of real ``eval()``/``exec()`` calls (not method calls) without a ``nosec`` marker."""
    eval_lines: set[int] = set()
    for node in astcache.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_eval_exec = (isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec")) or (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in ("eval", "exec")
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in ("builtins", "__builtins__")
        )
        if is_eval_exec:
            ln = getattr(node, "lineno", 0)
            if 1 <= ln <= len(raw_lines) and "nosec" not in raw_lines[ln - 1]:
                eval_lines.add(ln)
    return eval_lines


def _scan_python_security(src: str, raw_lines: list[str], rel: str) -> list[dict[str, Any]]:
    """AST-aware Python scan (ignores docstrings and comments)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = astcache.parse(src)
    except SyntaxError:
        return _scan_python_syntax_error_fallback(raw_lines, rel)

    doc_lines = _python_docstring_lines(tree)
    eval_lines = _eval_exec_lines(tree, raw_lines)
    findings: list[dict[str, Any]] = [{"rule": "EVAL_EXEC", "path": rel, "line": ln} for ln in sorted(eval_lines)]
    for lineno, line in enumerate(raw_lines, 1):
        if lineno in doc_lines or lineno in eval_lines or "nosec" in line:
            continue
        code = _strip_python_comment(line).strip()
        if not code:
            continue
        rule_name = _first_sec_pattern(code)
        if rule_name:
            findings.append({"rule": rule_name, "path": rel, "line": lineno})
    return findings


def _scan_js_security(src: str, raw_lines: list[str], rel: str) -> list[dict[str, Any]]:
    """Comment-stripped scan for JS / TS / JSX / TSX / Vue sources."""
    findings: list[dict[str, Any]] = []
    for lineno, code in _strip_js_comments(src):
        raw = raw_lines[lineno - 1] if lineno <= len(raw_lines) else ""
        s = code.strip()
        if not s or "nosec" in raw:
            continue
        if _JS_EVAL_RE.search(s):
            findings.append({"rule": "EVAL_EXEC", "path": rel, "line": lineno})
            continue
        rule_name = _first_sec_pattern(s)
        if rule_name:
            findings.append({"rule": rule_name, "path": rel, "line": lineno})
    return findings


def _scan_security_hygiene(src: str, ext: str, rel: str) -> list[dict[str, Any]]:
    """Language-aware security quick-scan avoiding false positives on docstrings, comments, and .exec()/.eval() method calls."""
    raw_lines = src.splitlines()
    if ext == ".py":
        return _scan_python_security(src, raw_lines, rel)
    return _scan_js_security(src, raw_lines, rel)


def _add_clone_blocks(src: str, rel: str, block_hashes: dict[str, list[str]]) -> None:
    """Register the 6-line normalized blocks (stride 3) of one file for clone detection."""
    norm_lines = [
        re.sub(r"\s+", " ", ln.strip())
        for ln in src.splitlines()
        if len(ln.strip()) >= 18 and not ln.strip().startswith(("#", "//", "import ", "from ", "*"))
    ]
    seen_in_file: set[str] = set()
    for i in range(0, max(0, len(norm_lines) - 5), 3):
        sig = "\n".join(norm_lines[i : i + 6])
        if sig not in seen_in_file:
            seen_in_file.add(sig)
            block_hashes[sig].append(rel)


def _find_unpinned_deps(project_dir: Path) -> list[dict[str, str]]:
    """Unpinned requirements*.txt lines and ``*``/``latest`` package.json dependencies."""
    unpinned: list[dict[str, str]] = []
    for req_file in list(project_dir.glob("requirements*.txt")) + list(project_dir.glob("backend/requirements*.txt")):
        if req_file.is_file():
            for ln in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = ln.strip()
                if not s or s.startswith(("#", "-")):
                    continue
                if "==" not in s:
                    unpinned.append({"file": str(req_file.relative_to(project_dir)).replace("\\", "/"), "dep": s[:60]})
    for pkg_file in (project_dir / "package.json", project_dir / "frontend" / "package.json"):
        if pkg_file.is_file():
            try:
                pj = json.loads(pkg_file.read_text(encoding="utf-8"))
                for sec in ("dependencies", "devDependencies"):
                    for k, v in (pj.get(sec) or {}).items():
                        if str(v).strip() in ("*", "latest"):
                            unpinned.append(
                                {"file": str(pkg_file.relative_to(project_dir)).replace("\\", "/"), "dep": f"{k}:{v}"}
                            )
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("skip unparsable %s: %s", pkg_file, exc)
    return unpinned


def analyze_extended_health_checks(project_dir: Path, max_files: int = 2000) -> dict[str, Any]:
    """ADR-075: 4 additional zero-dep health checks:
    1. Code Clones (6-line normalized block hashes)
    2. Dependency Hygiene (unpinned deps in requirements/pyproject/package.json)
    3. Security Hygiene Quick-Scan (eval/exec/pickle/shell=True/unsafe yaml in non-test code)
    4. Test-to-Code Ratio by Domain
    """
    project_dir = Path(project_dir).resolve()
    block_hashes: dict[str, list[str]] = defaultdict(list)
    sec_findings: list[dict[str, Any]] = []
    prod_by_domain: Counter[str] = Counter()
    test_by_domain: Counter[str] = Counter()
    scanned = 0

    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in files:
            if scanned >= max_files:
                break
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".py", ".ts", ".tsx", ".js", ".jsx", ".vue"):
                continue
            if _is_generated_asset(fname):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored_path(rel):
                continue
            scanned += 1
            parts = rel.split("/")
            dom = f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else parts[0]
            is_test = any(h in f"/{rel.lower()}" for h in ("/tests/", "/test/", "test_", ".spec.", ".test."))
            if is_test:
                test_by_domain[dom] += 1
            else:
                prod_by_domain[dom] += 1

            try:
                if fpath.stat().st_size > 400_000:
                    continue
                src = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                logger.debug("skip unreadable %s: %s", fpath, exc)
                continue

            # 1. Security quick-scan (production code only)
            if not is_test:
                sec_findings.extend(_scan_security_hygiene(src, ext, rel))

            # 2. 6-line normalized clone detection
            _add_clone_blocks(src, rel, block_hashes)

    clones: list[dict[str, Any]] = [
        {"files": sorted(set(flist))[:5], "occurrences": len(set(flist)), "preview": sig.splitlines()[0][:90]}
        for sig, flist in block_hashes.items()
        if len(set(flist)) >= 2
    ]
    clones.sort(key=lambda c: -int(c["occurrences"]))

    # 3. Dependency hygiene (unpinned deps)
    unpinned = _find_unpinned_deps(project_dir)

    # 4. Test-to-code ratio
    total_prod = sum(prod_by_domain.values())
    total_test = sum(test_by_domain.values())
    ratio_pct = round(100.0 * total_test / total_prod, 1) if total_prod > 0 else 0.0

    return {
        "code_clones": {"count": len(clones), "top_clones": clones[:15]},
        "dependency_hygiene": {"unpinned_count": len(unpinned), "unpinned": unpinned[:20]},
        "security_hygiene": {"findings_count": len(sec_findings), "findings": sec_findings[:25]},
        "test_ratio": {"prod_files": total_prod, "test_files": total_test, "ratio_pct": ratio_pct},
    }
