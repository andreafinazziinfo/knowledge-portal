# Contributing

Thanks for helping improve Knowledge Portal. The runtime is Python standard library only (no
third-party runtime dependencies); please keep it that way.

## Reporting security issues

Do **not** open a public issue. Follow [SECURITY.md](SECURITY.md) and use GitHub's private
"Report a vulnerability" form.

## Development setup

```bash
git clone https://github.com/andreafinazziinfo/knowledge-portal.git
cd knowledge-portal
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
```

Python 3.10 or newer is required (CI runs 3.10 to 3.13 on Linux, plus 3.12 on Windows and macOS). Node 20 is only needed for the optional frontend lint and the browser tests.

## Running the tests

```bash
pytest tests --ignore=tests/e2e -q                                             # all Python suites
pytest tests --ignore=tests/e2e -q --cov=knowledge_portal --cov-branch --cov-fail-under=86   # the CI gate (Linux)
pytest tests/unit -q                                                           # unit tests only
pytest tests/security -q                                                       # security regressions
pytest tests/unit/codemode -q                                                  # one area
```

Unit tests live under `tests/unit/<module>/` (named after the module under test). Security
regressions that exercise the HTTP server end to end live in `tests/security/`. The browser
(E2E) suite needs Node and Playwright and is described in [tests/README.md](tests/README.md):

```bash
npm install --no-save playwright@1.65.2 axe-core@4
PORTAL_BASE_URL=http://127.0.0.1:18999 node tests/e2e/playwright_smoke.mjs
```

Test servers must bind `127.0.0.1` on an ephemeral port and be shut down by the test.

## Lint, types and static checks

CI runs exactly these; run them before pushing:

```bash
ruff check knowledge_portal tests scripts
ruff format --check knowledge_portal
mypy                                  # strict, configured in pyproject.toml
interrogate knowledge_portal          # docstring coverage >= 80% (pip install interrogate)
bandit -r knowledge_portal -s B104 -ll
python verify_sanitization.py .
python scripts/vendor_manifest.py --check
python scripts/gen_docs.py --check
```

Ruff caps cyclomatic complexity at 20 per function. For the JavaScript under `template/` (needs Node):

```bash
npm ci
npx eslint template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js
npx prettier --check template/dashboard template/views/js template/views/portal-core.js template/views/portal-ui.js template/views/live-reload.js   # npm run format rewrites
```

HTML must be built with the `Portal.html` tag, never by concatenating strings (a local ESLint rule enforces it).

If you change anything under `template/assets` or `template/vendor`, regenerate the manifest
with `python scripts/vendor_manifest.py --write` and commit it.

## Docs

[docs/README.md](docs/README.md) indexes all documentation.

- `docs/API_HTTP.md`, `docs/openapi.json` and `docs/MCP_TOOLS.md` are **generated** from the route
  tables and MCP tool specs. After changing an HTTP route, a query parameter, a handler docstring, an
  MCP tool, resource or prompt, run `python scripts/gen_docs.py` and commit the result.
  `python scripts/gen_docs.py --check` (also `pytest tests/unit/scripts`) fails when they are stale.
- `docs/ARCHITECTURE.md` is hand-written and owned by whoever changes the package layout, data flow or
  security controls: update it in the same pull request.
- Performance budgets live in `scripts/bench/baseline.json`; see [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## Commit style

Use [Conventional Commits](https://www.conventionalcommits.org/):
`feat(server): ...`, `fix(scanner): ...`, `docs: ...`, `test: ...`, `refactor: ...`,
`chore(ci): ...`. Keep the subject under about 72 characters, in the imperative, and explain the
why in the body. One logical change per commit. Add a line to the `Unreleased` section of
[CHANGELOG.md](CHANGELOG.md) for user-visible changes.

## Pull requests

- Branch from `main`; keep the PR focused.
- Add or update tests; behaviour changes without tests will be asked for them.
- Never commit secrets, generated data from private projects or proprietary keywords
  (`verify_sanitization.py` enforces this).
- GitHub Actions must be pinned to a full commit SHA with a version comment.

## Releasing (maintainers)

Pushing a tag `vX.Y.Z` that matches `knowledge_portal.__version__` and points at a commit on
`main` triggers `.github/workflows/release.yml`: build sdist and wheel, run the test suite against
the installed wheel, generate CycloneDX SBOMs (Python package and vendored JS), create build
provenance attestations, publish to PyPI via Trusted Publishing and create the GitHub Release.

One-time repository setup:

1. PyPI: add a (pending) trusted publisher for project `knowledge-portal` with owner
   `andreafinazziinfo`, repository `knowledge-portal`, workflow `release.yml`, environment `pypi`.
2. GitHub: create an environment named `pypi` (Settings, Environments) and add required reviewers
   so every publish needs a manual approval.
3. GitHub: add a tag ruleset restricting who can create `v*` tags. Attestations need no setup on public repositories.
4. Optional: protect `main` (required reviews and status checks) to raise the OpenSSF Scorecard.

Verify a release artifact with `gh attestation verify <file> --repo andreafinazziinfo/knowledge-portal`.
