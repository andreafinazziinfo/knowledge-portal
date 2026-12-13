"""JS / TS / Vue runtime antipattern detector (ADR-080 P0.2, stdlib regex/structural)."""

from __future__ import annotations

import re
from typing import Any

# JS / TS / Vue Runtime Antipatterns (ADR-080 P0.2, 100% stdlib)
_VUE_TEMPLATE_RE = re.compile(r"<template[^>]*>(.*?)</template>", re.IGNORECASE | re.DOTALL)


_VUE_VFOR_TAG_RE = re.compile(r"<[a-zA-Z][a-zA-Z0-9_-]*\b[^>]*\bv-for\s*=[^>]*>", re.DOTALL)


_VUE_KEY_ATTR_RE = re.compile(r"(?::key|v-bind:key)\s*=", re.IGNORECASE)


_VUE_PROP_MUTATION_RE = re.compile(
    r"\bprops\.[a-zA-Z_$][a-zA-Z0-9_$]*(?:\s*(?:=(?!=)|\+=|-=|\*=|/=)|\.(?:push|pop|splice|shift|unshift|sort|reverse)\s*\()"
)


_JS_SET_INTERVAL_RE = re.compile(r"\bsetInterval\s*\(")


_JS_ADD_LISTENER_RE = re.compile(r"\b(?:window|document)\.addEventListener\s*\(")


_TS_FLOATING_PROMISE_RE = re.compile(
    r"^\s*(?:fetch|axios\.(?:get|post|put|patch|delete|request)|api\.(?:get|post|put|patch|delete|request))\s*\("
)


def _line_has_ignore(lines: list[str], lineno: int) -> bool:
    """True when the 1-based source line carries a ``nosec`` / ``eslint-disable`` marker."""
    if 1 <= lineno <= len(lines):
        ln = lines[lineno - 1]
        return "nosec" in ln or "eslint-disable" in ln
    return False


def _vfor_without_key(rel: str, src: str, lines: list[str]) -> list[dict[str, Any]]:
    """Vue template: ``v-for`` without ``:key`` / ``v-bind:key``."""
    findings: list[dict[str, Any]] = []
    for tmpl_m in _VUE_TEMPLATE_RE.finditer(src):
        tmpl_start_line = src[: tmpl_m.start()].count("\n") + 1
        tmpl_body = tmpl_m.group(1)
        for tag_m in _VUE_VFOR_TAG_RE.finditer(tmpl_body):
            tag_txt = tag_m.group(0)
            if not _VUE_KEY_ATTR_RE.search(tag_txt):
                lineno = tmpl_start_line + tmpl_body[: tag_m.start()].count("\n")
                if not _line_has_ignore(lines, lineno):
                    findings.append(
                        {
                            "language": "vue",
                            "severity": "HIGH",
                            "rule": "VUE_VFOR_NO_KEY",
                            "path": rel,
                            "line": lineno,
                            "detail": "`v-for` directive used without `:key` attribute.",
                            "remediation": 'Add a stable `:key="item.id"` to the `v-for` element to prevent DOM patching bugs.',
                        }
                    )
    return findings


def _line_level_findings(rel: str, lines: list[str], ext: str) -> list[dict[str, Any]]:
    """Direct prop mutation & floating promises (line-level)."""
    findings: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith(("//", "/*", "*")) or _line_has_ignore(lines, lineno):
            continue
        if _VUE_PROP_MUTATION_RE.search(s):
            findings.append(
                {
                    "language": "vue" if ext == ".vue" else "ts",
                    "severity": "HIGH",
                    "rule": "VUE_PROP_MUTATION",
                    "path": rel,
                    "line": lineno,
                    "detail": "Direct mutation of `props.*` detected.",
                    "remediation": "Emit an event (`emit('update:...')`) or clone into local reactive state instead of mutating props.",
                }
            )
        if _TS_FLOATING_PROMISE_RE.search(line):
            # Check if chained with .then / .catch on this or next line
            next_ln = lines[lineno].strip() if lineno < len(lines) else ""
            if not any(
                tok in s for tok in (".then(", ".catch(", ".finally(", "await ", "return ", "void ")
            ) and not next_ln.startswith((".then(", ".catch(")):
                findings.append(
                    {
                        "language": "vue" if ext == ".vue" else "ts",
                        "severity": "MEDIUM",
                        "rule": "TS_FLOATING_PROMISE",
                        "path": rel,
                        "line": lineno,
                        "detail": f"Unhandled async call without `await` or `.catch()`: `{s[:65]}`",
                        "remediation": "Await the Promise inside `try/catch` or attach `.catch(...)` to prevent unhandled rejections.",
                    }
                )
    return findings


def _first_leak(
    rx: re.Pattern[str], rel: str, lines: list[str], ext: str, detail: str, remediation: str
) -> list[dict[str, Any]]:
    """Finding for the first non-comment, non-ignored line matching ``rx`` (empty when there is none)."""
    for lineno, line in enumerate(lines, 1):
        if rx.search(line) and not line.strip().startswith("//") and not _line_has_ignore(lines, lineno):
            return [
                {
                    "language": "vue" if ext == ".vue" else "ts",
                    "severity": "HIGH",
                    "rule": "JS_LEAKED_LISTENER_OR_TIMER",
                    "path": rel,
                    "line": lineno,
                    "detail": detail,
                    "remediation": remediation,
                }
            ]
    return []


def _leak_findings(rel: str, src: str, lines: list[str], ext: str) -> list[dict[str, Any]]:
    """Leaked timers / global event listeners without cleanup."""
    findings: list[dict[str, Any]] = []
    has_unmount = any(
        k in src for k in ("onUnmounted", "onBeforeUnmount", "beforeUnmount", "unmounted", "componentWillUnmount")
    )
    if _JS_SET_INTERVAL_RE.search(src) and "clearInterval" not in src and not has_unmount:
        findings += _first_leak(
            _JS_SET_INTERVAL_RE,
            rel,
            lines,
            ext,
            "`setInterval()` registered without `clearInterval()` or unmount cleanup.",
            "Store the timer ID and call `clearInterval(id)` inside `onUnmounted()`.",
        )
    if _JS_ADD_LISTENER_RE.search(src) and "removeEventListener" not in src and not has_unmount:
        findings += _first_leak(
            _JS_ADD_LISTENER_RE,
            rel,
            lines,
            ext,
            "Global `addEventListener()` registered without `removeEventListener()` or unmount cleanup.",
            "Remove the listener in `onUnmounted()` to prevent memory leaks across route transitions.",
        )
    return findings


def _scan_js_vue_antipatterns(rel: str, src: str, ext: str) -> list[dict[str, Any]]:
    """Stdlib regex/structural detector for JS/TS/Vue runtime bugs (ADR-080 P0.2)."""
    lines = src.splitlines()
    findings: list[dict[str, Any]] = []
    if ext == ".vue":
        findings += _vfor_without_key(rel, src, lines)
    findings += _line_level_findings(rel, lines, ext)
    findings += _leak_findings(rel, src, lines, ext)
    return findings
