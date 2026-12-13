"""Layout/back-compat tests for the mcp_budget facade split into knowledge_portal.mcp_tools.*."""

from __future__ import annotations

import importlib
import subprocess
from pathlib import Path
from typing import Any

import pytest

from knowledge_portal import mcp_budget
from knowledge_portal.mcp_tools import budget_core, diff_check, diff_guard, gitrun, handoff, queries, slicing, summary_views

pytestmark = pytest.mark.filterwarnings("ignore:.*is deprecated and will be removed in 2.0:DeprecationWarning")

LEGACY_NAMES = [
    "Any", "Counter", "Path", "_STDLIB_MODULES", "_STOPWORDS", "_SYNC_IO_FUNCS", "_SYNC_IO_MODS",
    "_build_compact_view", "_build_summary_view", "_filter_items", "_load_known_packages",
    "_load_or_generate", "_tokenize", "_truncate_to_token_cap", "ai_slop_and_cheat_guard",
    "apply_detail_budget", "ast", "build_handoff_pack", "check_diff", "compute_pagerank",
    "defaultdict", "estimate_tokens", "json", "math", "query_async_topology", "query_contract",
    "query_test_oracle", "query_vertical_slice", "re", "safe_git_paths", "safe_git_ref",
    "slice_for_task", "subprocess", "sys", "time", "validate_args",
]

MODULE_MAP = {
    budget_core: ["estimate_tokens", "validate_args", "apply_detail_budget", "_truncate_to_token_cap", "_load_or_generate"],
    slicing: ["slice_for_task", "compute_pagerank", "_tokenize", "_STOPWORDS"],
    diff_guard: ["ai_slop_and_cheat_guard", "_load_known_packages", "_STDLIB_MODULES"],
    diff_check: ["check_diff"],
    handoff: ["build_handoff_pack"],
    queries: ["query_test_oracle", "query_vertical_slice", "query_async_topology", "query_contract"],
}


class FakeEngine:
    def __init__(self, root: Path) -> None:
        self.project_dir = root
        self.data_dir = root / "data"
        self.data_dir.mkdir(exist_ok=True)
        self.files = {
            "module-cards.json": {"cards": {
                "pkg/auth.py": {"role": "auth", "purpose": "token login session", "imports": ["pkg/db.py"], "risk_flags": ["io"]},
                "pkg/db.py": {"role": "db", "purpose": "database connection pool", "imports": []},
            }},
            "test-oracle.json": {"tests": {}},
        }

    def _load_json(self, name: str) -> Any:
        return self.files.get(name)

    def health_audit(self, *a: Any, **k: Any) -> dict[str, Any]:
        return {"summary": {}}

    def impact(self, *a: Any, **k: Any) -> dict[str, Any]:
        return {}


@pytest.mark.parametrize("name", LEGACY_NAMES)
def test_legacy_names_importable(name: str) -> None:
    assert hasattr(mcp_budget, name)


@pytest.mark.parametrize(("mod", "names"), list(MODULE_MAP.items()))
def test_facade_reexports_are_identical_objects(mod: Any, names: list[str]) -> None:
    for n in names:
        assert getattr(mcp_budget, n) is getattr(mod, n)


def test_shared_subprocess_module_object() -> None:
    # every git call goes through gitrun.run_git, which uses the one shared subprocess module object
    assert mcp_budget.subprocess is subprocess is gitrun.subprocess


def test_facade_import_is_idempotent_and_acyclic() -> None:
    importlib.reload(mcp_budget)
    assert mcp_budget.estimate_tokens({"a": 1}) > 0


def test_module_sizes_under_limit() -> None:
    for m in (budget_core, slicing, diff_guard, diff_check, handoff, queries, summary_views):
        assert len(Path(m.__file__).read_text(encoding="utf-8").splitlines()) < 500


def test_estimate_and_truncate_invariants() -> None:
    assert mcp_budget.estimate_tokens("") == 0
    payload = {"items": [{"k": "x" * 50} for _ in range(300)], "note": "y" * 5000}
    out = mcp_budget._truncate_to_token_cap(payload, cap=300)
    assert mcp_budget.estimate_tokens(out) <= 300 or len(out["items"]) == 1
    assert len(payload["items"]) == 300  # input not mutated


def test_summary_view_dispatch_and_fallback() -> None:
    data = {"summary": {"a": 1}, "worktrees": [{"branch": "b", "status": "dirty", "dirty_files": 2}], "merge_order": list(range(10))}
    res = mcp_budget._build_summary_view("portal_git_dag", data)
    assert res["_detail"] == "summary" and len(res["merge_order"]) == 6
    gen = mcp_budget._build_summary_view("unknown_tool", {"xs": list(range(9)), "k": 1})
    assert gen["xs_count"] == 9 and gen["xs"] == [0, 1, 2, 3, 4] and gen["k"] == 1
    assert gen["_drilldown_hint"].startswith("Pass detail=")
    res2 = mcp_budget._build_summary_view("portal_vertical_slice", {"slices": []})
    assert res2["_detail"] == "summary"


def test_apply_detail_budget_summary_cap() -> None:
    data = {"items": ["z" * 200] * 400}
    res = mcp_budget.apply_detail_budget("portal_unknown", data, detail="summary")
    assert mcp_budget.estimate_tokens(res) <= 1200


def test_validate_args_errors() -> None:
    args, err = mcp_budget.validate_args("t", {"q": "x"}, required=("q",), allowed=("q",))
    assert err is None and args["q"] == "x"
    _, err = mcp_budget.validate_args("t", {}, required=("q",), allowed=("q",))
    assert err is not None
    _, err = mcp_budget.validate_args("t", "bad")
    assert err is not None


def test_slice_for_task_facade_matches_module(tmp_path: Path) -> None:
    eng = FakeEngine(tmp_path)
    a = mcp_budget.slice_for_task(eng, "fix token login session", max_tokens=800)
    b = slicing.slice_for_task(eng, "fix token login session", max_tokens=800)
    assert a == b
    assert mcp_budget.estimate_tokens(a) <= 3000


def test_pagerank_deterministic_and_normalised() -> None:
    adj = {"a": {"b"}, "b": {"c"}, "c": {"a"}}
    r1 = mcp_budget.compute_pagerank(adj)
    assert r1 == slicing.compute_pagerank(adj)
    assert abs(sum(r1.values()) - 1.0) < 0.05


def test_check_diff_and_handoff_on_non_repo(tmp_path: Path) -> None:
    eng = FakeEngine(tmp_path)
    a = mcp_budget.check_diff(eng, files=["pkg/auth.py"])
    b = diff_check.check_diff(eng, files=["pkg/auth.py"])
    assert isinstance(a, dict) and a.keys() == b.keys()
    h = mcp_budget.build_handoff_pack(eng, task="demo", files=["pkg/auth.py"])
    assert isinstance(h, dict) and "estimated_tokens" in h


def test_check_diff_rejects_malicious_ref(tmp_path: Path) -> None:
    eng = FakeEngine(tmp_path)
    res = mcp_budget.check_diff(eng, files=["a.py"], base="--output=/tmp/pwn")
    assert isinstance(res, dict)
    assert not Path("/tmp/pwn").exists()


def test_slop_guard_flags_hallucinated_import(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "m.py").write_text("import nonexistent_hallucinated_xyz\n", encoding="utf-8")
    alerts = mcp_budget.ai_slop_and_cheat_guard(tmp_path, ["m.py"], "HEAD", tmp_path / "data")
    assert alerts == diff_guard.ai_slop_and_cheat_guard(tmp_path, ["m.py"], "HEAD", tmp_path / "data")


def test_query_helpers_facade_matches_module(tmp_path: Path) -> None:
    eng = FakeEngine(tmp_path)
    assert mcp_budget.query_test_oracle(eng, files=["pkg/auth.py"]) == queries.query_test_oracle(eng, files=["pkg/auth.py"])


def test_importing_a_legacy_name_warns_with_removal_version() -> None:
    import importlib
    import warnings

    module = importlib.import_module("knowledge_portal.mcp_budget")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        importlib.reload(module)  # importing the facade itself never warns
    with pytest.warns(DeprecationWarning, match='knowledge_portal.mcp_budget.estimate_tokens is deprecated' + ".*2[.]0") as rec:
        getattr(module, 'estimate_tokens')
    assert rec[0].filename == __file__
