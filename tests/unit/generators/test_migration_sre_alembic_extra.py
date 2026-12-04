"""Alembic + SQL guard edge cases and SRE gap detection for analyze_migration_and_sre."""

from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.migration_sre import analyze_migration_and_sre

ALEMBIC_RISKY = '''
from alembic import op
import sqlalchemy as sa


def upgrade():
    op.drop_table("old")
    op.drop_column("t", "c")
    op.create_index("ix", "t", ["c"])
    op.create_index("ix2", "t", ["c"], postgresql_concurrently=True)
    op.add_column("t", sa.Column("n", sa.Integer(), nullable=False))
    op.add_column("t", sa.Column("m", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("t", "c", nullable=True)
    op.drop_table("legacy")  # migration-safe
'''
ALEMBIC_GUARDED = '''
from alembic import op


def upgrade():
    op.execute("SET lock_timeout = '5s'")
    op.create_foreign_key("fk", "a", "b", ["x"], ["y"])
    op.create_unique_constraint("uq", "a", ["x"])
'''


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_alembic_findings_and_guards(tmp_path):
    _write(tmp_path, "alembic/versions/001_risky.py", ALEMBIC_RISKY)
    _write(tmp_path, "alembic/versions/002_guarded.py", ALEMBIC_GUARDED)
    _write(tmp_path, "alembic/versions/003_broken.py", "def (:\n")
    out = analyze_migration_and_sre(tmp_path)["migration_safety"]
    assert out["files_scanned"] == 3
    by_rule = out["by_rule"]
    assert by_rule["SQL_DESTRUCTIVE_DDL"] == 2  # drop_table + drop_column; the migration-safe line is skipped
    assert by_rule["SQL_INDEX_WITHOUT_CONCURRENTLY"] == 1
    assert by_rule["SQL_NOT_NULL_NO_DEFAULT"] == 1
    assert by_rule["SQL_LOCK_TIMEOUT_MISSING"] == 1  # only the risky file lacks lock_timeout
    assert out["by_severity"]["CRITICAL"] == 2
    sev = [f["severity"] for f in out["findings"]]
    assert sev == sorted(sev, key=["CRITICAL", "HIGH", "MEDIUM"].index)
    assert all(f["path"].startswith("alembic/versions/001") for f in out["findings"])


def test_sql_variants(tmp_path):
    _write(tmp_path, "db/migrations/a.sql", "-- DROP TABLE commented;\nTRUNCATE TABLE logs;\nDROP COLUMN x;\n"
                                          "CREATE UNIQUE INDEX u ON t(c);\n-- migration-safe\nCREATE INDEX ok ON t(c);\n"
                                          "ALTER TABLE t ADD COLUMN IF NOT EXISTS z INT NOT NULL;\n")
    _write(tmp_path, "db/migrations/b.sql", "SET LOCAL statement_timeout = 1;\nALTER TABLE t ADD y INT NOT NULL DEFAULT 0;\n")
    _write(tmp_path, "migrations/c.sql", "SELECT 1;\n")
    _write(tmp_path, "frozen/migrations/d.sql", "DROP TABLE x;\n")
    out = analyze_migration_and_sre(tmp_path)["migration_safety"]
    assert out["files_scanned"] == 3
    rules = [f["rule"] for f in out["findings"]]
    assert rules.count("SQL_DESTRUCTIVE_DDL") == 2
    assert rules.count("SQL_INDEX_WITHOUT_CONCURRENTLY") == 1
    assert rules.count("SQL_NOT_NULL_NO_DEFAULT") == 1
    assert rules.count("SQL_LOCK_TIMEOUT_MISSING") == 1
    assert all(f["path"] != "frozen/migrations/d.sql" for f in out["findings"])


def test_sre_gaps_and_fstring_logging(tmp_path):
    _write(tmp_path, "svc/client.py", "import requests\nimport logging\nlogger = logging.getLogger('x')\n\n"
                                       "def go(u):\n    logger.info(f'fetch {u}')\n    return requests.get(u)\n")
    _write(tmp_path, "svc/broken.py", "def (:\n")
    _write(tmp_path, "tests/test_x.py", "import requests\n")
    res = analyze_migration_and_sre(tmp_path)
    sre = res["sre_resilience"]
    assert sre["py_files_scanned"] == 2 and sre["has_graceful_shutdown"] is False and sre["score_pct"] == 0
    rules = {f["rule"] for f in res["findings"]}
    assert {"SRE_MISSING_GRACEFUL_SHUTDOWN", "SRE_MISSING_STRUCTURED_LOGGING", "SRE_MISSING_RETRY_BACKOFF",
            "SRE_MISSING_RATE_LIMITING", "SRE_FSTRING_LOGGING"} <= rules
    assert sre["fstring_logging_count"] == 1 and sre["http_llm_retry_coverage_pct"] == 0.0


def test_sre_all_good_scores_high(tmp_path):
    _write(tmp_path, "app/main.py",
           "import signal, structlog, httpx\nfrom tenacity import retry\nfrom slowapi import Limiter\n"
           "class CircuitBreaker: pass\nsignal.signal(signal.SIGTERM, lambda *a: None)\n"
           "@retry\ndef call():\n    return httpx.get('x')\n")
    res = analyze_migration_and_sre(tmp_path)
    assert res["sre_resilience"]["score_pct"] == 100
    assert res["sre_resilience"]["has_graceful_shutdown"] is True


def test_oversized_and_ignored_files_skipped(tmp_path):
    _write(tmp_path, "node_modules/x/migrations/z.sql", "DROP TABLE q;\n")
    _write(tmp_path, ".hidden/migrations/z.sql", "DROP TABLE q;\n")
    _write(tmp_path, "migrations/big.sql", "-- " + "x" * 600_000 + "\nDROP TABLE q;\n")
    out = analyze_migration_and_sre(tmp_path)
    assert out["migration_safety"]["files_scanned"] == 0 and out["migration_safety"]["total_issues"] == 0
