from __future__ import annotations

import json
import textwrap
from pathlib import Path

from knowledge_portal.generators.audit_analyzers import analyze_db_health
from knowledge_portal.scanner.polyglot import scan_polyglot_codebase


def test_p01_polyglot_timescaledb_hypertables_caggs_and_alter(tmp_path: Path) -> None:
    mig = tmp_path / "migration"
    mig.mkdir()
    (mig / "01_base.sql").write_text(
        textwrap.dedent("""\
            CREATE TABLE market_bars (
                bar_time TIMESTAMPTZ NOT NULL,
                symbol TEXT NOT NULL,
                close DOUBLE PRECISION
            );
            CREATE TABLE accounts (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE orders (
                id BIGSERIAL,
                account_id BIGINT NOT NULL
            );
        """),
        encoding="utf-8",
    )
    (mig / "02_timescale.sql").write_text(
        textwrap.dedent("""\
            DO $ht$
            BEGIN
              EXECUTE $e$
                SELECT create_hypertable(
                  'market_bars',
                  by_range('bar_time', INTERVAL '30 days'),
                  if_not_exists => TRUE
                )
              $e$;
            END $ht$;

            ALTER TABLE market_bars SET (
              timescaledb.compress,
              timescaledb.compress_segmentby = 'symbol'
            );

            CREATE MATERIALIZED VIEW IF NOT EXISTS market_bars_1d
            WITH (timescaledb.continuous) AS
            SELECT time_bucket('1 day', bar_time) AS bucket, symbol, last(close, bar_time) AS close
            FROM market_bars
            GROUP BY bucket, symbol;

            ALTER TABLE orders ADD COLUMN status TEXT NOT NULL;
            ALTER TABLE orders ADD CONSTRAINT pk_orders PRIMARY KEY (id);
            ALTER TABLE orders ADD CONSTRAINT fk_orders_acc FOREIGN KEY (account_id) REFERENCES accounts(id);
        """),
        encoding="utf-8",
    )

    out = tmp_path / "out"
    scan_polyglot_codebase(tmp_path, out)
    schema = json.loads((out / "db-schema.json").read_text(encoding="utf-8"))

    assert schema["summary"]["hypertables_count"] == 1
    assert schema["summary"]["caggs_count"] == 1
    assert schema["summary"]["compressed_count"] == 1

    by_name = {t["name"]: t for t in schema["tables"]}
    assert by_name["market_bars"]["is_hypertable"] is True
    assert by_name["market_bars"]["hypertable_time_column"] == "bar_time"
    assert by_name["market_bars"]["chunk_interval"] == "30 days"
    assert by_name["market_bars"]["compression_enabled"] is True

    assert by_name["market_bars_1d"]["is_cagg"] is True
    assert by_name["market_bars_1d"]["is_hypertable"] is True
    assert by_name["market_bars_1d"]["is_view"] is True
    assert by_name["market_bars_1d"]["source_table"] == "market_bars"

    orders = by_name["orders"]
    assert any(c["name"] == "status" for c in orders["columns"])
    assert any(c["name"] == "id" and c["pk"] is True for c in orders["columns"])
    assert any(fk["target_table"] == "accounts" for fk in orders["foreign_keys"])

    dbh = analyze_db_health(out)
    assert dbh["hypertables_count"] == 1
    assert dbh["caggs_count"] == 1
    assert "market_bars_1d" not in dbh["tables_without_pk"]
