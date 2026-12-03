from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.call_graph import generate_call_graph


# ── P1.1: Import-Aware Call Graph & Symbol-Level Dead Code ───────────────────
def test_p1_1_python_import_aware_and_dead_code(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    data = tmp_path / "data"
    (proj / "app").mkdir(parents=True)

    (proj / "app" / "helpers.py").write_text(
        """
__all__ = ["exported_util"]

def used_helper(x: int) -> int:
    return x + 1

def unused_orphan(x: int) -> int:
    return x * 2

def exported_util() -> str:
    return "ok"

def main() -> None:
    pass
""",
        encoding="utf-8",
    )
    (proj / "app" / "routes.py").write_text(
        """
from app.helpers import used_helper

class Router:
    def get(self, path):
        def dec(fn):
            return fn
        return dec

router = Router()

@router.get("/items")
def list_items():
    return used_helper(1)
""",
        encoding="utf-8",
    )

    res = generate_call_graph(proj, data)
    assert (data / "dead-code.json").exists()
    dc = res["dead_code"]
    dead_names = {s["symbol"] for s in dc["python_dead_symbols"]}
    assert "unused_orphan" in dead_names
    # Exclusions must hold
    assert "used_helper" not in dead_names
    assert "exported_util" not in dead_names
    assert "list_items" not in dead_names
    assert "main" not in dead_names


def test_p1_1_js_ts_vue_unused_exports_and_components(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    data = tmp_path / "data"
    (proj / "frontend" / "src" / "utils").mkdir(parents=True)
    (proj / "frontend" / "src" / "components").mkdir(parents=True)
    (proj / "frontend" / "src" / "views").mkdir(parents=True)

    (proj / "frontend" / "src" / "utils" / "math.ts").write_text(
        "export function usedFn(a: number) { return a; }\nexport const deadExport = 42;\n",
        encoding="utf-8",
    )
    (proj / "frontend" / "src" / "components" / "UsedCard.vue").write_text(
        "<template><div>ok</div></template>\n",
        encoding="utf-8",
    )
    (proj / "frontend" / "src" / "components" / "OrphanWidget.vue").write_text(
        "<template><div>orphan</div></template>\n",
        encoding="utf-8",
    )
    (proj / "frontend" / "src" / "views" / "HomeView.vue").write_text(
        "<script setup lang='ts'>\nimport { usedFn } from '../utils/math'\nimport UsedCard from '../components/UsedCard.vue'\n</script>\n<template><UsedCard /></template>\n",
        encoding="utf-8",
    )

    res = generate_call_graph(proj, data)
    dc = res["dead_code"]
    dead_js = {x["symbol"] for x in dc["js_unused_exports"]}
    dead_vue = {x["symbol"] for x in dc["vue_unused_components"]}
    assert "deadExport" in dead_js
    assert "usedFn" not in dead_js
    assert "OrphanWidget" in dead_vue
    assert "UsedCard" not in dead_vue
