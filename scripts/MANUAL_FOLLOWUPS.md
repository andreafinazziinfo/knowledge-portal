# Manual follow-ups for the repository owner

GitHub settings
- Enable private vulnerability reporting (Settings > Code security > Private vulnerability reporting); SECURITY.md points to it.
- Branch protection on `main`: require the CI Suite jobs; enable "Require actions to be pinned to a full-length commit SHA" (Settings > Actions > General).
- Optional secret `SANITIZE_KEYWORDS` (comma-separated private keywords) so CI also matches by plain substring; the committed hash file already covers the previous list.
- Tag `v1.1.0` after merging to publish the semver Docker tags (`1.1.0`, `1.1`); `latest` is only produced from `main`.
- Update the CHANGELOG "Unreleased" date at release time.

Local
- Keep your private keyword list only in `.sanitize-keywords` (gitignored) or in `SANITIZE_KEYWORDS`. To add a keyword to the committed hash file: `SANITIZE_KEYWORDS=newword python verify_sanitization.py --hash` and append the digest to `knowledge_portal/data/sanitize_hashes.txt`.
- Rotate/consider the old keyword list compromised: it remains in git history. Rewriting history is a separate decision.
- After merging the DOMPurify branch run `python scripts/vendor_manifest.py --write` and commit `template/vendor/MANIFEST.json`.

Unresolved
- Dockerfile base image is not digest-pinned (registry host blocked from the build sandbox). Run `docker buildx imagetools inspect python:3.11-alpine` and replace the `FROM` line with `python:3.11-alpine@sha256:<index digest>`; Dependabot (docker ecosystem) will then maintain it.
- Docker runs `serve` with `--host 0.0.0.0`; once non-loopback binds auto-generate a token, set `PORTAL_API_TOKEN` for the container (and for the smoke test in docker.yml) or the smoke test's unauthenticated curls may fail.
