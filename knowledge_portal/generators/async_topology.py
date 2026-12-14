"""
ADR-082 Wave 2 (AI-4): Async / WebSocket / Redis / Celery Topology Generator (100% Python stdlib).

Extracts via AST + multi-pattern scanning (Python + TypeScript/Vue):
  1. Celery Tasks (@celery_app.task, @shared_task, queue, rate_limit, soft_time_limit,
     max_retries, autoretry_for, producers via .delay()/.apply_async()/.send_task())
  2. Celery Beat Schedules (AST parsing of beat_schedule = {...})
  3. Redis Keys & Distributed Locks (set/get/hset/delete/lock/setnx, key pattern, TTL,
     producers & consumers)
  4. Redis Pub/Sub Channels (.publish <-> .subscribe/.psubscribe)
  5. WebSocket & SSE Streams (@router.websocket, StreamingResponse text/event-stream
     <-> frontend new WebSocket / new EventSource)

Writes:
  - <data_dir>/async-topology.json
  - <data_dir>/async_topology.js (window.ASYNC_TOPOLOGY_DATA)
"""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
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
    "htmlcov",
    "tests",
    "test",
}

FE_EXTENSIONS = {".vue", ".ts", ".tsx", ".js", ".jsx"}

_REDIS_WRITE_METHODS = {
    "set",
    "setex",
    "psetex",
    "setnx",
    "hset",
    "hmset",
    "lpush",
    "rpush",
    "sadd",
    "zadd",
    "incr",
    "decr",
    "expire",
    "delete",
    "unlink",
}
_REDIS_READ_METHODS = {
    "get",
    "mget",
    "hget",
    "hgetall",
    "lrange",
    "smembers",
    "zrange",
    "exists",
    "ttl",
}
_REDIS_LOCK_METHODS = {"lock"}
_REDIS_RECEIVER_HINTS = ("redis", "cache", "rc", "broker", "client")

_FE_WS_RE = re.compile(r"""new\s+WebSocket\s*\(\s*([^)\n]{1,180})\)""")
_FE_SSE_RE = re.compile(r"""new\s+EventSource\s*\(\s*([^)\n]{1,180})\)""")
_URL_PATH_EXTRACT_RE = re.compile(r"""(/api(?:/v\d+)?/[^'"`\s?)]+|/ws/[^'"`\s?)]+)""")


def _walk_source_files(project_dir: Path, extensions: set[str], include_tests: bool = False) -> list[Path]:
    """List source files with the given extensions, skipping ignored directories."""
    results: list[Path] = []
    skip = SKIP_DIRS - {"tests", "test"} if include_tests else SKIP_DIRS
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in skip and not d.startswith("."))
        for fname in files:
            p = Path(root) / fname
            if p.suffix.lower() not in extensions:
                continue
            low = fname.lower()
            if any(low.endswith(s) for s in (".min.js", ".d.ts", ".generated.ts", ".spec.ts", ".test.ts")):
                continue
            if not include_tests and (low.startswith("test_") or low.endswith("_test.py")):
                continue
            results.append(p)
    return sorted(results)


def _eval_joined_str(node: ast.JoinedStr, local_consts: dict[str, str], global_consts: dict[str, str]) -> str | None:
    """Resolve an f-string: resolvable short interpolations are inlined, the rest become ``*`` wildcards."""
    parts: list[str] = []
    for val in node.values:
        if isinstance(val, ast.Constant) and isinstance(val.value, str):
            parts.append(val.value)
        elif isinstance(val, ast.FormattedValue):
            resolved = _eval_str_expr(val.value, local_consts, global_consts)
            if resolved and ":" not in resolved and len(resolved) < 32 and not resolved.startswith("{"):
                parts.append(resolved)
            else:
                parts.append("*")
    joined = "".join(parts)
    return joined if joined and joined != "*" else None


def _eval_concat(node: ast.BinOp, local_consts: dict[str, str], global_consts: dict[str, str]) -> str | None:
    """Resolve ``a + b``; an unresolvable side becomes a ``*`` wildcard when the other side is known."""
    left = _eval_str_expr(node.left, local_consts, global_consts)
    right = _eval_str_expr(node.right, local_consts, global_consts)
    if left and right:
        return left + right
    if left:
        return left + "*"
    if right:
        return "*" + right
    return None


def _eval_str_expr(node: ast.AST | None, local_consts: dict[str, str], global_consts: dict[str, str]) -> str | None:
    """Resolve a Python AST expression into a string pattern (f-strings become `*` wildcards)."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return local_consts.get(node.id) or global_consts.get(node.id)
    if isinstance(node, ast.Attribute):
        return local_consts.get(node.attr) or global_consts.get(node.attr)
    if isinstance(node, ast.JoinedStr):
        return _eval_joined_str(node, local_consts, global_consts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _eval_concat(node, local_consts, global_consts)
    return None


def _eval_scalar(node: ast.AST | None) -> Any:
    """Evaluate a literal AST node to a Python value (None when not a constant)."""
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, (ast.Tuple, ast.List)):
        vals = [_eval_scalar(elt) for elt in node.elts]
        return [v for v in vals if v is not None]
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return ast.unparse(node)
    if isinstance(node, ast.Call):
        return ast.unparse(node)
    try:
        return ast.unparse(node)
    except (ValueError, RecursionError) as exc:
        logger.debug("ast.unparse failed: %s", exc)
        return None


def _is_celery_task_decorator(dec: ast.AST) -> tuple[bool, dict[str, Any]]:
    """Return (is_task, kwargs) for @celery_app.task(...), @shared_task(...), etc."""
    func_node = dec.func if isinstance(dec, ast.Call) else dec
    is_task = False
    if (isinstance(func_node, ast.Name) and func_node.id in ("shared_task", "task")) or (
        isinstance(func_node, ast.Attribute) and func_node.attr in ("task", "shared_task")
    ):
        is_task = True
    if not is_task:
        return False, {}

    meta: dict[str, Any] = {}
    if isinstance(dec, ast.Call):
        for kw in dec.keywords:
            if kw.arg:
                meta[kw.arg] = _eval_scalar(kw.value)
    return True, meta


def _is_redis_receiver(node: ast.AST) -> bool:
    """Heuristic check if an attribute call target looks like a Redis client."""
    try:
        src = ast.unparse(node).lower()
    except (ValueError, RecursionError) as exc:
        logger.debug("ast.unparse failed: %s", exc)
        return False
    if src in ("r", "rc", "redis", "redis_client", "cache", "pubsub"):
        return True
    return bool(any(h in src for h in _REDIS_RECEIVER_HINTS))


def _format_beat_schedule(node: ast.AST) -> str:
    """Render a Celery beat schedule expression as human-readable text."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return f"every {node.value}s"
        return str(node.value)
    try:
        return ast.unparse(node)
    except (ValueError, RecursionError) as exc:
        logger.debug("ast.unparse failed: %s", exc)
        return "custom"


def _parse_beat_entry(k_node: ast.Constant, v_node: ast.Dict, line: int, rel_path: str) -> dict[str, Any]:
    """Build one beat-schedule entry from ``"name": {"task": ..., "schedule": ..., "options": {...}}``."""
    entry: dict[str, Any] = {
        "name": k_node.value,
        "task": "",
        "schedule": "",
        "queue": "default",
        "file": rel_path,
        "line": getattr(k_node, "lineno", line),
    }
    for ek, ev in zip(v_node.keys, v_node.values, strict=False):
        if not isinstance(ek, ast.Constant) or not isinstance(ek.value, str):
            continue
        if ek.value == "task":
            val = _eval_scalar(ev)
            entry["task"] = str(val) if val is not None else ""
        elif ek.value == "schedule":
            entry["schedule"] = _format_beat_schedule(ev)
        elif ek.value == "options" and isinstance(ev, ast.Dict):
            for ok, ov in zip(ev.keys, ev.values, strict=False):
                if isinstance(ok, ast.Constant) and ok.value == "queue":
                    q = _eval_scalar(ov)
                    if q:
                        entry["queue"] = str(q)
    return entry


def _parse_beat_dict(dnode: ast.Dict, line: int, rel_path: str, schedules: list[dict[str, Any]]) -> None:
    """Append every well-formed schedule entry of a ``beat_schedule`` dict literal."""
    for k_node, v_node in zip(dnode.keys, dnode.values, strict=False):
        if not isinstance(k_node, ast.Constant) or not isinstance(k_node.value, str):
            continue
        if not isinstance(v_node, ast.Dict):
            continue
        entry = _parse_beat_entry(k_node, v_node, line, rel_path)
        if entry["task"] or entry["schedule"]:
            schedules.append(entry)


def _extract_beat_schedules(tree: ast.AST, rel_path: str) -> list[dict[str, Any]]:
    """Extract Celery beat schedule entries from ``beat_schedule`` dicts."""
    schedules: list[dict[str, Any]] = []
    for node in astcache.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            for tgt in node.targets:
                tname = ast.unparse(tgt) if isinstance(tgt, (ast.Name, ast.Attribute)) else ""
                if "beat_schedule" in tname:
                    _parse_beat_dict(node.value, node.lineno, rel_path, schedules)
        elif isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "beat_schedule" and isinstance(kw.value, ast.Dict):
                    _parse_beat_dict(kw.value, node.lineno, rel_path, schedules)
    return schedules


def _first_str_arg(dec: ast.Call) -> str | None:
    """First positional argument of a decorator call when it is a string literal."""
    if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
        return dec.args[0].value
    return None


def _decorator_route(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, bool]:
    """Return ``(route_path, is_websocket)`` from the framework decorators of a handler."""
    route_path = ""
    is_ws = False
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        fn = dec.func
        attr = fn.attr if isinstance(fn, ast.Attribute) else ""
        first = _first_str_arg(dec)
        if attr == "websocket":
            is_ws = True
            if first is not None:
                route_path = first
        elif attr in ("get", "post", "put", "patch", "delete", "api_route") and first is not None:
            route_path = first
    return route_path, is_ws


def _is_event_stream_call(sub: ast.Call) -> bool:
    """True for ``EventSourceResponse(...)`` and ``StreamingResponse(..., media_type="text/event-stream")``."""
    cname = (
        sub.func.id
        if isinstance(sub.func, ast.Name)
        else (sub.func.attr if isinstance(sub.func, ast.Attribute) else "")
    )
    if cname == "EventSourceResponse":
        return True
    if cname == "StreamingResponse":
        return any(
            kw.arg == "media_type"
            and isinstance(kw.value, ast.Constant)
            and "event-stream" in str(kw.value.value).lower()
            for kw in sub.keywords
        )
    return False


def _returns_sse(node: ast.AST) -> bool:
    """Detect SSE via StreamingResponse(..., media_type="text/event-stream") or EventSourceResponse."""
    return any(isinstance(sub, ast.Call) and _is_event_stream_call(sub) for sub in astcache.walk(node))


def _stream_record(
    path: str, node: ast.FunctionDef | ast.AsyncFunctionDef, rel_path: str, protocol: str
) -> dict[str, Any]:
    """Stream record for a WebSocket / SSE handler."""
    return {
        "path": path,
        "handler": node.name,
        "file": rel_path,
        "line": node.lineno,
        "protocol": protocol,
        "consumers": [],
    }


def _extract_ws_and_sse_python(tree: ast.AST, rel_path: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract WebSocket and SSE handlers declared in a Python module."""
    ws_streams: list[dict[str, Any]] = []
    sse_streams: list[dict[str, Any]] = []

    for node in astcache.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        route_path, is_ws = _decorator_route(node)
        if is_ws:
            ws_streams.append(_stream_record(route_path or f"/ws/{node.name}", node, rel_path, "websocket"))
            continue
        if _returns_sse(node):
            sse_streams.append(_stream_record(route_path or f"/sse/{node.name}", node, rel_path, "sse"))

    return ws_streams, sse_streams


def _normalize_ws_or_sse_path(raw: str) -> str:
    """Normalize a WS/SSE URL to a path with ``{param}`` placeholders."""
    m = _URL_PATH_EXTRACT_RE.search(raw)
    path = m.group(1) if m else raw.strip(" '\"`")
    path = re.sub(r"""\$\{[^}]+\}""", "{param}", path)
    path = re.sub(r"""\{[^}]+\}""", "{param}", path)
    return path.split("?", 1)[0]


@dataclass
class _Extraction:
    """Mutable accumulators for the AST extraction pass."""

    celery_tasks: list[dict[str, Any]] = field(default_factory=list)
    task_by_fn: dict[str, dict[str, Any]] = field(default_factory=dict)
    task_by_name: dict[str, dict[str, Any]] = field(default_factory=dict)
    beat_schedules: list[dict[str, Any]] = field(default_factory=list)
    raw_producers: list[dict[str, Any]] = field(default_factory=list)
    redis_keys_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    pubsub_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    ws_streams: list[dict[str, Any]] = field(default_factory=list)
    sse_streams: list[dict[str, Any]] = field(default_factory=list)


_CONST_NAME_HINTS = ("CHANNEL", "TOPIC", "LOCK", "KEY", "PREFIX", "QUEUE", "STREAM")


def _collect_constants(
    py_files: list[Path], project_dir: Path
) -> tuple[dict[str, str], list[tuple[str, ast.Module, dict[str, str]]]]:
    """Pass 1: parse files and collect string constants (e.g. *_CHANNEL, *_KEY, *_LOCK, *_PREFIX)."""
    global_consts: dict[str, str] = {}
    parsed_trees: list[tuple[str, ast.Module, dict[str, str]]] = []
    for fpath in py_files:
        rel = fpath.relative_to(project_dir).as_posix()
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
            tree = astcache.parse(text)
        except (OSError, SyntaxError):
            continue

        local_consts: dict[str, str] = {}
        for stmt in tree.body:
            if (
                isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        local_consts[tgt.id] = stmt.value.value
                        if tgt.id.isupper() or any(k in tgt.id.upper() for k in _CONST_NAME_HINTS):
                            global_consts[tgt.id] = stmt.value.value
            elif (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                local_consts[stmt.target.id] = stmt.value.value
                if stmt.target.id.isupper():
                    global_consts[stmt.target.id] = stmt.value.value
        parsed_trees.append((rel, tree, local_consts))
    return global_consts, parsed_trees


def _register_celery_tasks(ex: _Extraction, tree: ast.Module, rel: str) -> list[tuple[int, int, str]]:
    """Register Celery task decorators; returns function spans for caller attribution."""
    func_spans: list[tuple[int, int, str]] = []
    for node in astcache.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
        func_spans.append((node.lineno, end_line, node.name))

        for dec in node.decorator_list:
            is_task, meta = _is_celery_task_decorator(dec)
            if is_task:
                t_name = str(meta.get("name") or node.name)
                t_entry: dict[str, Any] = {
                    "name": t_name,
                    "function": node.name,
                    "file": rel,
                    "line": node.lineno,
                    "queue": str(meta.get("queue") or "default"),
                    "rate_limit": meta.get("rate_limit"),
                    "soft_time_limit": meta.get("soft_time_limit"),
                    "time_limit": meta.get("time_limit"),
                    "max_retries": meta.get("max_retries"),
                    "autoretry_for": meta.get("autoretry_for"),
                    "bind": bool(meta.get("bind", False)),
                    "producers": [],
                }
                ex.celery_tasks.append(t_entry)
                ex.task_by_fn[node.name] = t_entry
                ex.task_by_name[t_name] = t_entry
                break
    return func_spans


def _enclosing_function(func_spans: list[tuple[int, int, str]], lineno: int) -> str:
    """Name of the innermost function containing a line number."""
    best = "<module>"
    best_span = 10**9
    for start, end, fname in func_spans:
        if start <= lineno <= end and (end - start) < best_span:
            best = fname
            best_span = end - start
    return best


def _record_producer(
    ex: _Extraction, node: ast.Call, attr: str, rel: str, caller_fn: str, consts: tuple[dict[str, str], dict[str, str]]
) -> bool:
    """A. Celery task producers (.delay, .apply_async, .send_task). Returns True if the call was handled."""
    if attr in ("delay", "apply_async"):
        target_fn = ast.unparse(node.func.value).split(".")[-1]  # type: ignore[attr-defined]
        if target_fn not in ("workflow", "chain", "group", "chord", "sig", "signature"):
            ex.raw_producers.append(
                {"target": target_fn, "call": attr, "file": rel, "line": node.lineno, "function": caller_fn}
            )
        return True
    if attr == "send_task" and node.args:
        tname = _eval_str_expr(node.args[0], consts[0], consts[1])
        if tname:
            ex.raw_producers.append(
                {"target": tname, "call": "send_task", "file": rel, "line": node.lineno, "function": caller_fn}
            )
        return True
    return False


def _record_pubsub(
    ex: _Extraction, node: ast.Call, attr: str, rel: str, caller_fn: str, consts: tuple[dict[str, str], dict[str, str]]
) -> None:
    """B. Redis Pub/Sub (.publish, .subscribe, .psubscribe)."""
    ch = _eval_str_expr(node.args[0], consts[0], consts[1])
    if not ch:
        # Fallback to variable name if descriptive
        arg0 = node.args[0]
        if isinstance(arg0, ast.Name) and any(k in arg0.id.lower() for k in ("chan", "topic", "stream", "pattern")):
            ch = f"<{arg0.id}>"
    if not ch:
        return
    rec = ex.pubsub_map.setdefault(
        ch,
        {"channel": ch, "pattern": attr == "psubscribe" or "*" in ch, "publishers": [], "subscribers": []},
    )
    ref = {"file": rel, "line": node.lineno, "function": caller_fn}
    if attr == "publish":
        if ref not in rec["publishers"]:
            rec["publishers"].append(ref)
    else:
        if attr == "psubscribe":
            rec["pattern"] = True
        if ref not in rec["subscribers"]:
            rec["subscribers"].append(ref)


def _redis_ttl_and_lock(node: ast.Call, attr: str, key_pat: str) -> tuple[Any, bool]:
    """TTL (seconds) and lock flag for a Redis call."""
    ttl: Any = None
    is_lock = attr in _REDIS_LOCK_METHODS or "lock" in key_pat.lower()
    if attr in ("setex", "expire") and len(node.args) >= 2:
        ttl = _eval_scalar(node.args[1])
    for kw in node.keywords:
        if kw.arg in ("ex", "px", "timeout"):
            ttl = _eval_scalar(kw.value)
        if kw.arg == "nx" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            is_lock = True
    return ttl, is_lock


def _record_redis_key(
    ex: _Extraction, node: ast.Call, attr: str, rel: str, caller_fn: str, consts: tuple[dict[str, str], dict[str, str]]
) -> None:
    """C. Redis Keys & Distributed Locks."""
    key_pat = _eval_str_expr(node.args[0], consts[0], consts[1])
    if not key_pat or len(key_pat) < 2 or len(key_pat) > 120:
        return
    if " " in key_pat or key_pat.startswith("http"):
        return

    ttl, is_lock = _redis_ttl_and_lock(node, attr, key_pat)
    rec = ex.redis_keys_map.setdefault(
        key_pat,
        {
            "key_pattern": key_pat,
            "kind": "lock" if is_lock else "key",
            "ttl": ttl,
            "operations": [],
            "producers": [],
            "consumers": [],
        },
    )
    if is_lock:
        rec["kind"] = "lock"
    if ttl is not None and rec["ttl"] is None:
        rec["ttl"] = ttl
    if attr not in rec["operations"]:
        rec["operations"].append(attr)

    ref = {"file": rel, "line": node.lineno, "function": caller_fn, "op": attr}
    bucket = rec["consumers"] if attr in _REDIS_READ_METHODS else rec["producers"]
    if ref not in bucket:
        bucket.append(ref)


_REDIS_ALL_METHODS = _REDIS_WRITE_METHODS | _REDIS_READ_METHODS | _REDIS_LOCK_METHODS


def _scan_calls(
    ex: _Extraction,
    tree: ast.Module,
    rel: str,
    func_spans: list[tuple[int, int, str]],
    consts: tuple[dict[str, str], dict[str, str]],
) -> None:
    """Record Redis keys and pub/sub channels used by the calls of one module."""
    for node in astcache.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr = node.func.attr
        caller_fn = _enclosing_function(func_spans, node.lineno)
        if _record_producer(ex, node, attr, rel, caller_fn, consts):
            continue
        if attr in ("publish", "subscribe", "psubscribe") and node.args:
            _record_pubsub(ex, node, attr, rel, caller_fn, consts)
        elif attr in _REDIS_ALL_METHODS and node.args and _is_redis_receiver(node.func.value):
            _record_redis_key(ex, node, attr, rel, caller_fn, consts)


def _extract_python_topology(
    parsed_trees: list[tuple[str, ast.Module, dict[str, str]]], global_consts: dict[str, str]
) -> _Extraction:
    """Pass 2: Celery tasks, Beat schedules, producers, Redis keys/locks, Pub/Sub, WS/SSE."""
    ex = _Extraction()
    for rel, tree, local_consts in parsed_trees:
        ex.beat_schedules.extend(_extract_beat_schedules(tree, rel))
        file_ws, file_sse = _extract_ws_and_sse_python(tree, rel)
        ex.ws_streams.extend(file_ws)
        ex.sse_streams.extend(file_sse)
        func_spans = _register_celery_tasks(ex, tree, rel)
        _scan_calls(ex, tree, rel, func_spans, (local_consts, global_consts))
    return ex


def _link_producers(ex: _Extraction) -> None:
    """Link producers to Celery tasks."""
    for prod in ex.raw_producers:
        tgt = prod["target"]
        task = ex.task_by_name.get(tgt) or ex.task_by_fn.get(tgt)
        if task is not None:
            ref = {"file": prod["file"], "line": prod["line"], "function": prod["function"], "call": prod["call"]}
            if ref not in task["producers"]:
                task["producers"].append(ref)


def _scan_frontend_consumers(project_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pass 3: scan Frontend for WebSocket / EventSource consumers."""
    fe_ws_consumers: list[dict[str, Any]] = []
    fe_sse_consumers: list[dict[str, Any]] = []
    for fpath in _walk_source_files(project_dir, FE_EXTENSIONS):
        rel = fpath.relative_to(project_dir).as_posix()
        try:
            content = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pattern, bucket in ((_FE_WS_RE, fe_ws_consumers), (_FE_SSE_RE, fe_sse_consumers)):
            for m in pattern.finditer(content):
                line = content.count("\n", 0, m.start()) + 1
                bucket.append({"file": rel, "line": line, "url": _normalize_ws_or_sse_path(m.group(1))})
    return fe_ws_consumers, fe_sse_consumers


def _attach_stream_consumers(streams: list[dict[str, Any]], consumers: list[dict[str, Any]]) -> None:
    """Link frontend WS/SSE consumers to the matching server streams."""
    for st in streams:
        norm = _normalize_ws_or_sse_path(st["path"])
        seg = norm.strip("/").split("/")[-1] if norm else ""
        for c in consumers:
            if norm and (norm in c["url"] or (seg and seg != "{param}" and seg in c["url"])):
                st["consumers"].append(c)


class _GraphBuilder:
    """Topology graph (nodes & edges) for interactive SVG rendering."""

    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self._seen: set[str] = set()

    def add_node(self, nid: str, label: str, kind: str, meta: dict[str, Any] | None = None) -> None:
        """Add a node to the graph (ignored when its id was already added)."""
        if nid not in self._seen:
            self._seen.add(nid)
            self.nodes.append({"id": nid, "label": label, "kind": kind, "meta": meta or {}})

    def link_file(
        self, prefix: str, kind: str, ref: dict[str, Any], other: str, etype: str, outgoing: bool = False
    ) -> None:
        """Add a file-level node (producer/subscriber/frontend consumer) and its edge to/from `other`."""
        fid = f"{prefix}:{ref['file']}"
        self.add_node(fid, Path(ref["file"]).name, kind, {"file": ref["file"]})
        src, tgt = (other, fid) if outgoing else (fid, other)
        self.edges.append({"source": src, "target": tgt, "type": etype})


def _build_topology_graph(
    ex: _Extraction,
    redis_keys_list: list[dict[str, Any]],
    pubsub_list: list[dict[str, Any]],
) -> _GraphBuilder:
    """Build the topology graph of tasks, queues, Redis keys, channels and streams."""
    g = _GraphBuilder()
    for task in ex.celery_tasks:
        tid = f"task:{task['name']}"
        g.add_node(tid, task["function"], "celery_task", {"queue": task["queue"], "file": task["file"]})
        for p in task["producers"][:8]:
            g.link_file("prod", "producer", p, tid, p["call"])

    for b in ex.beat_schedules:
        bid = f"beat:{b['name']}"
        g.add_node(bid, b["name"], "beat_schedule", {"schedule": b["schedule"], "queue": b["queue"]})
        # Link to matching celery task if known
        matched = ex.task_by_name.get(b["task"]) or ex.task_by_fn.get(b["task"].split(".")[-1])
        if matched:
            g.edges.append({"source": bid, "target": f"task:{matched['name']}", "type": "schedules"})

    for rk in redis_keys_list:
        rid = f"redis:{rk['key_pattern']}"
        g.add_node(rid, rk["key_pattern"], "redis_lock" if rk["kind"] == "lock" else "redis_key", {"ttl": rk["ttl"]})
        for p in rk["producers"][:4]:
            g.link_file("prod", "producer", p, rid, p["op"])

    for ps in pubsub_list:
        cid = f"pubsub:{ps['channel']}"
        g.add_node(cid, ps["channel"], "pubsub", {"pattern": ps["pattern"]})
        for pub in ps["publishers"][:6]:
            g.link_file("prod", "producer", pub, cid, "publish")
        for sub in ps["subscribers"][:6]:
            g.link_file("sub", "subscriber", sub, cid, "subscribe", outgoing=True)

    for prefix, kind, etype, streams in (
        ("ws", "websocket", "ws_stream", ex.ws_streams),
        ("sse", "sse", "sse_stream", ex.sse_streams),
    ):
        for st in streams:
            sid = f"{prefix}:{st['path']}"
            g.add_node(sid, st["path"], kind, {"file": st["file"], "handler": st["handler"]})
            for c in st["consumers"][:6]:
                g.link_file("fe", "frontend_consumer", c, sid, etype, outgoing=True)
    return g


def generate_async_topology(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Scan Python & Frontend sources for async/event-driven topology and write JSON + JS."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    global_consts, parsed_trees = _collect_constants(_walk_source_files(project_dir, {".py"}), project_dir)
    ex = _extract_python_topology(parsed_trees, global_consts)
    _link_producers(ex)

    fe_ws_consumers, fe_sse_consumers = _scan_frontend_consumers(project_dir)
    _attach_stream_consumers(ex.ws_streams, fe_ws_consumers)
    _attach_stream_consumers(ex.sse_streams, fe_sse_consumers)

    redis_keys_list = sorted(ex.redis_keys_map.values(), key=lambda x: (x["kind"] != "lock", x["key_pattern"]))
    pubsub_list = sorted(ex.pubsub_map.values(), key=lambda x: x["channel"])
    graph = _build_topology_graph(ex, redis_keys_list, pubsub_list)

    queues = sorted({t["queue"] for t in ex.celery_tasks} | {b["queue"] for b in ex.beat_schedules})
    locks_count = sum(1 for rk in redis_keys_list if rk["kind"] == "lock")

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "celery_tasks_count": len(ex.celery_tasks),
            "beat_schedules_count": len(ex.beat_schedules),
            "redis_keys_count": len(redis_keys_list),
            "redis_locks_count": locks_count,
            "pubsub_channels_count": len(pubsub_list),
            "ws_streams_count": len(ex.ws_streams),
            "sse_streams_count": len(ex.sse_streams),
            "frontend_ws_consumers_count": len(fe_ws_consumers),
            "frontend_sse_consumers_count": len(fe_sse_consumers),
            "producers_count": len(ex.raw_producers),
            "queues": queues,
            "graph_nodes_count": len(graph.nodes),
            "graph_edges_count": len(graph.edges),
        },
        "celery_tasks": ex.celery_tasks,
        "beat_schedules": ex.beat_schedules,
        "redis_keys": redis_keys_list,
        "pubsub_channels": pubsub_list,
        "ws_streams": ex.ws_streams,
        "sse_streams": ex.sse_streams,
        "frontend_consumers": {
            "websocket": fe_ws_consumers,
            "sse": fe_sse_consumers,
        },
        "graph": {
            "nodes": graph.nodes,
            "edges": graph.edges,
        },
    }

    json_path = data_dir / "async-topology.json"
    js_path = data_dir / "async_topology.js"
    json_text = json.dumps(payload, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    js_path.write_text(f"window.ASYNC_TOPOLOGY_DATA = {json_text};\n", encoding="utf-8")
    return payload
