"""Single-pass Python AST scanner behind ``_scan_python_ast_v4`` (ADR-075 + ADR-080 P0.1/P0.2 checks)."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from knowledge_portal.core import astcache
from knowledge_portal.generators.audit.reliability_checks import (
    _all_defaults,
    _classify_blocking_call,
    _extract_target_names,
    _has_auth_signature,
    _has_close_call,
    _is_mutable_default,
    _is_resource_open_call,
    _logs_or_raises,
    _runtime_finding,
)
from knowledge_portal.generators.audit.reliability_rules import (
    _DB_QUERY_METHODS,
    _DB_RECEIVER_HINTS,
    _HTTP_CLIENTS,
    _HTTP_TIMEOUT_CALLS,
    _PUBLIC_ROUTE_HINTS,
    _SECRET_PLACEHOLDER_HINTS,
    _SECRET_VAR_RE,
    _SUBPROCESS_CALLS,
    _call_name_parts,
    _is_dynamic_sql_arg,
    _shannon_entropy,
)

_FuncNode = ast.FunctionDef | ast.AsyncFunctionDef
_MUTATING_METHODS = ("post", "put", "patch", "delete")
_ROUTER_RECEIVERS = ("app", "router", "api_router", "bp", "blueprint")

_REMEDIATION_MUTABLE_DEFAULT = (
    "Use `None` as default and initialize inside the function body (`if arg is None: arg = []`)."
)
_REMEDIATION_ASYNC_BLOCKING = (
    "Offload via `await asyncio.to_thread(...)` or use an async client (`aiofiles`/`httpx.AsyncClient`)."
)


@dataclass(frozen=True)
class _Ctx:
    """Traversal context carried down the AST (async function, loop, ``with`` item, thread offload...)."""

    async_fn: str | None = None
    in_loop: bool = False
    loop_vars: frozenset[str] = frozenset()
    in_with_item: bool = False
    in_thread_offload: bool = False
    fn_has_close: bool = False


@dataclass
class ScanSinks:
    """Output collections the scanner appends findings to."""

    owasp_findings: list[dict[str, Any]]
    silent_except: list[dict[str, Any]]
    missing_timeout: list[dict[str, Any]]
    async_blocking: list[dict[str, Any]]
    obs_samples: list[dict[str, Any]]
    n_plus_one: list[dict[str, Any]]
    unprotected_routes: list[dict[str, Any]]
    missing_resp_model: list[dict[str, Any]]
    test_smells: list[dict[str, Any]]
    counters: Counter[str]
    py_runtime_v2: list[dict[str, Any]] = field(default_factory=list)


class ProductionScanner:
    """Walks one production module once, applying every per-node check with traversal context."""

    def __init__(
        self,
        rel: str,
        lines: list[str],
        is_cli: bool,
        sinks: ScanSinks,
        declared_routers: set[str],
        protected_routers: set[str],
    ) -> None:
        self.rel = rel
        self.lines = lines
        self.is_cli = is_cli
        self.sinks = sinks
        self.declared_routers = declared_routers
        self.protected_routers = protected_routers

    def has_nosec(self, lineno: int) -> bool:
        """True when the source line carries a ``nosec`` marker."""
        if 1 <= lineno <= len(self.lines):
            return "nosec" in self.lines[lineno - 1]
        return False

    # ---- traversal -------------------------------------------------------------------------------------------

    def visit(self, node: ast.AST, ctx: _Ctx) -> None:
        """Apply all checks to ``node`` then recurse with the updated context."""
        if isinstance(node, ast.Assign):
            self._check_secret(node)
        if isinstance(node, ast.ExceptHandler):
            self._check_except_handler(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._check_function(node, ctx)
        if isinstance(node, ast.Lambda) and ctx.in_loop and ctx.loop_vars:
            self._check_lambda(node, ctx)
        if isinstance(node, ast.Assign):
            self._check_resource_leak(node, ctx)
        if isinstance(node, ast.Call):
            self._check_call(node, ctx)

        child = self._child_ctx(node, ctx)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            item_ctx = _replace_with_item(child, True)
            for item in node.items:
                self.visit(item, item_ctx)
            body_ctx = _replace_with_item(child, False)
            for stmt in node.body:
                self.visit(stmt, body_ctx)
            return
        for sub in ast.iter_child_nodes(node):
            self.visit(sub, child)

    @staticmethod
    def _child_ctx(node: ast.AST, ctx: _Ctx) -> _Ctx:
        """Traversal context for the children of a node (async function, loop, offload, close-call tracking)."""
        async_fn = ctx.async_fn
        fn_has_close = ctx.fn_has_close
        if isinstance(node, ast.AsyncFunctionDef):
            async_fn = node.name
            fn_has_close = _has_close_call(node)
        elif isinstance(node, ast.FunctionDef):
            async_fn = None
            fn_has_close = _has_close_call(node)

        in_loop = ctx.in_loop or isinstance(node, (ast.For, ast.AsyncFor, ast.While))
        loop_vars = ctx.loop_vars
        if isinstance(node, (ast.For, ast.AsyncFor)):
            loop_vars = loop_vars | _extract_target_names(node.target)

        offload = ctx.in_thread_offload
        if isinstance(node, ast.Call) and _call_name_parts(node)[1] in ("to_thread", "run_in_executor"):
            offload = True
        return _Ctx(async_fn, in_loop, loop_vars, ctx.in_with_item, offload, fn_has_close)

    # ---- individual checks -----------------------------------------------------------------------------------

    def _check_secret(self, node: ast.Assign) -> None:
        """High-entropy secret literal assigned to a secret-looking name."""
        if not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            return
        val = node.value.value.strip()
        lineno = getattr(node, "lineno", 1)
        if len(val) < 20 or " " in val or self.has_nosec(lineno):
            return
        low_val = val.lower()
        if any(h in low_val for h in _SECRET_PLACEHOLDER_HINTS):
            return
        for tgt in node.targets:
            tname = tgt.id if isinstance(tgt, ast.Name) else (tgt.attr if isinstance(tgt, ast.Attribute) else "")
            if tname and _SECRET_VAR_RE.search(tname) and _shannon_entropy(val) >= 4.3:
                self.sinks.owasp_findings.append(
                    {
                        "severity": "CRITICAL",
                        "rule": "HIGH_ENTROPY_SECRET",
                        "path": self.rel,
                        "line": lineno,
                        "detail": f"High-entropy literal assigned to `{tname}` (H={_shannon_entropy(val):.2f})",
                    }
                )
                break

    def _check_except_handler(self, node: ast.ExceptHandler) -> None:
        """Silent ``except: pass`` / bare except and swallowed broad exceptions (ADR-080 P0.2)."""
        lineno = getattr(node, "lineno", 1)
        if self.has_nosec(lineno):
            return
        is_bare = node.type is None
        is_broad = is_bare or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
        is_pass_only = len(node.body) == 1 and (
            isinstance(node.body[0], ast.Pass)
            or (
                isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and node.body[0].value.value is Ellipsis
            )
        )
        if is_bare or is_pass_only:
            self.sinks.silent_except.append(
                {"path": self.rel, "line": lineno, "kind": "bare_except" if is_bare else "except_pass"}
            )
        if is_broad and len(node.body) == 1 and isinstance(node.body[0], ast.Return) and not _logs_or_raises(node):
            self.sinks.py_runtime_v2.append(
                _runtime_finding(
                    "HIGH",
                    "SWALLOWED_EXCEPTION",
                    self.rel,
                    lineno,
                    "Broad `except Exception:` silently returns without logging or re-raising.",
                    "Log the exception (`logger.warning`/`logger.exception`) or catch a specific exception type.",
                )
            )

    def _check_function(self, node: _FuncNode, ctx: _Ctx) -> None:
        """Mutable defaults, late-binding closures and route-decorator API governance."""
        fn_lineno = getattr(node, "lineno", 1)
        if not self.has_nosec(fn_lineno) and any(_is_mutable_default(d) for d in _all_defaults(node)):
            self.sinks.py_runtime_v2.append(
                _runtime_finding(
                    "MEDIUM",
                    "MUTABLE_DEFAULT_ARG",
                    self.rel,
                    fn_lineno,
                    f"Mutable default argument in `{node.name}()` (shared across calls).",
                    _REMEDIATION_MUTABLE_DEFAULT,
                )
            )

        if ctx.in_loop and ctx.loop_vars and not self.has_nosec(fn_lineno):
            bound_args = {a.arg for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs}
            used_names = {n.id for n in astcache.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            leaked = sorted((used_names & ctx.loop_vars) - bound_args)
            if leaked:
                self.sinks.py_runtime_v2.append(
                    _runtime_finding(
                        "MEDIUM",
                        "LATE_BINDING_CLOSURE",
                        self.rel,
                        fn_lineno,
                        f"Inner function `{node.name}` captures loop variable `{leaked[0]}` by reference.",
                        f"Bind it as a default argument (`{leaked[0]}={leaked[0]}`) or use `functools.partial`.",
                    )
                )

        for dec in node.decorator_list:
            if isinstance(dec, ast.Call):
                self._check_route_decorator(node, dec)

    def _check_route_decorator(self, node: _FuncNode, dec: ast.Call) -> None:
        """Mutating route without auth dependency / without ``response_model``."""
        recv, method = _call_name_parts(dec)
        if method not in _MUTATING_METHODS or not (recv in _ROUTER_RECEIVERS or recv in self.declared_routers):
            return
        route_str = ""
        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
            route_str = dec.args[0].value
        if any(h in route_str.lower() for h in _PUBLIC_ROUTE_HINTS):
            return
        counters = self.sinks.counters
        counters["mutating_routes_scanned"] += 1
        lineno = getattr(node, "lineno", 1)
        dec_kw_names = {kw.arg for kw in dec.keywords if kw.arg}
        if recv in self.protected_routers:
            has_auth = True
            counters["router_protected_routes"] += 1
        else:
            has_auth = "dependencies" in dec_kw_names or _has_auth_signature(node)
        entry = {
            "path": self.rel,
            "line": lineno,
            "method": method.upper(),
            "route": route_str or node.name,
            "func": node.name,
        }
        if not has_auth:
            self.sinks.unprotected_routes.append(dict(entry))
        if "response_model" not in dec_kw_names and node.returns is None:
            self.sinks.missing_resp_model.append(dict(entry))

    def _check_lambda(self, node: ast.Lambda, ctx: _Ctx) -> None:
        """Late-binding closure over a loop variable via ``lambda`` (ADR-080 P0.2)."""
        lineno = getattr(node, "lineno", 1)
        if self.has_nosec(lineno):
            return
        bound_args = {a.arg for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs}
        used_names = {n.id for n in astcache.walk(node.body) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        leaked = sorted((used_names & ctx.loop_vars) - bound_args)
        if leaked:
            self.sinks.py_runtime_v2.append(
                _runtime_finding(
                    "MEDIUM",
                    "LATE_BINDING_CLOSURE",
                    self.rel,
                    lineno,
                    f"`lambda` inside loop captures variable `{leaked[0]}` by late binding.",
                    f"Capture loop variable eagerly: `lambda {leaked[0]}={leaked[0]}: ...`.",
                )
            )

    def _check_resource_leak(self, node: ast.Assign, ctx: _Ctx) -> None:
        """open()/httpx.Client()/sqlite3.connect() assigned outside ``with`` without ``.close()``."""
        if not isinstance(node.value, ast.Call) or ctx.in_with_item or ctx.fn_has_close:
            return
        lineno = getattr(node, "lineno", 1)
        if self.has_nosec(lineno):
            return
        res_call = _is_resource_open_call(node.value)
        if res_call:
            self.sinks.py_runtime_v2.append(
                _runtime_finding(
                    "MEDIUM",
                    "UNCLOSED_RESOURCE",
                    self.rel,
                    lineno,
                    f"`{res_call}` assigned outside a `with` context manager without `.close()`.",
                    f"Use `with {res_call} as ...:` to guarantee deterministic cleanup.",
                )
            )

    def _check_sql_injection(self, node: ast.Call, fname: str, lineno: int) -> None:
        """Dynamic string interpolation in ``execute`` / ``executemany`` / ``raw`` calls."""
        if fname in ("execute", "executemany", "raw") and node.args and _is_dynamic_sql_arg(node.args[0]):
            self.sinks.owasp_findings.append(
                {
                    "severity": "CRITICAL",
                    "rule": "SQL_INJECTION_AST",
                    "path": self.rel,
                    "line": lineno,
                    "detail": f"Dynamic string interpolation in `.{fname}()` — use parameterized queries.",
                }
            )

    def _check_missing_timeout(self, node: ast.Call, recv: str, fname: str, lineno: int) -> None:
        """HTTP / subprocess / urlopen calls without ``timeout=``."""
        kw_names = {kw.arg for kw in node.keywords if kw.arg}
        needs_timeout = (
            (recv in _HTTP_CLIENTS and fname in _HTTP_TIMEOUT_CALLS)
            or (recv == "subprocess" and fname in _SUBPROCESS_CALLS)
            or fname == "urlopen"
        )
        if needs_timeout and "timeout" not in kw_names:
            self.sinks.missing_timeout.append(
                {"path": self.rel, "line": lineno, "call": f"{recv}.{fname}" if recv else fname}
            )

    def _check_async_blocking(self, recv: str, fname: str, lineno: int, ctx: _Ctx) -> None:
        """Blocking I/O called directly inside an ``async def`` (not offloaded to a thread)."""
        if not ctx.async_fn or ctx.in_thread_offload:
            return
        blocking_call = _classify_blocking_call(recv, fname)
        if blocking_call:
            self.sinks.async_blocking.append(
                {"path": self.rel, "line": lineno, "func": ctx.async_fn, "call": blocking_call}
            )
            self.sinks.py_runtime_v2.append(
                _runtime_finding(
                    "CRITICAL",
                    "ASYNC_BLOCKING_IO",
                    self.rel,
                    lineno,
                    f"Blocking `{blocking_call}()` called directly inside `async def {ctx.async_fn}()`.",
                    _REMEDIATION_ASYNC_BLOCKING,
                )
            )

    def _check_call(self, node: ast.Call, ctx: _Ctx) -> None:
        """SQLi AST, missing ``timeout=``, async blocking I/O, ``print()`` and DB N+1 in loops."""
        lineno = getattr(node, "lineno", 1)
        recv, fname = _call_name_parts(node)
        if self.has_nosec(lineno):
            return
        sinks = self.sinks

        self._check_sql_injection(node, fname, lineno)
        self._check_missing_timeout(node, recv, fname, lineno)
        self._check_async_blocking(recv, fname, lineno, ctx)

        if not self.is_cli and recv == "" and fname == "print":
            sinks.counters["prod_print_count"] += 1
            if len(sinks.obs_samples) < 20:
                sinks.obs_samples.append({"kind": "print()", "path": self.rel, "line": lineno})

        if ctx.in_loop and fname in _DB_QUERY_METHODS and recv and any(h in recv for h in _DB_RECEIVER_HINTS):
            sinks.n_plus_one.append({"path": self.rel, "line": lineno, "call": f"{recv}.{fname}()"})


def _replace_with_item(ctx: _Ctx, in_with_item: bool) -> _Ctx:
    """Copy of the context with a different ``in_with_item`` flag."""
    return _Ctx(ctx.async_fn, ctx.in_loop, ctx.loop_vars, in_with_item, ctx.in_thread_offload, ctx.fn_has_close)
