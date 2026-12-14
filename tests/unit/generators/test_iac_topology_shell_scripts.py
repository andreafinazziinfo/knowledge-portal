from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.iac_topology import generate_iac_topology


def test_shell_scripts_parser_extracts_roles_cmds_and_env_names_only(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data = tmp_path / "data"
    (proj / "scripts").mkdir(parents=True)

    (proj / "scripts" / "backup_db.sh").write_text(
        """#!/usr/bin/env bash
set -euo pipefail
pgbackrest --stanza=main backup
rclone sync /var/backups "$REMOTE_BUCKET_URL"
psql "$DATABASE_URL" -c "SELECT 1;"
""",
        encoding="utf-8",
    )
    (proj / "scripts" / "deploy_prod.sh").write_text(
        """#!/usr/bin/env bash
set -euo pipefail
docker compose up -d
systemctl reload nginx
curl -sf http://127.0.0.1:8000/health
""",
        encoding="utf-8",
    )

    iac = generate_iac_topology(proj, data)
    assert iac["summary"]["shell_scripts_count"] == 2
    assert iac["shell_scripts_count"] == 2
    sh_sum = iac["shell_scripts_summary"]
    assert sh_sum["strict_mode_count"] == 2
    assert sh_sum["by_role"]["backup"] == 1
    assert sh_sum["by_role"]["deploy"] == 1

    bkp = next(s for s in sh_sum["scripts"] if s["path"] == "scripts/backup_db.sh")
    assert "DATABASE_URL" in bkp["env_vars_referenced"]
    assert "REMOTE_BUCKET_URL" in bkp["env_vars_referenced"]
    assert {"pgbackrest", "rclone", "psql"} <= set(bkp["infra_commands"])
