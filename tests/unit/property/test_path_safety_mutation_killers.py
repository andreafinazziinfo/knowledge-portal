"""Exact-behaviour tests for server path helpers (each pins a branch a mutant would otherwise change)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from knowledge_portal.http.security import is_text_file_allowed, safe_resolve_text_file, safe_resolve_under


@pytest.fixture
def base(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.py").write_text("x", encoding="utf-8")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM x", encoding="utf-8")
    (tmp_path / "a%2Fb.txt").write_text("x", encoding="utf-8")
    return tmp_path.resolve()


def test_dot_segments_are_ignored_not_rejected(base):
    assert safe_resolve_under(base, "./b.txt") == base / "b.txt"
    assert safe_resolve_under(base, "sub/./c.py") == base / "sub" / "c.py"


def test_leading_slashes_are_stripped_into_base(base):
    assert safe_resolve_under(base, "/sub/c.py") == base / "sub" / "c.py"
    assert safe_resolve_under(base, "///b.txt") == base / "b.txt"


@pytest.mark.skipif(os.name == "nt", reason="backslash is a path separator on Windows, so the literal-name case differs")
def test_backslash_is_separator_in_result(base):
    assert safe_resolve_under(base, "sub\\c.py") == base / "sub" / "c.py"


@pytest.mark.skipif(os.name == "nt", reason="'%' file names are fine but the check is about decoding, kept POSIX for clarity")
def test_percent_sequences_decoded_only_when_url_encoded(base):
    # Without url_encoded the literal name is looked up; with it, '%2F' becomes a separator.
    assert safe_resolve_under(base, "a%2Fb.txt", url_encoded=False) == base / "a%2Fb.txt"
    assert safe_resolve_under(base, "a%2Fb.txt", url_encoded=True) == base / "a" / "b.txt"


def test_empty_and_nul_inputs(base):
    assert safe_resolve_under(base, "") is None
    assert safe_resolve_under(base, "\x00") is None
    assert safe_resolve_under(base, "b.txt\x00") is None
    assert safe_resolve_under(base, "b%00.txt", url_encoded=True) is None
    assert safe_resolve_under(base, "%00") is None


def test_text_allowlist_basenames_and_extensions():
    assert is_text_file_allowed(Path("Dockerfile")) and is_text_file_allowed(Path("MAKEFILE"))
    assert is_text_file_allowed(Path("x/README")) and is_text_file_allowed(Path("LICENSE"))
    assert is_text_file_allowed(Path("A.PY")) and is_text_file_allowed(Path("a.md"))
    assert not is_text_file_allowed(Path("a.exe")) and not is_text_file_allowed(Path("noext"))


def test_text_file_resolution(base):
    assert safe_resolve_text_file(base, "Dockerfile") == base / "Dockerfile"
    assert safe_resolve_text_file(base, "sub/c.py") == base / "sub" / "c.py"
    assert safe_resolve_text_file(base, "../c.py") is None
