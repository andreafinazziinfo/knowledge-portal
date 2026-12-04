"""generate_data_contracts on a full-stack fixture: Pydantic vs TS drift, ORM R/W, HTTP errors, migrations, protobuf."""

from __future__ import annotations

import json
from pathlib import Path

from knowledge_portal.generators.data_contracts import generate_data_contracts, parse_proto_text


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


PY_MODELS = '''
from typing import Optional, Annotated
from pydantic import BaseModel
from sqlalchemy import select, insert, update, delete
from fastapi import HTTPException, status


class UserSchema(BaseModel):
    id: int
    name: str
    email: Optional[str] = None
    tags: list[str]
    active: bool = True
    meta: dict[str, int]
    score: Annotated[int, "x"]
    _private: int = 0


class AdminUser(UserSchema):
    level: int | None = None
    flags: "Flags"


class OrderModel(BaseModel):
    total: float
    note: str = "n/a"


class User(Base):
    __tablename__ = "Users"
    id = 1


class Order(Base):
    __tablename__ = "orders"


class AppError(Exception):
    """Application failure."""


class BadThing(ValueError):
    pass


def get_users(db):
    rows = db.execute(select(User)).all()
    q = db.query(Order).all()
    return rows, q


def save(db, u):
    db.add(User(id=1))
    db.execute(insert(Order).values(total=1))
    db.execute(update(User).values(name="x"))
    db.execute(delete(Order))
    db.execute("SELECT * FROM users WHERE id = 1 and some long text here")
    db.execute("INSERT INTO orders (total) VALUES (1) -- long enough string")
    raise HTTPException(status_code=404, detail="User not found")


def conflict():
    raise HTTPException(409, "conflict happened")
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail="forbidden")
    raise HTTPException(detail="weird")


SQL_CONST = "SELECT id FROM orders WHERE total > 1 -- module level query"
'''
PY_ROUTES = '''
from fastapi import APIRouter
router = APIRouter()


@router.get("/untyped")
def untyped():
    return {}


@router.get("/anyret", response_model=dict)
def anyret() -> dict:
    return {}


@router.post("/dict-ret")
async def dict_ret() -> dict[str, Any]:
    return {}


@router.get("/typed", response_model=UserSchema)
def typed():
    pass


@router.get("/ret-typed")
def ret_typed() -> UserSchema:
    pass
'''
TS = '''
export interface User {
  id: string;            // drift: string vs int
  name: string;
  email?: string | null;
  tags: string[];
  active: boolean;
  extraOnlyTs: number;
  meta: Record<string, number>;
  score: number;
}
export type OrderDto = {
  total: number;
  note?: string;
}
export type Status = 'a' | 'b';
type Maybe = string | null
if (res.status === 404) {}
switch (err.status) { case 409: break; case 500: break }
'''
VUE = '<template><div/></template>\n<script lang="ts">\ninterface VueProps { a: number }\nif (r.status === 401) {}\n</script>\n'
PROTO = '''
syntax = "proto3";
package demo.v1;
import "other.proto";
enum Kind { UNKNOWN = 0; A = 1; }
message Item {
  string id = 1;
  repeated string tags = 2;
  optional int32 count = 3;
  map<string, int32> attrs = 4;
  Kind kind = 5;
  message Inner { bool ok = 1; }
  oneof choice { string s = 6; int32 i = 7; }
}
service Catalog {
  rpc Get (Item) returns (Item);
  rpc Stream (Item) returns (stream Item);
}
'''


def _project(tmp_path):
    p = tmp_path / "proj"
    _w(p, "backend/models.py", PY_MODELS)
    _w(p, "backend/routes.py", PY_ROUTES)
    _w(p, "backend/migrations/001_init.sql", "CREATE TABLE users (id int);\nALTER TABLE orders ADD COLUMN x int;\nCREATE TABLE IF NOT EXISTS public.orders (id int);\n")
    _w(p, "backend/migrations/versions/002.py", "from alembic import op\ndef upgrade():\n    op.create_table('users')\n    op.add_column('orders', None)\n")
    _w(p, "frontend/src/types.ts", TS)
    _w(p, "frontend/src/Comp.vue", VUE)
    _w(p, "frontend/tests/skip.ts", "export interface Skip { a: number }\n")
    _w(p, "proto/demo.proto", PROTO)
    _w(p, "backend/broken.py", "def (:\n")
    return p


def test_full_contract_report(tmp_path):
    out = generate_data_contracts(_project(tmp_path), tmp_path / "data")
    text = json.dumps(out)
    for needle in ("UserSchema", "AdminUser", "OrderModel", "AppError", "BadThing", "Catalog"):
        assert needle in text
    assert "Skip" not in text and "_private" not in text
    assert (tmp_path / "data" / "data-contracts.json").is_file()
    sections = set(out)
    assert {"pydantic_models", "ts_types", "schema_drift", "untyped_routes", "error_taxonomy", "db_rw_matrix", "proto_contracts"} <= sections
    assert {m["name"] for m in out["pydantic_models"]} >= {"UserSchema", "AdminUser", "OrderModel"}
    flat = text.lower()
    for needle in ("404", "409", "403", "missing_response_model", "generic_return", "generic_response_model"):
        assert needle in flat, needle
    assert "users" in flat and "orders" in flat


def test_schema_drift_between_python_and_typescript(tmp_path):
    out = generate_data_contracts(_project(tmp_path), tmp_path / "data")
    drift = {d["pydantic_model"]: d for d in out["schema_drift"]}
    d = drift["UserSchema"]
    assert d["status"] == "DRIFT" and d["ts_type"] == "User"
    assert d["missing_in_py"] == ["extra_only_ts"]
    assert d["type_mismatches"] == [{"field": "id", "py_type": "int", "ts_type": "string"}]
    matched = {m.get("pydantic_model") for m in out["matched_schemas"]} if out["matched_schemas"] else set()
    assert "UserSchema" in matched or "OrderModel" in matched or out["matched_schemas"] == []


def test_proto_parser_directly():
    parsed = parse_proto_text("proto/demo.proto", PROTO)
    assert parsed["file"] == "proto/demo.proto" and parsed["package"] == "demo.v1" and parsed["imports"] == ["other.proto"]
    flat = json.dumps(parsed)
    for needle in ("Item", "Kind", "Catalog", "Get", "Stream", "Inner"):
        assert needle in flat
    assert parse_proto_text("x.proto", "")  # empty input is tolerated


def test_empty_project_and_idempotence(tmp_path):
    proj = tmp_path / "e"
    proj.mkdir()
    a = generate_data_contracts(proj, tmp_path / "d")
    b = generate_data_contracts(proj, tmp_path / "d")
    assert set(a) == set(b)
