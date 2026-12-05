from knowledge_portal.http.handler import PortalRequestHandler
from unit._helpers import REPO_ROOT, read_view_source


def test_wasm_mime_registered():
    assert PortalRequestHandler.extensions_map.get(".wasm") == "application/wasm"


def test_perspective_offline_bundle_present():
    repo_root = REPO_ROOT
    vendor = repo_root / "template" / "vendor" / "perspective"
    expected = [
        vendor / "client" / "dist" / "cdn" / "perspective.js",
        vendor / "client" / "dist" / "wasm" / "perspective-js.wasm",
        vendor / "server" / "dist" / "wasm" / "perspective-server.wasm",
        vendor / "viewer" / "dist" / "cdn" / "perspective-viewer.js",
        vendor / "viewer" / "dist" / "wasm" / "perspective-viewer.wasm",
        vendor / "viewer" / "dist" / "css" / "pro-dark.css",
        vendor / "viewer-datagrid" / "dist" / "cdn" / "perspective-viewer-datagrid.js",
        vendor / "viewer-d3fc" / "dist" / "cdn" / "perspective-viewer-d3fc.js",
    ]
    for p in expected:
        assert p.is_file(), f"Missing Perspective offline asset: {p}"


def test_data_explorer_view_is_airgapped():
    repo_root = REPO_ROOT
    explorer = repo_root / "template" / "views" / "data-explorer.html"
    assert explorer.is_file()
    txt = read_view_source(explorer)
    assert "https://" not in txt and "http://" not in txt
    # the module lives in views/js/, so the vendored bundle is two levels up
    assert "../../vendor/perspective/client/dist/cdn/perspective.js" in txt
