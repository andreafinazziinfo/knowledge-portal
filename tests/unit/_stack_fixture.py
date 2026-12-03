"""A compact polyglot full-stack project (FastAPI + Celery + Redis + Vue + IaC + git history) built on demand."""

from __future__ import annotations

from pathlib import Path

from unit._helpers import _git

FILES: dict[str, str] = {
    "CODEOWNERS": "* @core\n/backend/ @be-team\n",
    "README.md": "# Stack\nSee docs.\n",
    "docs/adr/0001-use-fastapi.md": "# 1. Use FastAPI\n\nStatus: Accepted\nDate: 2024-01-02\n\n## Context\nbackend/app/main.py\n",
    "docs/adr/0002-use-celery.md": "# 2. Use Celery\n\nStatus: Proposed\nSupersedes ADR-0001\n\n## Decision\nUse Celery with Redis.\n",
    "docs/runbook.md": "# Runbook\n- [ ] restart worker\n- [ ] check redis\n",
    "backend/app/__init__.py": "",
    "backend/app/main.py": '''
"""FastAPI entrypoint."""
import asyncio
import signal
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, WebSocket
from fastapi.responses import StreamingResponse

from backend.app.cache import cache_user, publish_event, rc
from backend.app.models import Order, User
from backend.app.schemas import UserOut
from backend.app.tasks import send_email, sync_users


@asynccontextmanager
async def lifespan(app):
    yield


app = FastAPI(lifespan=lifespan)


def current_user():
    return User()


@app.get("/api/users", response_model=list[UserOut])
async def list_users(user=Depends(current_user)):
    """List users."""
    send_email.delay("x")
    return [cache_user(1)]


@app.post("/api/users")
def create_user(payload: UserOut):
    sync_users.apply_async(args=[1], queue="sync")
    publish_event("user.created", payload)
    if not payload:
        raise HTTPException(status_code=422, detail="bad")
    return payload


@app.get("/api/orders/{order_id}")
def get_order(order_id: int):
    return Order.query.get(order_id)


@app.websocket("/ws/live")
async def live(ws: WebSocket):
    await ws.accept()
    sub = rc.pubsub()
    sub.subscribe("events:user")
    while True:
        await asyncio.sleep(1)


@app.get("/api/stream")
async def stream():
    async def gen():
        yield "data: x\\n\\n"
    return StreamingResponse(gen(), media_type="text/event-stream")


signal.signal(signal.SIGTERM, lambda *a: None)
''',
    "backend/app/cache.py": '''
import redis

rc = redis.Redis()
PREFIX = "user:"
LOCK = "lock:sync"


def cache_user(uid):
    key = f"{PREFIX}{uid}"
    val = rc.get(key)
    if val is None:
        rc.setex(key, 60, "v")
        rc.hset("hash:users", uid, "v")
    with rc.lock(LOCK, timeout=30):
        rc.delete("tmp:" + str(uid))
    return val


def publish_event(channel, payload):
    rc.publish(f"events:{channel}", payload)
    rc.incr("counter:events")
''',
    "backend/app/tasks.py": '''
from celery import Celery, shared_task
from celery.schedules import crontab

celery_app = Celery("app")
celery_app.conf.beat_schedule = {
    "sync-nightly": {"task": "backend.app.tasks.sync_users", "schedule": crontab(hour=2, minute=0)},
    "email-digest": {"task": "backend.app.tasks.send_email", "schedule": 3600.0},
}


@celery_app.task(bind=True, queue="sync", rate_limit="10/m", max_retries=3, soft_time_limit=30, autoretry_for=(Exception,))
def sync_users(self, n):
    return n


@shared_task(name="email.send")
def send_email(to):
    celery_app.send_task("backend.app.tasks.sync_users", args=[1])
    return to
''',
    "backend/app/models.py": '''
from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    orders = relationship("Order")


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
''',
    "backend/app/schemas.py": "from pydantic import BaseModel\n\n\nclass UserOut(BaseModel):\n    id: int\n    name: str\n",
    "backend/app/client.py": '''
import logging
import requests

logger = logging.getLogger(__name__)


def fetch(url):
    logger.info(f"fetching {url}")
    try:
        return requests.get(url, timeout=3).json()
    except Exception:
        pass
''',
    "backend/migrations/versions/001_init.py": "from alembic import op\n\n\ndef upgrade():\n    op.create_table('users')\n    op.drop_table('legacy')\n",
    "backend/migrations/002_add.sql": "CREATE INDEX idx_o ON orders(user_id);\nALTER TABLE orders ADD COLUMN note TEXT NOT NULL;\n",
    "backend/tests/test_main.py": "from backend.app.main import create_user, list_users\n\n\ndef test_create_user():\n    assert create_user(None) is None\n\n\ndef test_list():\n    assert list_users\n",
    "frontend/package.json": '{"name":"fe","dependencies":{"vue":"^3","axios":"^1","pinia":"^2"},"devDependencies":{"vitest":"^1"}}',
    "frontend/src/api/users.ts": '''
import axios from "axios";
export interface UserOut { id: number; name: string }
export async function fetchUsers(): Promise<UserOut[]> {
  const r = await axios.get("/api/users");
  return r.data;
}
export async function createUser(u: UserOut) {
  return fetch("/api/users", { method: "POST", body: JSON.stringify(u) });
}
export function openLive() {
  return new WebSocket("ws://localhost/ws/live");
}
export function openStream() {
  return new EventSource("/api/stream");
}
''',
    "frontend/src/stores/users.ts": '''
import { defineStore } from "pinia";
import { fetchUsers } from "../api/users";
export const useUsersStore = defineStore("users", {
  state: () => ({ users: [] }),
  actions: { async load() { this.users = await fetchUsers(); } },
});
''',
    "frontend/src/views/UsersView.vue": '''
<template><div v-for="u in store.users" :key="u.id" v-html="u.name">{{ u.name }}</div></template>
<script setup lang="ts">
import { useUsersStore } from "../stores/users";
const store = useUsersStore();
store.load();
console.log("debug");
</script>
''',
    "frontend/nginx/default.conf": "server {\n  listen 80;\n  location /api/ { proxy_pass http://backend:8000; }\n  location / { root /usr/share/nginx/html; }\n}\n",
    "Dockerfile": "FROM python:latest\nCOPY . /app\nEXPOSE 8000\nCMD [\"uvicorn\", \"backend.app.main:app\"]\n",
    "docker-compose.yml": "services:\n  web:\n    build: .\n    privileged: true\n    ports:\n      - '8000:8000'\n    depends_on:\n      - redis\n    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n  redis:\n    image: redis:latest\n",
    "infra/main.tf": 'resource "aws_s3_bucket" "b" {\n  bucket = "x"\n  acl    = "public-read"\n}\nresource "aws_security_group" "sg" {\n  ingress { cidr_blocks = ["0.0.0.0/0"] }\n}\n',
    "k8s/deploy.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  template:\n    spec:\n      containers:\n        - name: web\n          image: web:latest\n          securityContext:\n            privileged: true\n",
    ".github/workflows/ci.yml": "name: CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - uses: some/action@main\n      - run: pytest\n",
    ".env.example": "DATABASE_URL=postgres://x\nREDIS_URL=redis://r\nUNUSED_VAR=1\n",
    "backend/config.py": "import os\nDB = os.environ['DATABASE_URL']\nR = os.getenv('REDIS_URL', 'x')\nS = os.getenv('SECRET_KEY')\n",
    "CLAUDE.md": "# Agent rules\nSee `backend/app/missing.py` and `docs/nope.md`.\n" + "word " * 3000,
    "reports/junit.xml": '<testsuite><testcase classname="backend.tests.test_main" name="test_create_user" time="0.1"/></testsuite>',
    "backend/coverage.xml": '<c><class filename="app/main.py" line-rate="0.7"/><class filename="app/cache.py" line-rate="0.2"/></c>',
    "ruff.json": '[{"code":"F401","filename":"backend/app/main.py","location":{"row":1},"message":"unused"}]',
}


def build_stack_project(root: Path, with_git: bool = True) -> Path:
    for rel, text in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if with_git:
        _git(root, "init", "-b", "main")
        _git(root, "config", "user.email", "alice@example.org")
        _git(root, "config", "user.name", "Alice")
        _git(root, "add", ".")
        _git(root, "commit", "-m", "feat: initial import")
        _git(root, "config", "user.name", "Bob")
        _git(root, "config", "user.email", "bob@example.org")
        (root / "backend/app/cache.py").write_text(FILES["backend/app/cache.py"] + "\n# touched\n", encoding="utf-8")
        _git(root, "commit", "-am", "fix: touch cache")
        _git(root, "checkout", "-b", "feat/stacked-a")
        (root / "backend/app/extra.py").write_text("def extra():\n    return 1\n", encoding="utf-8")
        _git(root, "add", ".")
        _git(root, "commit", "-m", "feat: extra")
        _git(root, "checkout", "-b", "feat/stacked-b")
        (root / "backend/app/extra2.py").write_text("def extra2():\n    return 2\n", encoding="utf-8")
        _git(root, "add", ".")
        _git(root, "commit", "-m", "feat: extra2")
        _git(root, "checkout", "main")
    return root
