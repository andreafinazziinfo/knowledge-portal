"""Python-side contract scanning (Pydantic models, exceptions, untyped routes, ORM/SQL R/W)."""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from knowledge_portal.generators.data_contracts_common import (
    _SQL_READ_RE,
    _SQL_WRITE_RE,
    _extract_base_names,
    _is_migration_path,
    _is_test_path,
    _iter_source_files,
    _safe_unparse,
)

_HTTP_STATUS_NAME_MAP: dict[str, int] = {
    "HTTP_400_BAD_REQUEST": 400,
    "HTTP_401_UNAUTHORIZED": 401,
    "HTTP_402_PAYMENT_REQUIRED": 402,
    "HTTP_403_FORBIDDEN": 403,
    "HTTP_404_NOT_FOUND": 404,
    "HTTP_405_METHOD_NOT_ALLOWED": 405,
    "HTTP_408_REQUEST_TIMEOUT": 408,
    "HTTP_409_CONFLICT": 409,
    "HTTP_410_GONE": 410,
    "HTTP_413_REQUEST_ENTITY_TOO_LARGE": 413,
    "HTTP_415_UNSUPPORTED_MEDIA_TYPE": 415,
    "HTTP_422_UNPROCESSABLE_ENTITY": 422,
    "HTTP_422_UNPROCESSABLE_CONTENT": 422,
    "HTTP_429_TOO_MANY_REQUESTS": 429,
    "HTTP_500_INTERNAL_SERVER_ERROR": 500,
    "HTTP_501_NOT_IMPLEMENTED": 501,
    "HTTP_502_BAD_GATEWAY": 502,
    "HTTP_503_SERVICE_UNAVAILABLE": 503,
    "HTTP_504_GATEWAY_TIMEOUT": 504,
}


def _resolve_status_code(node: ast.AST | None) -> int | None:
    """Integer HTTP status code of a literal/``status.HTTP_xxx`` expression, or None."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return int(node.value)
    if isinstance(node, ast.Attribute):
        return _HTTP_STATUS_NAME_MAP.get(node.attr)
    if isinstance(node, ast.Name):
        return _HTTP_STATUS_NAME_MAP.get(node.id)
    return None


_PYDANTIC_ROOTS = {"BaseModel", "SQLModel", "BaseSettings", "RootModel"}


_GENERIC_RETURNS = ("dict", "Dict", "Any", "dict[str, Any]", "Dict[str, Any]", "list[dict]", "List[dict]")


_GENERIC_RESPONSE_MODELS = ("dict", "Dict", "Any", "dict[str, Any]", "Dict[str, Any]")


_BUILTIN_EXC_BASES = ("Exception", "BaseException", "RuntimeError", "ValueError", "KeyError")


@dataclass
class _PyContractAcc:
    """Accumulator for Pydantic models, ORM tables, routes and exception facts of one scan."""

    orm_class_to_table: dict[str, str]
    all_tables: set[str]
    discovered_pydantic: set[str]
    pydantic_models: list[dict[str, Any]] = field(default_factory=list)
    http_exceptions: list[dict[str, Any]] = field(default_factory=list)
    custom_exceptions: list[dict[str, Any]] = field(default_factory=list)
    untyped_routes: list[dict[str, Any]] = field(default_factory=list)
    readers_by_table: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    writers_by_table: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))


def _parse_python_files(project_dir: Path) -> list[tuple[str, str, ast.Module]]:
    """Parse every non-test Python file into ``(rel_path, source, tree)`` tuples."""
    parsed_files: list[tuple[str, str, ast.Module]] = []
    for fpath in _iter_source_files(project_dir, {".py"}):
        rel = fpath.relative_to(project_dir).as_posix()
        if _is_test_path(rel) or _is_migration_path(rel):
            continue
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
            tree = astcache.parse(text, filename=rel)
        except (OSError, SyntaxError):
            continue
        parsed_files.append((rel, text, tree))
    return parsed_files


def _orm_tablename(stmt: ast.stmt) -> str | None:
    """Table name declared by a ``__tablename__ = "..."`` assignment, or None."""
    if not isinstance(stmt, ast.Assign):
        return None
    for tgt in stmt.targets:
        if (
            isinstance(tgt, ast.Name)
            and tgt.id == "__tablename__"
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        ):
            return stmt.value.value.strip().lower()
    return None


def _discover_pydantic_and_orm(parsed_files: list[tuple[str, str, ast.Module]]) -> tuple[set[str], dict[str, str]]:
    """Pass 1: discover Pydantic subclasses & ORM __tablename__."""
    discovered_pydantic: set[str] = set(_PYDANTIC_ROOTS)
    orm_class_to_table: dict[str, str] = {}
    for _ in range(3):
        changed = False
        for _rel, _text, tree in parsed_files:
            for node in astcache.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                bases = _extract_base_names(node)
                if any(b in discovered_pydantic for b in bases) and node.name not in discovered_pydantic:
                    discovered_pydantic.add(node.name)
                    changed = True
                for stmt in node.body:
                    table = _orm_tablename(stmt)
                    if table is not None:
                        orm_class_to_table[node.name] = table
        if not changed:
            break
    return discovered_pydantic, orm_class_to_table


def _pydantic_fields(node: ast.ClassDef) -> list[dict[str, Any]]:
    """Annotated fields of a Pydantic model class body."""
    fields: list[dict[str, Any]] = []
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            fname = stmt.target.id
            if fname.startswith("_") or fname == "model_config":
                continue
            ftype = _safe_unparse(stmt.annotation)
            has_default = stmt.value is not None
            is_opt = "Optional[" in ftype or "| None" in ftype or "None |" in ftype or has_default
            default_preview = repr(stmt.value.value)[:40] if isinstance(stmt.value, ast.Constant) else ""
            fields.append(
                {
                    "name": fname,
                    "type": ftype[:80],
                    "optional": is_opt,
                    "has_default": has_default,
                    "default": default_preview,
                }
            )
    return fields


def _scan_classes(acc: _PyContractAcc, tree: ast.Module, rel: str) -> None:
    """2a. Classes (Pydantic + Custom Exceptions)."""
    for node in astcache.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        bases = _extract_base_names(node)

        if any(b in acc.discovered_pydantic for b in bases):
            fields = _pydantic_fields(node)
            acc.pydantic_models.append(
                {
                    "name": node.name,
                    "file": rel,
                    "line": node.lineno,
                    "bases": bases,
                    "fields": fields,
                    "field_count": len(fields),
                }
            )

        if any(b in _BUILTIN_EXC_BASES or b.endswith(("Error", "Exception")) for b in bases):
            doc = (ast.get_docstring(node) or "").splitlines()[0].strip()[:120] if ast.get_docstring(node) else ""
            acc.custom_exceptions.append(
                {
                    "name": node.name,
                    "bases": bases,
                    "file": rel,
                    "line": node.lineno,
                    "docstring": doc,
                }
            )


def _classify_untyped(resp_model: str | None, ret_ann: str) -> tuple[bool, str]:
    """Whether a route lacks a typed response; returns (is_untyped, reason)."""
    if resp_model is None:
        if not ret_ann or ret_ann in _GENERIC_RETURNS:
            return True, "missing_response_model" if not ret_ann else f"generic_return:{ret_ann}"
        return False, ""
    if resp_model in _GENERIC_RESPONSE_MODELS:
        return True, f"generic_response_model:{resp_model}"
    return False, ""


def _scan_route_decorators(acc: _PyContractAcc, node: ast.FunctionDef | ast.AsyncFunctionDef, rel: str) -> None:
    """Check FastAPI / Flask route decorator for response_model & return annotation."""
    for dec in node.decorator_list:
        if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
            continue
        method = dec.func.attr.lower()
        if method not in ("get", "post", "put", "patch", "delete"):
            continue
        route_path = ""
        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
            route_path = dec.args[0].value
        resp_model = None
        for kw in dec.keywords:
            if kw.arg == "response_model":
                resp_model = _safe_unparse(kw.value)
        ret_ann = _safe_unparse(node.returns) if node.returns is not None else ""
        is_generic, reason = _classify_untyped(resp_model, ret_ann)
        if is_generic and route_path:
            acc.untyped_routes.append(
                {
                    "method": method.upper(),
                    "path": route_path,
                    "handler": node.name,
                    "file": rel,
                    "line": node.lineno,
                    "reason": reason,
                }
            )


def _record_http_exception(acc: _PyContractAcc, sub: ast.Call, rel: str, fn_name: str) -> None:
    """Record an ``HTTPException(...)`` call (status code, detail and location)."""
    sc: int | None = None
    detail_str = ""
    if sub.args:
        sc = _resolve_status_code(sub.args[0])
    if len(sub.args) >= 2:
        detail_str = _safe_unparse(sub.args[1])[:100]
    for kw in sub.keywords:
        if kw.arg == "status_code":
            sc = _resolve_status_code(kw.value)
        elif kw.arg == "detail":
            detail_str = _safe_unparse(kw.value)[:100]
    acc.http_exceptions.append(
        {
            "status_code": sc or 500,
            "detail": detail_str.strip("'\""),
            "file": rel,
            "line": sub.lineno,
            "function": fn_name,
        }
    )


def _record_orm_access(acc: _PyContractAcc, sub: ast.Call, callee: str, rel: str, fn_name: str) -> None:
    """ORM read/write detection."""
    if not sub.args:
        return
    ref = f"{rel}:{fn_name}"
    if callee in ("select", "query", "insert", "update", "delete"):
        arg_name = _safe_unparse(sub.args[0]).split(".")[-1]
        if arg_name in acc.orm_class_to_table:
            bucket = acc.readers_by_table if callee in ("select", "query") else acc.writers_by_table
            bucket[acc.orm_class_to_table[arg_name]].add(ref)
    elif callee in ("add", "add_all", "merge"):
        arg_src = _safe_unparse(sub.args[0])
        for cls_name, tbl in acc.orm_class_to_table.items():
            if cls_name in arg_src:
                acc.writers_by_table[tbl].add(ref)


def _callee_name(sub: ast.Call) -> str:
    """Simple name of the called function or method."""
    if isinstance(sub.func, ast.Name):
        return sub.func.id
    if isinstance(sub.func, ast.Attribute):
        return sub.func.attr
    return ""


def _record_sql_strings(acc: _PyContractAcc, fn_strings: list[str], rel: str, fn_name: str) -> None:
    """Record tables read/written by SQL strings found in a function."""
    if not (fn_strings and acc.all_tables):
        return
    joined = "\n".join(fn_strings)
    for rx, bucket in ((_SQL_READ_RE, acc.readers_by_table), (_SQL_WRITE_RE, acc.writers_by_table)):
        for m in rx.finditer(joined):
            tbl = m.group(1).split(".")[-1].lower()
            if tbl in acc.all_tables:
                bucket[tbl].add(f"{rel}:{fn_name}")


def _scan_functions(acc: _PyContractAcc, tree: ast.Module, rel: str) -> None:
    """2b. Functions: HTTPException, untyped API routes, DB R/W per function."""
    for node in astcache.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        _scan_route_decorators(acc, node, rel)

        fn_strings: list[str] = []
        for sub in astcache.walk(node):
            if isinstance(sub, ast.Call):
                callee = _callee_name(sub)
                if callee == "HTTPException":
                    _record_http_exception(acc, sub, rel, node.name)
                _record_orm_access(acc, sub, callee, rel, node.name)
            elif isinstance(sub, ast.Constant) and isinstance(sub.value, str) and len(sub.value) > 10:
                fn_strings.append(sub.value)
        _record_sql_strings(acc, fn_strings, rel, node.name)


def _scan_module_sql(acc: _PyContractAcc, text: str, rel: str) -> None:
    """2c. Module-level SQL strings (e.g. module constants)."""
    if not acc.all_tables:
        return
    for rx, bucket in ((_SQL_READ_RE, acc.readers_by_table), (_SQL_WRITE_RE, acc.writers_by_table)):
        for m in rx.finditer(text):
            tbl = m.group(1).split(".")[-1].lower()
            if tbl in acc.all_tables and not any(r.startswith(f"{rel}:") for r in bucket[tbl]):
                bucket[tbl].add(rel)


def _scan_python_contracts(
    project_dir: Path,
    known_tables: set[str],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, str],
    dict[str, set[str]],
    dict[str, set[str]],
]:
    """Collect Pydantic models, ORM tables, routes, exceptions and DB usage from parsed Python files."""
    parsed_files = _parse_python_files(project_dir)
    discovered_pydantic, orm_class_to_table = _discover_pydantic_and_orm(parsed_files)
    acc = _PyContractAcc(
        orm_class_to_table=orm_class_to_table,
        all_tables=set(known_tables) | set(orm_class_to_table.values()),
        discovered_pydantic=discovered_pydantic,
    )

    # Pass 2: extract models, exceptions, untyped routes, and DB R/W
    for rel, text, tree in parsed_files:
        _scan_classes(acc, tree, rel)
        _scan_functions(acc, tree, rel)
        _scan_module_sql(acc, text, rel)

    return (
        acc.pydantic_models,
        acc.http_exceptions,
        acc.custom_exceptions,
        acc.untyped_routes,
        orm_class_to_table,
        acc.readers_by_table,
        acc.writers_by_table,
    )
