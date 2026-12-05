"""GitHub Actions workflow misconfiguration findings for the IaC topology."""

from __future__ import annotations

from typing import Any

from knowledge_portal.generators.iac_topology_consts import (
    _GHA_ISSUE_COMMENT_RE,
    _GHA_PERMISSIONS_RE,
    _GHA_PR_TARGET_RE,
    _GHA_SCRIPT_INJECTION_RE,
    _GHA_SELF_HOSTED_RE,
    _GHA_WRITE_ALL_RE,
    _SHA_PIN_RE,
    _USES_RE,
)


def _gha_permission_findings(text: str, rel: str) -> list[dict[str, Any]]:
    """GHA_WRITE_ALL / GHA_MISSING_PERMISSIONS."""
    m_wa = _GHA_WRITE_ALL_RE.search(text)
    if m_wa:
        wa_line = text[: m_wa.start()].count("\n") + 1
        return [
            {
                "severity": "CRITICAL",
                "rule": "GHA_WRITE_ALL",
                "file": rel,
                "line": wa_line,
                "detail": "Workflow grants `permissions: write-all` to GITHUB_TOKEN.",
                "remediation": "Restrict token permissions to least privilege (e.g. `permissions: { contents: read }`).",
            }
        ]
    if not _GHA_PERMISSIONS_RE.search(text):
        return [
            {
                "severity": "MEDIUM",
                "rule": "GHA_MISSING_PERMISSIONS",
                "file": rel,
                "line": 1,
                "detail": "Workflow does not declare an explicit `permissions:` block.",
                "remediation": "Add top-level `permissions: { contents: read }` and elevate only specific jobs.",
            }
        ]
    return []


def _gha_trigger_findings(text: str, rel: str) -> list[dict[str, Any]]:
    """GHA_PULL_REQUEST_TARGET and GHA_ISSUE_COMMENT_SELF_HOSTED."""
    out: list[dict[str, Any]] = []
    m_prt = _GHA_PR_TARGET_RE.search(text)
    if m_prt:
        prt_line = text[: m_prt.start()].count("\n") + 1
        checks_out_head = "pull_request.head" in text
        out.append(
            {
                "severity": "CRITICAL" if checks_out_head else "HIGH",
                "rule": "GHA_PULL_REQUEST_TARGET",
                "file": rel,
                "line": prt_line,
                "detail": "Workflow uses `pull_request_target` trigger"
                + (
                    " with PR head checkout (untrusted code execution with repo secrets!)."
                    if checks_out_head
                    else " (runs with write token/secrets on fork PRs)."
                ),
                "remediation": "Use `pull_request` trigger or never checkout/execute untrusted PR head code inside `pull_request_target`.",
            }
        )
    m_ic = _GHA_ISSUE_COMMENT_RE.search(text)
    if m_ic and _GHA_SELF_HOSTED_RE.search(text) and "author_association" not in text:
        ic_line = text[: m_ic.start()].count("\n") + 1
        out.append(
            {
                "severity": "CRITICAL",
                "rule": "GHA_ISSUE_COMMENT_SELF_HOSTED",
                "file": rel,
                "line": ic_line,
                "detail": "`issue_comment` workflow runs on `self-hosted` runner without `author_association` guard.",
                "remediation": "Restrict execution to trusted maintainers (`github.event.comment.author_association == 'OWNER'`).",
            }
        )
    return out


def _gha_line_findings(wf_lines: list[str], rel: str) -> tuple[list[dict[str, Any]], int, int]:
    """Per-line checks: uncapped GHA_UNPINNED_ACTION + GHA_SCRIPT_INJECTION in run: blocks."""
    findings: list[dict[str, Any]] = []
    actions_count = 0
    unpinned_actions = 0
    in_run_block = False
    run_indent = 0
    for lineno, ln in enumerate(wf_lines, 1):
        s = ln.strip()
        indent = len(ln) - len(ln.lstrip(" "))
        if s.startswith("run:") or s.startswith("- run:"):
            in_run_block = True
            run_indent = indent
        elif s and not s.startswith("#") and indent <= run_indent and not s.startswith("|") and not s.startswith(">"):
            in_run_block = False

        if in_run_block and _GHA_SCRIPT_INJECTION_RE.search(ln):
            findings.append(
                {
                    "severity": "HIGH",
                    "rule": "GHA_SCRIPT_INJECTION",
                    "file": rel,
                    "line": lineno,
                    "detail": "Untrusted `${{ github.event.* }}` expression interpolated directly inside `run:` shell script.",
                    "remediation": 'Pass the expression via an `env:` variable and reference it as `"$VAR"` in shell.',
                }
            )

        m = _USES_RE.search(ln)
        if m:
            act = m.group(1)
            actions_count += 1
            if not _SHA_PIN_RE.search(act) and not act.startswith("./"):
                unpinned_actions += 1
                findings.append(
                    {
                        "severity": "MEDIUM",
                        "rule": "GHA_UNPINNED_ACTION",
                        "file": rel,
                        "line": lineno,
                        "detail": f"GitHub Action `{act}` is not pinned to a full commit SHA.",
                        "remediation": "Pin third-party actions to a 40-char commit SHA (`uses: owner/action@<sha> # vX`).",
                    }
                )
    return findings, actions_count, unpinned_actions
