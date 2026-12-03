from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.api_catalog import generate_api_catalog


def test_api_catalog_polyglot_extraction_and_p4_gate(tmp_path: Path):
    repo = tmp_path / "poly_api"
    data_dir = tmp_path / "data"
    (repo / "backend" / "api").mkdir(parents=True)
    (repo / "node_svc").mkdir(parents=True)
    (repo / "go_svc").mkdir(parents=True)
    (repo / "core" / "frozen").mkdir(parents=True)

    (repo / "backend" / "api" / "items.py").write_text(
        '''router = APIRouter(prefix="/api/v1", tags=["Items"])

@router.get("/items")
def list_items():
    """List all items."""
    return []

@router.post("/items", response_model=ItemOut)
def create_item(user=Depends(get_current_user)):
    """Create a new item."""
    return {}
''',
        encoding="utf-8",
    )
    (repo / "node_svc" / "server.js").write_text(
        'app.get("/js/ping", (req, res) => res.send("pong"));\nrouter.delete("/js/items/:id", authGuard, delItem);\n',
        encoding="utf-8",
    )
    (repo / "go_svc" / "main.go").write_text(
        'package main\nfunc main() { r.GET("/go/status", statusHandler) }\n',
        encoding="utf-8",
    )
    (repo / "core" / "frozen" / "secret_routes.py").write_text(
        '@app.post("/secret")\ndef secret(): pass\n',
        encoding="utf-8",
    )

    cat = generate_api_catalog(repo, data_dir)
    assert cat["summary"]["total_endpoints"] == 5
    paths = {(e["method"], e["path"]) for e in cat["endpoints"]}
    assert ("GET", "/api/v1/items") in paths
    assert ("POST", "/api/v1/items") in paths
    assert ("GET", "/js/ping") in paths
    assert ("DELETE", "/js/items/:id") in paths
    assert ("GET", "/go/status") in paths
    assert all("frozen" not in e["file"] for e in cat["endpoints"])

    post_ep = next(e for e in cat["endpoints"] if e["method"] == "POST" and e["path"] == "/api/v1/items")
    assert post_ep["auth"] == "Protected"
    assert post_ep["response_model"] == "ItemOut"
    assert cat["openapi"]["openapi"] == "3.1.0"
    assert (data_dir / "api-catalog.json").exists()
    assert (data_dir / "api_catalog.js").exists()
