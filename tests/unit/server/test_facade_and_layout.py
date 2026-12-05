"""The server facade keeps the old import surface; the http package stays small and consistent."""

import importlib
import json
import pkgutil
import warnings
from pathlib import Path

import pytest

import knowledge_portal.http as http_pkg
from knowledge_portal import server

PUBLIC_NAMES = {"run_server", "iter_routes"}
PKG_DIR = Path(http_pkg.__file__).parent

HISTORICAL_NAMES = [
    "PortalRequestHandler", "BadRequest", "run_server", "get_engine", "invalidate_engine_cache", "safe_resolve_under",
    "safe_resolve_text_file", "is_text_file_allowed", "resolve_startup_token", "get_template_dir", "PORTAL_CSP",
    "MAX_FILE_BYTES", "MAX_POST_BYTES", "MAX_SSE_CLIENTS", "DEFAULT_RATE_LIMIT", "_GET_ROUTES", "_POST_ROUTES",
    "_PROBE_ROUTES", "_ENGINE_GET", "_qint", "_clamp_int", "_s", "_i", "_b", "_P", "_part_violations", "_split_host",
    "_is_public_read", "_require_auth_mode", "_compute_graph_stats", "_data_fingerprint", "_ENGINE_TTL_SEC",
    "_SSE_SLOTS", "_SHUTDOWN", "_LIMITER_STATE", "_READY_CACHE", "_PortalServer", "_graceful_stop",
    "_install_signal_handlers", "_shutdown_timeout", "_sample_cpu_pct", "_SERVER_START_TIME",
]


@pytest.mark.parametrize("name", HISTORICAL_NAMES)
def test_facade_exports_historical_name(name):
    if name in PUBLIC_NAMES:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert hasattr(server, name)
        assert name in server.__all__
    else:
        vars(server).pop(name, None)  # a name assigned by an earlier test (patching) is no longer lazy
        with pytest.warns(DeprecationWarning, match=rf"knowledge_portal\.server\.{name} is deprecated.*2\.0") as rec:
            assert hasattr(server, name)
        assert rec[0].filename == __file__  # attributed to the importing code (stacklevel=2)


def test_public_api_is_the_only_star_export():
    assert sorted(server.__all__) == ["iter_routes", "run_server"]


def test_importing_the_facade_module_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        importlib.reload(server)
        from knowledge_portal.server import iter_routes, run_server  # noqa: F401


def test_http_modules_are_under_500_lines():
    for info in pkgutil.iter_modules(http_pkg.__path__):
        lines = (PKG_DIR / f"{info.name}.py").read_text(encoding="utf-8").count("\n")
        assert lines < 500, f"{info.name} has {lines} lines"
        importlib.import_module(f"knowledge_portal.http.{info.name}")


def test_iter_routes_lists_every_registered_route():
    routes = list(server.iter_routes())
    assert len(routes) == len({(m, p) for m, p, _ in routes})
    from knowledge_portal.http.routes_api import _GET_ROUTES
    from knowledge_portal.http.routes_post import _POST_ROUTES

    assert {("GET", p) for p in _GET_ROUTES} <= {(m, p) for m, p, _ in routes}
    assert {("POST", p) for p in _POST_ROUTES} == {(m, p) for m, p, _ in routes if m == "POST"}
    assert ("GET", "/healthz") in {(m, p) for m, p, _ in routes}
    assert all(callable(h) for _, _, h in routes)


def test_facade_assignment_reaches_the_owning_module(monkeypatch):
    from knowledge_portal.http import engine_cache

    with pytest.warns(DeprecationWarning):
        monkeypatch.setattr(server, "_ENGINE_TTL_SEC", 123.0)
    assert engine_cache._ENGINE_TTL_SEC == 123.0
    monkeypatch.undo()
    assert engine_cache._ENGINE_TTL_SEC != 123.0


def test_access_log_is_json_on_stdout_and_can_be_disabled(monkeypatch, capsys):
    from knowledge_portal.http.logs import log_access

    monkeypatch.setenv("PORTAL_ACCESS_LOG", "1")
    log_access("127.0.0.1", "GET", "/x", "hello")
    entry = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert entry["client"] == "127.0.0.1" and entry["method"] == "GET" and entry["path"] == "/x"
    monkeypatch.setenv("PORTAL_ACCESS_LOG", "0")
    log_access("127.0.0.1", "GET", "/y", "quiet")
    assert capsys.readouterr().out == ""


def test_error_log_is_json_on_stderr(capsys):
    from knowledge_portal.http.logs import log_error

    log_error("GET", "/boom", ValueError("kaput"))
    entry = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert entry["level"] == "error" and entry["error"] == "ValueError: kaput"
