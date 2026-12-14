from __future__ import annotations

import json
from pathlib import Path


def test_health_engine_v4_all_eight_checks_and_p4_gate(tmp_path: Path):
    from knowledge_portal.generators.audit.health_v4 import analyze_health_v4

    repo = tmp_path / "v4_repo"
    data_dir = tmp_path / "data"
    (repo / "backend" / "api").mkdir(parents=True)
    (repo / "frontend").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "core" / "frozen").mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (data_dir / "db-schema.json").write_text(
        json.dumps({"tables": [{"name": "orders", "columns": [{"name": "id", "pk": True}]}, {"name": "unused_legacy_tbl", "columns": [{"name": "id", "pk": True}]}]}),
        encoding="utf-8",
    )
    (repo / "backend" / "api" / "orders.py").write_text(
        '''import time
import requests

allow_origins = ["*"]

@router.get("/health")
def health_check():
    return {"ok": True}

@router.post("/orders")
async def create_order(oid: str, cursor, db, items):
    print("debug order")
    time.sleep(1)
    requests.get("https://api.example.com", verify=False)
    cursor.execute(f"SELECT id FROM orders WHERE id = {oid}")
    q = "SELECT id, name FROM orders"
    for it in items:
        db.execute("SELECT id FROM orders WHERE id = ?", (it,))
    try:
        return q
    except:
        pass
''',
        encoding="utf-8",
    )
    (repo / "frontend" / "app.vue").write_text(
        '<template><div v-html="raw"></div></template><script>console.log("dbg")</script>\n',
        encoding="utf-8",
    )
    (repo / "tests" / "test_orders.py").write_text(
        '''import time
import pytest

@pytest.mark.skip(reason="wip")
def test_skipped():
    assert True

def test_no_assert():
    time.sleep(0.01)
    x = 1 + 1
''',
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndependencies = ["requests>=2.31", "pydantic==2.5.0"]\n',
        encoding="utf-8",
    )
    (repo / "poetry.lock").write_text("# lock\n", encoding="utf-8")
    # P4 Gate: frozen/ must be completely ignored
    fake_tok = "AKIA" + "IOSFODNN7EXAMPLE"
    (repo / "core" / "frozen" / "secret.py").write_text(
        f'AWS_KEY = "{fake_tok}"\ntry:\n    pass\nexcept:\n    pass\n',
        encoding="utf-8",
    )
    (repo / "llms.txt").write_text("# Demo\n", encoding="utf-8")

    res = analyze_health_v4(
        repo,
        data_dir=data_dir,
        complexity={"top_complex_files": [{"path": "backend/api/orders.py", "mccabe": 32, "loc": 50}]},
        git_crime_scene={
            "available": True,
            "hotspots": [{"path": "backend/api/orders.py", "commits": 8, "lines_churned": 220, "authors": 1, "hotspot_score": 43.2}],
            "temporal_coupling": [{"file_a": "backend/api/orders.py", "file_b": "frontend/app.vue", "co_changes": 4}],
        },
        coverage={"available": True, "overall_pct": 40.0, "lowest_covered": [{"path": "backend/api/orders.py", "coverage_pct": 10.0}]},
    )

    # 1. CodeScene Risk Matrix
    assert len(res["codescene_risk"]["top_risks"]) == 1
    assert res["codescene_risk"]["top_risks"][0]["risk_score"] > 10.0
    assert res["codescene_risk"]["temporal_coupling_enriched"][0]["coupling_ratio_pct"] > 0

    # 2. OWASP Quick-Audit (SQLi AST + TLS verify=False + CORS * + XSS v-html, zero frozen/)
    ow_rules = {f["rule"] for f in res["owasp_audit"]["findings"]}
    assert {"SQL_INJECTION_AST", "TLS_VERIFY_FALSE", "CORS_WILDCARD", "XSS_UNSAFE_HTML"} <= ow_rules
    assert all("frozen" not in f["path"] for f in res["owasp_audit"]["findings"])

    # 3. Reliability AST
    assert res["reliability_ast"]["async_blocking_count"] >= 1
    assert res["reliability_ast"]["missing_timeout_count"] >= 1
    assert res["reliability_ast"]["silent_except_count"] >= 1

    # 4. Observability
    assert res["observability"]["has_health_probe"] is True
    assert res["observability"]["prod_print_count"] >= 1
    assert res["observability"]["prod_console_log_count"] >= 1

    # 5. DB Governance
    assert res["db_governance"]["n_plus_one_count"] >= 1
    assert res["db_governance"]["unbounded_select_count"] >= 1
    assert "unused_legacy_tbl" in res["db_governance"]["unreferenced_tables"]
    assert "orders" not in res["db_governance"]["unreferenced_tables"]

    # 6. API Governance
    assert res["api_governance"]["mutating_routes_scanned"] == 1
    assert res["api_governance"]["unprotected_count"] == 1
    assert res["api_governance"]["missing_response_model_count"] == 1

    # 7. Test Suite Quality
    smell_rules = {s["rule"] for s in res["test_quality"]["test_smells"]}
    assert {"ASSERT_LESS_TEST", "SKIPPED_TEST", "SLEEP_IN_TEST"} <= smell_rules
    assert len(res["test_quality"]["by_domain"]) >= 1

    # 8. Supply Chain & AI
    assert res["supply_chain_and_ai"]["pyproject_unpinned_count"] == 1
    assert res["supply_chain_and_ai"]["has_lockfile"] is True
    assert res["supply_chain_and_ai"]["llms_txt_drift"]["status"] == "fresh"
    assert len(res["severity_summary"]) >= 6
