"""Operator tables and attribute allowlists for the Code Mode evaluator."""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable
from typing import Any

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.limits import _SEQ_TYPES, _check_value, _seq_cap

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


def _binop(op_type: type[ast.operator], left: Any, right: Any) -> Any:
    """Apply an allowlisted binary operator with size guards."""
    op_fn = _BIN_OPS.get(op_type)
    if op_fn is None:
        raise CodeModeSecurityError(f"Disallowed binary operator: {op_type.__name__}")
    if op_type is ast.Mod and isinstance(left, (str, bytes, bytearray)):
        raise CodeModeSecurityError("String '%' formatting is disallowed (use f-strings)")
    if op_type is ast.Mult:
        seq, count = (left, right) if isinstance(left, _SEQ_TYPES) else (right, left)
        if isinstance(seq, _SEQ_TYPES) and isinstance(count, int) and count > 0 and len(seq) * count > _seq_cap(seq):
            raise CodeModeLimitError("Sequence repetition result too large")
    elif (
        op_type is ast.Add
        and isinstance(left, _SEQ_TYPES)
        and isinstance(right, _SEQ_TYPES)
        and len(left) + len(right) > _seq_cap(left)
    ):
        raise CodeModeLimitError("Sequence concatenation result too large")
    return _check_value(op_fn(left, right))
