#!/usr/bin/env python3
"""Scan wall-time benchmark (stdlib only).

Runs `python -m knowledge_portal.cli scan <path> --output <tmp>` 3 times per
configuration and reports the median wall time in seconds:
  - cold / no cache: `--no-cache`
  - warm / cache:    first run populates .portal-cache.json, then 3 timed runs
for sample_project/ and for the repository itself.

With --big, also scans a synthetic corpus made of 3 copies of this repository's
knowledge_portal/, tests/ and scripts/ trees (~850 Python files), cold and warm.

Usage: python scripts/bench/bench_scan.py [--json out.json] [--big]
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(path: Path, out: Path, extra: list[str]) -> float:
    t = time.perf_counter()
    subprocess.run(
        [sys.executable, "-m", "knowledge_portal.cli", "scan", str(path), "--output", str(out), *extra],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return time.perf_counter() - t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--big", action="store_true", help="also scan a 3x-repository synthetic corpus")
    a = ap.parse_args()
    res = {}
    big = tempfile.TemporaryDirectory() if a.big else None
    targets = [("sample_project", ROOT / "sample_project"), ("repository", ROOT)]
    if big is not None:
        for i in (1, 2, 3):
            for sub in ("knowledge_portal", "tests", "scripts"):
                shutil.copytree(
                    ROOT / sub, Path(big.name) / f"p{i}" / sub, ignore=shutil.ignore_patterns("__pycache__", ".*")
                )
        targets.append(("synthetic_3x_repo", Path(big.name)))
    for label, path in targets:
        with tempfile.TemporaryDirectory() as td:
            nocache = [run(path, Path(td) / "nc", ["--no-cache"]) for _ in range(3)]
            run(path, Path(td) / "c", [])  # populate cache
            cached = [run(path, Path(td) / "c", []) for _ in range(3)]
        res[label] = {
            "no_cache_median_s": round(statistics.median(nocache), 2),
            "no_cache_runs": [round(x, 2) for x in nocache],
            "cache_median_s": round(statistics.median(cached), 2),
            "cache_runs": [round(x, 2) for x in cached],
        }
    if big is not None:
        big.cleanup()
    print(json.dumps(res, indent=2))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
