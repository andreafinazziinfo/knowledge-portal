# Tests

Four independent checks live here.

| Suite | Path | Runner | Needs |
|---|---|---|---|
| Unit | `tests/unit/` | pytest | `pip install -e '.[test]'` |
| Security | `tests/security/` | pytest | same (in-process server on an ephemeral port) |
| E2E | `tests/e2e/` | Node + Playwright | Chromium/Chrome, `npm install --no-save playwright@1.65.2 axe-core@4` |
| Frontend lint | `template/` JavaScript | ESLint + Prettier (Node) | `npm ci` (dev-only tooling from `package.json`; the runtime has no Node dependency) |

## Setup

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
```

## Unit and security suites

```bash
pytest tests --ignore=tests/e2e -q                                   # everything Python
pytest tests --ignore=tests/e2e -q --cov=knowledge_portal --cov-branch --cov-fail-under=86   # CI gate (line+branch)
pytest tests --ignore=tests/e2e -q -n auto                           # parallel (pytest-xdist)
pytest tests/unit -q                                                 # unit only
pytest tests/security -q                                             # security regressions only
pytest tests/unit/generators -q                                      # one area
```

## Frontend lint (ESLint and Prettier)

The CI job `frontend-lint` runs the same two commands (Node 20). Both must report 0 findings. ESLint uses
`eslint.config.mjs` (recommended rules, `eslint-plugin-no-unsanitized`, and a local rule that rejects untagged markup
templates and string-concatenated markup: build HTML with `Portal.html` instead), Prettier uses `.prettierrc`.

```bash
npm ci
npx eslint template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
npx prettier --check template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
npm run format          # rewrite files with Prettier
```

## Property, protocol, snapshot and mutation tests

| What | Where | Notes |
|---|---|---|
| Hypothesis property tests | `tests/unit/property/` | `gitsafe`, path resolution (`safe_resolve_under`), Code Mode sandbox fuzzing |
| MCP conformance | `tests/unit/mcp/test_mcp_stdio_conformance.py` | real `knowledge-portal mcp` subprocess over stdio, standard and `--code-mode` |
| In-process CLI | `tests/unit/cli/test_cli_inprocess.py` | calls `knowledge_portal.cli.main` with argv so coverage sees it |
| Golden snapshots | `tests/unit/golden/`, `tests/fixtures/golden/` | normalised `scan` output of `sample_project`; regenerate with `UPDATE_GOLDEN=1 pytest tests/unit/golden` and review the diff (Linux only) |
| Shared fixtures | `tests/unit/conftest.py` | `scan_env` (one scanned copy of `sample_project` per session), `isolated_template`, `data_copy` |
| Mutation testing | `[tool.mutmut]` in `pyproject.toml`, `.github/workflows/mutation.yml` | weekly and non-blocking; locally: `mutmut run 'knowledge_portal.core.gitsafe.*'` then `mutmut results` |

Tests that document a known bug are `xfail(strict=True)` with the reason; they start failing (and must be
un-marked) the moment the bug is fixed. Fork-based sandbox isolation is POSIX-only: those cases skip on Windows,
where the inline fallback is exercised instead. Always pass an explicit `--output`/`--data-dir` to `scan` in tests.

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

### Taint fuzzer (`tests/e2e/xss_taint_fuzz.mjs`)

Scans a project, rewrites every string (values and data-like keys) in the generated data so that it carries an XSS
payload with a unique id, serves a copy of the UI over the poisoned data, opens the dashboard and every view, sweeps the
mouse over the page and clicks delegated handlers. Any payload that executes is reported with its id and page. The run is
only meaningful because of two checks that make it fail instead of passing vacuously:

- **self-check**: before browsing, it fetches `/data/graph.json` and exits with status 2 (`FAIL self-check`) when the
  served data is not the poisoned copy (the server read a different data directory);
- **5xx**: any HTTP 5xx response from the server during the run fails the test, and the last lines of the server log
  (`PORTAL_LOG_LEVEL=DEBUG`) are printed;
- **page errors**: any uncaught JavaScript error on a page fails the test and is printed with the page and message
  (`PAGE_ERROR_ALLOWLIST` in the script is empty on purpose; add an entry only with a written justification).

```bash
XSS_PORT=18997 PORTAL_PYTHON=$PWD/.venv/bin/python node tests/e2e/xss_taint_fuzz.mjs
```

Variables: `FUZZ_PROJECT`, `FUZZ_PAYLOAD` (`html`, `js`, `url`, `both`, `all`), `FUZZ_MODE` (`all` or `rare`), `FUZZ_KEYS`,
`FUZZ_ONLY`, `FUZZ_PARAMS=0`; see the header of the script.

### Other E2E scripts

| Script | Checks |
|---|---|
| `playwright_smoke.mjs` | every view loads with no JS errors or 4xx/5xx; all requests to hosts other than the portal's own are aborted and any attempt fails the run (offline check) |
| `views_a11y.mjs` | axe-core on every view; fails on critical, serious and moderate violations |
| `dashboard_functional.mjs` | dashboard under a strict CSP: no inline scripts, search, reader (read-only), Rebuild with POST and token prompt, keyboard navigation, deep links, axe on every tab |
| `floorplan_xss.mjs` | generated floorplan built from a malicious `architecture.yaml` |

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
