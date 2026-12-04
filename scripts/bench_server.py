"""Tiny latency benchmark: N sequential GETs against a running portal. Usage: bench_server.py PORT [N]."""

import sys
import time
import urllib.request

port = int(sys.argv[1])
n = int(sys.argv[2]) if len(sys.argv) > 2 else 200
for ep in ("/api/health-audit", "/api/module-cards", "/api/ownership"):
    url = f"http://127.0.0.1:{port}{ep}"
    urllib.request.urlopen(url, timeout=30).read()  # warm up
    t0 = time.perf_counter()
    for _ in range(n):
        urllib.request.urlopen(url, timeout=30).read()
    dt = time.perf_counter() - t0
    print(f"{ep}: {n} GETs in {dt:.2f}s = {dt / n * 1000:.2f} ms/req")
