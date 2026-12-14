"""In-process evaluation with only the in-interpreter limits (also the body of every isolated run)."""

from __future__ import annotations

import json
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError
from knowledge_portal.codemode.evaluator import _SafeAstEvaluator
from knowledge_portal.codemode.limits import MAX_OUTPUT_BYTES
from knowledge_portal.codemode.sdk import PortalReadOnlySDK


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
