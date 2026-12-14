# Benchmarks

Sections 1 and 2 were measured on 2026-12-03, section 3 on 2026-12-14 (3.1 on 2026-12-05); all on Python 3.13.18, Linux x86_64, 2 vCPUs (Intel Xeon @ 2.30GHz). Numbers are single-machine
measurements, not guarantees; re-run the commands below to reproduce them. Scripts are stdlib only.

## Reproduce

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e .
python scripts/bench/bench_mcp_budget.py --json mcp.json --md mcp.md   # sections 1 and 2
python scripts/bench/bench_scan.py --json scan.json                    # section 3
```

## 1. MCP token budget: `detail="summary"` vs `detail="full"`

Each MCP tool whose schema exposes `detail` (25 of 37 tools) was called through
`handle_jsonrpc_request` (`tools/call`) with both settings. Size is the length of the returned text
payload; tokens use the project's own estimator (`knowledge_portal.mcp_tools.budget_core.estimate_tokens`,
`ceil(len/3.8)`), not a real model tokenizer. Tools that require arguments were called with
`portal_search query=service` and `portal_impact target=app`; all other tools use defaults.
Projects: `sample_project/` and this repository, each scanned first with
`knowledge-portal scan <path> --output <tmp>`.

Headline: summing all measured tools, summary responses are **70.2% smaller** on
`sample_project` (5366 vs 17983 tokens) and
**91.4% smaller** on this repository (6271 vs
73342 tokens). Large payloads shrink the most (for example `portal_call_chain`
and `portal_health_audit` on the repo: ~98-99%). The earlier "-98.7%" figure is only reached for a
few of the largest payloads. For tools whose full output is already tiny (`portal_db_schema`,
`portal_stack`, `portal_api_catalog`, `portal_cve_report`, `portal_sarif_findings`, `portal_contract`,
`portal_arch_diff` on these inputs), summary is slightly larger than full because it adds metadata;
the negative percentages below are real.

#### sample_project

| Tool | summary bytes | full bytes | summary tok | full tok | reduction |
|---|---:|---:|---:|---:|---:|
| `portal_search` | 1013 | 2275 | 267 | 594 | 55.1% |
| `portal_process_flow` | 1469 | 3431 | 387 | 903 | 57.1% |
| `portal_db_schema` | 183 | 69 | 49 | 19 | -157.9% |
| `portal_stack` | 432 | 331 | 114 | 88 | -29.5% |
| `portal_impact` | 277 | 4123 | 73 | 1085 | 93.3% |
| `portal_health_audit` | 1630 | 17918 | 429 | 4716 | 90.9% |
| `portal_api_catalog` | 310 | 200 | 82 | 53 | -54.7% |
| `portal_arch_diff` | 1022 | 803 | 269 | 212 | -26.9% |
| `portal_call_chain` | 499 | 1211 | 132 | 319 | 58.6% |
| `portal_pr_context` | 302 | 513 | 80 | 132 | 39.4% |
| `portal_config_matrix` | 341 | 508 | 90 | 134 | 32.8% |
| `portal_iac_topology` | 595 | 1086 | 157 | 286 | 45.1% |
| `portal_ai_registry` | 365 | 557 | 97 | 147 | 34.0% |
| `portal_compliance` | 2222 | 3044 | 585 | 802 | 27.1% |
| `portal_cve_report` | 388 | 251 | 103 | 67 | -53.7% |
| `portal_dead_code` | 561 | 2043 | 148 | 538 | 72.5% |
| `portal_deep_audit` | 1112 | 8222 | 293 | 2164 | 86.5% |
| `portal_git_dag` | 2842 | 13825 | 748 | 3639 | 79.4% |
| `portal_adr_graph` | 269 | 682 | 71 | 180 | 60.6% |
| `portal_mission_control` | 1592 | 4090 | 419 | 1065 | 60.7% |
| `portal_agent_instructions_audit` | 438 | 604 | 116 | 159 | 27.0% |
| `portal_sarif_findings` | 404 | 341 | 107 | 90 | -18.9% |
| `portal_vertical_slice` | 583 | 760 | 154 | 200 | 23.0% |
| `portal_async_topology` | 719 | 771 | 190 | 203 | 6.4% |
| `portal_contract` | 780 | 713 | 206 | 188 | -9.6% |

Total over 25 tools: 5366 vs 17983 tokens, **70.2% reduction**.

#### repository source (self-scan)

| Tool | summary bytes | full bytes | summary tok | full tok | reduction |
|---|---:|---:|---:|---:|---:|
| `portal_search` | 1246 | 2884 | 328 | 752 | 56.4% |
| `portal_process_flow` | 1329 | 5920 | 350 | 1558 | 77.5% |
| `portal_db_schema` | 183 | 69 | 49 | 19 | -157.9% |
| `portal_stack` | 432 | 331 | 114 | 88 | -29.5% |
| `portal_impact` | 277 | 2749 | 73 | 724 | 89.9% |
| `portal_health_audit` | 2152 | 96642 | 567 | 25432 | 97.8% |
| `portal_api_catalog` | 310 | 200 | 82 | 53 | -54.7% |
| `portal_arch_diff` | 1028 | 809 | 271 | 213 | -27.2% |
| `portal_call_chain` | 1022 | 100750 | 269 | 26514 | 99.0% |
| `portal_pr_context` | 1398 | 3869 | 368 | 1015 | 63.7% |
| `portal_config_matrix` | 1368 | 4554 | 360 | 1199 | 70.0% |
| `portal_iac_topology` | 595 | 2905 | 157 | 765 | 79.5% |
| `portal_ai_registry` | 386 | 892 | 102 | 235 | 56.6% |
| `portal_compliance` | 2213 | 3033 | 583 | 799 | 27.0% |
| `portal_cve_report` | 388 | 251 | 103 | 67 | -53.7% |
| `portal_dead_code` | 710 | 11229 | 187 | 2955 | 93.7% |
| `portal_deep_audit` | 1116 | 17148 | 294 | 4513 | 93.5% |
| `portal_git_dag` | 2842 | 14301 | 748 | 3764 | 80.1% |
| `portal_adr_graph` | 269 | 682 | 71 | 180 | 60.6% |
| `portal_mission_control` | 1605 | 5248 | 422 | 1370 | 69.2% |
| `portal_agent_instructions_audit` | 438 | 604 | 116 | 159 | 27.0% |
| `portal_sarif_findings` | 404 | 341 | 107 | 90 | -18.9% |
| `portal_vertical_slice` | 583 | 1722 | 154 | 454 | 66.1% |
| `portal_async_topology` | 719 | 895 | 190 | 236 | 19.5% |
| `portal_contract` | 780 | 713 | 206 | 188 | -9.6% |

Total over 25 tools: 6271 vs 73342 tokens, **91.4% reduction**.


## 2. Counts

| Item | Value | Source |
|---|---:|---|
| MCP tools (normal mode) | 37 | `tools/list` |
| MCP tools (`--code-mode`) | 2 (`portal_discover`, `portal_codemode`) | `tools/list` with `code_mode=True` |
| MCP resources | 22 (same in `--code-mode`) | `resources/list` |
| Tool schema size, normal / code mode | ~4769 / ~172 tokens | estimator on `tools/list` JSON |
| HTML views in `template/views/` | 40 | `*.html` files |
| Graph Studio modes | 18 | `MODES` map in `graph-studio.html` |
| Runtime dependencies | 0 | `dependencies` in `pyproject.toml` (optional extra: `treesitter`) |

Note: the 37 normal-mode tools include the 2 code-mode tools (35 + 2), they are not additional.
The `--code-mode` schema is about 170 tokens by this estimator, well under the "~1k" previously claimed.

## 3. Scan wall time

Measured on 2026-12-14 at commit `7049016` (branch `final/wave-c`), Python 3.13.18, Linux x86_64,
2 CPUs (idle machine, load average below 1), with `python scripts/bench/bench_scan.py --json scan.json`:
`knowledge-portal scan <path> --output <tmp>`, 3 runs each, median reported. "Cache" runs reuse the
`.portal-cache.json` file-hash cache after one priming run; "no cache" (cold) uses `--no-cache`.

| Target | Cold, no cache (median) | Cache (median) | Speedup |
|---|---:|---:|---:|
| `sample_project/` (6 files) | 0.96 s | 0.12 s | 8.0x |
| this repository (self-scan, includes docs and assets) | 4.71 s | 0.14 s | 33.6x |

Raw runs (s): sample cold [0.91, 0.96, 0.96], cache [0.13, 0.12, 0.12];
repository cold [4.71, 4.61, 4.74], cache [0.14, 0.14, 0.15].
The 2026-12-03 table that used to stand here (repository cold 10.04 s, cache 2.77 s) predates the
cold-scan optimisation below and the shared scan cache, and is superseded by this table.
The older "72x-118x, under 1 s" warm-rebuild claim is not reproduced: the repository warm scan is
about 0.14 s, a 34x speedup over cold, and a cold scan is about 4.7 s.

### 3.1 Cold-scan optimisation (2026-12-05)

Measured on 2026-12-05, Python 3.13.18, Linux x86_64, 2 CPUs, on a shared machine (load average 2 to 3,
so absolute numbers are noisy; base and new runs were measured back to back). Median of 3 runs of
`python -m knowledge_portal.cli scan <path> --data-dir <tmp> [--no-cache]`.
Base is commit `a75a990`; new adds `core/astcache.py` (one `ast.parse` and one `ast.walk` list per file,
shared by all generators) and `core/prefetch.py` (heavy audit analyzers computed by a forked child during
Waves A/B; set `KP_NO_PREFETCH=1` to disable).

| Corpus | Cold base | Cold new | Speedup | Warm base | Warm new |
|---|---:|---:|---:|---:|---:|
| `sample_project/` | 1.04 to 1.12 s | 1.04 to 1.11 s | ~1.0x (noise) | 0.14 s | 0.15 s |
| repository copy (278 py files, ~22k lines, with docs) | 6.7 to 7.4 s | 3.7 to 3.8 s | 1.8x to 2.0x | 0.16 s | 0.17 s |
| synthetic: 3 copies of the repository (~830 py files) | 23.0 s | 11.2 s | 2.1x | 0.22 s | 0.30 s (noise, <0.1 s in-process) |

Profile of the repository copy (cProfile, `--sequential`): before, `ast.walk` and its helpers took
13.5 s of 26.6 s cumulative (3.97 M `walk` calls, `ast.parse` called 2,252 times for 278 files);
after, `ast.parse` is called 260 to 660 times (clone detection keeps its own mutable trees) and
`ast.walk` calls fall from 3.97 M to ~0.38 M. The biggest remaining items are the reliability visitor
(`reliability_scan.visit`), the shared `fast_walk`, and semantic-clone fingerprinting.

Reproduce: `python scripts/bench/bench_scan.py --big --json scan.json` (adds the 3x corpus).

## 4. Performance regression budget (CI)

`scripts/bench/bench_check.py` measures, in a temporary copy of `sample_project/`, the median of 3
cold scans (`--no-cache`), the median of 3 warm scans, and the median latency of five HTTP calls
(`/healthz`, `/api/stats`, `/api/search`, `/api/health-audit`, `/api/context-pack`) against an
in-process server with rate limiting disabled. `scripts/bench/baseline.json` stores **budgets**, not
measurements: each is a local measurement times 3, floored at 1.0 s for scans and 0.25 s for API calls
because CI runners are slower and noisier than a developer machine. The `bench` workflow
(`.github/workflows/bench.yml`, pull requests touching `knowledge_portal/` or `scripts/bench/`) fails
when a metric exceeds `1.5 x` its budget, so only large regressions (a lost cache, quadratic
behavior) trip it.

```bash
python scripts/bench/bench_check.py --check scripts/bench/baseline.json --tolerance 1.5
python scripts/bench/bench_check.py --write-baseline scripts/bench/baseline.json --budget-factor 3   # refresh
```

Local measurement used for the committed baseline (2 CPUs, Python 3.13): cold scan 0.19 to 0.23 s,
warm scan 0.11 to 0.16 s, API calls 1 to 5 ms.
