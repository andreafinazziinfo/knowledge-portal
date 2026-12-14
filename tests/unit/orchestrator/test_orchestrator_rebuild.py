from __future__ import annotations

import json
import time
from pathlib import Path

from knowledge_portal.orchestrator import run_portal_rebuild
from unit._helpers import _seed_mini_project


def test_parallel_rebuild_cache_and_real_arch_diff(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    portal = tmp_path / "portal"
    data_dir = portal / "data"
    _seed_mini_project(proj)

    # Cold run (parallel, emit_js=False)
    cold = run_portal_rebuild(proj, data_dir, template_dir=portal, use_cache=True, parallel=True, max_workers=2, emit_js=False)
    assert cold["ok"] is True
    assert cold["cache_misses"] > 0
    assert (portal / ".portal-cache.json").is_file()
    assert (data_dir / "graph.json").is_file()
    assert (data_dir / "omni-search.fts.sqlite").is_file()
    # Redundant JS wrappers pruned, essential graph JS kept
    assert (data_dir / "graph_viz.js").is_file()
    assert not (data_dir / "api_catalog.js").is_file()

    # Verify _meta envelope injected into JSON artifacts
    for fname in ("graph.json", "api-catalog.json", "arch-health.json", "mission-control.json"):
        doc = json.loads((data_dir / fname).read_text(encoding="utf-8"))
        assert "_meta" in doc
        assert doc["_meta"]["schema_version"] == "1.0"
        assert "git_head_sha" in doc["_meta"]
        assert "generated_at" in doc["_meta"]

    # Warm run (no changes) -> 100% cache hits
    warm = run_portal_rebuild(proj, data_dir, template_dir=portal, use_cache=True, parallel=True, max_workers=2, emit_js=False)
    assert warm["ok"] is True
    assert warm["cache_misses"] == 0
    assert warm["cache_hits"] == cold["cache_misses"]

    # Add a new Python module -> graph-prev.json saved before overwrite -> real arch-diff!
    time.sleep(0.02)
    (proj / "app" / "extra.py").write_text("def extra_fn() -> int:\n    return 42\n", encoding="utf-8")
    inc = run_portal_rebuild(proj, data_dir, template_dir=portal, use_cache=True, parallel=True, max_workers=2, emit_js=False)
    assert inc["ok"] is True
    assert inc["steps"]["core_graph"]["cache_hit"] is False
    assert inc["steps"]["adr_graph"]["cache_hit"] is True  # docs unchanged!
    assert (data_dir / "graph-prev.json").is_file()
    diff = json.loads((data_dir / "arch-diff.json").read_text(encoding="utf-8"))
    added = diff.get("added_modules") or []
    assert any("extra.py" in str(m) for m in added)


def test_parallel_vs_sequential_deterministic_steps(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    _seed_mini_project(proj)
    d_par = tmp_path / "p_par" / "data"
    d_seq = tmp_path / "p_seq" / "data"

    r_par = run_portal_rebuild(proj, d_par, template_dir=d_par.parent, use_cache=False, parallel=True, max_workers=2, emit_js=False)
    r_seq = run_portal_rebuild(proj, d_seq, template_dir=d_seq.parent, use_cache=False, parallel=False, emit_js=False)

    assert list(r_par["steps"].keys()) == list(r_seq["steps"].keys())
    assert r_par["total_nodes"] == r_seq["total_nodes"]
    assert r_par["total_edges"] == r_seq["total_edges"]
