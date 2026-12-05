"""Regex and name tables plus the shared scan state used by the IaC topology scanners."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_IGNORE_DIRS = frozenset(
    {
        "node_modules",
        "dist",
        "build",
        ".venv",
        "venv",
        "__pycache__",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        "bin",
        "obj",
        "frozen",
    }
)


_USES_RE = re.compile(r"uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:@[A-Za-z0-9_./-]+)?)")


_SHA_PIN_RE = re.compile(r"@[0-9a-f]{40}$")


_GHA_SCRIPT_INJECTION_RE = re.compile(
    r"\$\{\{\s*github\.event\.(?:issue\.(?:title|body)|pull_request\.(?:title|body|head\.ref|head\.label)|comment\.body|review\.body|head_commit\.message|discussion\.(?:title|body)|commits\[[^\]]*\]\.message)\s*\}\}"
)


_GHA_PERMISSIONS_RE = re.compile(r"(?m)^\s*permissions\s*:")


_GHA_WRITE_ALL_RE = re.compile(r"(?m)^\s*permissions\s*:\s*write-all\b")


_GHA_PR_TARGET_RE = re.compile(r"(?m)^\s*pull_request_target\s*:|\bon\s*:\s*\[[^\]]*\bpull_request_target\b")


_GHA_ISSUE_COMMENT_RE = re.compile(r"(?m)^\s*issue_comment\s*:|\bon\s*:\s*\[[^\]]*\bissue_comment\b")


_GHA_SELF_HOSTED_RE = re.compile(r"runs-on\s*:.*self-hosted", re.IGNORECASE)


_TF_RES_RE = re.compile(r'resource\s+"([^"]+)"\s+"([^"]+)"')


_NGINX_PROXY_RE = re.compile(r"proxy_pass\s+([^;\s]+);")


_NGINX_LISTEN_RE = re.compile(r"listen\s+([0-9:.*\[\]]+)")


_NGINX_SERVER_NAME_RE = re.compile(r"(?m)^\s*server_name\s+([^;]+);")


_NGINX_UPSTREAM_RE = re.compile(r"(?m)^\s*upstream\s+([A-Za-z0-9_.-]+)\s*\{")


_NGINX_LOCATION_RE = re.compile(r"(?m)^\s*location\s+([^{;\n]+?)\s*\{")


_NGINX_INCLUDE_RE = re.compile(r"(?m)^\s*include\s+([^;\s]+);")


_NGINX_REWRITE_RE = re.compile(r"(?m)^\s*rewrite\s+([^;]+);")


_NGINX_TRY_FILES_RE = re.compile(r"(?m)^\s*try_files\s+([^;]+);")


_NGINX_ADD_HEADER_RE = re.compile(r"(?m)^\s*add_header\s+([A-Za-z0-9_-]+)\s+([^;]+);")


_NGINX_SECURITY_HEADERS = frozenset(
    {
        "content-security-policy",
        "strict-transport-security",
        "x-frame-options",
        "x-content-type-options",
        "referrer-policy",
        "cross-origin-opener-policy",
        "cross-origin-resource-policy",
        "cross-origin-embedder-policy",
        "permissions-policy",
    }
)


_SH_ENV_RE = re.compile(r"\$\{?([A-Z][A-Z0-9_]{2,})\}?")


_SH_BUILTIN_ENVS = frozenset(
    {
        "PATH",
        "HOME",
        "PWD",
        "USER",
        "SHELL",
        "IFS",
        "LINENO",
        "FUNCNAME",
        "BASH_SOURCE",
        "SHLVL",
        "OLDPWD",
        "UID",
        "EUID",
        "PIPESTATUS",
        "RANDOM",
        "SECONDS",
        "REPLY",
        "OPTIND",
        "OPTARG",
        "TERM",
        "LANG",
        "LC_ALL",
        "HOSTNAME",
    }
)


_SH_INFRA_CMDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("docker-compose", re.compile(r"\bdocker[\s-]+compose\b")),
    ("docker", re.compile(r"\bdocker\b")),
    ("pgbackrest", re.compile(r"\bpgbackrest\b")),
    ("psql", re.compile(r"\bpsql\b")),
    ("pg_dump", re.compile(r"\bpg_dump\b")),
    ("systemctl", re.compile(r"\bsystemctl\b")),
    ("rclone", re.compile(r"\brclone\b")),
    ("rsync", re.compile(r"\brsync\b")),
    ("curl", re.compile(r"\bcurl\b")),
    ("kubectl", re.compile(r"\bkubectl\b")),
    ("helm", re.compile(r"\bhelm\b")),
    ("terraform", re.compile(r"\bterraform\b")),
    ("nginx", re.compile(r"\bnginx\b")),
    ("redis-cli", re.compile(r"\bredis-cli\b")),
    ("crontab", re.compile(r"\bcrontab\b")),
    ("ssh", re.compile(r"\bssh\b")),
)


_COMPOSE_ONESHOT_HINTS = ("init", "migrate", "migration", "seed", "backup", "cli", "tool", "certbot")


def _is_ignored(rel: str) -> bool:
    """True when any path segment is an ignored directory."""
    parts = [p.lower() for p in rel.replace("\\", "/").split("/")]
    return any(p in _IGNORE_DIRS for p in parts)


@dataclass
class _IacState:
    """Mutable collection of IaC findings gathered while walking the project."""

    dockerfiles: list[dict[str, Any]] = field(default_factory=list)
    compose_services: list[dict[str, Any]] = field(default_factory=list)
    nginx_proxies: list[dict[str, Any]] = field(default_factory=list)
    ci_workflows: list[dict[str, Any]] = field(default_factory=list)
    terraform_resources: list[dict[str, Any]] = field(default_factory=list)
    k8s_workloads: list[dict[str, Any]] = field(default_factory=list)
    misconfigs: list[dict[str, Any]] = field(default_factory=list)
