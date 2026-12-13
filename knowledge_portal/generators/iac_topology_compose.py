"""docker-compose service parser for the IaC topology."""

from __future__ import annotations

import re
from typing import Any

from knowledge_portal.generators.iac_topology_consts import (
    _COMPOSE_ONESHOT_HINTS,
    _IacState,
)


class _ComposeParser:
    """Line-oriented parser for docker-compose files that records services and misconfigurations."""

    def __init__(self, st: _IacState, rel: str) -> None:
        self.st = st
        self.rel = rel
        self.in_svc = False
        self.cur: dict[str, Any] | None = None
        self.cur_line = 1
        self.has_healthcheck = False
        self.in_ports = False
        self.in_deps = False
        self.in_vols = False

    def finalize(self) -> None:
        """Flush the service being parsed into the state."""
        svc = self.cur
        if not svc:
            return
        self.st.compose_services.append(svc)
        sname_low = str(svc.get("name", "")).lower()
        if not self.has_healthcheck and not any(h in sname_low for h in _COMPOSE_ONESHOT_HINTS):
            self.st.misconfigs.append(
                {
                    "severity": "LOW",
                    "rule": "COMPOSE_NO_HEALTHCHECK",
                    "file": self.rel,
                    "line": self.cur_line,
                    "detail": f"Service `{svc['name']}` has no `healthcheck:` directive defined.",
                    "remediation": "Add a `healthcheck:` block so orchestrators can detect unhealthy containers.",
                }
            )

    def _flag(self, severity: str, rule: str, lineno: int, detail: str, remediation: str) -> None:
        """Record one compose misconfiguration."""
        self.st.misconfigs.append(
            {
                "severity": severity,
                "rule": rule,
                "file": self.rel,
                "line": lineno,
                "detail": detail,
                "remediation": remediation,
            }
        )

    def _service_property(self, s: str, lineno: int) -> None:
        """Handle a ``key: value`` line inside a service block."""
        cur = self.cur
        if cur is None:
            return
        self.in_ports = s == "ports:"
        self.in_deps = s == "depends_on:"
        self.in_vols = s == "volumes:"
        if s.startswith("image:"):
            cur["image"] = s.split(":", 1)[1].strip().strip("\"'")
        elif s.startswith("healthcheck:"):
            self.has_healthcheck = True
        elif re.match(r"^privileged\s*:\s*true\b", s, re.IGNORECASE):
            self._flag(
                "CRITICAL",
                "COMPOSE_PRIVILEGED",
                lineno,
                f"Service `{cur['name']}` runs with `privileged: true` (full host root capabilities).",
                "Remove `privileged: true` and grant only specific Linux capabilities via `cap_add`.",
            )
        elif re.match(r"^network_mode\s*:\s*[\"']?host[\"']?\b", s, re.IGNORECASE):
            self._flag(
                "MEDIUM",
                "COMPOSE_HOST_NETWORK",
                lineno,
                f"Service `{cur['name']}` uses `network_mode: host` (bypasses container network isolation).",
                "Use a dedicated bridge network with explicit port mappings instead of host networking.",
            )

    def _list_item(self, s: str, lineno: int) -> None:
        """Handle a ``- item`` line (ports, depends_on, volumes) inside a service block."""
        cur = self.cur
        if cur is None:
            return
        val = s[2:].strip().strip("\"'")
        if self.in_ports:
            cur["ports"].append(val)
        elif self.in_deps:
            cur["depends_on"].append(val)
        elif self.in_vols and "/var/run/docker.sock" in val:
            self._flag(
                "HIGH",
                "COMPOSE_DOCKER_SOCK",
                lineno,
                f"Service `{cur['name']}` mounts `/var/run/docker.sock` (container escape / host root risk).",
                "Avoid mounting docker.sock directly or proxy read-only calls through a restricted socket proxy.",
            )

    def feed(self, lineno: int, ln: str) -> None:
        """Consume one compose file line."""
        s = ln.strip()
        if not s or s.startswith("#"):
            return
        indent = len(ln) - len(ln.lstrip(" "))
        if indent == 0 and s == "services:":
            self.in_svc = True
            return
        if indent == 0 and s.endswith(":"):
            self.finalize()
            self.in_svc = False
            self.cur = None
            return
        if self.in_svc and indent == 2 and s.endswith(":"):
            self.finalize()
            self.cur = {"name": s[:-1], "image": "build", "ports": [], "depends_on": [], "file": self.rel}
            self.cur_line = lineno
            self.has_healthcheck = False
            self.in_ports = self.in_deps = self.in_vols = False
        elif self.in_svc and self.cur and indent == 4:
            self._service_property(s, lineno)
        elif self.in_svc and self.cur and indent >= 6 and s.startswith("- "):
            self._list_item(s, lineno)
