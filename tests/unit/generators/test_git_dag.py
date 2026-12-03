from __future__ import annotations

from pathlib import Path

from knowledge_portal.generators.git_dag import build_stacked_dag, generate_git_dag
from unit._helpers import _git, _init_sample_git_repo


def test_git_dag_generator_worktrees_branches_and_offline_fallback(tmp_path: Path) -> None:
    repo = _init_sample_git_repo(tmp_path / "repo")
    wt_dirty = tmp_path / "wt-dirty"
    wt_detached = tmp_path / "wt-detached"

    _git(repo, "worktree", "add", str(wt_dirty), "feat/stacked-a")
    (wt_dirty / "untracked.txt").write_text("dirty state\n", encoding="utf-8")
    _git(repo, "worktree", "add", "--detach", str(wt_detached), "HEAD")

    out_dir = tmp_path / "data"
    data = generate_git_dag(repo, out_dir, include_gh=False)

    assert data["default_branch"] == "main"
    assert data["summary"]["is_git_repo"] is True
    assert data["summary"]["gh_available"] is False
    assert data["summary"]["total_worktrees"] == 3
    assert data["summary"]["dirty_worktrees"] >= 1
    assert data["summary"]["detached_worktrees"] >= 1
    assert data["summary"]["workflows_count"] == 1
    assert any(w["name"] == "Unit CI" for w in data["workflows"])

    statuses = {w["name"]: w["status"] for w in data["worktrees"]}
    assert statuses["wt-dirty"] == "dirty"
    assert statuses["wt-detached"] == "detached"
    assert (out_dir / "git-dag.json").is_file()
    assert (out_dir / "git_dag.js").is_file()


def test_git_dag_stacked_pr_chains_and_merge_order() -> None:
    open_prs = [
        {"number": 10, "title": "Base feature", "head": "feat/a", "base": "main", "is_draft": False, "additions": 50, "deletions": 5, "ci_status": "green"},
        {"number": 11, "title": "Stacked layer 2", "head": "feat/b", "base": "feat/a", "is_draft": False, "additions": 30, "deletions": 2, "ci_status": "pending"},
        {"number": 12, "title": "Stacked layer 3", "head": "feat/c", "base": "feat/b", "is_draft": True, "additions": 10, "deletions": 0, "ci_status": "draft"},
        {"number": 15, "title": "Independent fix", "head": "fix/x", "base": "main", "is_draft": False, "additions": 4, "deletions": 1, "ci_status": "green"},
    ]
    nodes, edges, chains, merge_order = build_stacked_dag(open_prs, [], "main")

    assert len(nodes) == 5  # main + 4 PRs
    assert len(edges) == 4
    assert len(chains) == 1
    assert chains[0]["prs"] == [10, 11, 12]
    ordered_nums = [m["pr_number"] for m in merge_order]
    assert ordered_nums.index(10) < ordered_nums.index(11) < ordered_nums.index(12)
