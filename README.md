# Knowledge Portal

> Static-analysis architecture portal and read-only MCP server for codebases. Python standard library only, no runtime dependencies.

[![CI Suite](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/ci.yml/badge.svg)](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/ci.yml)
[![Docker Publish GHCR](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/docker.yml/badge.svg)](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/docker.yml)
[![CodeQL Security Analysis](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/codeql.yml/badge.svg)](https://github.com/andreafinazziinfo/knowledge-portal/actions/workflows/codeql.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Code Style: Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Type Checked: Mypy](https://img.shields.io/badge/type%20checked-mypy-blue.svg)](http://mypy-lang.org/)
[![Security: Bandit](https://img.shields.io/badge/security-bandit-yellow.svg)](https://github.com/PyCQA/bandit)
[![Release: v1.1.0](https://img.shields.io/badge/release-v1.1.0-purple.svg)](https://github.com/andreafinazziinfo/knowledge-portal/releases)
[![No CDN](https://img.shields.io/badge/vendored%20assets-no%20CDN-success.svg)](#features)


## Overview

Knowledge Portal scans a source tree (AST-based for Python, with regex/structure parsers for other languages and config formats) and writes JSON artifacts: dependency graph, DB schema, API routes, process flows, health and audit reports. These are served as a local web portal with interactive views, and exposed to AI agents through a read-only [Model Context Protocol](https://modelcontextprotocol.io) server.

![Home dashboard](docs/screenshots/home-dashboard.png)

## Features

Numbers below were measured on this repository; see [docs/BENCHMARKS.md](docs/BENCHMARKS.md) for methodology and reproduction commands.

- **Zero runtime dependencies**: `dependencies = []` in `pyproject.toml`. An optional `treesitter` extra adds multi-language parsing.
- **40 HTML views** in `template/views/`: graphs (2D/3D), floorplan, DB lineage, API catalog, health and audit center, sequence tracer, impact simulator, mission control, and more.
- **Graph Studio** with 18 visualization modes (network, architecture, and hierarchy groups) and SVG/PNG snapshot export.
- **Health and audit**: dependency cycles, complexity metrics, dead code, SQL and CI/CD checks, SBOM and CVE correlation, SARIF 2.1.0 export, and a `gate` command for CI.
- **MCP server**: 37 read-only tools and 22 `portal://` resources (`tools/list` and `resources/list`). A `--code-mode` variant exposes only 2 tools (`portal_discover`, `portal_codemode`; a sandboxed, read-only query interface).
- **Token budgeting**: heavy MCP tools (25 of 37) default to `detail="summary"`. Measured against `detail="full"` with the project's token estimator, summary responses are 70.2% smaller on the sample project and 91.4% smaller on this repository in aggregate. Small payloads can be slightly larger in summary mode; see the benchmark table.
- **Fast scan**: a shared AST cache and a background prefetch of the heavy audit analyzers make a cold scan of this repository about 2x faster than before (about 7 s to about 3.8 s on 2 CPUs, 278 Python files); a warm scan with the file-hash cache takes about 0.2 s. See [docs/BENCHMARKS.md](docs/BENCHMARKS.md) section 3.1 for methodology, noise and reproduction commands.
- **Offline-friendly**: vendored front-end libraries under `template/`, and unit tests that check the views for external CDN links. The portal makes no outbound calls of its own; the E2E smoke test aborts every non-local request and fails if any view attempts one.

## Quick start

Requires Python 3.10+.

```bash
git clone https://github.com/andreafinazziinfo/knowledge-portal.git
cd knowledge-portal
pip install -e .          # or: pip install knowledge-portal (the web UI ships inside the package)

# Scan a project. Generated data (graph.json, db-schema.json, llms.txt, ...) goes to
# <project>/.portal/ (gitignored), never into the package or the UI directory.
knowledge-portal scan ./sample_project

# Serve the portal for that project at http://127.0.0.1:8000/dashboard.html
knowledge-portal serve --dir ./sample_project --port 8000

# Or export a self-contained static site
knowledge-portal export ./sample_project --output ./dist
```

### Data directory

Generated data lives in `<project>/.portal/data/`; `llms.txt`, `llms-full.txt` and the incremental cache
(`.portal-cache.json`) live in `<project>/.portal/`. Override the data directory with `--data-dir DIR`
(`scan`, `serve`, `export`, `mcp`, `status`, `query`, `report`, `gate`, `pr-comment`; `scan --output` is an alias) or the
`PORTAL_DATA_DIR` environment variable. Precedence: flag, then env, then `<project>/.portal/data`.
Until a scan has run, the dashboard shows a "run `knowledge-portal scan`" banner, `/data/*` answers 404 JSON and
`/readyz` answers 503.

### Network exposure

`serve` binds to `127.0.0.1` by default; pass `--host 0.0.0.0` to expose it. The server is meant for local,
single-user use. Requests whose `Host` header is not on the allowlist get `403`; POST endpoints accept only
`Content-Type: application/json` (otherwise `415`). If you bind beyond loopback, set the variables below.
`GET /healthz` (liveness) and `GET /readyz` (readiness, `503` with `reasons` until data exists) need no token.

| Variable | Purpose |
|---|---|
| `PORTAL_API_TOKEN` | Token for mutating requests (`X-Portal-Token` or `Authorization: Bearer`). For a non-loopback bind without `PORTAL_READ_ONLY=1`, a random one is generated and printed once if unset. |
| `PORTAL_REQUIRE_AUTH` | `mutations` (default) or `all`: `all` also protects `GET /api/*`, `/data/*` and `/llms*.txt`; only probes and static UI files stay open. Recommended for any shared deployment. |
| `PORTAL_READ_ONLY=1` | Disable mutating endpoints (default in the Docker image). |
| `PORTAL_ALLOWED_HOSTS` | Extra Host-header values, comma-separated (DNS-rebinding protection; `*` disables the check). |
| `PORTAL_CORS_ORIGINS` | Origins allowed for cross-origin requests (none by default). |
| `PORTAL_RATE_LIMIT` | Per-IP limit on expensive endpoints, default `30/min` (also `5/s`, `100/hour`; `0` disables); `429` with `Retry-After`. |
| `PORTAL_ENABLE_CODEMODE=1` | Enable the Code Mode HTTP endpoint (off by default; runs sandboxed code). |
| `PORTAL_CODEMODE_WORKERS`, `_RECYCLE_AFTER`, `_TIMEOUT_S`, `_MAX_MEM_MB`, `_ISOLATION` | Code Mode worker pool and per-execution limits. |
| `PORTAL_CSP` | Override the Content-Security-Policy. |
| `PORTAL_LOG_LEVEL`, `PORTAL_LOG_FORMAT` | Logging on stderr: `DEBUG`/`INFO`/`WARNING` (default)/`ERROR`; `text` (default) or `json`. |
| `PORTAL_ACCESS_LOG` | JSON access log on stdout, on by default; `0` turns it off. |
| `PORTAL_SHUTDOWN_TIMEOUT_S` | Grace period for in-flight requests on SIGTERM/SIGINT (default `10`). |

Details, health endpoints and recommendations are in [SECURITY.md](SECURITY.md). Report vulnerabilities privately via
GitHub Security Advisories.

### Docker

The image runs as a non-root user, read-only by default (`PORTAL_READ_ONLY=1`) and keeps generated data in the
`/portal-data` volume (`PORTAL_DATA_DIR=/portal-data/data`), so the project can be mounted read-only. Scan first, then serve:

```bash
docker volume create portal-data
docker run --rm -v "$PWD":/project:ro -v portal-data:/portal-data ghcr.io/andreafinazziinfo/knowledge-portal:latest scan /project
docker run -d -p 127.0.0.1:8000:8000 -v "$PWD":/project:ro -v portal-data:/portal-data ghcr.io/andreafinazziinfo/knowledge-portal:latest
```

`docker compose run --rm knowledge-portal scan /project` followed by `docker compose up` does the same
(`PORTAL_PROJECT_DIR` selects the project, default `./sample_project`). The container healthcheck calls `/healthz`. Publish the port on
loopback unless you set a token, and extend `PORTAL_ALLOWED_HOSTS` when you reach the container under another name.
More in [docs/MANUALE_OPERATIVO.md](docs/MANUALE_OPERATIVO.md) (Italian).

## MCP setup

Scan first so the server has data (`--data-dir` is optional: it defaults to `<project>/.portal/data`), then register it
with your MCP client (stdio transport). Example client configuration:

```json
{
  "mcpServers": {
    "knowledge-portal": {
      "command": "knowledge-portal",
      "args": ["mcp", "--dir", "/path/to/project"]
    }
  }
}
```

For the compact surface with only 2 tools (`portal_discover`, `portal_codemode`) add `"--code-mode"` to `args`; in that mode
`tools/call` for any other tool answers JSON-RPC error `-32601`. `--url` points live-telemetry tools at a running portal
(default `http://127.0.0.1:8000`). Useful tools: `portal_search`, `portal_slice_for_task`, `portal_check_diff`,
`portal_impact`, `portal_health_audit`, `portal_test_oracle`, `portal_handoff_pack`. The full list is in [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md).

## CLI

```text
knowledge-portal {scan,export,serve,floorplan,audit,mcp,status,query,report,gate,pr-comment} ...
```

| Command | Purpose |
|---|---|
| `scan` | Scan a codebase and generate graph data into `<project>/.portal/` (`--data-dir`/`--output`, `--no-cache`, `--workers`, `--static-js`) |
| `export` | Export a static, serverless bundle |
| `serve` | Start the HTTP server with SSE live-reload (`--host`, `--port`, `--dir`, `--data-dir`) |
| `floorplan` | Generate the SVG floorplan from `architecture.yaml` |
| `audit` | Sanitization audit |
| `mcp` | Start the stdio MCP server |
| `status` / `query` | Inspect telemetry; query search, flows, schema, stack |
| `report` / `gate` | Markdown or SARIF 2.1.0 report; CI quality gate (exit 1 on violation) |
| `pr-comment` | Markdown PR review comment with doc-drift and impacted tests |

Run `knowledge-portal <command> --help` for options.

## Screenshots

| Graph Studio | Health and Audit Center |
|---|---|
| ![Graph Studio](docs/screenshots/graph-studio-view.png) | ![Health and Audit](docs/screenshots/health-audit-v4-view.png) |

| Interactive Floorplan | Sequence Tracer |
|---|---|
| ![Floorplan](docs/screenshots/floorplan-view.png) | ![Sequence Tracer](docs/screenshots/sequence-tracer-view.png) |

| Mission Control | Impact Simulator |
|---|---|
| ![Mission Control](docs/screenshots/mission-control.png) | ![Impact Simulator](docs/screenshots/impact-simulator-view.png) |

More in the [full gallery](docs/GALLERY.md).

## Documentation

- [docs/README.md](docs/README.md): index of all documentation
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): architecture, security model, public API and deprecations, testing and CI
- [docs/API_HTTP.md](docs/API_HTTP.md) ([OpenAPI](docs/openapi.json)) and [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md): generated HTTP and MCP references
- [docs/MANUALE_OPERATIVO.md](docs/MANUALE_OPERATIVO.md): installation, server configuration, Docker, CI/CD (Italian)
- [docs/MANUALE_UTENTE_E_AI.md](docs/MANUALE_UTENTE_E_AI.md): user guide and JSON query protocol for AI agents (Italian)
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md): measured token budget, counts and scan times
- [docs/GALLERY.md](docs/GALLERY.md): all screenshots
- [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md)

## Development

```bash
pip install -e '.[test]'
python3 verify_sanitization.py .        # sanitization gate, must report 0 violations
ruff check knowledge_portal tests scripts && ruff format --check knowledge_portal && mypy
python3 -m pytest tests --ignore=tests/e2e -q -n auto
python3 scripts/gen_docs.py --check     # generated docs (API_HTTP.md, openapi.json, MCP_TOOLS.md) are current
npm ci && npx eslint template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js   # optional, needs Node
```

CI runs lint, strict type checking, docstring coverage, Bandit, the sanitization gate, tests with a coverage gate on a
Linux, Windows and macOS matrix, browser E2E, a wheel-install smoke test, ESLint and Prettier on the front-end, a Docker
build check, CodeQL and Docker image publishing (`.github/workflows/`). See [CONTRIBUTING.md](CONTRIBUTING.md) and
[tests/README.md](tests/README.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).
