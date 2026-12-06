"""Tests for the sanitization gate. Uses dummy keywords only, never real protected tokens."""

import hashlib

import pytest

from knowledge_portal import sanitize
from unit._helpers import REPO_ROOT

DUMMY = "zzdummyproject"


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture()
def hashes_file(tmp_path, monkeypatch):
    f = tmp_path / "hashes.txt"
    f.write_text(
        "# comment\n"
        f"{_h(DUMMY)}\n"
        f"{_h('dummy.local')}\n"
        f"{_h('allowedword')} ok.md,other.md\n"
    , encoding="utf-8")
    monkeypatch.setenv("SANITIZE_HASHES_FILE", str(f))
    monkeypatch.delenv("SANITIZE_KEYWORDS", raising=False)
    monkeypatch.delenv("SANITIZE_KEYWORDS_FILE", raising=False)
    return f


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    return root


def _run(root, capsys):
    rc = sanitize.main([str(root)])
    return rc, capsys.readouterr().out


def test_clean_tree_passes(repo, hashes_file, capsys):
    (repo / "a.py").write_text("print('hello world')\n", encoding="utf-8")
    assert _run(repo, capsys)[0] == 0


@pytest.mark.parametrize(
    "text",
    [
        f"x = '{DUMMY}'",
        f"import {DUMMY}_engine",
        f"path /srv/{DUMMY}/data",
        "host build.dummy.local",
        f"Name-{DUMMY.upper()}",
        f"/home/{DUMMY}/secrets",
    ],
)
def test_hashed_tokens_detected_without_echoing(repo, hashes_file, capsys, text):
    (repo / "a.py").write_text(text + "\n", encoding="utf-8")
    rc, out = _run(repo, capsys)
    assert rc == 1
    assert "a.py:1" in out
    assert DUMMY not in out.lower() and "dummy.local" not in out


def test_per_file_allowlist(repo, hashes_file, capsys):
    (repo / "ok.md").write_text("allowedword here\n", encoding="utf-8")
    assert _run(repo, capsys)[0] == 0
    (repo / "bad.md").write_text("allowedword here\n", encoding="utf-8")
    assert _run(repo, capsys)[0] == 1


def test_env_keywords(repo, hashes_file, monkeypatch, capsys):
    monkeypatch.setenv("SANITIZE_KEYWORDS", "Secretcodename, another")
    (repo / "a.py").write_text("# uses secretcodename-v2 internally\n", encoding="utf-8")
    rc, out = _run(repo, capsys)
    assert rc == 1 and "secretcodename" not in out.lower()


def test_keywords_file(repo, hashes_file, tmp_path, monkeypatch, capsys):
    kw = tmp_path / "kw.txt"
    kw.write_text("# private\nmycodename\n", encoding="utf-8")
    monkeypatch.setenv("SANITIZE_KEYWORDS_FILE", str(kw))
    (repo / "a.py").write_text("x = 'MyCodeName'\n", encoding="utf-8")
    assert _run(repo, capsys)[0] == 1


@pytest.mark.parametrize(
    "text",
    [
        "ip = '192." + "168.1.20'",
        "ip = '10." + "0.0.5'",
        "api" + "_key = 'abcdefgh12345678'",
        "-----BEGIN RSA " + "PRIVATE KEY-----",
    ],
)
def test_generic_patterns(repo, hashes_file, capsys, text):
    (repo / "a.py").write_text(text + "\n", encoding="utf-8")
    rc, out = _run(repo, capsys)
    assert rc == 1
    assert "abcdefgh12345678" not in out


def test_ignored_dirs_and_extensions(repo, hashes_file, capsys):
    (repo / "vendor").mkdir()
    (repo / "vendor" / "lib.js").write_text(DUMMY, encoding="utf-8")
    (repo / "data.bin").write_text(DUMMY, encoding="utf-8")
    assert _run(repo, capsys)[0] == 0


def test_hash_helper_prints_hashes(repo, hashes_file, monkeypatch, capsys):
    monkeypatch.setenv("SANITIZE_KEYWORDS", "Abc")
    assert sanitize.main(["--hash", str(repo)]) == 0
    assert capsys.readouterr().out.strip() == _h("abc")


def test_bad_directory(tmp_path, hashes_file):
    assert sanitize.main([str(tmp_path / "nope")]) == 2


def test_shipped_hash_file_is_hashes_only():
    for raw in sanitize.DEFAULT_HASHES_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            assert len(line.split()[0]) == 64


def test_repo_passes_with_default_hashes(monkeypatch, capsys):
    monkeypatch.delenv("SANITIZE_HASHES_FILE", raising=False)
    monkeypatch.delenv("SANITIZE_KEYWORDS", raising=False)
    monkeypatch.delenv("SANITIZE_KEYWORDS_FILE", raising=False)
    root = REPO_ROOT
    assert sanitize.main([str(root)]) == 0
