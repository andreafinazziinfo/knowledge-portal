"""
Knowledge Portal — Cloudflare-Style Code Mode Read-Only AST Sandbox (ADR-069).
Evaluates multi-step Python query pipelines against a read-only `portal` SDK
without using eval()/exec(), without imports, without I/O, and without access
to private/dunder attributes. 100% Python stdlib zero-dependency.

Isolation (reported as `"isolation"` in every response):

* ``"pool"``    - a small pool of long-lived worker processes started with the
  ``forkserver`` start method (``spawn`` on Windows / where forkserver is missing), so no
  fork ever happens from the multithreaded HTTP server. Workers rebuild the engine from
  ``project_dir`` / ``data_dir`` (cached per worker), apply RLIMIT_AS / RLIMIT_CPU per
  execution (POSIX) and are recycled after ``PORTAL_CODEMODE_RECYCLE_AFTER`` executions or
  on any limit breach. The parent enforces the wall-clock timeout (kill + replace).
* ``"process"`` - one forked, rlimit-constrained child per execution. Only used for engine
  objects a worker cannot rebuild (anything but ``PortalMcpEngine``, e.g. embedders/tests).
* ``"inline"``  - in-interpreter limits only (``PORTAL_CODEMODE_ISOLATION=inline`` or no
  process isolation available).
"""

from __future__ import annotations

import ast
import json
import math
import operator
import os
import signal
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Callable

MAX_STEPS = 5000
MAX_OUTPUT_BYTES = 32_768
MAX_CODE_BYTES = 8_192
MAX_RANGE = 10_000
MAX_STR_LEN = 1_000_000
MAX_COLLECTION_LEN = 100_000
MAX_INT_BITS = 256

DEFAULT_TIMEOUT_S = 5.0
DEFAULT_MAX_MEM_MB = 512
_TIMEOUT_MARGIN_S = 1.0


class CodeModeSecurityError(ValueError):
    """Raised when a Code Mode script attempts a disallowed operation."""


class CodeModeLimitError(RuntimeError):
    """Raised when a Code Mode script exceeds step or output limits."""


_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_CMP_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}

_SAFE_LIST_METHODS = frozenset({"append", "extend", "count", "index"})
_SAFE_DICT_METHODS = frozenset({"get", "keys", "values", "items"})
_SAFE_STR_METHODS = frozenset(
    {
        "lower",
        "upper",
        "strip",
        "lstrip",
        "rstrip",
        "startswith",
        "endswith",
        "split",
        "rsplit",
        "join",
        "replace",
        "find",
        "count",
    }
)


_SEQ_TYPES = (str, bytes, list, tuple)
_COLLECTION_TYPES = (list, tuple, set, frozenset, dict)


def _seq_cap(value: Any) -> int:
    return MAX_STR_LEN if isinstance(value, (str, bytes)) else MAX_COLLECTION_LEN


def _check_value(value: Any) -> Any:
    """Raise CodeModeLimitError if `value` is oversized; otherwise return it."""
    if isinstance(value, (str, bytes)):
        if len(value) > MAX_STR_LEN:
            raise CodeModeLimitError(f"String/bytes result exceeds {MAX_STR_LEN} characters")
    elif isinstance(value, _COLLECTION_TYPES):
        if len(value) > MAX_COLLECTION_LEN:
            raise CodeModeLimitError(f"Collection result exceeds {MAX_COLLECTION_LEN} items")
    elif isinstance(value, int) and not isinstance(value, bool):
        if value.bit_length() > MAX_INT_BITS:
            raise CodeModeLimitError(f"Integer result exceeds {MAX_INT_BITS} bits")
    return value


def _consume(iterable: Any, cap: int = MAX_COLLECTION_LEN) -> list[Any]:
    """Materialise an iterable, raising CodeModeLimitError past `cap` items."""
    try:
        if len(iterable) > cap:
            raise CodeModeLimitError(f"Iterable exceeds {cap} items")
    except TypeError:
        pass
    out: list[Any] = []
    for item in iterable:
        out.append(item)
        if len(out) > cap:
            raise CodeModeLimitError(f"Iterable exceeds {cap} items")
    return out


def _safe_range(*args: Any) -> range:
    if not 1 <= len(args) <= 3:
        raise CodeModeSecurityError("range() takes 1 to 3 arguments")
    if any(type(a) is not int for a in args):
        raise CodeModeSecurityError("range() arguments must be integers")
    r = range(*args)
    try:
        n = len(r)
    except OverflowError:
        raise CodeModeLimitError("range limit exceeded") from None
    if n > MAX_RANGE:
        raise CodeModeLimitError(f"range limit exceeded (max {MAX_RANGE} items)")
    return r


def _safe_list(iterable: Any = ()) -> list[Any]:
    return _consume(iterable)


def _safe_tuple(iterable: Any = ()) -> tuple[Any, ...]:
    return tuple(_consume(iterable))


def _safe_set(iterable: Any = ()) -> set[Any]:
    return set(_consume(iterable))


def _safe_dict(*args: Any, **kwargs: Any) -> dict[Any, Any]:
    if len(args) > 1:
        raise TypeError("dict expected at most 1 argument")
    if args:
        src = args[0]
        return dict(src if isinstance(src, dict) else _consume(src), **kwargs)
    return dict(**kwargs)


def _safe_any(iterable: Any) -> bool:
    return any(_consume(iterable))


def _safe_all(iterable: Any) -> bool:
    return all(_consume(iterable))


def _safe_enumerate(iterable: Any, start: int = 0) -> list[tuple[int, Any]]:
    return list(enumerate(_consume(iterable), start))


def _safe_zip(*iterables: Any) -> list[tuple[Any, ...]]:
    return list(zip(*[_consume(i) for i in iterables]))


def _safe_sum(iterable: Any, start: Any = 0) -> Any:
    if isinstance(start, bool) or not isinstance(start, (int, float)):
        raise CodeModeSecurityError("sum() start must be a number")
    return sum(_consume(iterable), start)


def _minmax(fn: Callable[..., Any]) -> Callable[..., Any]:
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        if not set(kwargs) <= {"key", "default"}:
            raise CodeModeSecurityError(f"{fn.__name__}() got unsupported keyword arguments")
        if len(args) == 1:
            args = (_consume(args[0]),)
        return fn(*args, **kwargs)

    return _wrapped


class PortalReadOnlySDK:
    """Explicit allowlisted read-only SDK exposed as `portal` inside Code Mode."""

    ALLOWED_METHODS = frozenset(
        {
            "search",
            "neighbors",
            "impact",
            "flows",
            "schema",
            "stack",
            "health",
            "api_catalog",
            "arch_diff",
            "call_graph",
            "ownership",
            "invariants",
            "validate_change",
            "mission_pack",
            "pr_context",
            "config_matrix",
            "iac_topology",
            "ai_registry",
            "compliance",
            "telemetry",
            "context_pack",
            "read_doc",
            "git_dag",
            "adr_graph",
            "mission_control",
        }
    )

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def search(self, query: str, limit: int = 15) -> dict[str, Any]:
        return self._engine.search(query, limit=limit)

    def neighbors(self, node_id: str, depth: int = 1) -> dict[str, Any]:
        return self._engine.graph_neighbors(node_id, depth=depth)

    def impact(self, target: str, max_depth: int = 3) -> dict[str, Any]:
        return self._engine.impact(target, max_depth=max_depth)

    def flows(self, query: str = "", limit: int = 10) -> dict[str, Any]:
        return self._engine.process_flow(query=query, limit=limit)

    def schema(self, table: str = "") -> dict[str, Any]:
        return self._engine.db_schema(table=table)

    def stack(self) -> dict[str, Any]:
        return self._engine.stack()

    def health(self) -> dict[str, Any]:
        return self._engine.health_audit()

    def api_catalog(self, query: str = "") -> dict[str, Any]:
        return self._engine.api_catalog(query=query)

    def arch_diff(self) -> dict[str, Any]:
        return self._engine.arch_diff()

    def call_graph(self, symbol: str = "", max_depth: int = 3) -> dict[str, Any]:
        return self._engine.call_graph(symbol=symbol, max_depth=max_depth)

    def ownership(self) -> dict[str, Any]:
        return self._engine.ownership()

    def invariants(self) -> dict[str, Any]:
        return self._engine.invariants()

    def validate_change(self, paths: list[str]) -> dict[str, Any]:
        return self._engine.validate_change(paths)

    def mission_pack(self, task: str, max_tokens: int = 6000) -> dict[str, Any]:
        return self._engine.mission_pack(task=task, max_tokens=max_tokens)

    def pr_context(self, base: str = "main") -> dict[str, Any]:
        return self._engine.pr_context(base=base)

    def config_matrix(self, drift_only: bool = False) -> dict[str, Any]:
        return self._engine.config_matrix(drift_only=drift_only)

    def iac_topology(self) -> dict[str, Any]:
        return self._engine.iac_topology()

    def ai_registry(self) -> dict[str, Any]:
        return self._engine.ai_registry()

    def compliance(self, framework: str = "all") -> dict[str, Any]:
        return self._engine.compliance_posture(framework=framework)

    def telemetry(self) -> dict[str, Any]:
        return self._engine.telemetry()

    def context_pack(self, topic: str, max_tokens: int = 4000) -> dict[str, Any]:
        return self._engine.context_pack(topic, max_tokens=max_tokens)

    def read_doc(self, path: str, max_chars: int = 8000) -> dict[str, Any]:
        return self._engine.read_doc(path, max_chars=max_chars)

    def git_dag(self, refresh: bool = False) -> dict[str, Any]:
        return self._engine.git_dag(refresh=refresh)

    def adr_graph(self, domain: str = "", status: str = "") -> dict[str, Any]:
        return self._engine.adr_graph(domain=domain, status=status)

    def mission_control(self, refresh: bool = False) -> dict[str, Any]:
        return self._engine.mission_control(refresh=refresh)


def get_codemode_sdk_reference(topic: str = "") -> dict[str, Any]:
    """Return typed SDK reference for `portal_discover` (~1k token footprint)."""
    methods = [
        {
            "call": "portal.search(query, limit=15)",
            "returns": "{query, engine, count, results: [{name, category, path, tab, subtitle}]}",
        },
        {"call": "portal.neighbors(node_id, depth=1)", "returns": "{query, depth, matched_nodes, neighbors, edges}"},
        {
            "call": "portal.impact(target, max_depth=3)",
            "returns": "{target, risk, counts: {d1, d2, d3, total}, by_depth, affected_flows}",
        },
        {"call": "portal.flows(query='', limit=10)", "returns": "{query, count, flows}"},
        {"call": "portal.schema(table='')", "returns": "{table, count, tables}"},
        {"call": "portal.stack()", "returns": "Technology stack inventory dict"},
        {
            "call": "portal.health()",
            "returns": "{summary: {health_score, grade, cycle_count, orphan_count, ...}, cycles, orphans, god_files, layer_violations}",
        },
        {
            "call": "portal.api_catalog(query='')",
            "returns": "{summary, tags, endpoints: [{method, path, tag, handler, file, line, auth, response_model}]}",
        },
        {
            "call": "portal.arch_diff()",
            "returns": "{has_previous_snapshot, summary: {score_delta, cycle_delta, added_modules, ...}, history}",
        },
        {
            "call": "portal.call_graph(symbol='', max_depth=3)",
            "returns": "{summary, chains} or {query, count, matches: [{id, signature, callers, callees, db_tables}]}",
        },
        {
            "call": "portal.ownership()",
            "returns": "{codeowners_file, domains: [{domain, bus_factor, codeowners, conway_status}]}",
        },
        {"call": "portal.invariants()", "returns": "{rules_file, builtin_invariants: [{id, severity, rule}]}"},
        {"call": "portal.validate_change(paths)", "returns": "{allowed, violations, warnings}"},
        {
            "call": "portal.mission_pack(task, max_tokens=6000)",
            "returns": "{task, target_files, estimated_tokens, validation, markdown}",
        },
        {"call": "portal.pr_context(base='main')", "returns": "{stale_docs, impacted_tests, pr_comment_markdown}"},
        {"call": "portal.telemetry()", "returns": "Live host & portal sync telemetry dict"},
        {"call": "portal.context_pack(topic, max_tokens=4000)", "returns": "{topic, estimated_tokens, markdown}"},
        {"call": "portal.read_doc(path, max_chars=8000)", "returns": "{path, content, truncated}"},
        {
            "call": "portal.git_dag(refresh=False)",
            "returns": "{default_branch, summary, worktrees, open_prs, stacked_chains, merge_order, workflows}",
        },
        {
            "call": "portal.adr_graph(domain='', status='')",
            "returns": "{total_adrs, by_status, by_domain, nodes, edges, runbooks}",
        },
        {
            "call": "portal.mission_control(refresh=False)",
            "returns": "{kpis, subsystems, anomalies, quick_jumps, hub_extension}",
        },
    ]
    q = (topic or "").strip().lower()
    if q:
        filtered = [m for m in methods if q in m["call"].lower() or q in m["returns"].lower()]
        if filtered:
            methods = filtered
    return {
        "mode": "cloudflare-style-codemode-readonly",
        "usage": "Write a short Python snippet using `portal.<method>(...)` and assign the final value to `result` (or end with an expression). Imports, I/O, and private attributes are blocked.",
        "builtins": [
            "len",
            "sorted",
            "min",
            "max",
            "sum",
            "any",
            "all",
            "list",
            "dict",
            "set",
            "tuple",
            "str",
            "int",
            "float",
            "bool",
            "round",
            "enumerate",
            "zip",
            "range",
        ],
        "methods": methods,
    }


class _SafeAstEvaluator:
    """Strictly allowlisted AST interpreter — never calls Python eval()/exec()."""

    def __init__(self, sdk: PortalReadOnlySDK, max_steps: int = MAX_STEPS) -> None:
        self._sdk = sdk
        self._max_steps = max_steps
        self._steps = 0
        self._env: dict[str, Any] = {
            "portal": sdk,
            "len": len,
            "min": _minmax(min),
            "max": _minmax(max),
            "sum": _safe_sum,
            "any": _safe_any,
            "all": _safe_all,
            "list": _safe_list,
            "dict": _safe_dict,
            "set": _safe_set,
            "tuple": _safe_tuple,
            "str": str,
            "int": int,
            "float": float,
            "bool": bool,
            "round": round,
            "enumerate": _safe_enumerate,
            "zip": _safe_zip,
            "range": _safe_range,
            "sorted": self._safe_sorted,
        }

    def _tick(self) -> None:
        self._steps += 1
        if self._steps > self._max_steps:
            raise CodeModeLimitError(f"Execution exceeded max step budget ({self._max_steps})")

    def _safe_sorted(self, iterable: Any, key: Any = None, reverse: bool = False) -> list[Any]:
        if key is not None and not callable(key):
            raise CodeModeSecurityError("sorted() key must be a safe lambda")
        return sorted(_consume(iterable), key=key, reverse=bool(reverse))

    @staticmethod
    def _binop(op_type: type[ast.operator], left: Any, right: Any) -> Any:
        op_fn = _BIN_OPS.get(op_type)
        if op_fn is None:
            raise CodeModeSecurityError(f"Disallowed binary operator: {op_type.__name__}")
        if op_type is ast.Mod and isinstance(left, (str, bytes, bytearray)):
            raise CodeModeSecurityError("String '%' formatting is disallowed (use f-strings)")
        if op_type is ast.Mult:
            seq, count = (left, right) if isinstance(left, _SEQ_TYPES) else (right, left)
            if isinstance(seq, _SEQ_TYPES) and isinstance(count, int) and count > 0:
                if len(seq) * count > _seq_cap(seq):
                    raise CodeModeLimitError("Sequence repetition result too large")
        elif op_type is ast.Add and isinstance(left, _SEQ_TYPES) and isinstance(right, _SEQ_TYPES):
            if len(left) + len(right) > _seq_cap(left):
                raise CodeModeLimitError("Sequence concatenation result too large")
        return _check_value(op_fn(left, right))

    def run(self, code: str) -> Any:
        if not isinstance(code, str) or not code.strip():
            raise CodeModeSecurityError("Empty code snippet")
        if len(code.encode("utf-8")) > MAX_CODE_BYTES:
            raise CodeModeLimitError(f"Code exceeds {MAX_CODE_BYTES} byte limit")
        try:
            tree = ast.parse(code, mode="exec")
        except SyntaxError as exc:
            raise CodeModeSecurityError(f"Syntax error: {exc}") from exc

        last_val: Any = None
        for stmt in tree.body:
            last_val = self._exec_stmt(stmt)

        if "result" in self._env:
            return self._env["result"]
        return last_val

    def _exec_stmt(self, node: ast.stmt) -> Any:
        self._tick()
        if isinstance(node, ast.Expr):
            return self._eval_expr(node.value)
        if isinstance(node, ast.Assign):
            val = self._eval_expr(node.value)
            for target in node.targets:
                self._assign_target(target, val)
            return val
        if isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name):
                raise CodeModeSecurityError("Augmented assignment only supported on variable names")
            if type(node.op) not in _BIN_OPS:
                raise CodeModeSecurityError(f"Disallowed operator: {type(node.op).__name__}")
            cur = self._lookup_name(node.target.id)
            new_val = self._binop(type(node.op), cur, self._eval_expr(node.value))
            self._set_name(node.target.id, new_val)
            return new_val
        if isinstance(node, ast.If):
            branch = node.body if self._eval_expr(node.test) else node.orelse
            res = None
            for s in branch:
                res = self._exec_stmt(s)
            return res
        if isinstance(node, ast.For):
            iterable = self._eval_expr(node.iter)
            res = None
            for item in iterable:
                self._tick()
                self._assign_target(node.target, item)
                for s in node.body:
                    res = self._exec_stmt(s)
            return res
        if isinstance(node, ast.Pass):
            return None
        raise CodeModeSecurityError(f"Disallowed statement: {type(node).__name__}")

    def _set_name(self, name: str, val: Any) -> None:
        if name.startswith("_") or name == "portal":
            raise CodeModeSecurityError(f"Cannot assign to protected identifier '{name}'")
        self._env[name] = val

    def _assign_target(self, target: ast.AST, val: Any) -> None:
        if isinstance(target, ast.Name):
            self._set_name(target.id, val)
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = _consume(val)
            if len(items) != len(target.elts):
                raise CodeModeSecurityError("Unpacking length mismatch")
            for elt, item in zip(target.elts, items):
                self._assign_target(elt, item)
        elif isinstance(target, ast.Subscript):
            container = self._eval_expr(target.value)
            key = self._eval_expr(target.slice)
            if not isinstance(container, (dict, list)):
                raise CodeModeSecurityError("Subscript assignment only allowed on dict or list")
            container[key] = val
        else:
            raise CodeModeSecurityError(f"Disallowed assignment target: {type(target).__name__}")

    def _lookup_name(self, name: str) -> Any:
        if name.startswith("_"):
            raise CodeModeSecurityError(f"Access to private identifier '{name}' is blocked")
        if name not in self._env:
            raise CodeModeSecurityError(f"Unknown identifier '{name}'")
        return self._env[name]

    def _eval_expr(self, node: ast.AST) -> Any:
        self._tick()
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self._lookup_name(node.id)
        if isinstance(node, ast.List):
            return [self._eval_expr(e) for e in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(self._eval_expr(e) for e in node.elts)
        if isinstance(node, ast.Set):
            return {self._eval_expr(e) for e in node.elts}
        if isinstance(node, ast.Dict):
            return {self._eval_expr(k): self._eval_expr(v) for k, v in zip(node.keys, node.values) if k is not None}
        if isinstance(node, ast.UnaryOp):
            unary_fn = _UNARY_OPS.get(type(node.op))
            if unary_fn is None:
                raise CodeModeSecurityError(f"Disallowed unary operator: {type(node.op).__name__}")
            return unary_fn(self._eval_expr(node.operand))
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _BIN_OPS:
                raise CodeModeSecurityError(f"Disallowed binary operator: {type(node.op).__name__}")
            return self._binop(type(node.op), self._eval_expr(node.left), self._eval_expr(node.right))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                val: Any = True
                for v in node.values:
                    val = self._eval_expr(v)
                    if not val:
                        return val
                return val
            if isinstance(node.op, ast.Or):
                val = False
                for v in node.values:
                    val = self._eval_expr(v)
                    if val:
                        return val
                return val
            raise CodeModeSecurityError("Disallowed BoolOp")
        if isinstance(node, ast.Compare):
            left = self._eval_expr(node.left)
            for op, comp in zip(node.ops, node.comparators):
                cmp_fn = _CMP_OPS.get(type(op))
                if cmp_fn is None:
                    raise CodeModeSecurityError(f"Disallowed comparator: {type(op).__name__}")
                right = self._eval_expr(comp)
                if not cmp_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self._eval_expr(node.body) if self._eval_expr(node.test) else self._eval_expr(node.orelse)
        if isinstance(node, ast.Subscript):
            container = self._eval_expr(node.value)
            if isinstance(node.slice, ast.Slice):
                low = self._eval_expr(node.slice.lower) if node.slice.lower is not None else None
                up = self._eval_expr(node.slice.upper) if node.slice.upper is not None else None
                step = self._eval_expr(node.slice.step) if node.slice.step is not None else None
                return container[slice(low, up, step)]
            return container[self._eval_expr(node.slice)]
        if isinstance(node, ast.ListComp):
            return self._eval_comp(node.generators, lambda: self._eval_expr(node.elt))
        if isinstance(node, ast.SetComp):
            return set(self._eval_comp(node.generators, lambda: self._eval_expr(node.elt)))
        if isinstance(node, ast.DictComp):
            pairs = self._eval_comp(
                node.generators,
                lambda: (self._eval_expr(node.key), self._eval_expr(node.value)),
            )
            return dict(pairs)
        if isinstance(node, ast.Lambda):
            arg_names = [a.arg for a in node.args.args]
            if any(a.startswith("_") for a in arg_names):
                raise CodeModeSecurityError("Lambda argument cannot start with '_'")

            def _safe_lambda(*args: Any) -> Any:
                if len(args) != len(arg_names):
                    raise CodeModeSecurityError("Lambda argument count mismatch")
                saved = {k: self._env.get(k) for k in arg_names}
                existed = {k: (k in self._env) for k in arg_names}
                try:
                    for k, v in zip(arg_names, args):
                        self._env[k] = v
                    return self._eval_expr(node.body)
                finally:
                    for k in arg_names:
                        if existed[k]:
                            self._env[k] = saved[k]
                        else:
                            self._env.pop(k, None)

            return _safe_lambda
        if isinstance(node, ast.Attribute):
            return self._eval_attribute(node)
        if isinstance(node, ast.Call):
            return self._eval_call(node)
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            total = 0
            for v in node.values:
                piece = _check_value(str(self._eval_expr(v)))
                total += len(piece)
                if total > MAX_STR_LEN:
                    raise CodeModeLimitError(f"String result exceeds {MAX_STR_LEN} characters")
                parts.append(piece)
            return "".join(parts)
        if isinstance(node, ast.FormattedValue):
            return self._eval_expr(node.value)
        raise CodeModeSecurityError(f"Disallowed expression: {type(node).__name__}")

    def _eval_comp(self, generators: list[ast.comprehension], emit: Callable[[], Any]) -> list[Any]:
        results: list[Any] = []

        def _recurse(idx: int) -> None:
            if idx >= len(generators):
                results.append(emit())
                if len(results) > MAX_COLLECTION_LEN:
                    raise CodeModeLimitError(f"Collection result exceeds {MAX_COLLECTION_LEN} items")
                return
            gen = generators[idx]
            for item in self._eval_expr(gen.iter):
                self._tick()
                self._assign_target(gen.target, item)
                if all(self._eval_expr(cond) for cond in gen.ifs):
                    _recurse(idx + 1)

        _recurse(0)
        return results

    def _eval_attribute(self, node: ast.Attribute) -> Any:
        attr = node.attr
        if attr.startswith("_"):
            raise CodeModeSecurityError(f"Access to private/dunder attribute '{attr}' is blocked")
        obj = self._eval_expr(node.value)
        if isinstance(obj, PortalReadOnlySDK):
            if attr not in PortalReadOnlySDK.ALLOWED_METHODS:
                raise CodeModeSecurityError(f"Unknown portal method '{attr}'")
            return getattr(obj, attr)
        if isinstance(obj, dict) and attr in _SAFE_DICT_METHODS:
            return getattr(obj, attr)
        if isinstance(obj, list) and attr in _SAFE_LIST_METHODS:
            return getattr(obj, attr)
        if isinstance(obj, str) and attr in _SAFE_STR_METHODS:
            if attr == "join":
                return self._guarded_join(obj)
            if attr == "replace":
                return self._guarded_replace(obj)
            return getattr(obj, attr)
        raise CodeModeSecurityError(f"Disallowed attribute access '{attr}' on {type(obj).__name__}")

    @staticmethod
    def _guarded_join(sep: str) -> Callable[[Any], str]:
        def _join(iterable: Any) -> str:
            items = _consume(iterable)
            total = sum(len(i) for i in items if isinstance(i, str))
            total += len(sep) * max(len(items) - 1, 0)
            if total > MAX_STR_LEN:
                raise CodeModeLimitError(f"String result exceeds {MAX_STR_LEN} characters")
            return sep.join(items)

        return _join

    @staticmethod
    def _guarded_replace(text: str) -> Callable[..., str]:
        def _replace(old: Any, new: Any, count: int = -1) -> str:
            if isinstance(old, str) and isinstance(new, str) and isinstance(count, int):
                occurrences = len(text) + 1 if old == "" else text.count(old)
                if count >= 0:
                    occurrences = min(occurrences, count)
                if len(text) + occurrences * (len(new) - len(old)) > MAX_STR_LEN:
                    raise CodeModeLimitError(f"String result exceeds {MAX_STR_LEN} characters")
            return text.replace(old, new, count)

        return _replace

    def _eval_call(self, node: ast.Call) -> Any:
        fn = self._eval_expr(node.func)
        if not callable(fn):
            raise CodeModeSecurityError("Target is not callable")
        args = [self._eval_expr(a) for a in node.args]
        kwargs: dict[str, Any] = {}
        for kw in node.keywords:
            if kw.arg is None or kw.arg.startswith("_"):
                raise CodeModeSecurityError("Disallowed keyword argument")
            kwargs[kw.arg] = self._eval_expr(kw.value)
        result = _check_value(fn(*args, **kwargs))
        receiver = getattr(fn, "__self__", None)
        if isinstance(receiver, _COLLECTION_TYPES):
            _check_value(receiver)
        return result


def _run_inline(engine: Any, code: str, max_steps: int) -> dict[str, Any]:
    """Evaluate in the current process using only the in-interpreter limits."""
    sdk = PortalReadOnlySDK(engine)
    evaluator = _SafeAstEvaluator(sdk, max_steps=max_steps)
    try:
        raw_result = evaluator.run(code)
        serialized = json.dumps(raw_result, ensure_ascii=False, default=str)
    except RecursionError:
        raise CodeModeLimitError("Code Mode recursion limit exceeded") from None
    except MemoryError:
        raise CodeModeLimitError("Code Mode memory limit exceeded") from None
    if len(serialized.encode("utf-8")) > MAX_OUTPUT_BYTES:
        serialized = serialized[:MAX_OUTPUT_BYTES] + "... [TRUNCATED]"
        return {
            "ok": True,
            "steps": evaluator._steps,
            "truncated": True,
            "result_preview": serialized,
        }
    return {
        "ok": True,
        "steps": evaluator._steps,
        "truncated": False,
        "result": json.loads(serialized),
    }


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _current_vm_bytes() -> int:
    try:
        with open("/proc/self/statm", encoding="ascii") as fh:
            pages = int(fh.read().split()[0])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def _child_main(conn: Any, engine: Any, code: str, max_steps: int, mem_mb: float, timeout_s: float) -> None:
    payload: dict[str, Any]
    try:
        import resource

        # RLIMIT_AS counts the whole (inherited) address space, so allow `mem_mb` on top of it.
        limit = int(_current_vm_bytes() + mem_mb * 1024 * 1024)
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY:
            limit = min(limit, hard)
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
        cpu = max(1, math.ceil(timeout_s))
        _, cpu_hard = resource.getrlimit(resource.RLIMIT_CPU)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu_hard if cpu_hard != resource.RLIM_INFINITY else cpu + 1))
        payload = {"t": "ok", "v": _run_inline(engine, code, max_steps)}
    except CodeModeSecurityError as exc:
        payload = {"t": "security", "v": str(exc)}
    except CodeModeLimitError as exc:
        payload = {"t": "limit", "v": str(exc)}
    except MemoryError:
        payload = {"t": "limit", "v": "Code Mode memory limit exceeded"}
    except BaseException as exc:  # noqa: BLE001 - everything must cross the pipe
        payload = {"t": "error", "v": f"{type(exc).__name__}: {exc}"}
    try:
        conn.send_bytes(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
    except BaseException:  # noqa: BLE001
        pass
    finally:
        os._exit(0)


# ---------------------------------------------------------------------------
# Worker pool (forkserver / spawn)
# ---------------------------------------------------------------------------
DEFAULT_RECYCLE_AFTER = 200
_WORKER_START_TIMEOUT_S = 15.0
_ACQUIRE_TIMEOUT_MARGIN_S = 5.0


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _data_fingerprint(data_dir: Path) -> list[int]:
    """(file count, newest mtime_ns) over the data dir and the optional sibling views/data dir."""
    count, newest = 0, 0
    for d in (data_dir, data_dir.parent / "views" / "data"):
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    count += 1
                    newest = max(newest, st.st_mtime_ns)
        except OSError:
            continue
    return [count, newest]


def _apply_limits(mem_mb: float, timeout_s: float) -> None:
    """Per-execution RLIMIT_AS / RLIMIT_CPU relative to the worker's current usage (POSIX only)."""
    try:
        import resource
    except ImportError:  # Windows: only the parent's wall-clock timeout applies
        return
    limit = int(_current_vm_bytes() + mem_mb * 1024 * 1024)
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    if _current_vm_bytes():
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    ru = resource.getrusage(resource.RUSAGE_SELF)
    cpu = int(ru.ru_utime + ru.ru_stime) + max(1, math.ceil(timeout_s))
    _, cpu_hard = resource.getrlimit(resource.RLIMIT_CPU)
    if cpu_hard != resource.RLIM_INFINITY:
        cpu = min(cpu, cpu_hard)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu_hard))


def _worker_execute(req: dict[str, Any], engines: dict[tuple[str, str], tuple[Any, Any]]) -> dict[str, Any]:
    try:
        from knowledge_portal.mcp_server import PortalMcpEngine

        project_dir, data_dir = str(req["project_dir"]), str(req["data_dir"])
        cached = engines.get((project_dir, data_dir))
        if cached is None or cached[1] != req["fp"]:
            engines[(project_dir, data_dir)] = (
                PortalMcpEngine(Path(project_dir), Path(data_dir), portal_url=str(req["portal_url"])),
                req["fp"],
            )
        engine = engines[(project_dir, data_dir)][0]
        _apply_limits(float(req["mem_mb"]), float(req["timeout_s"]))
        return {"t": "ok", "v": _run_inline(engine, str(req["code"]), int(req["max_steps"]))}
    except CodeModeSecurityError as exc:
        return {"t": "security", "v": str(exc)}
    except CodeModeLimitError as exc:
        return {"t": "limit", "v": str(exc)}
    except MemoryError:
        return {"t": "limit", "v": "Code Mode memory limit exceeded"}
    except BaseException as exc:  # noqa: BLE001 - everything must cross the pipe
        return {"t": "error", "v": f"{type(exc).__name__}: {exc}"}


def _worker_main(conn: Any) -> None:
    """Worker loop: one JSON request in, one JSON payload out; exits on limit breach (recycled)."""
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent decides when workers stop
    except (ValueError, OSError):
        pass
    engines: dict[tuple[str, str], tuple[Any, Any]] = {}
    try:
        conn.send_bytes(b"ready")
        while True:
            try:
                raw = conn.recv_bytes()
            except (EOFError, OSError):
                return
            if raw == b"stop":
                return
            payload = _worker_execute(json.loads(raw.decode("utf-8")), engines)
            try:
                conn.send_bytes(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
            except (OSError, ValueError):
                return
            if payload["t"] in ("limit", "error"):
                return  # limit breach / unexpected failure: let the parent replace this worker
    finally:
        os._exit(0)


class _Worker:
    def __init__(self, proc: Any, conn: Any) -> None:
        self.proc, self.conn, self.uses = proc, conn, 0

    @property
    def pid(self) -> int | None:
        return self.proc.pid  # type: ignore[no-any-return]

    def alive(self) -> bool:
        return bool(self.proc.is_alive())

    def kill(self) -> None:
        try:
            self.proc.kill()
            self.proc.join(2)
        except (OSError, ValueError, AttributeError):
            pass
        try:
            self.conn.close()
        except OSError:
            pass

    def stop(self) -> None:
        try:
            self.conn.send_bytes(b"stop")
            self.proc.join(1)
        except (OSError, ValueError):
            pass
        self.kill()


def _pool_start_method() -> str:
    import multiprocessing

    methods = multiprocessing.get_all_start_methods()
    if os.name != "nt" and "forkserver" in methods:
        return "forkserver"
    return "spawn"


class _WorkerPool:
    def __init__(self, size: int, recycle_after: int, method: str) -> None:
        import multiprocessing

        self.size, self.recycle_after, self.method = size, recycle_after, method
        self._ctx: Any = multiprocessing.get_context(method)
        if method == "forkserver":
            try:
                self._ctx.set_forkserver_preload(["knowledge_portal.codemode_sandbox", "knowledge_portal.mcp_server"])
            except (AttributeError, ValueError):
                pass
        self._cond = threading.Condition()
        self._idle: list[_Worker] = []
        self._total = 0
        self._closed = False
        self.started = 0  # workers ever spawned (observability / tests)

    def key(self) -> tuple[int, int, str]:
        return (self.size, self.recycle_after, self.method)

    def _spawn(self) -> _Worker | None:
        parent_conn, child_conn = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(target=_worker_main, args=(child_conn,), daemon=True)
        try:
            proc.start()
        except (OSError, RuntimeError, ValueError):
            parent_conn.close()
            child_conn.close()
            return None
        child_conn.close()
        worker = _Worker(proc, parent_conn)
        try:
            if not parent_conn.poll(_WORKER_START_TIMEOUT_S) or parent_conn.recv_bytes() != b"ready":
                raise OSError("worker did not become ready")
        except (EOFError, OSError):
            worker.kill()
            return None
        self.started += 1
        return worker

    def _acquire(self, wait_s: float) -> _Worker | None:
        deadline = time.monotonic() + wait_s
        with self._cond:
            while True:
                if self._closed:
                    return None
                while self._idle:
                    w = self._idle.pop()
                    if w.alive():
                        return w
                    w.kill()
                    self._total -= 1
                if self._total < self.size:
                    self._total += 1
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CodeModeLimitError("Code Mode is busy; try again shortly")
                self._cond.wait(remaining)
        worker = self._spawn()
        if worker is None:
            with self._cond:
                self._total -= 1
                self._cond.notify()
        return worker

    def _release(self, worker: _Worker, reusable: bool) -> None:
        with self._cond:
            if reusable and not self._closed and worker.alive() and worker.uses < self.recycle_after:
                self._idle.append(worker)
            else:
                worker.kill()
                self._total -= 1
            self._cond.notify()

    def run(self, req: dict[str, Any], timeout_s: float) -> dict[str, Any] | None:
        """Execute on a pooled worker. Returns the raw payload, or None if no worker can be started."""
        worker = self._acquire(timeout_s + _TIMEOUT_MARGIN_S + _ACQUIRE_TIMEOUT_MARGIN_S)
        if worker is None:
            return None
        reusable = False
        try:
            worker.uses += 1
            try:
                worker.conn.send_bytes(json.dumps(req).encode("utf-8"))
                if not worker.conn.poll(timeout_s + _TIMEOUT_MARGIN_S):
                    raise CodeModeLimitError("Code Mode execution timed out")  # worker killed in finally
                raw = worker.conn.recv_bytes()
            except (EOFError, OSError):
                worker.proc.join(2)
                if worker.proc.exitcode == -signal.SIGXCPU:
                    raise CodeModeLimitError("Code Mode execution timed out") from None
                raise CodeModeLimitError(
                    f"Code Mode worker terminated unexpectedly (exit code {worker.proc.exitcode})"
                ) from None
            payload: dict[str, Any] = json.loads(raw.decode("utf-8"))
            reusable = payload.get("t") in ("ok", "security")
            return payload
        finally:
            self._release(worker, reusable)

    def status(self) -> dict[str, Any]:
        with self._cond:
            return {
                "method": self.method,
                "size": self.size,
                "recycle_after": self.recycle_after,
                "workers": [{"pid": w.pid, "uses": w.uses} for w in self._idle],
                "total": self._total,
                "started": self.started,
            }

    def close(self) -> None:
        with self._cond:
            self._closed = True
            idle, self._idle = self._idle, []
            self._total -= len(idle)
            self._cond.notify_all()
        for w in idle:
            w.stop()


_POOL: _WorkerPool | None = None
_POOL_LOCK = threading.Lock()


def _get_pool() -> _WorkerPool:
    global _POOL
    size = _env_int("PORTAL_CODEMODE_WORKERS", max(1, min(4, os.cpu_count() or 1)))
    recycle = _env_int("PORTAL_CODEMODE_RECYCLE_AFTER", DEFAULT_RECYCLE_AFTER)
    method = _pool_start_method()
    with _POOL_LOCK:
        pool = _POOL
        if pool is None or pool.key() != (size, recycle, method):
            if pool is not None:
                pool.close()
            pool = _POOL = _WorkerPool(size, recycle, method)
        return pool


def shutdown_pool() -> None:
    """Stop all pooled workers (graceful shutdown / tests). The pool restarts lazily on next use."""
    global _POOL
    with _POOL_LOCK:
        pool, _POOL = _POOL, None
    if pool is not None:
        pool.close()


def pool_status() -> dict[str, Any] | None:
    """Idle-worker pids / use counts of the current pool, or None if it was never started."""
    with _POOL_LOCK:
        pool = _POOL
    return pool.status() if pool is not None else None


def _engine_is_rebuildable(engine: Any) -> bool:
    try:
        from knowledge_portal.mcp_server import PortalMcpEngine
    except ImportError:  # pragma: no cover
        return False
    return type(engine) is PortalMcpEngine


def _run_in_pool(engine: Any, code: str, max_steps: int) -> dict[str, Any] | None:
    timeout_s = _env_float("PORTAL_CODEMODE_TIMEOUT_S", DEFAULT_TIMEOUT_S)
    req = {
        "code": code,
        "max_steps": max_steps,
        "mem_mb": _env_float("PORTAL_CODEMODE_MAX_MEM_MB", DEFAULT_MAX_MEM_MB),
        "timeout_s": timeout_s,
        "project_dir": str(engine.project_dir),
        "data_dir": str(engine.data_dir),
        "portal_url": str(engine.portal_url),
        "fp": _data_fingerprint(Path(engine.data_dir)),
    }
    payload = _get_pool().run(req, timeout_s)
    if payload is None:
        return None
    return _unpack_payload(payload)


def _unpack_payload(payload: dict[str, Any]) -> dict[str, Any]:
    kind, value = payload["t"], payload["v"]
    if kind == "ok":
        return dict(value)
    if kind == "security":
        raise CodeModeSecurityError(value)
    if kind == "limit":
        raise CodeModeLimitError(value)
    raise RuntimeError(value)


def _inline_forced() -> bool:
    return os.environ.get("PORTAL_CODEMODE_ISOLATION", "").strip().lower() == "inline"


def _process_isolation_available() -> bool:
    if _inline_forced():
        return False
    try:
        import multiprocessing
        import resource  # noqa: F401

        multiprocessing.get_context("fork")
    except (ImportError, ValueError):
        return False
    return True


def _run_in_process(engine: Any, code: str, max_steps: int) -> dict[str, Any] | None:
    """Run in a forked, resource-limited child. Returns None if a child cannot be started."""
    import multiprocessing

    timeout_s = _env_float("PORTAL_CODEMODE_TIMEOUT_S", DEFAULT_TIMEOUT_S)
    mem_mb = _env_float("PORTAL_CODEMODE_MAX_MEM_MB", DEFAULT_MAX_MEM_MB)
    ctx = multiprocessing.get_context("fork")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_child_main,
        args=(child_conn, engine, code, max_steps, mem_mb, timeout_s),
        daemon=True,
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            proc.start()
    except (OSError, RuntimeError):
        parent_conn.close()
        child_conn.close()
        return None
    child_conn.close()
    try:
        raw: bytes | None = None
        if parent_conn.poll(timeout_s + _TIMEOUT_MARGIN_S):
            try:
                raw = parent_conn.recv_bytes()
            except (EOFError, OSError):
                raw = None
        else:
            proc.kill()
            proc.join(2)
            raise CodeModeLimitError("Code Mode execution timed out")
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join(2)
        if raw is None:
            if proc.exitcode == -signal.SIGXCPU:
                raise CodeModeLimitError("Code Mode execution timed out")
            raise CodeModeLimitError(f"Code Mode worker terminated unexpectedly (exit code {proc.exitcode})")
    finally:
        parent_conn.close()
        if proc.is_alive():
            proc.kill()
            proc.join(2)

    return _unpack_payload(json.loads(raw.decode("utf-8")))


def execute_codemode(engine: Any, code: str, max_steps: int = MAX_STEPS) -> dict[str, Any]:
    """Execute a read-only Code Mode pipeline and return a JSON-safe response.

    Order of preference: worker pool (`"isolation": "pool"`, for `PortalMcpEngine`), a forked
    per-call child for engines a worker cannot rebuild (`"process"`), then inline with
    in-interpreter limits only (`"inline"`; also forced by PORTAL_CODEMODE_ISOLATION=inline).
    """
    # Validate before choosing an isolation mode: every path must reject the same inputs.
    if not isinstance(code, str) or not code.strip():
        raise CodeModeSecurityError("Empty code snippet")
    if not _inline_forced():
        if _engine_is_rebuildable(engine):
            out = _run_in_pool(engine, code, max_steps)
            if out is not None:
                out["isolation"] = "pool"
                return out
        if _process_isolation_available():
            out = _run_in_process(engine, code, max_steps)
            if out is not None:
                out["isolation"] = "process"
                return out
    out = _run_inline(engine, code, max_steps)
    out["isolation"] = "inline"
    return out
