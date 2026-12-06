"""Start run_server in a subprocess and verify SIGTERM / SIGINT exit cleanly (POSIX only)."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX signals")

_LAUNCH = """
import sys
from knowledge_portal.server import run_server
run_server(host="127.0.0.1", port=int(sys.argv[1]), template_dir=sys.argv[2], project_dir=sys.argv[3])
"""


def _read_until(sock: socket.socket, marker: bytes) -> bytes:
    buf = b""
    while marker not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    return buf


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def proc_factory(tmp_path: Path):
    tpl = tmp_path / "template"
    (tpl / "data").mkdir(parents=True)
    (tpl / "dashboard.html").write_text("<html>ok</html>", encoding="utf-8")
    started: list[subprocess.Popen] = []

    def start(**extra_env: str):
        port = _free_port()
        env = {**os.environ, "PORTAL_ACCESS_LOG": "0", "PORTAL_SHUTDOWN_TIMEOUT_S": "5", **extra_env}
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _LAUNCH, str(port), str(tpl), str(tmp_path)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )
        started.append(proc)
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1) as r:
                    if r.status == 200:
                        return proc, port
            except OSError:
                time.sleep(0.1)
        raise AssertionError("server did not start")

    yield start
    for p in started:
        if p.poll() is None:
            p.kill()
            p.wait(5)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_signal_exits_zero_and_closes_sse(proc_factory, sig):
    proc, port = proc_factory()
    sse = socket.create_connection(("127.0.0.1", port), timeout=5)
    sse.sendall(b"GET /api/live-events HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
    assert b"connected" in _read_until(sse, b"connected")
    t0 = time.monotonic()
    proc.send_signal(sig)
    assert proc.wait(timeout=15) == 0
    assert time.monotonic() - t0 < 8  # SSE loop (2s ticks) must not hold shutdown for its full 60s
    sse.settimeout(2)
    _read_until(sse, b"never-present")  # returns on EOF; raises socket.timeout if the stream were left hanging
    sse.close()
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)


def test_inflight_request_finishes_before_exit(proc_factory):
    proc, port = proc_factory()
    out: dict[str, object] = {}

    def slow_client() -> None:
        # An SSE stream is an in-flight request; it must receive its end-of-stream rather than a reset.
        s = socket.create_connection(("127.0.0.1", port), timeout=10)
        s.sendall(b"GET /api/live-events HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        buf = b""
        try:
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
        except OSError as exc:
            out["err"] = exc
        out["buf"] = buf
        s.close()

    th = threading.Thread(target=slow_client)
    th.start()
    time.sleep(0.5)
    proc.send_signal(signal.SIGTERM)
    th.join(15)
    assert proc.wait(timeout=15) == 0
    assert b"connected" in out.get("buf", b"")  # type: ignore[operator]
    assert "err" not in out


def test_healthz_json_from_subprocess(proc_factory):
    _proc, port = proc_factory()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as r:
        assert json.loads(r.read())["status"] == "ok"
