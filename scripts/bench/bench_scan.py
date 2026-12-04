#!/usr/bin/env python3
"""Scan wall-time benchmark (stdlib only).

Runs `python -m knowledge_portal.cli scan <path> --output <tmp>` 3 times per
configuration and reports the median wall time in seconds:
  - cold / no cache: `--no-cache`
  - warm / cache:    first run populates .portal-cache.json, then 3 timed runs
for sample_project/ and for the repository itself.

Usage: python scripts/bench/bench_scan.py [--json out.json]
"""

from __future__ import annotations

import argparse
import json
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
    a = ap.parse_args()
    res = {}
    for label, path in (("sample_project", ROOT / "sample_project"), ("repository", ROOT)):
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
    print(json.dumps(res, indent=2))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
