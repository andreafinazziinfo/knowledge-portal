"""generate_api_catalog across FastAPI/Flask/Express/Go/OpenAPI sources, ignore rules and output files."""

from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.api_catalog import generate_api_catalog

FASTAPI = '''
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/api/v1/", tags=["Users"])


@router.get("/users", response_model=list[User])
async def list_users(current_user=Depends(get_user)):
    """List all users.

    More text."""


@router.post("items", tags=["Items"], dependencies=[Depends(auth)])
def create_item(x: int) -> Item:
    pass


@router.websocket("/ws")
async def sock(ws):
    pass


@router.get(path="/kw")
def kw(token: str = Depends(tok)):
    pass


@router.get("")
def empty():
    pass


@other.get("/skipped")
def skipped():
    pass


@router.delete("/x/{id}")
def public_delete(id: int):
    pass
'''
FLASK = '''
from flask import Flask, Blueprint
app = Flask(__name__)
bp = Blueprint("b", __name__, url_prefix="/bp")

@app.route("/home")
def home():
    return "x"

@app.route("/multi", methods=["GET", "POST"])
def multi():
    return "x"

@bp.route(rule="/r", methods=("PUT",))
def r():
    return "x"
'''
JS = '''
app.get("/js/ping", (req, res) => res.send("ok"));
router.post('/js/login', authGuard, handler);
server.delete(`/js/x`, verifyJwt, h);
fastify.put("/js/y", h);
'''
GO = '''
mux.HandleFunc("/go/health", h)
r.GET("/go/users", h)
e.POST("/go/users", h)
'''
OPENAPI = {"openapi": "3.0.0", "paths": {
    "/oa/pets": {"get": {"summary": "List pets", "operationId": "listPets", "tags": ["Pets"]},
                  "post": {"security": [{"x": []}]}, "parameters": []},
    "/api/v1/users": {"get": {}},
    "/bad": "nope",
}}


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _catalog(tmp_path):
    proj = tmp_path / "proj"
    _w(proj, "backend/routes.py", FASTAPI)
    _w(proj, "backend/flask_app.py", FLASK)
    _w(proj, "web/server.js", JS)
    _w(proj, "web/types.d.ts", 'app.get("/ignored", x)')
    _w(proj, "web/app.min.js", 'app.get("/ignored2", x)')
    _w(proj, "svc/main.go", GO)
    _w(proj, "tests/test_routes.py", FASTAPI)
    _w(proj, "node_modules/x/index.js", JS)
    _w(proj, "frozen/old.py", FASTAPI)
    _w(proj, "backend/broken.py", "def (:\n")
    _w(proj, "docs/openapi.json", json.dumps(OPENAPI))
    return generate_api_catalog(proj, tmp_path / "data"), tmp_path / "data"


def test_routes_extracted_from_all_frameworks(tmp_path):
    cat, data = _catalog(tmp_path)
    eps = {(e["method"], e["path"]): e for e in cat["endpoints"]}
    assert eps[("GET", "/api/v1/users")]["auth"] == "Protected"
    assert eps[("GET", "/api/v1/users")]["summary"] == "List all users."
    assert eps[("GET", "/api/v1/users")]["response_model"] == "list[User]"
    assert eps[("POST", "/api/v1/items")]["tag"] == "Items" and eps[("POST", "/api/v1/items")]["auth"] == "Protected"
    assert eps[("WS", "/api/v1/ws")]["framework"] == "Python"
    assert eps[("GET", "/api/v1/kw")]["auth"] == "Protected"
    assert eps[("DELETE", "/api/v1/x/{id}")]["auth"] == "Public"
    assert ("GET", "/skipped") not in eps
    assert {("GET", "/bp/home"), ("GET", "/bp/multi"), ("POST", "/bp/multi"), ("PUT", "/bp/r")}  # file-level url_prefix applies <= set(eps)
    assert eps[("POST", "/js/login")]["auth"] == "Protected" and eps[("GET", "/js/ping")]["auth"] == "Public"
    assert eps[("DELETE", "/js/x")]["framework"] == "Node/TS"
    assert eps[("GET", "/go/health")]["framework"] == "Go"
    assert eps[("POST", "/go/users")]["framework"] == "Go"
    assert not any(p.startswith("/ignored") for _, p in eps)
    assert all("tests/" not in e["file"] and "frozen" not in e["file"] and "node_modules" not in e["file"] for e in cat["endpoints"])


def test_openapi_ingestion_and_summary(tmp_path):
    cat, data = _catalog(tmp_path)
    oa = [e for e in cat["endpoints"] if e["framework"] == "OpenAPI"]
    assert {(e["method"], e["path"]) for e in oa} == {("GET", "/oa/pets"), ("POST", "/oa/pets")}
    pets = {e["method"]: e for e in oa}
    assert pets["GET"]["tag"] == "Pets" and pets["GET"]["handler"] == "listPets" and pets["POST"]["auth"] == "Protected"
    s = cat["summary"]
    assert s["total_endpoints"] == len(cat["endpoints"])
    assert s["protected_endpoints"] + s["public_endpoints"] == s["total_endpoints"]
    assert sum(s["by_method"].values()) == s["total_endpoints"]
    keys = [(e["tag"], e["path"], e["method"]) for e in cat["endpoints"]]
    assert keys == sorted(keys)


def test_outputs_written(tmp_path):
    cat, data = _catalog(tmp_path)
    on_disk = json.loads((data / "api-catalog.json").read_text(encoding="utf-8"))
    assert on_disk["summary"] == cat["summary"]
    assert (data / "api_catalog.js").is_file()


def test_empty_project(tmp_path):
    proj = tmp_path / "empty"
    proj.mkdir()
    cat = generate_api_catalog(proj, tmp_path / "d")
    assert cat["summary"]["total_endpoints"] == 0 and cat["tags"] == []
