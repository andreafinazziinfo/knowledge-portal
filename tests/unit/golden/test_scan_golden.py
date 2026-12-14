"""Golden (snapshot) tests: every JSON artifact produced by ``scan`` on sample_project.

Regenerate fixtures with ``UPDATE_GOLDEN=1 pytest tests/unit/golden``; review the diff before committing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from unit._helpers import REPO_ROOT
from unit.golden.normalize import canonical, normalize, snapshot_for

GOLDEN_DIR = REPO_ROOT / "tests" / "fixtures" / "golden"
UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" and not UPDATE,
    reason="golden snapshots are recorded on Linux (path separators, sort order and git availability differ elsewhere)",
)

# Environment-dependent artifacts (depend on host tools/clock/git history), covered by shape checks instead.
SHAPE_ONLY = {"arch-health-history.json", "git-dag.json", "quality-telemetry.json"}


def _roots(env: dict) -> list[str]:
    return [str(env["project"]), str(env["data"]), str(env["data"].parent), str(Path(env["project"]).resolve())]


def _artifacts(env: dict) -> list[str]:
    return sorted(p.name for p in env["data"].glob("*.json"))


def test_expected_artifact_set_is_stable(scan_env):
    names = _artifacts(scan_env)
    manifest = GOLDEN_DIR / "_artifacts.json"
    text = canonical(names)
    if UPDATE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        manifest.write_text(text, encoding="utf-8")
    assert manifest.read_text(encoding="utf-8") == text, "set of generated JSON artifacts changed (run with UPDATE_GOLDEN=1)"


def _golden_names() -> list[str]:
    if UPDATE or not (GOLDEN_DIR / "_artifacts.json").exists():
        return []
    import json

    return json.loads((GOLDEN_DIR / "_artifacts.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", _golden_names() or ["__update__"])
def test_artifact_matches_golden(scan_env, name):
    if name == "__update__":
        _update_all(scan_env)
        pytest.skip("golden fixtures regenerated")
    src = scan_env["data"] / name
    assert src.is_file(), f"{name} no longer generated"
    fixture = GOLDEN_DIR / name
    if name in SHAPE_ONLY:
        import json

        data = normalize(json.loads(src.read_text(encoding="utf-8")), _roots(scan_env))
        assert isinstance(data, (dict, list))
        return
    actual = snapshot_for(src, _roots(scan_env))
    assert fixture.is_file(), f"missing golden for {name}; run UPDATE_GOLDEN=1"
    assert actual == fixture.read_text(encoding="utf-8"), f"{name} differs from golden (UPDATE_GOLDEN=1 to accept)"


def _update_all(env: dict) -> None:
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for old in GOLDEN_DIR.glob("*.json"):
        old.unlink()
    (GOLDEN_DIR / "_artifacts.json").write_text(canonical(_artifacts(env)), encoding="utf-8")
    for name in _artifacts(env):
        if name in SHAPE_ONLY:
            continue
        (GOLDEN_DIR / name).write_text(snapshot_for(env["data"] / name, _roots(env)), encoding="utf-8")


def test_update_golden_mode_regenerates(scan_env, tmp_path, monkeypatch):
    """The normaliser is deterministic: normalising the same artifact twice gives identical text."""
    for name in _artifacts(scan_env)[:5]:
        a = snapshot_for(scan_env["data"] / name, _roots(scan_env))
        b = snapshot_for(scan_env["data"] / name, _roots(scan_env))
        assert a == b


def test_normalizer_masks_volatile_values():
    raw = {
        "generated_at": 1796308812.8, "elapsed_sec": 0.5, "sha": "a" * 40, "path": "/tmp/x/pytest-of-u/p0/data/a.py",
        "note": "built 2026-12-03T10:11:12Z", "keep": 3, "nested": [{"duration_ms": 5, "name": "n"}], "_meta": {"x": 1},
    }
    out = normalize(raw, ["/tmp/x/pytest-of-u/p0"])
    assert out["generated_at"] == "<volatile>" and out["elapsed_sec"] == "<volatile>"
    assert out["sha"] == "<SHA>" and out["path"].startswith("<ROOT>")
    assert "<TS>" in out["note"] and out["keep"] == 3
    assert out["nested"][0] == {"duration_ms": "<volatile>", "name": "n"}
    assert out["_meta"] == "<meta>"
