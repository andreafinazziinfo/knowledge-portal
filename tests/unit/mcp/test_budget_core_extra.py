"""Token-budget core: validation, truncation and detail shaping (via the stable knowledge_portal.mcp_budget facade)."""

from __future__ import annotations

import json

import pytest

from knowledge_portal.mcp_tools.budget_core import apply_detail_budget, estimate_tokens, validate_args
from knowledge_portal.mcp_tools.budget_core import _filter_items, _load_or_generate, _truncate_to_token_cap


class _Engine:
    def __init__(self, tmp_path):
        self.data_dir = tmp_path
        self.project_dir = tmp_path


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 38) == 10
    assert estimate_tokens({"a": 1}) > 0


def test_validate_args_aliases_missing_unknown():
    out, err = validate_args("t", {"q": "x", "limit": 3}, required=("query",), allowed=("query",), aliases={"q": "query"})
    assert err is None and out["query"] == "x" and out["_normalized_args"] == {"q": "query"}
    out, err = validate_args("t", {"query": "a", "q": "b"}, required=("query",), allowed=("query",), aliases={"q": "query"})
    assert out["query"] == "a" and err["unknown"] == ["q"]  # canonical key wins; the alias is not silently merged
    _, err = validate_args("t", {}, required=("query",), allowed=("query",))
    assert err["missing"] == ["query"]
    _, err = validate_args("t", {"query": "  "}, required=("query",), allowed=("query",))
    assert err["missing"] == ["query"]
    _, err = validate_args("t", {"paths": []}, required=("paths",), allowed=("paths",))
    assert err["missing"] == ["paths"]
    _, err = validate_args("t", {"query": "x", "zzz": 1}, required=("query",), allowed=("query",))
    assert err["unknown"] == ["zzz"]
    for bad in (None, [], "x", 1):
        _, err = validate_args("t", bad)
        assert err["error"] == "invalid_arguments"
    out, err = validate_args("t", {"detail": "full", "section": "a", "path_prefix": "b", "limit": 1, "offset": 2})
    assert err is None


def test_truncate_to_token_cap_shrinks_lists_and_strings():
    payload = {"items": list(range(500)), "text": "x" * 5000, "_drilldown_hint": "y" * 500, "n": 1}
    out = _truncate_to_token_cap(payload, cap=200)
    assert estimate_tokens(out) <= 200 or len(out["items"]) <= 1
    assert len(out["items"]) < 500
    assert out["_drilldown_hint"] == "y" * 500
    small = {"a": 1}
    assert _truncate_to_token_cap(small, cap=1000) is small
    stubborn = {"a": "z" * 250, "b": list(range(2)), "c": "k" * 250}
    assert isinstance(_truncate_to_token_cap(stubborn, cap=5), dict)


DATA = {
    "schema_version": "1",
    "summary": {"total": 3, "score": 90},
    "findings": [{"path": f"src/mod{i}.py", "rule": "R", "n": i} for i in range(60)],
    "meta": {"k": "v"},
    "big": {str(i): i for i in range(30)},
    "text": "t",
}


def test_detail_full_compact_summary_modes():
    full = apply_detail_budget("portal_x", DATA, detail="full")
    assert full["_detail"] == "full" and len(full["findings"]) == 60
    huge = {"rows": ["x" * 100 for _ in range(1000)]}
    assert "_warning" in apply_detail_budget("portal_x", huge, detail="full")

    compact = apply_detail_budget("portal_x", DATA, detail="compact", limit=5)
    assert compact["_detail"] == "compact" and compact["summary"] == DATA["summary"]
    assert len(compact["findings"]) <= 5 and compact["findings_total"] == 60
    assert "big" not in compact and compact["meta"] == {"k": "v"}

    sec = apply_detail_budget("portal_x", DATA, detail="compact", section="findings", limit=4, offset=2, path_prefix="mod")
    assert [f["n"] for f in sec["findings"]] == [2, 3, 4, 5]
    assert sec["total_matching"] == 60 and sec["pagination"] == {"limit": 4, "offset": 2}
    only = apply_detail_budget("portal_x", DATA, detail="compact", section="findings", path_prefix="mod59")
    assert only["total_matching"] == 1
    scalar = apply_detail_budget("portal_x", DATA, detail="compact", section="meta")
    assert scalar["meta"] == {"k": "v"}

    summary = apply_detail_budget("portal_x", DATA, detail="summary")
    assert estimate_tokens(summary) <= 1100
    assert apply_detail_budget("portal_x", DATA, detail="bogus") == apply_detail_budget("portal_x", DATA, detail="summary")
    assert apply_detail_budget("portal_x", DATA, detail=None) == summary
    clamped = apply_detail_budget("portal_x", DATA, detail="compact", limit=10_000, offset=-5)
    assert len(clamped["findings"]) <= 15


def test_filter_items_paths():
    items = [{"p": "A/x"}, {"p": "b/y"}, {"p": "a/z"}]
    assert _filter_items(items, "", 2, 0) == (items[:2], 3)
    page, total = _filter_items(items, "a/", 10, 0)
    assert total == 2 and len(page) == 2
    assert _filter_items(items, "", 10, 5) == ([], 3)


def test_load_or_generate(tmp_path):
    eng = _Engine(tmp_path)
    calls = []

    def gen(project, data):
        calls.append(1)
        return {"generated": True}

    assert _load_or_generate(eng, "x.json", gen) == {"generated": True}
    (tmp_path / "x.json").write_text(json.dumps({"cached": 1}), encoding="utf-8")
    assert _load_or_generate(eng, "x.json", gen) == {"cached": 1}
    (tmp_path / "x.json").write_text("[1]", encoding="utf-8")
    assert _load_or_generate(eng, "x.json", gen) == {"generated": True}
    (tmp_path / "x.json").write_text("{broken", encoding="utf-8")
    assert _load_or_generate(eng, "x.json", gen) == {"generated": True}
    assert len(calls) == 3


@pytest.mark.parametrize("tool", ["portal_health_audit", "portal_search", "portal_impact", "portal_arch_diff", "portal_call_chain"])
@pytest.mark.parametrize("detail", ["summary", "compact", "full"])
def test_detail_budget_handles_empty_and_odd_payloads(tool, detail):
    for payload in ({}, {"summary": "str"}, {"results": []}, {"nodes": [1, 2, 3], "edges": {"a": 1}}):
        out = apply_detail_budget(tool, payload, detail=detail)
        assert isinstance(out, dict)
        json.dumps(out)
