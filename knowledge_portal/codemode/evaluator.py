"""Strictly allowlisted AST interpreter for Code Mode: never calls Python ``eval()``/``exec()``.

Statements and expressions are dispatched by node type through the ``_STMT_DISPATCH`` / ``_EXPR_DISPATCH``
tables; any node type not in a table is rejected as disallowed.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from typing import Any, ClassVar

from knowledge_portal.codemode.errors import CodeModeLimitError, CodeModeSecurityError
from knowledge_portal.codemode.limits import (
    _COLLECTION_TYPES,
    MAX_CODE_BYTES,
    MAX_COLLECTION_LEN,
    MAX_STEPS,
    MAX_STR_LEN,
    _check_value,
    _consume,
)
from knowledge_portal.codemode.operators import (
    _BIN_OPS,
    _CMP_OPS,
    _SAFE_DICT_METHODS,
    _SAFE_LIST_METHODS,
    _SAFE_STR_METHODS,
    _UNARY_OPS,
    _binop,
)
from knowledge_portal.codemode.safe_builtins import (
    _minmax,
    _safe_all,
    _safe_any,
    _safe_dict,
    _safe_enumerate,
    _safe_list,
    _safe_range,
    _safe_set,
    _safe_sum,
    _safe_tuple,
    _safe_zip,
)
from knowledge_portal.codemode.sdk import PortalReadOnlySDK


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
        """Count one evaluation step and enforce the step budget."""
        self._steps += 1
        if self._steps > self._max_steps:
            raise CodeModeLimitError(f"Execution exceeded max step budget ({self._max_steps})")

    def _safe_sorted(self, iterable: Any, key: Any = None, reverse: bool = False) -> list[Any]:
        """``sorted`` over a bounded copy of ``iterable``; ``key`` must be callable."""
        if key is not None and not callable(key):
            raise CodeModeSecurityError("sorted() key must be a safe lambda")
        return sorted(_consume(iterable), key=key, reverse=bool(reverse))

    @staticmethod
    def _binop(op_type: type[ast.operator], left: Any, right: Any) -> Any:
        """Apply an allowlisted binary operator with size guards."""
        return _binop(op_type, left, right)

    def run(self, code: str) -> Any:
        """Parse and execute ``code``; returns ``result`` if assigned, else the last statement's value."""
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

    # ---- statements ------------------------------------------------------------------------------------
    def _exec_stmt(self, node: ast.stmt) -> Any:
        """Execute one allowlisted statement."""
        self._tick()
        handler = self._STMT_DISPATCH.get(type(node))
        if handler is None:
            raise CodeModeSecurityError(f"Disallowed statement: {type(node).__name__}")
        return handler(self, node)

    def _s_expr(self, node: ast.Expr) -> Any:
        """Expression statement."""
        return self._eval_expr(node.value)

    def _s_assign(self, node: ast.Assign) -> Any:
        """Plain assignment (names, unpacking, dict/list subscripts)."""
        val = self._eval_expr(node.value)
        for target in node.targets:
            self._assign_target(target, val)
        return val

    def _s_augassign(self, node: ast.AugAssign) -> Any:
        """Augmented assignment on a variable name."""
        if not isinstance(node.target, ast.Name):
            raise CodeModeSecurityError("Augmented assignment only supported on variable names")
        if type(node.op) not in _BIN_OPS:
            raise CodeModeSecurityError(f"Disallowed operator: {type(node.op).__name__}")
        cur = self._lookup_name(node.target.id)
        new_val = self._binop(type(node.op), cur, self._eval_expr(node.value))
        self._set_name(node.target.id, new_val)
        return new_val

    def _s_if(self, node: ast.If) -> Any:
        """``if``/``else`` statement."""
        branch = node.body if self._eval_expr(node.test) else node.orelse
        res = None
        for s in branch:
            res = self._exec_stmt(s)
        return res

    def _s_for(self, node: ast.For) -> Any:
        """``for`` loop (every iteration costs a step)."""
        iterable = self._eval_expr(node.iter)
        res = None
        for item in iterable:
            self._tick()
            self._assign_target(node.target, item)
            for s in node.body:
                res = self._exec_stmt(s)
        return res

    def _s_pass(self, node: ast.Pass) -> Any:
        """``pass`` statement."""
        return None

    # ---- names and assignment --------------------------------------------------------------------------
    def _set_name(self, name: str, val: Any) -> None:
        """Bind a variable, refusing private names and ``portal``."""
        if name.startswith("_") or name == "portal":
            raise CodeModeSecurityError(f"Cannot assign to protected identifier '{name}'")
        self._env[name] = val

    def _assign_target(self, target: ast.AST, val: Any) -> None:
        """Assign ``val`` to a name, tuple/list pattern or dict/list subscript."""
        if isinstance(target, ast.Name):
            self._set_name(target.id, val)
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = _consume(val)
            if len(items) != len(target.elts):
                raise CodeModeSecurityError("Unpacking length mismatch")
            for elt, item in zip(target.elts, items, strict=True):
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
        """Read a variable, refusing private names and unknown identifiers."""
        if name.startswith("_"):
            raise CodeModeSecurityError(f"Access to private identifier '{name}' is blocked")
        if name not in self._env:
            raise CodeModeSecurityError(f"Unknown identifier '{name}'")
        return self._env[name]

    # ---- expressions -----------------------------------------------------------------------------------
    def _eval_expr(self, node: ast.AST) -> Any:
        """Evaluate one allowlisted expression node."""
        self._tick()
        handler = self._EXPR_DISPATCH.get(type(node))
        if handler is None:
            raise CodeModeSecurityError(f"Disallowed expression: {type(node).__name__}")
        return handler(self, node)

    def _x_constant(self, node: ast.Constant) -> Any:
        """Literal constant."""
        return node.value

    def _x_name(self, node: ast.Name) -> Any:
        """Variable read."""
        return self._lookup_name(node.id)

    def _x_list(self, node: ast.List) -> Any:
        """List display."""
        return [self._eval_expr(e) for e in node.elts]

    def _x_tuple(self, node: ast.Tuple) -> Any:
        """Tuple display."""
        return tuple(self._eval_expr(e) for e in node.elts)

    def _x_set(self, node: ast.Set) -> Any:
        """Set display."""
        return {self._eval_expr(e) for e in node.elts}

    def _x_dict(self, node: ast.Dict) -> Any:
        """Dict display (``**`` unpacking entries are skipped)."""
        return {
            self._eval_expr(k): self._eval_expr(v) for k, v in zip(node.keys, node.values, strict=True) if k is not None
        }

    def _x_unaryop(self, node: ast.UnaryOp) -> Any:
        """Unary ``not``/``+``/``-``."""
        unary_fn = _UNARY_OPS.get(type(node.op))
        if unary_fn is None:
            raise CodeModeSecurityError(f"Disallowed unary operator: {type(node.op).__name__}")
        return unary_fn(self._eval_expr(node.operand))

    def _x_binop(self, node: ast.BinOp) -> Any:
        """Binary arithmetic with size guards."""
        if type(node.op) not in _BIN_OPS:
            raise CodeModeSecurityError(f"Disallowed binary operator: {type(node.op).__name__}")
        return self._binop(type(node.op), self._eval_expr(node.left), self._eval_expr(node.right))

    def _x_boolop(self, node: ast.BoolOp) -> Any:
        """Short-circuit ``and``/``or``."""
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

    def _x_compare(self, node: ast.Compare) -> Any:
        """Chained comparison."""
        left = self._eval_expr(node.left)
        for op, comp in zip(node.ops, node.comparators, strict=True):
            cmp_fn = _CMP_OPS.get(type(op))
            if cmp_fn is None:
                raise CodeModeSecurityError(f"Disallowed comparator: {type(op).__name__}")
            right = self._eval_expr(comp)
            if not cmp_fn(left, right):
                return False
            left = right
        return True

    def _x_ifexp(self, node: ast.IfExp) -> Any:
        """Conditional expression."""
        return self._eval_expr(node.body) if self._eval_expr(node.test) else self._eval_expr(node.orelse)

    def _x_subscript(self, node: ast.Subscript) -> Any:
        """Index or slice read."""
        container = self._eval_expr(node.value)
        if isinstance(node.slice, ast.Slice):
            low = self._eval_expr(node.slice.lower) if node.slice.lower is not None else None
            up = self._eval_expr(node.slice.upper) if node.slice.upper is not None else None
            step = self._eval_expr(node.slice.step) if node.slice.step is not None else None
            return container[slice(low, up, step)]
        return container[self._eval_expr(node.slice)]

    def _x_listcomp(self, node: ast.ListComp) -> Any:
        """List comprehension."""
        return self._eval_comp(node.generators, lambda: self._eval_expr(node.elt))

    def _x_setcomp(self, node: ast.SetComp) -> Any:
        """Set comprehension."""
        return set(self._eval_comp(node.generators, lambda: self._eval_expr(node.elt)))

    def _x_dictcomp(self, node: ast.DictComp) -> Any:
        """Dict comprehension."""
        pairs = self._eval_comp(node.generators, lambda: (self._eval_expr(node.key), self._eval_expr(node.value)))
        return dict(pairs)

    def _x_lambda(self, node: ast.Lambda) -> Any:
        """Lambda with positional arguments only; arguments shadow variables for the call's duration."""
        arg_names = [a.arg for a in node.args.args]
        if any(a.startswith("_") for a in arg_names):
            raise CodeModeSecurityError("Lambda argument cannot start with '_'")

        def _safe_lambda(*args: Any) -> Any:
            if len(args) != len(arg_names):
                raise CodeModeSecurityError("Lambda argument count mismatch")
            saved = {k: self._env.get(k) for k in arg_names}
            existed = {k: (k in self._env) for k in arg_names}
            try:
                for k, v in zip(arg_names, args, strict=True):
                    self._env[k] = v
                return self._eval_expr(node.body)
            finally:
                for k in arg_names:
                    if existed[k]:
                        self._env[k] = saved[k]
                    else:
                        self._env.pop(k, None)

        return _safe_lambda

    def _x_attribute(self, node: ast.Attribute) -> Any:
        """Attribute read (allowlisted methods only)."""
        return self._eval_attribute(node)

    def _x_call(self, node: ast.Call) -> Any:
        """Call of an allowlisted callable."""
        return self._eval_call(node)

    def _x_joinedstr(self, node: ast.JoinedStr) -> Any:
        """f-string with a running size cap."""
        parts: list[str] = []
        total = 0
        for v in node.values:
            piece = _check_value(str(self._eval_expr(v)))
            total += len(piece)
            if total > MAX_STR_LEN:
                raise CodeModeLimitError(f"String result exceeds {MAX_STR_LEN} characters")
            parts.append(piece)
        return "".join(parts)

    def _x_formattedvalue(self, node: ast.FormattedValue) -> Any:
        """``{expr}`` inside an f-string."""
        return self._eval_expr(node.value)

    def _eval_comp(self, generators: list[ast.comprehension], emit: Callable[[], Any]) -> list[Any]:
        """Run nested comprehension generators, collecting ``emit()`` results under the collection cap."""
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
        """Resolve an attribute against the SDK / dict / list / str allowlists."""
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
        """``str.join`` that refuses to build results over the string cap."""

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
        """``str.replace`` that refuses to build results over the string cap."""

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
        """Call an allowlisted callable with evaluated arguments; results and receivers are size-checked."""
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

    _STMT_DISPATCH: ClassVar[dict[type[ast.stmt], Callable[[Any, Any], Any]]] = {
        ast.Expr: _s_expr,
        ast.Assign: _s_assign,
        ast.AugAssign: _s_augassign,
        ast.If: _s_if,
        ast.For: _s_for,
        ast.Pass: _s_pass,
    }
    _EXPR_DISPATCH: ClassVar[dict[type[ast.AST], Callable[[Any, Any], Any]]] = {
        ast.Constant: _x_constant,
        ast.Name: _x_name,
        ast.List: _x_list,
        ast.Tuple: _x_tuple,
        ast.Set: _x_set,
        ast.Dict: _x_dict,
        ast.UnaryOp: _x_unaryop,
        ast.BinOp: _x_binop,
        ast.BoolOp: _x_boolop,
        ast.Compare: _x_compare,
        ast.IfExp: _x_ifexp,
        ast.Subscript: _x_subscript,
        ast.ListComp: _x_listcomp,
        ast.SetComp: _x_setcomp,
        ast.DictComp: _x_dictcomp,
        ast.Lambda: _x_lambda,
        ast.Attribute: _x_attribute,
        ast.Call: _x_call,
        ast.JoinedStr: _x_joinedstr,
        ast.FormattedValue: _x_formattedvalue,
    }
