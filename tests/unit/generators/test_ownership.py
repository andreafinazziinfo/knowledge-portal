from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.ownership import generate_ownership_map, match_owners, parse_codeowners


def test_ownership_codeowners_and_conway_map(tmp_path: Path):
    repo = tmp_path / "own_repo"
    data_dir = tmp_path / "data"
    (repo / ".github").mkdir(parents=True)
    (repo / ".github" / "CODEOWNERS").write_text(
        "* @platform-team\nbackend/api/ @api-guild @sec-team\n",
        encoding="utf-8",
    )

    co_file, rules = parse_codeowners(repo)
    assert co_file == ".github/CODEOWNERS"
    assert len(rules) == 2
    assert match_owners("backend/api/orders.py", rules) == ["@api-guild", "@sec-team"]
    assert match_owners("README.md", rules) == ["@platform-team"]

    ow = generate_ownership_map(repo, data_dir)
    assert ow["codeowners_rules_count"] == 2
    assert (data_dir / "ownership.json").exists()
