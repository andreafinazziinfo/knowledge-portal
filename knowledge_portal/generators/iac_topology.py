"""
Knowledge Portal — IaC, Runtime & CI/CD Topology Scanner (ADR-078).
100% Python stdlib zero-dependency analyzer extracting:
- Dockerfiles: base images, :latest tags, USER root risk, EXPOSE ports, multi-stage hygiene
- docker-compose*.yml: services, images, published ports, depends_on edges
- Nginx / Caddy configs: upstream proxies & listen ports
- Terraform (*.tf) & Kubernetes YAML manifests
- GitHub Actions (.github/workflows/*.yml): triggers, jobs, unpinned third-party actions

Outputs `data/iac-topology.json` and `data/iac_topology.js`.
Strictly enforces P4 Gate (excludes frozen/).
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from knowledge_portal.generators.iac_topology_compose import (
    _ComposeParser as _ComposeParser,
)
from knowledge_portal.generators.iac_topology_consts import (
    _COMPOSE_ONESHOT_HINTS as _COMPOSE_ONESHOT_HINTS,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_ISSUE_COMMENT_RE as _GHA_ISSUE_COMMENT_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_PERMISSIONS_RE as _GHA_PERMISSIONS_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_PR_TARGET_RE as _GHA_PR_TARGET_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_SCRIPT_INJECTION_RE as _GHA_SCRIPT_INJECTION_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_SELF_HOSTED_RE as _GHA_SELF_HOSTED_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _GHA_WRITE_ALL_RE as _GHA_WRITE_ALL_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _IGNORE_DIRS as _IGNORE_DIRS,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_ADD_HEADER_RE as _NGINX_ADD_HEADER_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_INCLUDE_RE as _NGINX_INCLUDE_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_LISTEN_RE as _NGINX_LISTEN_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_LOCATION_RE as _NGINX_LOCATION_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_PROXY_RE as _NGINX_PROXY_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_REWRITE_RE as _NGINX_REWRITE_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_SECURITY_HEADERS as _NGINX_SECURITY_HEADERS,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_SERVER_NAME_RE as _NGINX_SERVER_NAME_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_TRY_FILES_RE as _NGINX_TRY_FILES_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _NGINX_UPSTREAM_RE as _NGINX_UPSTREAM_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _SH_BUILTIN_ENVS as _SH_BUILTIN_ENVS,
)
from knowledge_portal.generators.iac_topology_consts import (
    _SH_ENV_RE as _SH_ENV_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _SH_INFRA_CMDS as _SH_INFRA_CMDS,
)
from knowledge_portal.generators.iac_topology_consts import (
    _SHA_PIN_RE as _SHA_PIN_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _TF_RES_RE as _TF_RES_RE,
)
from knowledge_portal.generators.iac_topology_consts import (
    _USES_RE as _USES_RE,
)
from knowledge_portal.generators.iac_topology_consts import _IacState as _IacState
from knowledge_portal.generators.iac_topology_consts import (
    _is_ignored as _is_ignored,
)
from knowledge_portal.generators.iac_topology_gha import (
    _gha_line_findings as _gha_line_findings,
)
from knowledge_portal.generators.iac_topology_gha import (
    _gha_permission_findings as _gha_permission_findings,
)
from knowledge_portal.generators.iac_topology_gha import (
    _gha_trigger_findings as _gha_trigger_findings,
)
from knowledge_portal.generators.iac_topology_scripts import (
    _classify_shell_role as _classify_shell_role,
)
from knowledge_portal.generators.iac_topology_scripts import (
    _extract_brace_block as _extract_brace_block,
)
from knowledge_portal.generators.iac_topology_scripts import (
    _parse_nginx_conf as _parse_nginx_conf,
)
from knowledge_portal.generators.iac_topology_scripts import (
    scan_shell_scripts as scan_shell_scripts,
)


def _read_lines(fpath: Path) -> list[str] | None:
    """File lines, or None when the file cannot be read."""
    try:
        return fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None


def _read_text(fpath: Path) -> str | None:
    """File text, or None when the file cannot be read."""
    try:
        return fpath.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


# ── 1. Dockerfiles ───────────────────────────────────────────────────────────


def _handle_dockerfile(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Analyze a Dockerfile (base images, ports, non-root user) and record misconfigurations."""
    lines = _read_lines(fpath)
    if lines is None:
        return
    bases: list[str] = []
    ports: list[str] = []
    has_non_root = False
    for lineno, ln in enumerate(lines, 1):
        s = ln.strip()
        if s.upper().startswith("FROM "):
            img = s.split()[1]
            bases.append(img)
            if img.endswith(":latest") or (":" not in img and "@" not in img and img.lower() != "scratch"):
                st.misconfigs.append(
                    {
                        "severity": "MEDIUM",
                        "rule": "DOCKER_UNPINNED_BASE",
                        "file": rel,
                        "line": lineno,
                        "detail": f"Base image `{img}` is not pinned to a specific version/digest.",
                    }
                )
        elif s.upper().startswith("EXPOSE "):
            ports.extend(s.split()[1:])
        elif s.upper().startswith("USER "):
            u = s.split()[1].strip().lower()
            if u not in ("root", "0", "0:0"):
                has_non_root = True
    if bases and not has_non_root:
        st.misconfigs.append(
            {
                "severity": "HIGH",
                "rule": "DOCKER_ROOT_USER",
                "file": rel,
                "line": 1,
                "detail": "Dockerfile does not drop privileges with a non-root `USER` directive.",
            }
        )
    st.dockerfiles.append(
        {
            "file": rel,
            "base_images": bases,
            "exposed_ports": ports,
            "multi_stage": len(bases) > 1,
            "non_root": has_non_root,
        }
    )


# ── 2. docker-compose*.yml (ADR-080 P0.3 hardening: privileged, docker.sock, host network, healthcheck) ──


def _handle_compose(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Parse a docker-compose file into services and misconfigurations."""
    lines = _read_lines(fpath)
    if lines is None:
        return
    parser = _ComposeParser(st, rel)
    for lineno, ln in enumerate(lines, 1):
        parser.feed(lineno, ln)
    parser.finalize()


# ── 3. GitHub Actions Workflows (ADR-080 P0.3: uncapped unpinned actions + supply-chain hardening) ──


def _handle_workflow(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Check a GitHub Actions workflow for permission problems."""
    text = _read_text(fpath)
    if text is None:
        return
    st.misconfigs.extend(_gha_permission_findings(text, rel))
    st.misconfigs.extend(_gha_trigger_findings(text, rel))
    findings, actions_count, unpinned_actions = _gha_line_findings(text.splitlines(), rel)
    st.misconfigs.extend(findings)
    st.ci_workflows.append(
        {"name": Path(rel).stem, "file": rel, "actions_count": actions_count, "unpinned_actions": unpinned_actions}
    )


# ── 4-6. Nginx / Terraform / Kubernetes ──────────────────────────────────────


def _handle_nginx(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Parse an nginx configuration (proxies, security headers, misconfigurations)."""
    text = _read_text(fpath)
    if text is None:
        return
    nginx_entry, nginx_mc = _parse_nginx_conf(rel, text)
    st.nginx_proxies.append(nginx_entry)
    st.misconfigs.extend(nginx_mc)


def _handle_terraform(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Collect Terraform resources and risky settings."""
    text = _read_text(fpath)
    if text is None:
        return
    for rtype, rname in _TF_RES_RE.findall(text):
        st.terraform_resources.append({"type": rtype, "name": rname, "file": rel})
    if "0.0.0.0/0" in text:
        st.misconfigs.append(
            {
                "severity": "HIGH",
                "rule": "TF_OPEN_CIDR",
                "file": rel,
                "line": 1,
                "detail": "Open CIDR `0.0.0.0/0` found in Terraform configuration.",
            }
        )


def _handle_k8s(st: _IacState, fpath: Path, rel: str, low: str) -> None:
    """Record Kubernetes manifests (kind, name) found in a YAML file."""
    text = _read_text(fpath)
    if text is None:
        return
    m_kind = re.search(r"^kind:\s*(\w+)", text, re.MULTILINE)
    m_name = re.search(r"^\s*name:\s*([a-zA-Z0-9_.-]+)", text, re.MULTILINE)
    if m_kind:
        st.k8s_workloads.append(
            {"kind": m_kind.group(1), "name": m_name.group(1) if m_name else Path(rel).stem, "file": rel}
        )


# First matching rule wins (mirrors the original if/elif chain order).
_FILE_RULES: list[tuple[Callable[[str, str], bool], Callable[[_IacState, Path, str, str], None]]] = [
    (
        lambda rel, low: low == "dockerfile" or low.startswith("dockerfile.") or low.endswith(".dockerfile"),
        _handle_dockerfile,
    ),
    (lambda rel, low: low.startswith("docker-compose") and low.endswith((".yml", ".yaml")), _handle_compose),
    (lambda rel, low: ".github/workflows/" in rel and low.endswith((".yml", ".yaml")), _handle_workflow),
    # check full relative path `rel`, e.g. frontend/nginx/default.conf
    (lambda rel, low: ("nginx" in rel.lower() or "nginx" in low) and low.endswith(".conf"), _handle_nginx),
    (lambda rel, low: low.endswith(".tf"), _handle_terraform),
    (
        lambda rel, low: (
            low.endswith((".yml", ".yaml"))
            and any(k in rel.lower() for k in ("k8s/", "kubernetes/", "helm/", "manifests/"))
        ),
        _handle_k8s,
    ),
]


def _walk_iac_files(project_dir: Path, st: _IacState) -> None:
    """Walk the project and dispatch each IaC file to its handler."""
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and (not d.startswith(".") or d == ".github"))
        for fname in files:
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored(rel):
                continue
            low = fname.lower()
            for matches, handler in _FILE_RULES:
                if matches(rel, low):
                    handler(st, fpath, rel, low)
                    break


def _shell_summary(shell_scripts: list[dict[str, Any]]) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Count shell scripts per entrypoint role and select the entries to report."""
    role_counts: dict[str, int] = {}
    cmd_counts: dict[str, int] = {}
    for sc in shell_scripts:
        r = str(sc.get("entrypoint_role", "ops"))
        role_counts[r] = role_counts.get(r, 0) + 1
        for cmd in sc.get("infra_commands") or []:
            cmd_counts[cmd] = cmd_counts.get(cmd, 0) + 1
    top_infra_cmds = [
        {"command": k, "scripts_count": v} for k, v in sorted(cmd_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
    ]
    return role_counts, top_infra_cmds


def _sort_and_count_misconfigs(misconfigs: list[dict[str, Any]]) -> dict[str, int]:
    """Sort misconfigurations by severity and return the counts per severity."""
    sev_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    misconfigs.sort(
        key=lambda m: (
            sev_order.get(str(m.get("severity", "MEDIUM")).upper(), 4),
            str(m.get("file", "")),
            int(m.get("line", 1)),
        )
    )
    return {sev: sum(1 for m in misconfigs if str(m.get("severity", "")).upper() == sev) for sev in sev_order}


def generate_iac_topology(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Scan IaC, Docker, Nginx, Terraform, K8s, and GitHub Actions workflows."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)

    st = _IacState()
    _walk_iac_files(project_dir, st)

    # 7. Shell scripts (*.sh) — compact ops/backup/deploy/ci metadata (env names only, never values)
    shell_scripts = scan_shell_scripts(project_dir)
    role_counts, top_infra_cmds = _shell_summary(shell_scripts)
    nginx_proxies = st.nginx_proxies
    all_nginx_sec_headers = sorted({hdr for nx in nginx_proxies for hdr in (nx.get("security_headers") or {})})
    nginx_locations_total = sum(len(nx.get("locations") or []) for nx in nginx_proxies)
    misconfigs = st.misconfigs
    by_sev = _sort_and_count_misconfigs(misconfigs)

    payload: dict[str, Any] = {
        "generated_at": time.time(),
        "summary": {
            "dockerfiles": len(st.dockerfiles),
            "compose_services": len(st.compose_services),
            "nginx_configs": len(nginx_proxies),
            "nginx_locations_count": nginx_locations_total,
            "nginx_security_headers_count": len(all_nginx_sec_headers),
            "shell_scripts_count": len(shell_scripts),
            "shell_scripts_by_role": role_counts,
            "ci_workflows": len(st.ci_workflows),
            "terraform_resources": len(st.terraform_resources),
            "k8s_workloads": len(st.k8s_workloads),
            "misconfigs_count": len(misconfigs),
            "by_severity": by_sev,
        },
        "dockerfiles": st.dockerfiles[:30],
        "compose_services": st.compose_services[:60],
        "nginx_proxies": nginx_proxies[:20],
        "nginx_security_headers": all_nginx_sec_headers,
        "shell_scripts_count": len(shell_scripts),
        "shell_scripts_summary": {
            "total": len(shell_scripts),
            "strict_mode_count": sum(1 for s in shell_scripts if s.get("strict_mode")),
            "by_role": role_counts,
            "top_infra_commands": top_infra_cmds,
            "scripts": shell_scripts[:100],
        },
        "ci_workflows": st.ci_workflows[:30],
        "terraform_resources": st.terraform_resources[:60],
        "k8s_workloads": st.k8s_workloads[:60],
        "misconfigs": misconfigs[:150],
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "iac-topology.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (data_dir / "iac_topology.js").write_text(f"window.IAC_TOPOLOGY = {json.dumps(payload)};\n", encoding="utf-8")
    return payload
