"""generate_git_dag: worktrees, branch hygiene and open PRs via a fake `gh` CLI or the REST fallback."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from knowledge_portal.generators.git_dag import build_stacked_dag, generate_git_dag
from unit._helpers import _git, _init_sample_git_repo

PRS = [
    {"number": 2, "title": "B on A", "headRefName": "feat/b", "baseRefName": "feat/a", "state": "OPEN", "isDraft": False,
     "additions": 3, "deletions": 1, "url": "u2", "updatedAt": "t",
     "statusCheckRollup": [{"conclusion": "FAILURE"}, "x"]},
    {"number": 1, "title": "A", "headRefName": "feat/a", "baseRefName": "main", "state": "OPEN", "isDraft": False,
     "statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "NEUTRAL"}]},
    {"number": 3, "title": "draft", "headRefName": "feat/d", "baseRefName": "main", "isDraft": True},
    {"number": 4, "title": "pend", "headRefName": "feat/p", "baseRefName": "main", "statusCheckRollup": [{"status": "IN_PROGRESS"}]},
    {"number": 5, "title": "unk", "headRefName": "feat/u", "baseRefName": "main", "statusCheckRollup": []},
    "junk",
]


def _fake_gh(bin_dir: Path, payload: str, code: int = 0) -> None:
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\ncat <<'EOF'\n{payload}\nEOF\nexit {code}\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def repo(tmp_path):
    return _init_sample_git_repo(tmp_path / "repo")


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX shell script as a fake gh executable")
def test_open_prs_from_gh_cli_and_stacked_chain(repo, tmp_path, monkeypatch):
    _fake_gh(tmp_path / "bin", json.dumps(PRS))
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    out = generate_git_dag(repo, tmp_path / "out")
    assert out["summary"]["gh_available"] is True and out["summary"]["open_prs_count"] == 5
    by_num = {p["number"]: p for p in out["open_prs"]}
    assert by_num[2]["ci_status"] == "red" and by_num[1]["ci_status"] == "green"
    assert by_num[3]["ci_status"] == "draft" and by_num[4]["ci_status"] == "pending" and by_num[5]["ci_status"] == "unknown"
    assert out["summary"]["stacked_chains_count"] >= 1
    chain_text = json.dumps(out["stacked_chains"]) + json.dumps(out["merge_order"])
    assert "feat/a" in chain_text and "feat/b" in chain_text
    assert (tmp_path / "out" / "git-dag.json").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX shell script as a fake gh executable")
@pytest.mark.parametrize("payload,code", [("not json", 0), ('{"a": 1}', 0), ("", 1)])
def test_gh_failures_fall_back_without_network(repo, tmp_path, monkeypatch, payload, code):
    _fake_gh(tmp_path / "bin", payload, code)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    out = generate_git_dag(repo, tmp_path / "out")
    assert out["open_prs"] == [] and out["summary"]["gh_available"] is False


def test_include_gh_false_skips_pr_lookup(repo, tmp_path):
    out = generate_git_dag(repo, tmp_path / "out", include_gh=False)
    assert out["summary"]["gh_available"] is False and out["summary"]["is_git_repo"] is True
    assert out["default_branch"] == "main"
    names = {b["name"] for b in out["branches"]}
    assert {"main", "feat/stacked-a"} <= names
    assert out["branches"][0]["is_default"] is True
    assert [b for b in out["branches"] if b["name"] == "feat/stacked-a"][0]["merged_into_default"] is False


class _Resp:
    def __init__(self, body, status=200):
        self._b, self.status = body, status

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_rest_api_fallback_with_token(repo, tmp_path, monkeypatch):
    import urllib.request

    import shutil

    git_path = shutil.which("git")
    _git(repo, "remote", "add", "origin", "https://github.com/example-org/example-repo.git")
    monkeypatch.setenv("GITHUB_TOKEN", "dummy-token-for-test")
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        body = [{"number": 7, "title": "t", "head": {"ref": "feat/x"}, "base": {"ref": "main"}, "state": "open", "draft": True,
                 "additions": 1, "html_url": "h", "updated_at": "z"}, "junk"]
        return _Resp(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: git_path if name == "git" else None)
    out = generate_git_dag(repo, tmp_path / "out")
    assert seen["url"].endswith("/repos/example-org/example-repo/pulls?state=open&per_page=50")
    assert seen["auth"] == "Bearer dummy-token-for-test"
    assert out["open_prs"][0]["number"] == 7 and out["open_prs"][0]["ci_status"] == "draft"


@pytest.mark.parametrize("failure", ["urlerror", "badjson", "notlist", "http400"])
def test_rest_api_failure_modes(repo, tmp_path, monkeypatch, failure):
    import shutil
    import urllib.request

    monkeypatch.setenv("GH_TOKEN", "dummy-token-for-test")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    _git(repo, "remote", "add", "origin", "git@github.com:example-org/example-repo.git")

    def fake_urlopen(req, timeout=0):
        if failure == "urlerror":
            raise urllib.error.URLError("down")
        if failure == "badjson":
            return _Resp(b"{")
        if failure == "notlist":
            return _Resp(b"{}")
        return _Resp(b"[]", status=500)

    git_path = shutil.which("git")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: git_path if name == "git" else None)
    assert generate_git_dag(repo, tmp_path / "out")["open_prs"] == []


def test_no_token_or_no_github_remote_means_no_prs(repo, tmp_path, monkeypatch):
    import shutil

    git_path = shutil.which("git")
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: git_path if name == "git" else None)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert generate_git_dag(repo, tmp_path / "o1")["open_prs"] == []
    monkeypatch.setenv("GITHUB_TOKEN", "dummy-token-for-test")
    assert generate_git_dag(repo, tmp_path / "o2")["open_prs"] == []  # no origin remote
    _git(repo, "remote", "add", "origin", "https://gitlab.example.org/a/b.git")
    assert generate_git_dag(repo, tmp_path / "o3")["open_prs"] == []  # not a github remote


def test_worktree_states_dirty_detached_locked(repo, tmp_path):
    wt_dirty = tmp_path / "wt_dirty"
    wt_detached = tmp_path / "wt_detached"
    wt_locked = tmp_path / "wt_locked"
    _git(repo, "worktree", "add", str(wt_dirty), "feat/stacked-a")
    (wt_dirty / "scratch.txt").write_text("x", encoding="utf-8")
    _git(repo, "worktree", "add", "--detach", str(wt_detached), "main")
    _git(repo, "worktree", "add", "-b", "locked-branch", str(wt_locked))
    _git(repo, "worktree", "lock", "--reason", "testing", str(wt_locked))
    out = generate_git_dag(repo, tmp_path / "out", include_gh=False)
    status = {w["name"]: w for w in out["worktrees"]}
    assert status["wt_dirty"]["status"] == "dirty" and status["wt_dirty"]["modified_files"] == 1
    assert status["wt_detached"]["status"] == "detached"
    assert status["wt_locked"]["status"] == "locked"
    assert any(w["is_primary"] for w in out["worktrees"])
    s = out["summary"]
    assert s["total_worktrees"] == 4 and s["dirty_worktrees"] == 1 and s["detached_worktrees"] == 1 and s["locked_worktrees"] == 1


def test_non_git_directory(tmp_path):
    out = generate_git_dag(tmp_path, tmp_path / "out")
    assert out["summary"]["is_git_repo"] is False and out["worktrees"] == [] and out["open_prs"] == []


def test_build_stacked_dag_chain_ordering():
    prs = [
        {"number": 3, "head": "c", "base": "b", "title": "C", "is_draft": False, "ci_status": "green", "additions": 1, "deletions": 0},
        {"number": 2, "head": "b", "base": "a", "title": "B", "is_draft": False, "ci_status": "green", "additions": 1, "deletions": 0},
        {"number": 1, "head": "a", "base": "main", "title": "A", "is_draft": False, "ci_status": "red", "additions": 1, "deletions": 0},
    ]
    nodes, edges, chains, order = build_stacked_dag(prs, [], "main")
    assert len(edges) >= 2 and chains
    assert [o["pr_number"] for o in order] == [1, 2, 3]
    assert chains[0]["prs"] == [1, 2, 3]
