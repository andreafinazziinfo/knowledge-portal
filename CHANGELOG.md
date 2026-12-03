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

### Added
- `GET /healthz` (liveness) and `GET /readyz` (readiness, `503` with reasons); both are exempt from auth and rate limiting.
- `PORTAL_REQUIRE_AUTH=all` requires the API token for every request except probes and static UI files; a startup warning recommends it for non-loopback binds.
- `PORTAL_RATE_LIMIT` (default `30/min`, `0` disables): per-IP token-bucket limiter for expensive endpoints, answering `429` with `Retry-After`.
- Graceful shutdown on SIGTERM/SIGINT (drains in-flight requests, ends SSE streams, stops Code Mode workers, exits 0; `PORTAL_SHUTDOWN_TIMEOUT_S`).
- Release workflow (PyPI Trusted Publishing, build provenance attestations, CycloneDX SBOMs, GitHub Release), OpenSSF Scorecard workflow, `CONTRIBUTING.md`.

### Fixed
- `/api/stats` and `/api/telemetry` now return real data.

### Changed
- Code Mode now runs on a lazily started worker pool (`forkserver`, `spawn` on Windows) instead of forking a child from the threaded server; responses report `"isolation": "pool"`. Workers are recycled after `PORTAL_CODEMODE_RECYCLE_AFTER` executions or on any limit breach; the parent kills and replaces a worker on timeout.
- `serve --host` now defaults to `127.0.0.1` (previously all interfaces). Pass `--host 0.0.0.0` explicitly, and set `PORTAL_API_TOKEN`, to expose the portal.
- The package version is defined once in `knowledge_portal.__version__` and read by `pyproject.toml`.
- Docker image tags are produced with `docker/metadata-action` (semver tags on releases, `latest` only from `main`, plus the commit SHA). The image sets `PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1`; extend it when exposing the container.
- `docker-compose.yml` publishes the port on `127.0.0.1` only.
- `knowledge-portal audit` works from an installed package.
- The CI coverage gate was raised from 65% to 75% and now runs the whole `tests/` tree except `tests/e2e`.

## [1.0.0]

- Initial public release.
