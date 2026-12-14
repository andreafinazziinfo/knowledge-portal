from __future__ import annotations

import textwrap
from pathlib import Path

from knowledge_portal.generators.config_matrix import generate_config_matrix


def test_p01_config_matrix_builtin_allowlist_and_env_prefix(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("APP_DB_URL=\nCUSTOM_API_KEY=\n", encoding="utf-8")
    src_fe = tmp_path / "frontend" / "src"
    src_fe.mkdir(parents=True)
    (src_fe / "env.ts").write_text(
        textwrap.dedent("""\
            export const isDev = import.meta.env.DEV;
            export const isProd = import.meta.env.PROD;
            export const mode = import.meta.env.MODE;
            export const base = import.meta.env.BASE_URL;
            export const nodeEnv = process.env.NODE_ENV;
            export const undoc = import.meta.env.VITE_SECRET_WIDGET;
        """),
        encoding="utf-8",
    )
    src_be = tmp_path / "backend" / "app"
    src_be.mkdir(parents=True)
    (src_be / "settings.py").write_text(
        textwrap.dedent("""\
            from pydantic_settings import BaseSettings, SettingsConfigDict
            from pydantic import Field

            class AppSettings(BaseSettings):
                model_config = SettingsConfigDict(env_prefix="APP_")
                db_url: str = "sqlite:///local.db"
                api_key: str = Field(default="", validation_alias="CUSTOM_API_KEY")
        """),
        encoding="utf-8",
    )

    out = tmp_path / "out"
    res = generate_config_matrix(tmp_path, out)
    by_name = {v["name"]: v for v in res["variables"]}

    for builtin in ("DEV", "PROD", "MODE", "BASE_URL", "NODE_ENV"):
        assert by_name[builtin]["status"] == "BUILTIN"
    assert res["summary"]["builtin_count"] >= 5
    assert by_name["APP_DB_URL"]["status"] == "OK"
    assert by_name["CUSTOM_API_KEY"]["status"] == "OK"
    assert by_name["VITE_SECRET_WIDGET"]["status"] == "UNDOCUMENTED"
    assert res["summary"]["undocumented_count"] == 1
