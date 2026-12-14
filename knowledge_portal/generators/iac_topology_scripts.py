"""nginx configuration parsing and shell-script classification for the IaC topology."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from knowledge_portal.generators.iac_topology_consts import (
    _IGNORE_DIRS,
    _NGINX_ADD_HEADER_RE,
    _NGINX_INCLUDE_RE,
    _NGINX_LISTEN_RE,
    _NGINX_LOCATION_RE,
    _NGINX_PROXY_RE,
    _NGINX_REWRITE_RE,
    _NGINX_SECURITY_HEADERS,
    _NGINX_SERVER_NAME_RE,
    _NGINX_TRY_FILES_RE,
    _NGINX_UPSTREAM_RE,
    _SH_BUILTIN_ENVS,
    _SH_ENV_RE,
    _SH_INFRA_CMDS,
    _is_ignored,
)


def _extract_brace_block(text: str, open_idx: int) -> str:
    """Extract balanced `{ ... }` body starting at `open_idx`."""
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : idx]
    return text[open_idx + 1 :]


def _nginx_security_headers(clean: str, rel: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Security headers set with ``add_header`` plus CSP misconfigurations."""
    security_headers: dict[str, str] = {}
    nginx_misconfigs: list[dict[str, Any]] = []
    for hdr_name, hdr_val in _NGINX_ADD_HEADER_RE.findall(clean):
        if hdr_name.lower() in _NGINX_SECURITY_HEADERS:
            val_clean = hdr_val.strip()
            security_headers[hdr_name] = val_clean[:200]
            if hdr_name.lower() == "content-security-policy" and "'unsafe-eval'" in val_clean.lower():
                nginx_misconfigs.append(
                    {
                        "severity": "MEDIUM",
                        "rule": "NGINX_CSP_UNSAFE_EVAL",
                        "file": rel,
                        "line": 1,
                        "detail": "Nginx Content-Security-Policy allows `'unsafe-eval'`.",
                        "remediation": "Remove `'unsafe-eval'` from CSP or scope strictly to isolated worker routes.",
                    }
                )
    return security_headers, nginx_misconfigs


def _nginx_locations(
    clean: str, rel: str, includes: list[str], nginx_misconfigs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """``location`` blocks; header-inheritance-loss misconfigurations are appended to ``nginx_misconfigs``."""
    locations: list[dict[str, Any]] = []
    server_includes_sec = any("security" in inc.lower() for inc in includes)
    for m in _NGINX_LOCATION_RE.finditer(clean):
        loc_path = m.group(1).strip()
        brace_idx = clean.find("{", m.start())
        body = _extract_brace_block(clean, brace_idx) if brace_idx != -1 else ""
        loc_proxies = sorted(set(_NGINX_PROXY_RE.findall(body)))
        loc_rewrites = [r.strip() for r in _NGINX_REWRITE_RE.findall(body)]
        loc_try = [t.strip() for t in _NGINX_TRY_FILES_RE.findall(body)]
        loc_includes = sorted(set(_NGINX_INCLUDE_RE.findall(body)))
        loc_headers = [h[0] for h in _NGINX_ADD_HEADER_RE.findall(body)]
        locations.append(
            {
                "path": loc_path,
                "proxy_pass": loc_proxies[:4],
                "rewrite": loc_rewrites[:3],
                "try_files": loc_try[:2],
                "includes": loc_includes[:4],
                "has_add_header": bool(loc_headers),
            }
        )
        if (
            server_includes_sec
            and loc_headers
            and not any("security" in inc.lower() for inc in loc_includes)
            and not any(h.lower() in _NGINX_SECURITY_HEADERS for h in loc_headers)
        ):
            nginx_misconfigs.append(
                {
                    "severity": "MEDIUM",
                    "rule": "NGINX_HEADER_INHERITANCE_LOSS",
                    "file": rel,
                    "line": 1,
                    "detail": f"Location `{loc_path}` defines `add_header` without re-including security headers.",
                    "remediation": "Include the shared security-headers.conf inside any location block that sets `add_header`.",
                }
            )
    return locations


def _parse_nginx_conf(rel: str, text: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse an Nginx .conf file for listen, upstream, locations, proxy_pass, and security headers."""
    # Strip full-line comments to avoid false positives from commented examples
    uncommented_lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    clean = "\n".join(uncommented_lines)

    listens = sorted(set(_NGINX_LISTEN_RE.findall(clean)))
    proxies = sorted(set(_NGINX_PROXY_RE.findall(clean)))
    server_names = sorted({tok for m in _NGINX_SERVER_NAME_RE.findall(clean) for tok in m.split() if tok})
    upstreams = sorted(set(_NGINX_UPSTREAM_RE.findall(clean)))
    includes = sorted(set(_NGINX_INCLUDE_RE.findall(clean)))
    has_gzip = bool(re.search(r"(?m)^\s*gzip\s+on\s*;", clean))

    security_headers, nginx_misconfigs = _nginx_security_headers(clean, rel)
    locations = _nginx_locations(clean, rel, includes, nginx_misconfigs)

    entry: dict[str, Any] = {
        "file": rel,
        "listen": listens[:8],
        "server_name": server_names[:6],
        "upstreams": upstreams[:10],
        "proxy_pass": proxies[:12],
        "locations": locations[:30],
        "includes": includes[:12],
        "gzip": has_gzip,
        "security_headers": security_headers,
    }
    return entry, nginx_misconfigs


def _classify_shell_role(rel: str, text_low: str) -> str:
    """Classify a shell script into an operational entrypoint role."""
    rlow = rel.lower()
    if any(k in rlow for k in ("dr_test", "dr-drill", "restore", "recovery")):
        return "dr_drill"
    if any(k in rlow for k in ("backup", "pgbackrest", "dump", "rclone", "snapshot")):
        return "backup"
    if any(
        k in rlow
        for k in ("deploy", "release", "rollout", "install", "bootstrap", "setup", "provision", "entrypoint", "start")
    ):
        return "deploy"
    if any(k in rlow for k in ("notify", "alert", "telegram", "slack", "webhook")):
        return "notify"
    if any(k in rlow for k in ("ci", "lint", "test", "check", "verify", "audit", "gate", "smoke")):
        return "ci"
    if any(k in rlow for k in ("health", "monitor", "probe", "watchdog", "status")):
        return "healthcheck"
    if "pgbackrest" in text_low or "pg_dump" in text_low:
        return "backup"
    if "docker compose" in text_low or "systemctl" in text_low:
        return "deploy"
    return "ops"


def scan_shell_scripts(project_dir: Path) -> list[dict[str, Any]]:
    """Scan all `*.sh` scripts in `project_dir` extracting role, env var names (never values), and infra commands."""
    project_dir = Path(project_dir).resolve()
    scripts: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORE_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if not fname.lower().endswith(".sh"):
                continue
            fpath = Path(root) / fname
            rel = str(fpath.relative_to(project_dir)).replace("\\", "/")
            if _is_ignored(rel):
                continue
            try:
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            lines = text.splitlines()
            uncommented = "\n".join(ln for ln in lines if not ln.lstrip().startswith("#"))
            text_low = uncommented.lower()
            strict_mode = bool(
                re.search(r"(?m)^\s*set\s+-[a-zA-Z]*e", uncommented)
                and ("pipefail" in uncommented or re.search(r"(?m)^\s*set\s+-[a-zA-Z]*u", uncommented))
            )
            env_vars = sorted({m for m in _SH_ENV_RE.findall(uncommented) if m not in _SH_BUILTIN_ENVS})[:25]
            infra_cmds = [name for name, pat in _SH_INFRA_CMDS if pat.search(uncommented)]
            role = _classify_shell_role(rel, text_low)
            scripts.append(
                {
                    "path": rel,
                    "entrypoint_role": role,
                    "strict_mode": strict_mode,
                    "env_vars_referenced": env_vars,
                    "infra_commands": infra_cmds,
                }
            )
    scripts.sort(key=lambda s: str(s["path"]))
    return scripts
