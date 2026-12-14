"""Regression tests: FtsSearchEngine instances (one per request) share lock and index state per index file."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from knowledge_portal.indexer import fts_engine
from knowledge_portal.indexer.fts_engine import FtsSearchEngine

N_ENTITIES = 300


def _write_omni(data: Path, marker: str = "alpha") -> Path:
    data.mkdir(parents=True, exist_ok=True)
    omni = data / "omni-search-index.json"
    entities = [
        {"id": f"e{i}", "title": f"{marker}Widget{i}", "subtitle": f"pkg/mod{i}.py", "path": f"pkg/mod{i}.py",
         "search_text": f"{marker} widget number {i} handler"}
        for i in range(N_ENTITIES)
    ]
    omni.write_text(json.dumps({"entities": entities}), encoding="utf-8")
    return omni


def _bump_mtime(path: Path) -> None:
    st = path.stat()
    os.utime(path, (st.st_atime + 5, st.st_mtime + 5))


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    _write_omni(d)
    return d


@pytest.fixture
def rebuild_spy(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = FtsSearchEngine._rebuild.__func__  # type: ignore[attr-defined]

    def spy(cls, conn, omni_file, graph_file):
        calls.append(1)
        return real(cls, conn, omni_file, graph_file)

    monkeypatch.setattr(FtsSearchEngine, "_rebuild", classmethod(spy))
    return calls


def test_concurrent_instances_same_data_dir(data_dir: Path) -> None:
    expected = [r["id"] for r in FtsSearchEngine(data_dir).search("alpha", limit=50)]
    assert len(expected) == 50
    barrier = threading.Barrier(16)

    def work(_: int) -> list[list[str]]:
        barrier.wait()
        out = []
        for _ in range(5):
            out.append([r["id"] for r in FtsSearchEngine(data_dir).search("alpha", limit=50)])
        return out

    with ThreadPoolExecutor(16) as pool:
        results = [ids for batch in pool.map(work, range(16)) for ids in batch]
    assert all(ids == expected for ids in results)


def test_concurrent_cold_start_rebuilds_do_not_race(data_dir: Path) -> None:
    """Fresh index file + many instances at once: nothing may see 'already exists' / 'no such table'."""
    barrier = threading.Barrier(16)

    def work(_: int) -> int:
        barrier.wait()
        return len(FtsSearchEngine(data_dir).search("widget", limit=10))

    with ThreadPoolExecutor(16) as pool:
        assert list(pool.map(work, range(16))) == [10] * 16


_CHILD = """
import sys
from pathlib import Path
from knowledge_portal.indexer.fts_engine import FtsSearchEngine
d = Path(sys.argv[1])
for _ in range(20):
    ids = [r["id"] for r in FtsSearchEngine(d).search("alpha", limit=50)]
    assert len(ids) == 50, ids
print("ok")
"""


def test_second_process_searches_concurrently(data_dir: Path) -> None:
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _CHILD, str(data_dir)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for _ in range(2)
    ]
    errors: list[BaseException] = []

    def local() -> None:
        try:
            for _ in range(20):
                assert len(FtsSearchEngine(data_dir).search("alpha", limit=50)) == 50
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=local) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    outs = [p.communicate(timeout=120) for p in procs]
    assert not errors
    for p, (out, err) in zip(procs, outs, strict=True):
        assert p.returncode == 0, err
        assert out.strip() == "ok"


def test_index_not_rebuilt_across_instances_when_sources_unchanged(data_dir: Path, rebuild_spy: list[int]) -> None:
    for _ in range(5):
        assert FtsSearchEngine(data_dir).search("alpha")
    assert len(rebuild_spy) == 1


def test_index_rebuilt_after_source_change(data_dir: Path, rebuild_spy: list[int]) -> None:
    assert FtsSearchEngine(data_dir).search("alpha")
    assert not FtsSearchEngine(data_dir).search("bravo")
    omni = _write_omni(data_dir, marker="bravo")
    _bump_mtime(omni)
    assert FtsSearchEngine(data_dir).search("bravo")
    assert not FtsSearchEngine(data_dir).search("alphaWidget1")
    n = len(rebuild_spy)
    assert n == 2
    FtsSearchEngine(data_dir).search("bravo")
    assert len(rebuild_spy) == n


def test_failed_rebuild_rolls_back_and_keeps_previous_table(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert FtsSearchEngine(data_dir).search("alpha")
    omni = _write_omni(data_dir, marker="bravo")
    _bump_mtime(omni)

    def boom(conn, rows):
        conn.execute("DROP TABLE IF EXISTS fts_entities")  # destructive step done before the failure
        raise RuntimeError("disk full")

    monkeypatch.setattr(FtsSearchEngine, "_recreate_table", staticmethod(boom))
    with pytest.raises(RuntimeError, match="disk full"):
        FtsSearchEngine(data_dir).search("bravo")
    monkeypatch.undo()

    # The rollback restored the old table, and the signature was not advanced, so the next search retries.
    import sqlite3

    conn = sqlite3.connect(str(data_dir / "omni-search.fts.sqlite"))
    try:
        assert conn.execute("SELECT count(*) FROM fts_entities WHERE fts_entities MATCH 'alpha'").fetchone()[0] > 0
        assert not conn.in_transaction
    finally:
        conn.close()
    assert FtsSearchEngine(data_dir).search("bravo")


def test_registry_is_keyed_per_index_file(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    _write_omni(a)
    _write_omni(b)
    FtsSearchEngine(a).search("alpha")
    FtsSearchEngine(b).search("alpha")
    ka, kb = FtsSearchEngine(a)._index_key(), FtsSearchEngine(b)._index_key()
    assert ka != kb
    assert fts_engine._index_lock(ka) is fts_engine._index_lock(ka)
    assert fts_engine._index_lock(ka) is not fts_engine._index_lock(kb)
