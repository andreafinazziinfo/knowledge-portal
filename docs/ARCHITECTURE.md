# Architecture

Knowledge Portal turns a source tree into a queryable model of the project (symbols, imports, API
routes, database schema, ADRs, health findings) and serves it three ways: a static web UI, a JSON
HTTP API and an MCP server for AI agents. The runtime is Python standard library only; the UI is
plain JavaScript with vendored libraries.

Related documents: [docs/README.md](README.md) (index), [API_HTTP.md](API_HTTP.md) and
[MCP_TOOLS.md](MCP_TOOLS.md) (generated references), [BENCHMARKS.md](BENCHMARKS.md),
[../SECURITY.md](../SECURITY.md), [../CONTRIBUTING.md](../CONTRIBUTING.md).

## 1. Main flows

1. **Scan.** `knowledge-portal scan <project>` ([`knowledge_portal/cli.py`](../knowledge_portal/cli.py))
   calls the orchestrator ([`knowledge_portal/orchestrator.py`](../knowledge_portal/orchestrator.py)),
   which runs three waves: (A) the polyglot AST scanner builds `graph.json`, the omni-search index and
   the SQLite FTS5 index; (B) independent generators run in a thread pool (database schema, API
   catalog, config matrix, IaC topology, ownership, ...); (C) aggregators that need earlier output
   (vertical slices, architecture health, compliance, mission control, `llms.txt`). A file-hash cache
   makes warm scans incremental.
2. **Data directory.** Everything generated is written to `<project>/.portal/data` (plus caches and
   `llms.txt` in `<project>/.portal`). The location is resolved in one place,
   [`knowledge_portal/core/paths.py`](../knowledge_portal/core/paths.py): `--data-dir` /
   `scan --output`, then `PORTAL_DATA_DIR`, then the default. The UI directory is read-only package data.
3. **Serve.** `knowledge-portal serve` ([`knowledge_portal/server.py`](../knowledge_portal/server.py))
   serves the static UI and the JSON API from the data directory. `knowledge-portal mcp`
   ([`knowledge_portal/mcp_server.py`](../knowledge_portal/mcp_server.py)) exposes the same engine over
   stdio JSON-RPC. Both build on the same query engine in
   [`knowledge_portal/mcp/`](../knowledge_portal/mcp).
4. **Static export.** `knowledge-portal export` ([`knowledge_portal/exporter/static_export.py`](../knowledge_portal/exporter/static_export.py))
   copies the UI plus the data directory into a self-contained site that works from `file://` or any
   static host, with no server.

```mermaid
flowchart LR
    SRC[Scanned repository<br/>untrusted input] --> SCAN[scanner<br/>polyglot AST]
    SCAN --> ORCH[orchestrator<br/>waves A/B/C]
    ORCH --> GEN[generators]
    GEN --> DATA[(.portal/data<br/>graph.json, FTS5, reports)]
    SCAN --> DATA
    DATA --> ENG[mcp engine<br/>queries and budgets]
    ENG --> HTTP[server<br/>HTTP API + static UI]
    ENG --> MCP[mcp_server<br/>stdio JSON-RPC]
    ENG --> CM[codemode sandbox<br/>worker pool]
    DATA --> EXP[exporter<br/>static site]
    UI[template/<br/>dashboard, views] --> HTTP
    UI --> EXP
    BROWSER[Browser] --> HTTP
    AGENT[AI agent] --> MCP
```

```mermaid
sequenceDiagram
    actor Dev
    participant CLI as cli scan
    participant Orch as orchestrator
    participant Scan as scanner
    participant Gen as generators
    participant Data as .portal/data
    participant Srv as server
    participant UI as Browser UI
    Dev->>CLI: knowledge-portal scan project
    CLI->>Orch: run waves
    Orch->>Scan: wave A, parse files (hash cache)
    Scan->>Data: graph.json, search index, FTS5
    Orch->>Gen: wave B in parallel, then wave C
    Gen->>Data: reports, llms.txt
    Dev->>Srv: knowledge-portal serve
    UI->>Srv: GET dashboard.html and data files
    UI->>Srv: GET /api/... (Host, auth, rate limit checks)
    Srv->>Data: read JSON, query FTS5
    Srv-->>UI: JSON
```

## 2. Package map

| Path | Role |
| --- | --- |
| [`knowledge_portal/core/`](../knowledge_portal/core) | Shared primitives: `paths.py` (data/UI directory resolution), `gitsafe.py` (git ref and pathspec validation), `ratelimit.py` (token bucket), `freshness.py` (hash cache, atomic writes), `log.py`. |
| [`knowledge_portal/scanner/`](../knowledge_portal/scanner) | `polyglot.py` drives per-file parsing; `python_ast.py` uses the stdlib `ast`; `treesitter.py` is an optional backend; [`scanner/lang/`](../knowledge_portal/scanner/lang) holds one adapter per language (Python, JS/TS, Go, Rust, Java/Kotlin, C/C++, C#, SQL) behind `registry.py`. |
| [`knowledge_portal/generators/`](../knowledge_portal/generators) | One module per derived artifact (api_catalog, call_graph, arch_health, compliance_evidence, git_dag, llms_txt, ...). [`generators/audit/`](../knowledge_portal/generators/audit) contains the health audit pillars (security, reliability, clones, coverage, git risk, ...). |
| [`knowledge_portal/orchestrator.py`](../knowledge_portal/orchestrator.py) | Wave scheduling and the incremental cache. |
| [`knowledge_portal/indexer/`](../knowledge_portal/indexer) | `search_index.py` builds the omni-search index; `fts_engine.py` is the SQLite FTS5 (BM25, prefix) engine with mtime invalidation. |
| [`knowledge_portal/mcp/`](../knowledge_portal/mcp) | MCP protocol, transport, tool specs (`tools_spec.py`), dispatch, resources, prompts and the query engine (`engine*.py`). |
| [`knowledge_portal/mcp_tools/`](../knowledge_portal/mcp_tools) | Token-budgeted summary views and task helpers (slicing, diff guard, handoff). [`mcp_budget.py`](../knowledge_portal/mcp_budget.py) estimates tokens. |
| [`knowledge_portal/mcp_server.py`](../knowledge_portal/mcp_server.py) | Stable facade re-exporting the engine and JSON-RPC handler. |
| [`knowledge_portal/server.py`](../knowledge_portal/server.py) | Facade over the HTTP layer (keeps the historical import surface; `iter_routes()` lists every route). |
| [`knowledge_portal/http/`](../knowledge_portal/http/) | HTTP layer: `security` (Host allowlist, CORS, CSP, auth modes, path safety), `handler` (request guards and dispatch), `routes_api` / `routes_engine` / `routes_post` / `routes_probe` (route tables), `static` (UI and `/data/*` serving), `engine_cache`, `ratelimit`, `sse`, `rebuild`, `telemetry`, `logs`, `lifecycle` (`run_server`, graceful shutdown). |
| [`knowledge_portal/codemode/`](../knowledge_portal/codemode/) | Code Mode sandbox: AST `evaluator` with node-type dispatch tables, `limits`, `safe_builtins`, `operators`, `sdk`, isolation (`inline`, `pool` of forkserver/spawn workers); `codemode_sandbox.py` is its facade. |
| [`knowledge_portal/codemode_sandbox.py`](../knowledge_portal/codemode_sandbox.py) | Facade over `knowledge_portal/codemode/` (historical import surface). |
| [`knowledge_portal/exporter/`](../knowledge_portal/exporter) | Static zero-server export. |
| [`knowledge_portal/sanitize.py`](../knowledge_portal/sanitize.py) | The sanitization audit behind `verify_sanitization.py`. |
| [`template/`](../template) | The web UI shipped as package data. [`dashboard.html`](../template/dashboard.html) plus [`template/dashboard/`](../template/dashboard) (`main.js`, `core.js`, `search.js`, `tree.js`, ...) form the shell; [`template/views/`](../template/views) holds one HTML page per visualization with its code in [`template/views/js/`](../template/views/js); [`template/views/portal-core.js`](../template/views/portal-core.js) is the shared data-loading and rendering helper; [`template/assets/`](../template/assets) and [`template/vendor/`](../template/vendor) contain vendored libraries listed in `template/vendor/MANIFEST.json`. |

## 3. Security model

Details and reporting channel: [SECURITY.md](../SECURITY.md). The server defaults to loopback.

- **Host allowlist.** Every request (including probes) is rejected unless its `Host` header is
  loopback, the bound address or listed in `PORTAL_ALLOWED_HOSTS` (`*` disables the check). This blocks
  DNS rebinding.
- **Auth modes.** `PORTAL_REQUIRE_AUTH=mutations` (default) protects POST routes with
  `PORTAL_API_TOKEN` (`X-Portal-Token` or `Authorization: Bearer`); `PORTAL_REQUIRE_AUTH=all` also
  protects every read except `/healthz`, `/readyz` and static UI files; unknown values fail closed to
  `all`. `PORTAL_READ_ONLY=1` disables mutations. Binding a non-loopback address without a token
  generates one at startup. Generated data under `data/` is never public.
- **CSP.** Every response carries a Content-Security-Policy with `script-src 'self' blob:
  'wasm-unsafe-eval'` (no `unsafe-inline`, no `unsafe-eval` for scripts), `object-src 'none'`,
  `base-uri 'self'`, `frame-ancestors 'self'`. Only `style-src` allows inline styles. UI code renders
  scanned data with escaping or DOMPurify; the Playwright XSS suites guard this.
- **CORS.** No CORS headers unless the Origin is listed in `PORTAL_CORS_ORIGINS`.
- **Path safety.** File reads go through `safe_resolve_under` / `safe_resolve_text_file` in
  `server.py`: URL-decoding happens exactly once; traversal, symlink escape, sensitive names and suffixes are
  refused, and file-reading APIs additionally enforce a text-file extension allowlist.
- **Git ref validation.** Refs and pathspecs from HTTP, MCP or CLI callers pass
  [`core/gitsafe.py`](../knowledge_portal/core/gitsafe.py) so git never sees them as options.
- **Code Mode isolation.** Code is validated against an AST allowlist (no imports, I/O, dunder access,
  `eval`/`exec`) and runs in pooled worker processes with address-space and CPU limits and a
  parent-enforced wall-clock timeout; workers are recycled after limit breaches. Over HTTP it is off
  unless `PORTAL_ENABLE_CODEMODE=1`.
- **Rate limiting.** Expensive and mutating routes share a per-client token bucket
  (`PORTAL_RATE_LIMIT`, default `30/min`, `0` disables) and answer 429 with `Retry-After`.
  [API_HTTP.md](API_HTTP.md) marks which routes are limited.
- **Supply chain.** Zero runtime dependencies, vendored UI assets hashed in a manifest, workflows pin
  actions by SHA, CodeQL, Scorecard, pip-audit and Bandit run in CI.

## 4. Data and trust boundaries

```mermaid
flowchart TB
    subgraph Untrusted
        REPO[Scanned repository files]
        REQ[HTTP and MCP request arguments]
    end
    subgraph Trusted
        CODE[knowledge_portal code]
        UIPKG[Packaged UI]
    end
    subgraph Derived
        DATA[(.portal/data)]
    end
    REPO -->|parsed, never executed| CODE
    CODE -->|writes only here| DATA
    REQ -->|validated, clamped, rate limited| CODE
    DATA -->|escaped on render| UIPKG
```

- **Scanned repository content is untrusted.** It is parsed with `ast`/regex/tree-sitter and never
  imported or executed. Anything derived from it (symbol names, comments, docs, commit messages) may
  contain markup or prompt-injection text: the UI escapes or sanitizes it, and MCP consumers should treat
  tool output as data.
- **Request input is untrusted.** Numeric parameters are clamped, strings are length- and
  charset-checked where they reach git or the filesystem.
- **Output location.** Scans write only to the resolved data/portal directory, never into the package
  or UI directory.

## 5. Testing strategy

All Python suites run with `pytest tests --ignore=tests/e2e` (coverage gate in CI).

| Layer | Location | Purpose |
| --- | --- | --- |
| Unit | [`tests/unit/`](../tests/unit) (per package: scanner, generators, mcp, server, codemode, exporter, ...) | Behavior of each module, including exact limit boundaries. |
| Security | [`tests/security/`](../tests/security) | Regression tests for auth, limits and known vulnerabilities. |
| Property | [`tests/unit/property/`](../tests/unit/property) | Hypothesis tests for path safety, git ref validation and Code Mode. |
| Golden | [`tests/unit/golden/`](../tests/unit/golden) | Scan output of `sample_project` compared with a normalized snapshot. |
| MCP conformance | [`tests/unit/mcp/test_mcp_stdio_conformance.py`](../tests/unit/mcp/test_mcp_stdio_conformance.py) | The stdio server speaks JSON-RPC/MCP correctly. |
| E2E | [`tests/e2e/`](../tests/e2e) | Playwright smoke, functional, accessibility and XSS suites against a served portal. |
| Mutation | [`.github/workflows/mutation.yml`](../.github/workflows/mutation.yml) | mutmut on `gitsafe`, path safety and Code Mode limits. |
| Generated docs | [`tests/unit/scripts/test_gen_docs.py`](../tests/unit/scripts/test_gen_docs.py) | API and MCP references match the code. |
| Performance | [`scripts/bench/bench_check.py`](../scripts/bench/bench_check.py) | Scan and API latency budgets, see [BENCHMARKS.md](BENCHMARKS.md). |

## 6. CI and release

- [`ci.yml`](../.github/workflows/ci.yml): lint (ruff), strict mypy, docstring coverage, Bandit, the
  sanitization audit, vendor manifest check, the test matrix (Python 3.10 to 3.13) with coverage gate,
  pip-audit, sample scan/export smoke tests, Playwright E2E, wheel install smoke test, Docker build.
- [`bench.yml`](../.github/workflows/bench.yml): performance budgets on pull requests that touch
  `knowledge_portal/` or `scripts/bench/`.
- [`mutation.yml`](../.github/workflows/mutation.yml), [`codeql.yml`](../.github/workflows/codeql.yml),
  [`scorecard.yml`](../.github/workflows/scorecard.yml), [`docker.yml`](../.github/workflows/docker.yml).
- [`release.yml`](../.github/workflows/release.yml): on a `v*.*.*` tag it builds the sdist and wheel,
  tests the built wheel, produces SBOMs and provenance, publishes to PyPI and creates the GitHub
  Release. Steps for maintainers are in [CONTRIBUTING.md](../CONTRIBUTING.md).

## 7. Ownership of this document

`ARCHITECTURE.md` is hand-written: update it in the same pull request as any change to the package map,
data flow or security controls. [API_HTTP.md](API_HTTP.md), [openapi.json](openapi.json) and
[MCP_TOOLS.md](MCP_TOOLS.md) are generated by `python scripts/gen_docs.py` and verified in the test suite.
