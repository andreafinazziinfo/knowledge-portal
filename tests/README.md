# Tests

Three independent suites live here.

| Suite | Path | Runner | Needs |
|---|---|---|---|
| Unit | `tests/unit/` | pytest | `pip install -e '.[test]'` |
| Security | `tests/security/` | pytest | same (in-process server on an ephemeral port) |
| E2E | `tests/e2e/` | Node + Playwright | Chromium/Chrome, `npm install --no-save playwright` |

## Setup

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
```

## Unit and security suites

```bash
pytest tests --ignore=tests/e2e -q                                   # everything Python
pytest tests --ignore=tests/e2e -q --cov=knowledge_portal --cov-fail-under=75   # CI gate
pytest tests/unit -q                                                 # unit only
pytest tests/security -q                                             # security regressions only
pytest tests/unit/generators -q                                      # one area
```

## Unit layout

`tests/unit/` is organised by the module under test (not by sprint or ADR):

| Directory | Covers |
|---|---|
| `generators/` | `knowledge_portal.generators.*` (one file per generator or generator feature) |
| `mcp/` | `mcp_server`, `mcp_budget` (JSON-RPC protocol, tools, token budgets) |
| `codemode/` | `codemode_sandbox` (sandbox limits, escapes, pipelines) |
| `scanner/` | `scanner.*` (polyglot parsing, DB lineage, tree-sitter) |
| `indexer/` | `indexer.*` (FTS engine, search index) |
| `server/` | `server` (HTTP routes, security headers, path safety) |
| `cli/` | `cli` |
| `core/`, `orchestrator/`, `exporter/` | `core.*`, `orchestrator`, `exporter.*` |
| `sanitize/` | `sanitize` gate |
| `template/` | static frontend assets under `template/` (air-gap/zero-CDN, SVG views, vendored bundles) |
| `scripts/` | helper scripts under `scripts/` |
| `regressions/` | cross-cutting remediation/QA regressions that span several modules |

Conventions:

- Every directory is a package (`__init__.py`), so identical basenames in different
  directories are fine.
- Helpers shared by several files live in `tests/unit/_helpers.py`
  (`from unit._helpers import REPO_ROOT, ...`). `REPO_ROOT` is the repository root; do not
  compute it from `__file__` in tests.
- New tests go next to the module they exercise; name the file after that module.

## E2E suite (Playwright)

Not collected by pytest. Run from the repository root with a venv where the project is
installed and `playwright` available (`npm install --no-save playwright`).

### XSS regression (`tests/e2e/xss_regression.mjs`)

Builds a throw-away project whose Markdown, file names, ADR titles, routes and SQL tables
carry XSS payloads, scans it, serves the packaged UI against it (generated data lives in the
temporary project's `.portal/` directory, so the repository is never touched) and asserts that no payload executes
(`window.__xss` must stay undefined in every frame).

```bash
. .venv/bin/activate
npm install --no-save playwright
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome node tests/e2e/xss_regression.mjs
```

### Smoke test (`tests/e2e/playwright_smoke.mjs`)

Loads every `template/views/*.html` against an already running portal.

```bash
PORTAL_BASE_URL=http://127.0.0.1:18999 node tests/e2e/playwright_smoke.mjs
```

### Environment variables

| Variable | Used by | Meaning |
|---|---|---|
| `PLAYWRIGHT_CHROMIUM_EXECUTABLE` | both | Path to a Chrome/Chromium binary (default: Playwright's own) |
| `PORTAL_BASE_URL` | smoke | Base URL of the running portal (default `http://127.0.0.1:18999`) |
| `PORTAL_PYTHON` | XSS | Python interpreter able to `import knowledge_portal` (default `python`) |
| `PORTAL_VIEWS_DIR` | smoke | Directory of views to visit (default `template/views`) |
| `XSS_PORT` | XSS | Port of the throw-away server (default `18398`) |
| `PORTAL_CSP` | XSS | If set, the server sends this `Content-Security-Policy` and violations are reported (informational) |
