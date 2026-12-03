from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.frontend_hygiene import analyze_frontend_hygiene


# ── P2.1: Frontend Architecture, Bundle & a11y Hygiene ───────────────────────
def test_p2_1_frontend_hygiene_and_a11y(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    (proj / "frontend" / "src" / "router").mkdir(parents=True)
    (proj / "frontend" / "src" / "stores").mkdir(parents=True)
    (proj / "frontend" / "src" / "components").mkdir(parents=True)
    (proj / "frontend" / "dist" / "assets").mkdir(parents=True)

    (proj / "frontend" / "src" / "router" / "index.ts").write_text(
        """
import HomeView from '../views/HomeView.vue'
export const routes = [
  { path: '/', component: HomeView },
  { path: '/about', component: () => import('../views/AboutView.vue') },
]
""",
        encoding="utf-8",
    )
    # God store (>360 LOC)
    store_lines = ["import { ref, computed } from 'vue'"] + [f"const s{i} = ref({i})" for i in range(25)] + ["// pad"] * 350
    (proj / "frontend" / "src" / "stores" / "mega.ts").write_text("\n".join(store_lines), encoding="utf-8")

    # a11y issues
    (proj / "frontend" / "src" / "components" / "BadA11y.vue").write_text(
        """<template>
  <img src="/logo.png" />
  <div @click="openModal">Click me</div>
  <input type="text" v-model="query" />
  <img src="/ok.png" alt="Logo" />
</template>
""",
        encoding="utf-8",
    )
    # Oversized bundle chunk (>500 KB)
    (proj / "frontend" / "dist" / "assets" / "vendor.js").write_bytes(b"a" * (520 * 1024))

    res = analyze_frontend_hygiene(proj)
    rules = {f["rule"] for f in res["findings"]}
    assert "FE_EAGER_ROUTE_IMPORT" in rules
    assert "FE_GOD_STORE" in rules
    assert "A11Y_IMG_MISSING_ALT" in rules
    assert "A11Y_CLICKABLE_DIV_NO_ROLE" in rules
    assert "A11Y_INPUT_MISSING_LABEL" in rules
    assert "FE_LARGE_BUNDLE_CHUNK" in rules
    assert res["summary"]["lazy_route_coverage_pct"] == 50.0
    assert res["bundle_stats"]["available"] is True
