"""Property tests: safe_resolve_under / safe_resolve_text_file never escape their base directory."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from knowledge_portal.http.security import is_text_file_allowed, safe_resolve_text_file, safe_resolve_under

_SEGMENT = st.sampled_from(
    ["..", ".", "", "a", "b.txt", "sub", "%2e%2e", "%2E%2E", "%2f", "%252e%252e", "..%2f", "%5c", "\\", ".git", ".env",
     "id_rsa", "x.pem", "x.key", "docs", "README.md", "\x00", "%00", "link", "linkdir", "ü", " ", "...", "a\\b"]
)
_REL = st.lists(_SEGMENT, min_size=0, max_size=7).flatmap(
    lambda parts: st.sampled_from(["/", "\\", "//"]).map(lambda sep: sep.join(parts))
)


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("pathtree")
    base = root / "base"
    (base / "sub").mkdir(parents=True)
    (base / "docs").mkdir()
    (base / "a").write_text("x", encoding="utf-8")
    (base / "b.txt").write_text("x", encoding="utf-8")
    (base / "README.md").write_text("x", encoding="utf-8")
    (base / "sub" / "c.py").write_text("x", encoding="utf-8")
    outside = root / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("top secret", encoding="utf-8")
    symlinks = True
    try:
        os.symlink(outside, base / "linkdir")
        os.symlink(outside / "secret.txt", base / "link")
    except (OSError, NotImplementedError):
        symlinks = False
    return {"root": root, "base": base, "outside": outside, "symlinks": symlinks}


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(rel=_REL, enc=st.booleans())
def test_never_escapes_base(tree, rel, enc):
    base = tree["base"].resolve()
    for candidate in {rel, urllib.parse.quote(rel, safe=""), urllib.parse.quote(rel, safe="/")}:
        got = safe_resolve_under(tree["base"], candidate, url_encoded=enc)
        if got is not None:
            assert got.is_relative_to(base), (candidate, got)
            assert got != base
            assert not any(p.startswith(".") for p in got.relative_to(base).parts)


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(rel=st.text(max_size=40), enc=st.booleans())
def test_arbitrary_text_never_escapes(tree, rel, enc):
    base = tree["base"].resolve()
    got = safe_resolve_under(tree["base"], rel, url_encoded=enc)
    if got is not None:
        assert got.is_relative_to(base)
    text = safe_resolve_text_file(tree["base"], rel)
    if text is not None:
        assert text.is_relative_to(base)
        assert is_text_file_allowed(text)


@pytest.mark.parametrize("rel", [
    "../outside/secret.txt", "..\\outside\\secret.txt", "sub/../../outside/secret.txt", "%2e%2e/outside/secret.txt",
    "%2e%2e%2foutside%2fsecret.txt", "..%2foutside/secret.txt", "/etc/passwd", "//etc/passwd", "....//outside/secret.txt",
    "sub/%2e%2e/%2e%2e/outside/secret.txt", "a\x00.txt", "a%00.txt", "",
])
@pytest.mark.parametrize("enc", [False, True])
def test_traversal_vectors_rejected(tree, rel, enc):
    got = safe_resolve_under(tree["base"], rel, url_encoded=enc)
    assert got is None or got.is_relative_to(tree["base"].resolve())
    if got is not None:
        assert not got.exists() or got.read_text(encoding="utf-8") != "top secret"


def test_double_encoded_not_decoded_twice(tree):
    # %252e%252e decodes once to the literal text '%2e%2e' (a harmless file name), never to '..'
    got = safe_resolve_under(tree["base"], "%252e%252e/outside/secret.txt", url_encoded=True)
    assert got is None or got.is_relative_to(tree["base"].resolve())
    assert got is None or ".." not in got.parts


def test_legit_files_resolve(tree):
    base = tree["base"].resolve()
    assert safe_resolve_under(tree["base"], "sub/c.py") == base / "sub" / "c.py"
    assert safe_resolve_under(tree["base"], "sub%2Fc.py", url_encoded=True) == base / "sub" / "c.py"
    assert safe_resolve_text_file(tree["base"], "README.md") == base / "README.md"
    assert safe_resolve_text_file(tree["base"], "sub/c.py") == base / "sub" / "c.py"


@pytest.mark.parametrize("rel", [".git/config", ".env", "sub/.env", "id_rsa", "server.pem", "k.key", "docs/.hidden"])
def test_sensitive_names_rejected(tree, rel):
    assert safe_resolve_under(tree["base"], rel) is None


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
@pytest.mark.parametrize("rel", ["link", "linkdir/secret.txt", "linkdir/../secret.txt", "sub/../link"])
def test_symlink_escape_rejected(tree, rel):
    if not tree["symlinks"]:
        pytest.skip("symlinks unavailable")
    assert safe_resolve_under(tree["base"], rel) is None
    assert safe_resolve_text_file(tree["base"], rel) is None


def test_text_allowlist(tree):
    assert safe_resolve_text_file(tree["base"], "a") is None or is_text_file_allowed(tree["base"] / "a")
    assert is_text_file_allowed(Path("x.md")) and not is_text_file_allowed(Path("x.exe"))
