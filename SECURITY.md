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
| `PORTAL_READ_ONLY=1` | Disables mutating endpoints. Enabled by default in the Docker image. |
| `PORTAL_ALLOWED_HOSTS` | Comma-separated Host-header allowlist (DNS-rebinding protection). `*` disables the check. Extend it when you serve under another hostname or IP. |
| `PORTAL_CORS_ORIGINS` | Comma-separated origins allowed for cross-origin requests. No CORS headers are sent by default. |
| `PORTAL_ENABLE_CODEMODE=1` | Enables the Code Mode HTTP endpoint. Off by default; it executes sandboxed code, so enable it only on trusted, token-protected instances. |
| `PORTAL_CSP` | Overrides the Content-Security-Policy sent with pages. The default policy is restrictive; loosen it only if you know why. |

Recommendations:

- Keep the default `127.0.0.1` bind; use a reverse proxy with TLS and authentication for remote access.
- When running in Docker, publish the port on loopback (`-p 127.0.0.1:8000:8000`) unless you set `PORTAL_API_TOKEN`.
- Run `python scripts/vendor_manifest.py --check` and `pip-audit` before releases.
