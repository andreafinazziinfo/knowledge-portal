# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - Unreleased

### Security
- Fixed git ref argument injection: user-supplied refs are validated and passed to git after `--`/as non-option arguments.
- HTTP server hardening: removed the permissive CORS headers (opt in with `PORTAL_CORS_ORIGINS`), added a Host-header allowlist (`PORTAL_ALLOWED_HOSTS`), POST endpoints accept JSON only, and an API token is generated automatically for non-loopback binds.
- File API: dotfiles are blocked, only an allowlist of text file types is served, and responses are size-capped.
- Code Mode: sandbox resource limits, process isolation, and the HTTP endpoint is now opt-in (`PORTAL_ENABLE_CODEMODE`).
- Frontend: DOMPurify sanitisation, a Content-Security-Policy and escaped output for rendered data.
- Supply chain: GitHub Actions pinned to commit SHAs, least-privilege workflow permissions, blocking `pip-audit`, a vendored-asset manifest with hash verification (`scripts/vendor_manifest.py --check`), and Dependabot coverage for Docker.
- The sanitization gate's keyword list was removed from the repository; it is now supplied through `SANITIZE_KEYWORDS` / `SANITIZE_KEYWORDS_FILE` and a committed file of SHA-256 hashes.
- Added `SECURITY.md` with private vulnerability reporting and hardening notes.

### Fixed
- `/api/stats` and `/api/telemetry` now return real data.

### Changed
- `serve --host` now defaults to `127.0.0.1` (previously all interfaces). Pass `--host 0.0.0.0` explicitly, and set `PORTAL_API_TOKEN`, to expose the portal.
- The package version is defined once in `knowledge_portal.__version__` and read by `pyproject.toml`.
- Docker image tags are produced with `docker/metadata-action` (semver tags on releases, `latest` only from `main`, plus the commit SHA). The image sets `PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1`; extend it when exposing the container.
- The CI coverage gate was raised from 65% to 75% and now runs the whole `tests/` tree except `tests/e2e`.

## [1.0.0]

- Initial public release.
