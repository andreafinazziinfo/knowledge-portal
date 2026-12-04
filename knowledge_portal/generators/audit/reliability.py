"""Python AST reliability/SRE/API/DB checks (ADR-075 Health Engine 4.0 per-file scan)."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter
from typing import Any
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


_SECRET_PLACEHOLDER_HINTS = (
    "example",
    "changeme",
    "your_",
    "dummy",
    "placeholder",
    "xxxx",
    "test_",
    "fake",
    "sample",
    "localhost",
)


_SECRET_VAR_RE = re.compile(r"(?:secret|token|api_?key|passwd|password|private_?key)", re.IGNORECASE)


_PUBLIC_ROUTE_HINTS = (
    "/login",
    "/logout",
    "/auth",
    "/token",
    "/register",
    "/signup",
    "/health",
    "/ready",
    "/webhook",
    "/metrics",
    "/docs",
    "/openapi",
)


_AUTH_PARAM_HINTS = (
    "depends",
    "security",
    "auth",
    "current_user",
    "user",
    "token",
    "api_key",
    "session",
    "permission",
    "guard",
)


_HTTP_TIMEOUT_CALLS = frozenset({"get", "post", "put", "delete", "patch", "request", "head", "options"})


_HTTP_CLIENTS = frozenset({"requests", "httpx"})


_SUBPROCESS_CALLS = frozenset({"run", "call", "check_output", "check_call"})


_DB_QUERY_METHODS = frozenset({"execute", "executemany", "fetchall", "fetchone", "fetchmany", "query", "exec"})


_DB_RECEIVER_HINTS = ("db", "conn", "cursor", "cur", "session", "sess", "engine", "pool", "tx", "repo")


_ASYNC_BLOCKING_PATH_METHODS = frozenset({"read_text", "write_text", "read_bytes", "write_bytes"})


_ASYNC_BLOCKING_SUBPROCESS = frozenset({"run", "call", "check_output", "check_call", "popen"})


_ASYNC_BLOCKING_OS = frozenset({"system", "popen"})


_ASYNC_BLOCKING_SHUTIL = frozenset({"copy", "copy2", "copytree", "rmtree", "move"})


_UNCLOSED_RESOURCE_RECVS = frozenset({"sqlite3", "psycopg2", "httpx", "tempfile"})


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _call_name_parts(call: ast.Call) -> tuple[str, str]:
    """Return (receiver_lower, attr_or_func_lower) for an AST Call."""
    fn = call.func
    if isinstance(fn, ast.Name):
        return "", fn.id.lower()
    if isinstance(fn, ast.Attribute):
        attr = fn.attr.lower()
        if isinstance(fn.value, ast.Name):
            return fn.value.id.lower(), attr
        if isinstance(fn.value, ast.Attribute):
            return fn.value.attr.lower(), attr
        return "", attr
    return "", ""


def _is_dynamic_sql_arg(arg: ast.AST) -> bool:
    if isinstance(arg, ast.JoinedStr):
        return True
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)):
        return True
    return bool(isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format")


def _scan_python_ast_v4(
    rel: str,
    src: str,
    is_test: bool,
    is_cli: bool,
    owasp_findings: list[dict[str, Any]],
    silent_except: list[dict[str, Any]],
    missing_timeout: list[dict[str, Any]],
    async_blocking: list[dict[str, Any]],
    obs_samples: list[dict[str, Any]],
    n_plus_one: list[dict[str, Any]],
    unprotected_routes: list[dict[str, Any]],
    missing_resp_model: list[dict[str, Any]],
    test_smells: list[dict[str, Any]],
    counters: Counter[str],
    py_runtime_v2: list[dict[str, Any]] | None = None,
) -> None:
    """Single-pass Python AST scanner for all ADR-075 + ADR-080 P0.1/P0.2 checks."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError) as exc:
        logger.debug("skip unparsable %s: %s", rel, exc)
        return

    lines = src.splitlines()
    if py_runtime_v2 is None:
        py_runtime_v2 = []

    def _has_nosec(lineno: int) -> bool:
        if 1 <= lineno <= len(lines):
            return "nosec" in lines[lineno - 1]
        return False

    # 1. Test-file smells (only on test files)
    if is_test:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                lineno = getattr(node, "lineno", 1)
                for dec in node.decorator_list:
                    dec_src = ast.unparse(dec) if hasattr(ast, "unparse") else ""
                    if "skip" in dec_src.lower():
                        test_smells.append(
                            {"rule": "SKIPPED_TEST", "path": rel, "line": lineno, "detail": f"{node.name} is skipped"}
                        )
                        break
                has_assertion = False
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assert):
                        has_assertion = True
                    elif isinstance(sub, ast.Call):
                        recv, fname = _call_name_parts(sub)
                        if fname in ("raises", "warns", "fail") or fname.startswith("assert"):
                            has_assertion = True
                        if recv == "time" and fname == "sleep":
                            test_smells.append(
                                {
                                    "rule": "SLEEP_IN_TEST",
                                    "path": rel,
                                    "line": getattr(sub, "lineno", lineno),
                                    "detail": f"time.sleep() inside {node.name}",
                                }
                            )
                if not has_assertion:
                    test_smells.append(
                        {
                            "rule": "ASSERT_LESS_TEST",
                            "path": rel,
                            "line": lineno,
                            "detail": f"{node.name} has no assert / pytest.raises",
                        }
                    )
        return

    # 1b. ADR-080 P0.1: Pre-scan module for APIRouter/FastAPI instances & router-level dependencies
    declared_routers: set[str] = set()
    protected_routers: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
            _, cname = _call_name_parts(stmt.value)
            if cname in ("apirouter", "fastapi"):
                has_deps = any(kw.arg == "dependencies" for kw in stmt.value.keywords)
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        rname = tgt.id.lower()
                        declared_routers.add(rname)
                        if has_deps:
                            protected_routers.add(rname)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            _, cname = _call_name_parts(stmt.value)
            if cname == "include_router" and stmt.value.args:
                if any(kw.arg == "dependencies" for kw in stmt.value.keywords):
                    arg0 = stmt.value.args[0]
                    if isinstance(arg0, ast.Name):
                        rname = arg0.id.lower()
                        declared_routers.add(rname)
                        protected_routers.add(rname)

    def _is_mutable_default(d: ast.AST) -> bool:
        if isinstance(d, (ast.List, ast.Dict, ast.Set)):
            return True
        return bool(isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id in ("list", "dict", "set"))

    def _extract_target_names(target: ast.AST) -> set[str]:
        names: set[str] = set()
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                names.update(_extract_target_names(elt))
        return names

    def _has_close_call(fn_node: ast.AST) -> bool:
        for sub in ast.walk(fn_node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "close":
                return True
        return False

    def _is_resource_open_call(call: ast.Call) -> str | None:
        recv, fname = _call_name_parts(call)
        if recv == "" and fname == "open":
            return "open()"
        if recv == "sqlite3" and fname == "connect":
            return "sqlite3.connect()"
        if recv == "httpx" and fname in ("client", "asyncclient"):
            return f"httpx.{call.func.attr}()" if isinstance(call.func, ast.Attribute) else "httpx.Client()"
        if recv == "tempfile" and fname == "namedtemporaryfile":
            return "tempfile.NamedTemporaryFile()"
        return None

    # 2. Production Python AST single-pass walk with parent/loop/async/with/thread-offload context
    def _visit(
        node: ast.AST,
        in_async_fn: str | None,
        in_loop: bool,
        loop_vars: frozenset[str],
        in_with_item: bool,
        in_thread_offload: bool,
        enclosing_fn_has_close: bool,
    ) -> None:
        # High-entropy secret assignment check
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            val = node.value.value.strip()
            lineno = getattr(node, "lineno", 1)
            if len(val) >= 20 and " " not in val and not _has_nosec(lineno):
                low_val = val.lower()
                if not any(h in low_val for h in _SECRET_PLACEHOLDER_HINTS):
                    for tgt in node.targets:
                        tname = (
                            tgt.id
                            if isinstance(tgt, ast.Name)
                            else (tgt.attr if isinstance(tgt, ast.Attribute) else "")
                        )
                        if tname and _SECRET_VAR_RE.search(tname) and _shannon_entropy(val) >= 4.3:
                            owasp_findings.append(
                                {
                                    "severity": "CRITICAL",
                                    "rule": "HIGH_ENTROPY_SECRET",
                                    "path": rel,
                                    "line": lineno,
                                    "detail": f"High-entropy literal assigned to `{tname}` (H={_shannon_entropy(val):.2f})",
                                }
                            )
                            break

        # Reliability: Silent except: pass / bare except: + Swallowed Exception (ADR-080 P0.2)
        if isinstance(node, ast.ExceptHandler):
            lineno = getattr(node, "lineno", 1)
            if not _has_nosec(lineno):
                is_bare = node.type is None
                is_broad = is_bare or (
                    isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
                )
                is_pass_only = len(node.body) == 1 and (
                    isinstance(node.body[0], ast.Pass)
                    or (
                        isinstance(node.body[0], ast.Expr)
                        and isinstance(node.body[0].value, ast.Constant)
                        and node.body[0].value.value is Ellipsis
                    )
                )
                if is_bare or is_pass_only:
                    silent_except.append(
                        {
                            "path": rel,
                            "line": lineno,
                            "kind": "bare_except" if is_bare else "except_pass",
                        }
                    )
                if is_broad and len(node.body) == 1 and isinstance(node.body[0], ast.Return):
                    has_log_or_raise = False
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Raise):
                            has_log_or_raise = True
                            break
                        if isinstance(sub, ast.Call):
                            r_sub, f_sub = _call_name_parts(sub)
                            if any(h in r_sub for h in ("log", "logger", "logging", "sentry")) or f_sub in (
                                "exception",
                                "error",
                                "warning",
                                "warn",
                            ):
                                has_log_or_raise = True
                                break
                    if not has_log_or_raise:
                        py_runtime_v2.append(
                            {
                                "language": "python",
                                "severity": "HIGH",
                                "rule": "SWALLOWED_EXCEPTION",
                                "path": rel,
                                "line": lineno,
                                "detail": "Broad `except Exception:` silently returns without logging or re-raising.",
                                "remediation": "Log the exception (`logger.warning`/`logger.exception`) or catch a specific exception type.",
                            }
                        )

        # Mutable default arguments (ADR-080 P0.2) + API Contract Governance on route decorators
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_lineno = getattr(node, "lineno", 1)
            if not _has_nosec(fn_lineno):
                all_defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
                for d_node in all_defaults:
                    if _is_mutable_default(d_node):
                        py_runtime_v2.append(
                            {
                                "language": "python",
                                "severity": "MEDIUM",
                                "rule": "MUTABLE_DEFAULT_ARG",
                                "path": rel,
                                "line": fn_lineno,
                                "detail": f"Mutable default argument in `{node.name}()` (shared across calls).",
                                "remediation": "Use `None` as default and initialize inside the function body (`if arg is None: arg = []`).",
                            }
                        )
                        break

            # Late-binding closure in loop for inner def
            if in_loop and loop_vars and not _has_nosec(fn_lineno):
                bound_args = {a.arg for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs}
                used_names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
                leaked = sorted((used_names & loop_vars) - bound_args)
                if leaked:
                    py_runtime_v2.append(
                        {
                            "language": "python",
                            "severity": "MEDIUM",
                            "rule": "LATE_BINDING_CLOSURE",
                            "path": rel,
                            "line": fn_lineno,
                            "detail": f"Inner function `{node.name}` captures loop variable `{leaked[0]}` by reference.",
                            "remediation": f"Bind it as a default argument (`{leaked[0]}={leaked[0]}`) or use `functools.partial`.",
                        }
                    )

            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    recv, method = _call_name_parts(dec)
                    if method in ("post", "put", "patch", "delete") and (
                        recv in ("app", "router", "api_router", "bp", "blueprint") or recv in declared_routers
                    ):
                        route_str = ""
                        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                            route_str = dec.args[0].value
                        if any(h in route_str.lower() for h in _PUBLIC_ROUTE_HINTS):
                            continue
                        counters["mutating_routes_scanned"] += 1
                        lineno = getattr(node, "lineno", 1)
                        # Check auth dependency: router-level, decorator kwargs, or function args/defaults
                        dec_kw_names = {kw.arg for kw in dec.keywords if kw.arg}
                        has_auth = False
                        if recv in protected_routers:
                            has_auth = True
                            counters["router_protected_routes"] += 1
                        if not has_auth and "dependencies" in dec_kw_names:
                            has_auth = True
                        if not has_auth:
                            arg_names = [a.arg.lower() for a in node.args.args + node.args.kwonlyargs]
                            if any(any(h in an for h in _AUTH_PARAM_HINTS) for an in arg_names):
                                has_auth = True
                        if not has_auth:
                            defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
                            for d in defaults:
                                if isinstance(d, ast.Call):
                                    _, dn = _call_name_parts(d)
                                    if dn in ("depends", "security"):
                                        has_auth = True
                                        break
                        if not has_auth:
                            unprotected_routes.append(
                                {
                                    "path": rel,
                                    "line": lineno,
                                    "method": method.upper(),
                                    "route": route_str or node.name,
                                    "func": node.name,
                                }
                            )
                        if "response_model" not in dec_kw_names and node.returns is None:
                            missing_resp_model.append(
                                {
                                    "path": rel,
                                    "line": lineno,
                                    "method": method.upper(),
                                    "route": route_str or node.name,
                                    "func": node.name,
                                }
                            )

        # Late-binding closure in loop for lambda (ADR-080 P0.2)
        if isinstance(node, ast.Lambda) and in_loop and loop_vars:
            lineno = getattr(node, "lineno", 1)
            if not _has_nosec(lineno):
                bound_args = {a.arg for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs}
                used_names = {
                    n.id for n in ast.walk(node.body) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                }
                leaked = sorted((used_names & loop_vars) - bound_args)
                if leaked:
                    py_runtime_v2.append(
                        {
                            "language": "python",
                            "severity": "MEDIUM",
                            "rule": "LATE_BINDING_CLOSURE",
                            "path": rel,
                            "line": lineno,
                            "detail": f"`lambda` inside loop captures variable `{leaked[0]}` by late binding.",
                            "remediation": f"Capture loop variable eagerly: `lambda {leaked[0]}={leaked[0]}: ...`.",
                        }
                    )

        # Resource leak: open() / httpx.Client() / sqlite3.connect() assigned outside `with` (ADR-080 P0.2)
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and not in_with_item
            and not enclosing_fn_has_close
        ):
            lineno = getattr(node, "lineno", 1)
            if not _has_nosec(lineno):
                res_call = _is_resource_open_call(node.value)
                if res_call:
                    py_runtime_v2.append(
                        {
                            "language": "python",
                            "severity": "MEDIUM",
                            "rule": "UNCLOSED_RESOURCE",
                            "path": rel,
                            "line": lineno,
                            "detail": f"`{res_call}` assigned outside a `with` context manager without `.close()`.",
                            "remediation": f"Use `with {res_call} as ...:` to guarantee deterministic cleanup.",
                        }
                    )

        # Calls: SQLi AST, Missing timeout=, Async blocking I/O (extended), Observability print(), DB N+1 in loops
        if isinstance(node, ast.Call):
            lineno = getattr(node, "lineno", 1)
            recv, fname = _call_name_parts(node)
            kw_names = {kw.arg for kw in node.keywords if kw.arg}

            # SQLi AST: .execute(f"...") / + / % / .format()
            if fname in ("execute", "executemany", "raw") and node.args and not _has_nosec(lineno):
                if _is_dynamic_sql_arg(node.args[0]):
                    owasp_findings.append(
                        {
                            "severity": "CRITICAL",
                            "rule": "SQL_INJECTION_AST",
                            "path": rel,
                            "line": lineno,
                            "detail": f"Dynamic string interpolation in `.{fname}()` — use parameterized queries.",
                        }
                    )

            # Reliability: Missing timeout=
            if not _has_nosec(lineno):
                if (
                    (recv in _HTTP_CLIENTS and fname in _HTTP_TIMEOUT_CALLS)
                    or (recv == "subprocess" and fname in _SUBPROCESS_CALLS)
                    or fname == "urlopen"
                ):
                    if "timeout" not in kw_names:
                        missing_timeout.append(
                            {
                                "path": rel,
                                "line": lineno,
                                "call": f"{recv}.{fname}" if recv else fname,
                            }
                        )

            # Reliability: Blocking I/O inside async def (ADR-080 P0.2 extended, excludes to_thread/run_in_executor)
            if in_async_fn and not in_thread_offload and not _has_nosec(lineno):
                blocking_call: str | None = None
                if recv == "time" and fname == "sleep":
                    blocking_call = "time.sleep"
                elif recv == "requests" and fname in _HTTP_TIMEOUT_CALLS:
                    blocking_call = f"requests.{fname}"
                elif recv == "httpx" and fname in _HTTP_TIMEOUT_CALLS:
                    blocking_call = f"httpx.{fname}"
                elif recv == "" and fname == "open":
                    blocking_call = "open"
                elif recv == "subprocess" and fname in _ASYNC_BLOCKING_SUBPROCESS:
                    blocking_call = f"subprocess.{fname}"
                elif recv == "os" and fname in _ASYNC_BLOCKING_OS:
                    blocking_call = f"os.{fname}"
                elif fname == "urlopen":
                    blocking_call = f"{recv}.urlopen" if recv else "urlopen"
                elif recv in ("psycopg2", "sqlite3") and fname == "connect":
                    blocking_call = f"{recv}.connect"
                elif recv == "shutil" and fname in _ASYNC_BLOCKING_SHUTIL:
                    blocking_call = f"shutil.{fname}"
                elif fname in _ASYNC_BLOCKING_PATH_METHODS:
                    blocking_call = f"Path.{fname}"
                if blocking_call:
                    async_blocking.append(
                        {
                            "path": rel,
                            "line": lineno,
                            "func": in_async_fn,
                            "call": blocking_call,
                        }
                    )
                    py_runtime_v2.append(
                        {
                            "language": "python",
                            "severity": "CRITICAL",
                            "rule": "ASYNC_BLOCKING_IO",
                            "path": rel,
                            "line": lineno,
                            "detail": f"Blocking `{blocking_call}()` called directly inside `async def {in_async_fn}()`.",
                            "remediation": "Offload via `await asyncio.to_thread(...)` or use an async client (`aiofiles`/`httpx.AsyncClient`).",
                        }
                    )

            # Observability: print() in production code
            if not is_cli and recv == "" and fname == "print" and not _has_nosec(lineno):
                counters["prod_print_count"] += 1
                if len(obs_samples) < 20:
                    obs_samples.append({"kind": "print()", "path": rel, "line": lineno})

            # DB Governance: N+1 query inside loop
            if in_loop and fname in _DB_QUERY_METHODS and not _has_nosec(lineno):
                if recv and any(h in recv for h in _DB_RECEIVER_HINTS):
                    n_plus_one.append(
                        {
                            "path": rel,
                            "line": lineno,
                            "call": f"{recv}.{fname}()",
                        }
                    )

        # Recurse with updated context
        next_async = in_async_fn
        next_fn_close = enclosing_fn_has_close
        if isinstance(node, ast.AsyncFunctionDef):
            next_async = node.name
            next_fn_close = _has_close_call(node)
        elif isinstance(node, ast.FunctionDef):
            next_async = None
            next_fn_close = _has_close_call(node)

        next_loop = in_loop or isinstance(node, (ast.For, ast.AsyncFor, ast.While))
        next_loop_vars = loop_vars
        if isinstance(node, (ast.For, ast.AsyncFor)):
            next_loop_vars = loop_vars | _extract_target_names(node.target)

        next_offload = in_thread_offload
        if isinstance(node, ast.Call):
            _, call_fn = _call_name_parts(node)
            if call_fn in ("to_thread", "run_in_executor"):
                next_offload = True

        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                _visit(item, next_async, next_loop, next_loop_vars, True, next_offload, next_fn_close)
            for stmt in node.body:
                _visit(stmt, next_async, next_loop, next_loop_vars, False, next_offload, next_fn_close)
            return

        for child in ast.iter_child_nodes(node):
            _visit(child, next_async, next_loop, next_loop_vars, in_with_item, next_offload, next_fn_close)

    _visit(tree, None, False, frozenset(), False, False, False)
