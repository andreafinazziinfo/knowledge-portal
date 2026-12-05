"""POST /api routes (called after Host, auth, rate-limit and Content-Type checks) and ``_POST_ROUTES``."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from knowledge_portal.core.gitsafe import safe_git_ref
from knowledge_portal.http.engine_cache import _engine
from knowledge_portal.http.logs import log_error
from knowledge_portal.http.params import BadRequest, _clamp_int

if TYPE_CHECKING:
    from knowledge_portal.http.handler import PortalRequestHandler


def _post_rebuild(h: PortalRequestHandler) -> None:
    """POST /api/rebuild and /api/sync: start a single-flight background rebuild."""
    if not h._rebuild_lock.acquire(blocking=False):
        h.send_json({"status": "busy", "message": "Rebuild already in progress"}, status=409)
        return
    threading.Thread(target=h._run_background_rebuild, daemon=True).start()
    h.send_json({"status": "accepted", "message": "Background portal rebuild started"})


def _post_codemode(h: PortalRequestHandler) -> None:
    """POST /api/codemode: run sandboxed Code Mode (opt-in via PORTAL_ENABLE_CODEMODE=1)."""
    if os.environ.get("PORTAL_ENABLE_CODEMODE", "0") != "1":
        h.send_json(
            {"ok": False, "error": "Code Mode over HTTP is disabled (set PORTAL_ENABLE_CODEMODE=1 to enable)"},
            status=403,
        )
        return
    payload = h._read_json_body()
    if payload is None:
        return
    code_str = str(payload.get("code", ""))
    from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
    from knowledge_portal.codemode.isolation import execute_codemode

    eng = _engine(h)
    try:
        res = execute_codemode(eng, code_str)
    except (CodeModeSecurityError, CodeModeLimitError) as exc:
        # Sandbox policy messages are written by us and safe to show to the caller.
        h.send_json({"ok": False, "error": str(exc)}, status=400)
        return
    except Exception as exc:  # noqa: BLE001 - sandbox boundary: report generically, never leak internals
        log_error(getattr(h, "command", "-"), getattr(h, "path", "-"), exc)
        h.send_json({"ok": False, "error": "Code execution failed"})
        return
    h.send_json({"ok": True, "result": res})


def _validated_lists(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (files, focus_paths) from a task-tool payload, enforcing list-of-strings and size caps."""
    files = payload.get("files") or []
    focus = payload.get("focus_paths") or []
    for lst_name, lst in (("files", files), ("focus_paths", focus)):
        if not isinstance(lst, list) or len(lst) > 200 or not all(isinstance(x, str) for x in lst):
            raise BadRequest(f"'{lst_name}' must be a list of strings")
    return files, focus


def _reject_option_like_paths(files: list[str]) -> None:
    """Refuse paths that git could interpret as options."""
    if any(f.strip().startswith("-") for f in files):
        raise BadRequest("Invalid path")


def _post_task_tool(h: PortalRequestHandler, kind: str) -> None:
    """Shared body parsing/validation for slice-for-task, check-diff and handoff-pack."""
    payload = h._read_json_body()
    if payload is None:
        return
    eng = _engine(h)
    max_default = 2000 if kind == "slice" else 1500
    max_tokens = _clamp_int(payload.get("max_tokens"), "max_tokens", max_default, 1, 20000)
    files, focus = _validated_lists(payload)
    if kind == "slice":
        res = eng.slice_for_task(task=str(payload.get("task", "")), max_tokens=max_tokens, focus_paths=focus)
    elif kind == "check-diff":
        base_raw = payload.get("base")
        try:
            base = safe_git_ref(base_raw if base_raw is not None else "HEAD", "HEAD")
        except ValueError as exc:
            raise BadRequest(str(exc)) from None
        _reject_option_like_paths(files)
        res = eng.check_diff(files=files, base=base, max_tokens=max_tokens)
    else:
        _reject_option_like_paths(files)
        res = eng.handoff_pack(task=str(payload.get("task", "")), files=files, max_tokens=max_tokens)
    h.send_json(res)


_POST_ROUTES: dict[str, Callable[[PortalRequestHandler], None]] = {
    "/api/rebuild": _post_rebuild,
    "/api/sync": _post_rebuild,
    "/api/codemode": _post_codemode,
    "/api/slice-for-task": lambda h: _post_task_tool(h, "slice"),
    "/api/check-diff": lambda h: _post_task_tool(h, "check-diff"),
    "/api/handoff-pack": lambda h: _post_task_tool(h, "handoff-pack"),
}
