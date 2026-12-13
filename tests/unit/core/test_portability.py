"""Cross-platform regressions that can be exercised on any OS (Windows / macOS behaviour is simulated)."""

from __future__ import annotations

import io
import os
import signal
import sys
from pathlib import PureWindowsPath

import pytest

from knowledge_portal.codemode import pool as cm_pool
from knowledge_portal.core import freshness
from knowledge_portal.mcp import transport


def test_cpu_limit_exit_detection_without_sigxcpu(monkeypatch):
    """Windows has no SIGXCPU: the check must answer False instead of raising AttributeError."""
    monkeypatch.delattr(signal, "SIGXCPU", raising=False)
    assert cm_pool._is_cpu_limit_exit(-9) is False
    assert cm_pool._is_cpu_limit_exit(None) is False


@pytest.mark.skipif(not hasattr(signal, "SIGXCPU"), reason="needs SIGXCPU")
def test_cpu_limit_exit_detection_with_sigxcpu():
    assert cm_pool._is_cpu_limit_exit(-int(signal.SIGXCPU)) is True
    assert cm_pool._is_cpu_limit_exit(0) is False


def test_pool_start_method_never_fork():
    assert cm_pool._pool_start_method() in ("forkserver", "spawn")


def test_pool_start_method_is_spawn_on_windows(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    assert cm_pool._pool_start_method() == "spawn"


def test_mcp_stdio_forces_utf8_and_lf(monkeypatch):
    """Windows pipes default to the ANSI code page and CRLF: MCP stdio must be UTF-8 with bare LF."""
    raw_in, raw_out = io.BytesIO("x \u00e0\u2192\n".encode()), io.BytesIO()
    fake_in = io.TextIOWrapper(raw_in, encoding="cp1252", errors="strict", newline=None)
    fake_out = io.TextIOWrapper(raw_out, encoding="cp1252", newline="\r\n")
    monkeypatch.setattr(sys, "stdin", fake_in)
    monkeypatch.setattr(sys, "stdout", fake_out)
    transport._configure_stdio()
    assert sys.stdin.encoding == "utf-8"
    assert sys.stdout.encoding == "utf-8"
    sys.stdout.write("x\u2192\n")
    sys.stdout.flush()
    assert raw_out.getvalue() == "x\u2192\n".encode()


def test_atomic_write_is_lf_only_and_utf8(tmp_path):
    target = tmp_path / "out.txt"
    freshness.atomic_write_text(target, "a\nb \u00e9\n")
    assert target.read_bytes() == "a\nb \u00e9\n".encode()


def test_replace_retries_permission_error_on_windows(monkeypatch, tmp_path):
    calls = {"n": 0}
    real = os.replace

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("sharing violation")
        real(src, dst)

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(freshness.time, "sleep", lambda _s: None)
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_text("1", encoding="utf-8")
    freshness._replace_with_retry(src, dst)
    assert dst.read_text(encoding="utf-8") == "1" and calls["n"] == 3


def test_windows_relative_paths_serialise_with_forward_slashes():
    """The convention used across the scanners: str(relative_to).replace('\\\\', '/') yields POSIX-style keys."""
    rel = PureWindowsPath(r"C:\proj\pkg\mod.py").relative_to(PureWindowsPath("C:/proj"))
    assert str(rel).replace("\\", "/") == "pkg/mod.py"
    assert rel.as_posix() == "pkg/mod.py"


def test_git_helpers_decode_output_as_utf8():
    """Library subprocess calls must not depend on the locale code page (cp1252 on Windows)."""
    import inspect

    from knowledge_portal.generators import git_dag
    from knowledge_portal.mcp_tools import gitrun

    for mod in (git_dag, gitrun, freshness):
        src = inspect.getsource(mod)
        assert 'encoding="utf-8"' in src, mod.__name__
