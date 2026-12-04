# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| 1.1.x   | Yes       |
| < 1.1   | No        |

## Reporting a vulnerability

Please report vulnerabilities privately through
[GitHub Security Advisories](https://github.com/andreafinazziinfo/knowledge-portal/security/advisories/new)
("Report a vulnerability" under the repository's Security tab). Do not open public issues for
security problems. We aim to acknowledge reports within a few days and will coordinate a fix and
disclosure with you.

## Hardening notes

Knowledge Portal is designed for local, single-user use. By default `serve` binds to `127.0.0.1`.
If you expose it beyond loopback, review the following settings.

| Setting | Purpose |
| ------- | ------- |
| `PORTAL_API_TOKEN` | Bearer token required for API access. Mandatory for non-loopback binds; if unset, a random token is generated at startup and printed once. |
| `PORTAL_REQUIRE_AUTH` | `mutations` (default): only POST requests need the token. `all`: every request needs the token (`X-Portal-Token` or `Authorization: Bearer`), including `GET /api/*`, `/data/*` (generated data reveals code structure) and `/llms*.txt`; only `/healthz`, `/readyz` and static UI files (HTML/JS/CSS/fonts/images outside `data/`) stay open. Any other value is treated as `all`. If no `PORTAL_API_TOKEN` is set, one is generated at startup and printed once. Binding a non-loopback address without `all` prints a warning. Recommended for any shared deployment. |
| `PORTAL_RATE_LIMIT` | Per-client-IP token bucket for expensive endpoints (`POST /api/rebuild`, `/api/sync`, `/api/codemode`, `/api/slice-for-task`, `/api/check-diff`, `/api/handoff-pack`; `GET /api/impact`, `/api/context-pack`, `/api/search`, `/api/mission-pack`). Default `30/min` (also `5/s`, `100/hour`); `0` disables. Exceeding it returns `429` with `Retry-After`. The limiter keys on the TCP peer address, so behind a reverse proxy configure rate limiting there as well. |
| `PORTAL_SHUTDOWN_TIMEOUT_S` | Seconds to let in-flight requests (and a running rebuild) finish after SIGTERM/SIGINT before exiting (default `10`). |
| `PORTAL_CODEMODE_WORKERS`, `PORTAL_CODEMODE_RECYCLE_AFTER` | Size of the Code Mode worker pool (default `min(4, CPUs)`) and executions per worker before it is replaced (default `200`). Limits `PORTAL_CODEMODE_TIMEOUT_S` / `PORTAL_CODEMODE_MAX_MEM_MB` apply per execution. |
| `PORTAL_READ_ONLY=1` | Disables mutating endpoints. Enabled by default in the Docker image. |
| `PORTAL_ALLOWED_HOSTS` | Comma-separated Host-header allowlist (DNS-rebinding protection). `*` disables the check. Extend it when you serve under another hostname or IP. |
| `PORTAL_CORS_ORIGINS` | Comma-separated origins allowed for cross-origin requests. No CORS headers are sent by default. |
| `PORTAL_ENABLE_CODEMODE=1` | Enables the Code Mode HTTP endpoint. Off by default; it executes sandboxed code, so enable it only on trusted, token-protected instances. |
| `PORTAL_CSP` | Overrides the Content-Security-Policy sent with pages. The default policy is restrictive; loosen it only if you know why. |

### Health endpoints

- `GET /healthz` - liveness: always `200 {"status": "ok", "version": ...}` while the process serves requests.
- `GET /readyz` - readiness: `200` when generated data exists and loads and no rebuild has failed, otherwise
  `503` with `reasons` (`data_dir_missing`, `no_data`, `data_unreadable`, `rebuild_failed`).

Both are exempt from `PORTAL_REQUIRE_AUTH` and rate limiting but still subject to the Host allowlist
(`PORTAL_ALLOWED_HOSTS`). Suggested Docker healthcheck (replaces the `/dashboard.html` probe: cheaper, and unaffected by `PORTAL_REQUIRE_AUTH=all`):

```dockerfile
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')" || exit 1
```

Use `/readyz` for orchestrator readiness probes (for example a Kubernetes `readinessProbe`).

### Shutdown

SIGTERM and SIGINT stop the listener, let in-flight requests finish (up to `PORTAL_SHUTDOWN_TIMEOUT_S`),
end live-event streams, stop Code Mode workers and exit with status 0, including when the server runs
as PID 1 in a container. A second signal exits immediately.

Recommendations:

- For any non-loopback bind set `PORTAL_REQUIRE_AUTH=all` and a strong `PORTAL_API_TOKEN`.
- Keep the default `127.0.0.1` bind; use a reverse proxy with TLS and authentication for remote access.
- When running in Docker, publish the port on loopback (`-p 127.0.0.1:8000:8000`) unless you set `PORTAL_API_TOKEN`.
- Run `python scripts/vendor_manifest.py --check` and `pip-audit` before releases.

## Release integrity

Releases are built by `.github/workflows/release.yml` from a tag on `main`, published to PyPI with
Trusted Publishing (no long-lived token), and accompanied by build provenance attestations and CycloneDX
SBOMs (Python package and vendored JavaScript). Verify a downloaded file with
`gh attestation verify <file> --repo andreafinazziinfo/knowledge-portal`. The OpenSSF Scorecard
workflow reports repository security posture weekly to the Security tab.

### Browser UI with `PORTAL_REQUIRE_AUTH=all`

The dashboard and views ask for the token once (it is kept in `sessionStorage` for the tab) and send it
on every API and data request. Two features cannot carry a custom header and degrade gracefully: the
optional `data/*.js` wrapper scripts (the UI falls back to fetching the JSON files) and the live-reload
stream (`/api/live-events`, polling still works).
