"""Code Mode package layout, facade surface and dispatch-table coverage."""

import ast
import pkgutil
from pathlib import Path

import pytest

import knowledge_portal.codemode as pkg
from knowledge_portal import codemode_sandbox as facade
from knowledge_portal.codemode.evaluator import _SafeAstEvaluator

pytestmark = pytest.mark.filterwarnings("ignore:.*is deprecated and will be removed in 2.0:DeprecationWarning")

HISTORICAL = [
    "execute_codemode", "get_codemode_sdk_reference", "PortalReadOnlySDK", "CodeModeSecurityError", "CodeModeLimitError",
    "shutdown_pool", "pool_status", "MAX_STEPS", "MAX_OUTPUT_BYTES", "MAX_CODE_BYTES", "MAX_RANGE", "MAX_STR_LEN",
    "MAX_COLLECTION_LEN", "MAX_INT_BITS", "DEFAULT_TIMEOUT_S", "DEFAULT_MAX_MEM_MB", "_SafeAstEvaluator", "_consume",
    "_check_value", "_run_inline", "_get_pool", "_WorkerPool", "_Worker", "_BIN_OPS", "_CMP_OPS", "_UNARY_OPS",
]


@pytest.mark.parametrize("name", HISTORICAL)
def test_facade_exports_historical_name(name):
    assert hasattr(facade, name)


def test_modules_under_500_lines():
    root = Path(pkg.__file__).parent
    for info in pkgutil.iter_modules(pkg.__path__):
        assert (root / f"{info.name}.py").read_text(encoding="utf-8").count("\n") < 500, info.name


def test_dispatch_tables_cover_exactly_the_allowed_nodes():
    stmts = {t.__name__ for t in _SafeAstEvaluator._STMT_DISPATCH}
    exprs = {t.__name__ for t in _SafeAstEvaluator._EXPR_DISPATCH}
    assert stmts == {"Expr", "Assign", "AugAssign", "If", "For", "Pass"}
    assert "Await" not in exprs and "GeneratorExp" not in exprs and "NamedExpr" not in exprs
    assert {"Constant", "Name", "Call", "Attribute", "Lambda", "ListComp", "DictComp", "JoinedStr"} <= exprs


@pytest.mark.parametrize(
    "code",
    ["import os", "def f(): pass", "class A: pass", "while True: pass", "with x: pass", "try:\n pass\nexcept: pass",
     "global x", "del x", "assert 1", "raise E"],
)
def test_every_other_statement_type_is_rejected(code):
    with pytest.raises(facade.CodeModeSecurityError):
        facade.execute_codemode(object(), code)


@pytest.mark.parametrize("code", ["(x for x in [1])", "[(y := 1)]", "1 @ 2", "await x", "(yield)", "x if 1 else 2 if 3 else {**a}"])
def test_disallowed_expressions_are_rejected(code):
    with pytest.raises((facade.CodeModeSecurityError, SyntaxError)):
        facade.execute_codemode(object(), code)


def test_ast_node_classes_are_real():
    for t in list(_SafeAstEvaluator._STMT_DISPATCH) + list(_SafeAstEvaluator._EXPR_DISPATCH):
        assert issubclass(t, ast.AST)


def test_importing_a_legacy_name_warns_with_removal_version() -> None:
    import importlib
    import warnings

    module = importlib.import_module("knowledge_portal.codemode_sandbox")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        importlib.reload(module)  # importing the facade itself never warns
    with pytest.warns(DeprecationWarning, match='knowledge_portal.codemode_sandbox.execute_codemode is deprecated' + ".*2[.]0") as rec:
        getattr(module, 'execute_codemode')
    assert rec[0].filename == __file__
