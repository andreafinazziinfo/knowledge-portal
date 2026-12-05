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

### Fixed
- `/api/stats` and `/api/telemetry` now return real data.
- Dashboard: the Rebuild button now uses POST (it called a POST-only endpoint with GET and always failed), the API token is sent and asked for once on 401, backlinks and the Mermaid lightbox work again, and the broken in-browser editor (it saved to a non-existent endpoint) was removed.
- `safe_git_ref` rejected refs only up to a trailing newline (`'main\n'` was accepted).

### Changed
- UI: English throughout, landmarks, headings, labelled controls, keyboard-operable tabs and controls; axe-core reports 0 critical and 0 serious issues on the dashboard and every view.
- Code Mode now runs on a lazily started worker pool (`forkserver`, `spawn` on Windows) instead of forking a child from the threaded server; responses report `"isolation": "pool"`. Workers are recycled after `PORTAL_CODEMODE_RECYCLE_AFTER` executions or on any limit breach; the parent kills and replaces a worker on timeout.
- `serve --host` now defaults to `127.0.0.1` (previously all interfaces). Pass `--host 0.0.0.0` explicitly, and set `PORTAL_API_TOKEN`, to expose the portal.
- The package version is defined once in `knowledge_portal.__version__` and read by `pyproject.toml`.
- Docker image tags are produced with `docker/metadata-action` (semver tags on releases, `latest` only from `main`, plus the commit SHA). The image sets `PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1`; extend it when exposing the container.
- `docker-compose.yml` publishes the port on `127.0.0.1` only.
- `knowledge-portal audit` works from an installed package.
- The CI coverage gate was raised from 65% to 75% and now runs the whole `tests/` tree except `tests/e2e`.
- Generated data moved to `<project>/.portal/`: data in `.portal/data/`, `llms.txt`, `llms-full.txt` and the incremental cache in `.portal/`. `scan`, `serve`, `export`, `mcp` and the other data commands accept `--data-dir`; the `PORTAL_DATA_DIR` environment variable sets it globally (flag > env > default). `scan --output` still works as an alias. Previously `scan` wrote into `template/data` and `template/llms*.txt`, i.e. into the source tree or into `site-packages`. Add `.portal/` to your `.gitignore`; re-run `knowledge-portal scan` once after upgrading (old `template/data` content is no longer read) and update MCP client configs that pass `--data-dir .../template/data`.
- The web UI is now package data (`knowledge_portal._ui`, built from `template/` via `package-dir`), so `pip install` wheels and editable installs include it; previously a wheel shipped no UI. The server serves the UI from the package and `/data/*`, `/views/data/*`, `/llms.txt` from the data directory; without data it shows a "run `knowledge-portal scan`" banner and answers 404 JSON.
- `knowledge-portal floorplan` writes `.portal/views/floorplan.html` by default (served as `/views/floorplan.html`) instead of overwriting the packaged view.
- The committed demo data under `template/data`, `template/views/data` and `template/llms*.txt` was removed; tests and CI assert that the working tree stays clean.
- Docker: the image installs the wheel, uses `/project` (project) and `/portal-data` (generated data, `PORTAL_DATA_DIR=/portal-data/data`); `docker-compose.yml` mounts the project read-only and a writable `portal-data` volume next to `read_only: true`.
- Packaging: SPDX `license = "Apache-2.0"` with `license-files`; build requires `setuptools>=77`.
- CI: new `wheel-install-smoke` job (build wheel, install in a clean venv outside the repo, scan, serve, fetch UI and data) and a clean-working-tree check.

## [1.0.0]

- Initial public release.
