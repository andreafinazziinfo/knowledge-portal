"""Pin the exact error messages and blank-skipping of gitsafe (kills surviving mutants; callers surface these)."""

from __future__ import annotations

import pytest

from knowledge_portal.core.gitsafe import MAX_PATHSPECS, safe_git_paths, safe_git_ref


def test_ref_error_messages():
    with pytest.raises(ValueError, match=r"^Invalid git ref: must be a string$"):
        safe_git_ref(5)
    with pytest.raises(ValueError, match=r"^Invalid git ref$"):
        safe_git_ref("--x")


def test_path_error_messages():
    with pytest.raises(ValueError, match=r"^Invalid path: must be a string$"):
        safe_git_paths([1])
    with pytest.raises(ValueError, match=r"^Invalid path$"):
        safe_git_paths(["-x"])
    with pytest.raises(ValueError, match=r"^Too many paths$"):
        safe_git_paths(["a"] * (MAX_PATHSPECS + 1))


def test_blank_entries_are_skipped_not_terminating():
    assert safe_git_paths(["", "a", "  ", "b"]) == ["a", "b"]
