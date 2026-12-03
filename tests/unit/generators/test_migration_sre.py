from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.migration_sre import analyze_migration_and_sre


# ── P1.3: DB Migration Safety & SRE Resilience ───────────────────────────────
def test_p1_3_migration_safety_and_sre_resilience(tmp_path: Path) -> None:
    proj = tmp_path / "repo"
    (proj / "migration").mkdir(parents=True)
    (proj / "backend" / "app").mkdir(parents=True)

    (proj / "migration" / "01_risky.sql").write_text(
        """
DROP TABLE legacy_orders;
CREATE INDEX idx_orders_user ON orders(user_id);
ALTER TABLE orders ADD COLUMN tenant_id TEXT NOT NULL;
""",
        encoding="utf-8",
    )
    (proj / "migration" / "02_safe.sql").write_text(
        """
SET lock_timeout = '5s';
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_ts ON orders(created_at);
ALTER TABLE orders ADD COLUMN note TEXT NOT NULL DEFAULT '';
-- migration-safe
DROP TABLE temp_staging;
""",
        encoding="utf-8",
    )
    (proj / "backend" / "app" / "client.py").write_text(
        """
import logging
import httpx

logger = logging.getLogger(__name__)

def fetch_data(uid: str):
    logger.info(f"Fetching user {uid}")
    return httpx.get("https://example.invalid")
""",
        encoding="utf-8",
    )

    res = analyze_migration_and_sre(proj)
    mig = res["migration_safety"]
    rules = {f["rule"] for f in mig["findings"]}
    assert "SQL_DESTRUCTIVE_DDL" in rules
    assert "SQL_INDEX_WITHOUT_CONCURRENTLY" in rules
    assert "SQL_NOT_NULL_NO_DEFAULT" in rules
    assert "SQL_LOCK_TIMEOUT_MISSING" in rules
    # 02_safe.sql should produce 0 findings
    assert all(f["path"] != "migration/02_safe.sql" for f in mig["findings"])

    sre = res["sre_resilience"]
    assert sre["has_graceful_shutdown"] is False
    assert sre["fstring_logging_count"] == 1
    assert sre["http_llm_client_files_count"] == 1
    assert sre["http_llm_retry_coverage_pct"] == 0.0
    gap_rules = {g["rule"] for g in sre["gaps"]}
    assert "SRE_MISSING_GRACEFUL_SHUTDOWN" in gap_rules
    assert "SRE_MISSING_RETRY_BACKOFF" in gap_rules
