"""Query/body parameter parsing shared by the route modules."""

from __future__ import annotations

from typing import Any

_TRUE = frozenset({"1", "true", "yes"})


class BadRequest(ValueError):
    """Raised for invalid client input; mapped to a 400 JSON response."""


def _qint(query: dict[str, list[str]], name: str, default: int, lo: int, hi: int) -> int:
    """Parse an integer query parameter, clamped to [lo, hi]; invalid input raises BadRequest."""
    raw = query.get(name, [""])[0]
    return _clamp_int(raw, name, default, lo, hi)


def _clamp_int(raw: object, name: str, default: int, lo: int, hi: int) -> int:
    """Coerce ``raw`` to an int clamped to [lo, hi]; empty/None/bool yield ``default``, junk raises BadRequest."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return default
    try:
        val = int(str(raw).strip()) if not isinstance(raw, int) else raw
    except (ValueError, TypeError):
        raise BadRequest(f"Invalid integer for '{name}'") from None
    return max(lo, min(val, hi))


def _csv(query: dict[str, list[str]], name: str) -> list[str]:
    """Split a comma-separated query parameter into trimmed non-empty items."""
    return [x.strip() for x in query.get(name, [""])[0].split(",") if x.strip()]


class _P:
    """Query-param spec: kind is 'str', 'int' or 'bool'."""

    def __init__(
        self,
        kind: str,
        name: str,
        default: Any,
        kwarg: str | None = None,
        lo: int = 0,
        hi: int = 0,
        truthy: frozenset[str] = _TRUE,
    ) -> None:
        self.kind, self.name, self.default, self.kwarg = kind, name, default, kwarg or name
        self.lo, self.hi, self.truthy = lo, hi, truthy

    def read(self, query: dict[str, list[str]]) -> Any:
        """Read this parameter from a parsed query string."""
        if self.kind == "int":
            return _qint(query, self.name, self.default, self.lo, self.hi)
        raw = query.get(self.name, [self.default if self.kind == "str" else "0"])[0]
        return raw in self.truthy if self.kind == "bool" else raw


def _s(name: str, default: str = "", kwarg: str | None = None) -> _P:
    """String parameter spec."""
    return _P("str", name, default, kwarg)


def _i(name: str, default: int, lo: int, hi: int, kwarg: str | None = None) -> _P:
    """Clamped integer parameter spec."""
    return _P("int", name, default, kwarg, lo, hi)


def _b(name: str, truthy: frozenset[str] = _TRUE) -> _P:
    """Boolean parameter spec."""
    return _P("bool", name, False, truthy=truthy)
