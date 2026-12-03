from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.config_matrix import generate_config_matrix


def test_config_matrix_drift_flags_and_never_reads_dotenv(tmp_path: Path):
    repo = tmp_path / "cfg_repo"
    data_dir = tmp_path / "data"
    (repo / "src").mkdir(parents=True)
    (repo / "core" / "frozen").mkdir(parents=True)

    # Real .env MUST NEVER be read!
    (repo / ".env").write_text("TOP_SECRET_REAL_ENV=supersecret123\n", encoding="utf-8")
    (repo / ".env.example").write_text("DATABASE_URL=\nDEAD_UNUSED_VAR=\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text(
        'import os\nDB = os.getenv("DATABASE_URL")\nFF = os.getenv("FEATURE_NEW_UI", "0")\nUNDOC = os.environ["MISSING_FROM_EXAMPLE"]\n',
        encoding="utf-8",
    )
    (repo / "core" / "frozen" / "hidden.py").write_text('X = os.getenv("FROZEN_ONLY_VAR")\n', encoding="utf-8")

    res = generate_config_matrix(repo, data_dir)
    names = {v["name"]: v for v in res["variables"]}
    assert "TOP_SECRET_REAL_ENV" not in names
    assert "FROZEN_ONLY_VAR" not in names
    assert names["DATABASE_URL"]["status"] == "OK"
    assert names["MISSING_FROM_EXAMPLE"]["status"] == "UNDOCUMENTED"
    assert names["DEAD_UNUSED_VAR"]["status"] == "UNUSED"
    assert names["FEATURE_NEW_UI"]["is_feature_flag"] is True
    assert (data_dir / "config-matrix.json").exists()
