#!/usr/bin/env python3
"""Performance regression check (stdlib only).

Measures wall time of: cold scan (``--no-cache``) and warm scan (cache populated) of a copy of
``sample_project/``, plus the median latency of a few HTTP API calls against an in-process server
(``knowledge_portal.server.run_server`` in a daemon thread on a free port, rate limiting disabled).
Everything runs in a temp directory; the repository is not written to.

Modes:
    python scripts/bench/bench_check.py --json out.json
        measure and print/save the results
    python scripts/bench/bench_check.py --write-baseline bench_baseline.json --budget-factor 3
        measure and store ``measured * factor`` as a generous per-metric budget
    python scripts/bench/bench_check.py --check bench_baseline.json --tolerance 1.5 [--json out.json]
        measure; exit 1 when any metric is slower than ``tolerance * budget``

Budgets are seconds. CI runners differ from developer machines, so the committed baseline is a
budget (a multiple of a local measurement), not a measurement: it catches order-of-magnitude
regressions (an accidental O(n^2), a lost cache) rather than noise.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SCAN_RUNS = 3
API_WARMUP = 2
API_RUNS = 15
# Minimum budgets: sub-millisecond measurements would otherwise give budgets that CI jitter exceeds.
FLOORS_S = {"scan": 1.0, "api": 0.25}
API_PATHS = {
    "api_healthz_s": "/healthz",
    "api_stats_s": "/api/stats",
    "api_search_s": "/api/search?q=service",
    "api_health_audit_s": "/api/health-audit",
    "api_context_pack_s": "/api/context-pack?q=service",
}


def _scan(project: Path, out: Path, extra: list[str]) -> float:
    start = time.perf_counter()
    subprocess.run(
        [sys.executable, "-m", "knowledge_portal.cli", "scan", str(project), "--output", str(out), *extra],
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return time.perf_counter() - start


def measure_scans(work: Path) -> tuple[dict[str, float], Path]:
    """Return cold/warm medians and the data dir produced by the last cold scan."""
    project = work / "sample_project"
    shutil.copytree(ROOT / "sample_project", project)
    cold_out, warm_out = work / "cold", work / "warm"
    cold = [_scan(project, cold_out, ["--no-cache"]) for _ in range(SCAN_RUNS)]
    _scan(project, warm_out, [])  # populate the cache
    warm = [_scan(project, warm_out, []) for _ in range(SCAN_RUNS)]
    return {
        "scan_cold_s": statistics.median(cold),
        "scan_warm_s": statistics.median(warm),
    }, cold_out


def _free_port(base: int) -> int:
    for port in range(base, base + 20) if base else [0]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise RuntimeError("no free port")


def measure_api(project: Path, data: Path, port_base: int) -> dict[str, float]:
    os.environ["PORTAL_RATE_LIMIT"] = "0"
    os.environ["PORTAL_ACCESS_LOG"] = "0"
    from knowledge_portal.server import run_server

    port = _free_port(port_base)
    thread = threading.Thread(
        target=run_server,
        kwargs={"host": "127.0.0.1", "port": port, "project_dir": project, "data_dir": data},
        daemon=True,
    )
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):  # wait for the listener
        try:
            urllib.request.urlopen(base + "/healthz", timeout=1).read()
            break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError("server did not start")
    out = {}
    for key, path in API_PATHS.items():
        samples = []
        for i in range(API_WARMUP + API_RUNS):
            start = time.perf_counter()
            with urllib.request.urlopen(base + path, timeout=30) as resp:
                resp.read()
            if i >= API_WARMUP:
                samples.append(time.perf_counter() - start)
        out[key] = statistics.median(samples)
    return out


def measure(port_base: int) -> dict[str, float]:
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        scans, data = measure_scans(work)
        api = measure_api(work / "sample_project", data, port_base)
    return {k: round(v, 4) for k, v in {**scans, **api}.items()}


def compare(measured: dict[str, float], baseline: dict, tolerance: float) -> list[str]:
    failures = []
    for key, budget in sorted(baseline["budgets_s"].items()):
        limit = budget * tolerance
        value = measured.get(key)
        if value is None:
            failures.append(f"{key}: not measured")
        elif value > limit:
            failures.append(f"{key}: {value:.3f}s > {limit:.3f}s (budget {budget:.3f}s x {tolerance})")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", metavar="BASELINE.json", help="fail when slower than tolerance x budget")
    ap.add_argument("--tolerance", type=float, default=1.5)
    ap.add_argument("--write-baseline", metavar="OUT.json", help="store measured x --budget-factor as budgets")
    ap.add_argument("--budget-factor", type=float, default=3.0)
    ap.add_argument("--json", help="write the measurements to this file")
    ap.add_argument("--port-base", type=int, default=0, help="first port to try (default: OS-assigned)")
    args = ap.parse_args()

    measured = measure(args.port_base)
    meta = {"python": platform.python_version(), "platform": platform.platform(), "cpus": os.cpu_count()}
    result = {"measured_s": measured, "meta": meta}
    for key, value in measured.items():
        print(f"{key:22s} {value:8.3f}s")

    if args.write_baseline:
        baseline = {
            "comment": "Generous budgets in seconds (local measurement x budget_factor, floored at 1.0s for scans and 0.25s for API calls); see scripts/bench/bench_check.py",
            "budget_factor": args.budget_factor,
            "measured_on": meta,
            "budgets_s": {
                k: round(max(v * args.budget_factor, FLOORS_S[k.split("_")[0]]), 3) for k, v in measured.items()
            },
        }
        Path(args.write_baseline).write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.write_baseline}")
    status = 0
    if args.check:
        baseline = json.loads(Path(args.check).read_text(encoding="utf-8"))
        failures = compare(measured, baseline, args.tolerance)
        result["tolerance"] = args.tolerance
        result["failures"] = failures
        if failures:
            print("PERFORMANCE REGRESSION:\n  " + "\n  ".join(failures), file=sys.stderr)
            status = 1
        else:
            print(f"OK: all metrics within {args.tolerance}x of their budget")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return status


if __name__ == "__main__":
    sys.exit(main())
