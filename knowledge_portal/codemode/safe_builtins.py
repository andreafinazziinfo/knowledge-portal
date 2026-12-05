"""Allowlisted builtin replacements that bound their inputs (used inside the evaluator environment)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.limits import MAX_RANGE, _consume


def _safe_range(*args: Any) -> range:
    """``range`` restricted to ints and MAX_RANGE items."""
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
    """``list`` over a bounded copy."""
    return _consume(iterable)


def _safe_tuple(iterable: Any = ()) -> tuple[Any, ...]:
    """``tuple`` over a bounded copy."""
    return tuple(_consume(iterable))


def _safe_set(iterable: Any = ()) -> set[Any]:
    """``set`` over a bounded copy."""
    return set(_consume(iterable))


def _safe_dict(*args: Any, **kwargs: Any) -> dict[Any, Any]:
    """``dict`` over a bounded copy."""
    if len(args) > 1:
        raise TypeError("dict expected at most 1 argument")
    if args:
        src = args[0]
        return dict(src if isinstance(src, dict) else _consume(src), **kwargs)
    return dict(**kwargs)


def _safe_any(iterable: Any) -> bool:
    """``any`` over a bounded copy."""
    return any(_consume(iterable))


def _safe_all(iterable: Any) -> bool:
    """``all`` over a bounded copy."""
    return all(_consume(iterable))


def _safe_enumerate(iterable: Any, start: int = 0) -> list[tuple[int, Any]]:
    """``enumerate`` over a bounded copy."""
    return list(enumerate(_consume(iterable), start))


def _safe_zip(*iterables: Any) -> list[tuple[Any, ...]]:
    """``zip`` over bounded copies."""
    return list(zip(*[_consume(i) for i in iterables], strict=False))


def _safe_sum(iterable: Any, start: Any = 0) -> Any:
    """``sum`` over a bounded copy with a numeric start."""
    if isinstance(start, bool) or not isinstance(start, (int, float)):
        raise CodeModeSecurityError("sum() start must be a number")
    return sum(_consume(iterable), start)


def _minmax(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap ``min``/``max`` to accept only key/default keywords and bound a single iterable argument."""

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        if not set(kwargs) <= {"key", "default"}:
            raise CodeModeSecurityError(f"{fn.__name__}() got unsupported keyword arguments")
        if len(args) == 1:
            args = (_consume(args[0]),)
        return fn(*args, **kwargs)

    return _wrapped
