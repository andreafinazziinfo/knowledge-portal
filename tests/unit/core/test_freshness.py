from __future__ import annotations

import json
import time
from pathlib import Path

from knowledge_portal.core.freshness import (
    FileHashCache,
    build_meta,
    clear_git_cache,
    get_git_head_sha,
    stamp_json_file,
    stamp_meta,
)
from unit._helpers import REPO_ROOT, _seed_mini_project


def test_freshness_meta_envelope_and_git_sha(tmp_path: Path) -> None:
    clear_git_cache()
    sha = get_git_head_sha(REPO_ROOT, use_cache=True)
    assert isinstance(sha, str) and len(sha) >= 6 and sha != "unknown"

    meta = build_meta(REPO_ROOT)
    assert meta["schema_version"] == "1.0"
    assert meta["git_head_sha"] == sha
    assert "generated_at" in meta and "T" in meta["generated_at"]

    payload: dict[str, object] = {"summary": {"ok": True}}
    stamped = stamp_meta(payload, REPO_ROOT)
    assert stamped["_meta"]["git_head_sha"] == sha  # type: ignore[index]

    jf = tmp_path / "sample.json"
    jf.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    assert stamp_json_file(jf, REPO_ROOT) is True
    reloaded = json.loads(jf.read_text(encoding="utf-8"))
    assert reloaded["_meta"]["git_head_sha"] == sha
    assert reloaded["hello"] == "world"


def test_file_hash_cache_hit_miss_and_exclusions(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    _seed_mini_project(proj)
    cache_file = tmp_path / ".portal-cache.json"
    out_file = tmp_path / "out.json"
    out_file.write_text("{}", encoding="utf-8")

    cache = FileHashCache(cache_file)
    snap1 = cache.compute_project_snapshot(proj)
    rels = [entry[0] for entry in snap1]
    assert "app/main.py" in rels
    assert "docs/README.md" in rels
    # Must never index .env or frozen/
    assert not any(".env" in r for r in rels)
    assert not any("frozen/" in r for r in rels)

    h_code_1 = cache.hash_snapshot_bucket(snap1, extensions={".py"})
    h_docs_1 = cache.hash_snapshot_bucket(snap1, extensions={".md"})
    assert cache.is_dirty("code", h_code_1, [out_file]) is True
    cache.mark_clean("code", h_code_1)
    cache.mark_clean("docs", h_docs_1)
    cache.save()

    # Reload persisted cache -> both clean
    cache2 = FileHashCache(cache_file)
    snap2 = cache2.compute_project_snapshot(proj)
    assert cache2.is_dirty("code", cache2.hash_snapshot_bucket(snap2, extensions={".py"}), [out_file]) is False
    assert cache2.is_dirty("docs", cache2.hash_snapshot_bucket(snap2, extensions={".md"}), [out_file]) is False

    # Modify only a .py file -> code dirty, docs still clean!
    time.sleep(0.02)
    (proj / "app" / "service.py").write_text("def compute(x: int) -> int:\n    return x * 3\n", encoding="utf-8")
    snap3 = cache2.compute_project_snapshot(proj)
    assert cache2.is_dirty("code", cache2.hash_snapshot_bucket(snap3, extensions={".py"}), [out_file]) is True
    assert cache2.is_dirty("docs", cache2.hash_snapshot_bucket(snap3, extensions={".md"}), [out_file]) is False
