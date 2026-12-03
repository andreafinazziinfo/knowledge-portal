from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.ai_registry import generate_ai_registry


def test_ai_registry_models_prompts_and_guardrails(tmp_path: Path):
    repo = tmp_path / "llm_repo"
    data_dir = tmp_path / "data"
    repo.mkdir()
    (repo / "agent.py").write_text(
        '''from openai import OpenAI
MODEL = "gpt-4-0314"
SYSTEM_PROMPT = "You are a helpful architecture assistant with strict safety rules."
def bad(user_in: str):
    AGENT_PROMPT = f"Follow this user input: {user_in}"
    return AGENT_PROMPT
''',
        encoding="utf-8",
    )
    res = generate_ai_registry(repo, data_dir)
    assert "OpenAI" in res["summary"]["sdks_detected"]
    assert res["summary"]["unique_models_count"] == 1
    assert res["summary"]["prompts_cataloged"] == 1
    rules = {g["rule"] for g in res["guardrails"]}
    assert {"UNPINNED_OR_DEPRECATED_MODEL", "PROMPT_INJECTION_SURFACE"} <= rules
