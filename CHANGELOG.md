# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - Unreleased

### Security
- Fixed git argument injection (arbitrary file write via `base=--output=...` on `/api/pr-context`, `/api/check-diff` and the matching MCP tools): refs and paths are validated and passed after `--end-of-options`.
- HTTP server hardening: removed the permissive CORS headers (opt in with `PORTAL_CORS_ORIGINS`), added a Host-header allowlist (`PORTAL_ALLOWED_HOSTS`), POST endpoints accept JSON only, and an API token is generated automatically for non-loopback binds.
- File API: dotfiles are blocked, only an allowlist of text file types is served, and responses are size-capped.
- Code Mode: sandbox resource limits, process isolation, and the HTTP endpoint is now opt-in (`PORTAL_ENABLE_CODEMODE`).
- Frontend: Markdown from the scanned repository is sanitised with DOMPurify (vendored 3.5.1), Mermaid runs with `securityLevel: 'strict'`, a Content-Security-Policy is sent (`PORTAL_CSP` to override), output in the views is escaped and inline `onclick` handlers built from data were replaced with a delegated `data-pcall` dispatcher.
- `GET /llms.txt` no longer writes files on GET; unexpected errors return a generic JSON 500 instead of exception text; integer parameters are validated and capped; SSE connections are limited.
- Supply chain: GitHub Actions pinned to commit SHAs, least-privilege workflow permissions, blocking `pip-audit`, a vendored-asset manifest with hash verification (`scripts/vendor_manifest.py --check`), and Dependabot coverage for Docker.
- The sanitization gate's keyword list was removed from the repository; it is now supplied through `SANITIZE_KEYWORDS` / `SANITIZE_KEYWORDS_FILE` and a committed file of SHA-256 hashes.
- Added `SECURITY.md` with private vulnerability reporting and hardening notes.
- Frontend 2.0: the dashboard and all 40 views have no inline scripts and no `on*=` handlers (code moved to `template/dashboard/*.js` and `template/views/js/*.js`, shared `portal-core.js`), so the default CSP no longer allows `'unsafe-inline'` scripts. Fixed XSS sinks in force-graph tooltips, CI trigger lists, community colours in style attributes, `jumpToView`, and the floorplan generator (YAML values are now escaped and colours validated).

### Deprecated
- The facade modules `knowledge_portal.server` (except `run_server` and `iter_routes`), `knowledge_portal.mcp_server` (except `PortalMcpEngine` and `run_mcp_stdio`), `knowledge_portal.mcp_budget`, `knowledge_portal.codemode_sandbox`, `knowledge_portal.generators.audit_analyzers` and the parser re-exports of `knowledge_portal.scanner.polyglot` now emit a `DeprecationWarning` naming the replacement module when a name is imported from them; removal in 2.0. See "Public API" in `docs/ARCHITECTURE.md`. The CLI, `python -m` entry points and the public names above are unaffected.

### Added
- `GET /healthz` (liveness) and `GET /readyz` (readiness, `503` with reasons); both are exempt from auth and rate limiting.
- `PORTAL_REQUIRE_AUTH=all` requires the API token for every request except probes and static UI files; a startup warning recommends it for non-loopback binds.
- `PORTAL_RATE_LIMIT` (default `30/min`, `0` disables): per-IP token-bucket limiter for expensive endpoints, answering `429` with `Retry-After`.
- Graceful shutdown on SIGTERM/SIGINT (drains in-flight requests, ends SSE streams, stops Code Mode workers, exits 0; `PORTAL_SHUTDOWN_TIMEOUT_S`).
- Release workflow (PyPI Trusted Publishing, build provenance attestations, CycloneDX SBOMs, GitHub Release), OpenSSF Scorecard workflow, `CONTRIBUTING.md`.
- Frontend lint gate: ESLint 9 with `eslint-plugin-no-unsanitized` and a local rule that forbids untagged markup templates, plus Prettier, both at 0 findings and enforced by the new `frontend-lint` CI job (`npm ci`; Node is only needed for development, the runtime stays dependency-free). `Portal.html` returns nestable `SafeHtml` (with `Portal.html.join`) and every HTML sink in the dashboard and views goes through it.
- Performance regression budget: `scripts/bench/bench_check.py` and the `bench` workflow (fails above 1.5x the budgets in `scripts/bench/baseline.json`); `scripts/bench/bench_scan.py --big` adds a synthetic large corpus.
- Documentation: generated HTTP and MCP references (`docs/API_HTTP.md`, `docs/openapi.json`, `docs/MCP_TOOLS.md`, checked with `python scripts/gen_docs.py --check`), `docs/ARCHITECTURE.md` with the public API and deprecation table, `docs/BENCHMARKS.md`, a documentation index in `docs/README.md`.
- Test suite: property tests (Hypothesis), MCP stdio conformance (standard and `--code-mode`), golden snapshots, mutation testing (weekly, non-blocking) and E2E checks (XSS, taint fuzzer, axe on every view); `.gitattributes` forces LF checkouts.
- `KP_NO_PREFETCH=1` disables the background precomputation of the heavy audit analyzers during `scan`.

### Fixed
- `/api/stats` and `/api/telemetry` now return real data.
- Dashboard: the Rebuild button now uses POST (it called a POST-only endpoint with GET and always failed), the API token is sent and asked for once on 401, backlinks and the Mermaid lightbox work again, and the broken in-browser editor (it saved to a non-existent endpoint) was removed.
- `safe_git_ref` rejected refs only up to a trailing newline (`'main\n'` was accepted).
- Search: `FtsSearchEngine` is created per request, so its per-instance lock and "index is current" state did nothing; every search rebuilt the SQLite FTS index and concurrent requests raced on `DROP`/`CREATE` (`table fts_entities already exists`, `no such table`, HTTP 500 on `/api/search` and `/api/mission-pack`). The lock and the state are now shared per index file, the rebuild runs in one `BEGIN IMMEDIATE` transaction and connections wait up to 30 s for another process.
- HTTP: a client that disconnects while a file is being sent no longer causes an attempt to answer 500 on the closed socket (noisy tracebacks).
- MCP robustness: malformed requests no longer crash the server (`-32600`/`-32602`/`-32603`, `tools/call` arguments are validated against the tool schema), the stdio loop survives recursion errors, lone surrogates, broken pipes and undecodable input, `--code-mode` rejects every tool except `portal_discover` and `portal_codemode` with `-32601`, `portal_codemode` rejects non-string code in every isolation mode, `portal_read_doc` accepts `max_chars` (this fixes `portal.read_doc` in Code Mode) and search caps the query length and survives pattern errors.
- Portability (Windows and macOS): subprocess `git` output is decoded as UTF-8, MCP stdio is forced to UTF-8 with LF, Code Mode no longer fails on Windows (`SIGXCPU`) or on macOS (no absolute `RLIMIT_AS` without `/proc`), the path checks also reject names with a trailing dot or space or a `:` and deny lists are case-insensitive, SQLite handles are always closed and atomic writes retry `os.replace` on Windows.
- Generators: the last Compose service is no longer dropped and flat `deptry` items keep their code.

### Changed
- UI: English (a few Italian labels remain, such as `Cicli`/`Orfani` in the graph views), landmarks, headings, labelled controls, keyboard-operable tabs and controls; axe-core reports 0 violations of any impact (critical, serious and moderate) on the dashboard and every view, and the E2E check fails on moderate ones too.
- `scan` is about 2x faster on a cold cache (this repository: about 7 s to about 3.8 s on 2 CPUs, see `docs/BENCHMARKS.md` section 3.1): the parsed AST and `ast.walk` list of each file are shared by all generators (`core/astcache.py`) and the heavy audit analyzers are computed in a forked child while waves A and B run (`core/prefetch.py`).
- Architecture: `call_graph`, `vertical_slices`, `iac_topology`, `arch_health` and the static-export helpers were split into cohesive modules, `knowledge_portal.mcp` (from `mcp_server`), `mcp_tools` (from `mcp_budget`), `http` (from `server`) and `codemode` (from `codemode_sandbox`) are packages, and the cyclomatic complexity of every function is at most 20 (enforced by ruff `C90`). Public entry points are unchanged; see "Deprecated".
- Quality gates: ruff with an extended rule set, strict mypy, docstring coverage of at least 80% (`interrogate`), Bandit, and a test suite on Python 3.10 to 3.13 plus Windows and macOS (3.12).
- Code Mode now runs on a lazily started worker pool (`forkserver`, `spawn` on Windows) instead of forking a child from the threaded server; responses report `"isolation": "pool"`. Workers are recycled after `PORTAL_CODEMODE_RECYCLE_AFTER` executions or on any limit breach; the parent kills and replaces a worker on timeout.
- `serve --host` now defaults to `127.0.0.1` (previously all interfaces). Pass `--host 0.0.0.0` explicitly, and set `PORTAL_API_TOKEN`, to expose the portal.
- The package version is defined once in `knowledge_portal.__version__` and read by `pyproject.toml`.
- Docker image tags are produced with `docker/metadata-action` (semver tags on releases, `latest` only from `main`, plus the commit SHA). The image sets `PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1`; extend it when exposing the container.
- `docker-compose.yml` publishes the port on `127.0.0.1` only.
- `knowledge-portal audit` works from an installed package.
- The CI coverage gate was raised from 65% to 86% (line and branch) and now runs the whole `tests/` tree except `tests/e2e`.
- Generated data moved to `<project>/.portal/`: data in `.portal/data/`, `llms.txt`, `llms-full.txt` and the incremental cache in `.portal/`. `scan`, `serve`, `export`, `mcp` and the other data commands accept `--data-dir`; the `PORTAL_DATA_DIR` environment variable sets it globally (flag > env > default). `scan --output` still works as an alias. Previously `scan` wrote into `template/data` and `template/llms*.txt`, i.e. into the source tree or into `site-packages`. Add `.portal/` to your `.gitignore`; re-run `knowledge-portal scan` once after upgrading (old `template/data` content is no longer read) and update MCP client configs that pass `--data-dir .../template/data`.
- The web UI is now package data (`knowledge_portal._ui`, built from `template/` via `package-dir`), so `pip install` wheels and editable installs include it; previously a wheel shipped no UI. The server serves the UI from the package and `/data/*`, `/views/data/*`, `/llms.txt` from the data directory; without data it shows a "run `knowledge-portal scan`" banner and answers 404 JSON.
- `knowledge-portal floorplan` writes `.portal/views/floorplan.html` by default (served as `/views/floorplan.html`) instead of overwriting the packaged view.
- The committed demo data under `template/data`, `template/views/data` and `template/llms*.txt` was removed; tests and CI assert that the working tree stays clean.
- Docker: the image installs the wheel, uses `/project` (project) and `/portal-data` (generated data, `PORTAL_DATA_DIR=/portal-data/data`); `docker-compose.yml` mounts the project read-only and a writable `portal-data` volume next to `read_only: true`.
- Packaging: SPDX `license = "Apache-2.0"` with `license-files`; build requires `setuptools>=77`.
- CI: new `wheel-install-smoke` job (build wheel, install in a clean venv outside the repo, scan, serve, fetch UI and data) and a clean-working-tree check.

### Removed
- The Diff, IDE and Console buttons and panels of the dashboard (dead UI), together with the in-browser editor (see Fixed). The portal UI is read-only apart from the Rebuild button.

## [1.0.0]

- Initial public release.
