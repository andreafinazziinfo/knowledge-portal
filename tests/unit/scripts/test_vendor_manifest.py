"""Tests for scripts/vendor_manifest.py (vendored asset integrity manifest)."""

import importlib.util
import json

import pytest

from unit._helpers import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "vendor_manifest.py"


@pytest.fixture(scope="module")
def vm():
    spec = importlib.util.spec_from_file_location("vendor_manifest", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def tree(tmp_path):
    (tmp_path / "template" / "assets").mkdir(parents=True)
    (tmp_path / "template" / "vendor" / "katex").mkdir(parents=True)
    (tmp_path / "template" / "assets" / "marked.min.js").write_text("/** marked v1.2.3 - parser */ var a=1;", encoding="utf-8")
    (tmp_path / "template" / "assets" / "purify.min.js").write_text("/*! DOMPurify 9.8.7 | (c) Cure53 */", encoding="utf-8")
    (tmp_path / "template" / "vendor" / "katex" / "katex.min.js").write_text('x={version:"0.16.8"}', encoding="utf-8")
    (tmp_path / "template" / "vendor" / "katex" / "font.woff2").write_bytes(b"\x00\x01")
    (tmp_path / "template" / "assets" / "notes.txt").write_text("ignored", encoding="utf-8")
    return tmp_path


def test_write_then_check_passes(vm, tree):
    assert vm.main(["--root", str(tree), "--write"]) == 0
    assert vm.main(["--root", str(tree), "--check"]) == 0


def test_manifest_is_deterministic_and_grouped(vm, tree):
    first = vm.dump(vm.build_manifest(tree))
    assert first == vm.dump(vm.build_manifest(tree))
    data = json.loads(first)
    libs = {lib["name"]: lib for lib in data["libraries"]}
    assert libs["marked"]["version"] == "1.2.3"
    assert libs["DOMPurify"]["version"] == "9.8.7"
    assert libs["KaTeX"]["version"] == "0.16.8"
    assert len(libs["KaTeX"]["files"]) == 2  # font inherits the group
    assert all("notes.txt" not in f["path"] for lib in data["libraries"] for f in lib["files"])


def test_modified_file_fails_check(vm, tree, capsys):
    vm.main(["--root", str(tree), "--write"])
    (tree / "template" / "assets" / "marked.min.js").write_text("tampered", encoding="utf-8")
    assert vm.main(["--root", str(tree), "--check"]) == 1
    assert "HASH CHANGED" in capsys.readouterr().out


def test_unlisted_and_missing_files_fail_check(vm, tree, capsys):
    vm.main(["--root", str(tree), "--write"])
    (tree / "template" / "assets" / "extra.js").write_text("new", encoding="utf-8")
    assert vm.main(["--root", str(tree), "--check"]) == 1
    assert "NOT LISTED" in capsys.readouterr().out
    (tree / "template" / "assets" / "extra.js").unlink()
    (tree / "template" / "assets" / "purify.min.js").unlink()
    assert vm.main(["--root", str(tree), "--check"]) == 1
    assert "MISSING FILE" in capsys.readouterr().out


def test_missing_manifest_fails(vm, tree):
    assert vm.main(["--root", str(tree), "--check"]) == 1


def test_cyclonedx_output(vm, tree, tmp_path):
    out = tmp_path / "bom.json"
    assert vm.main(["--root", str(tree), "--cyclonedx", str(out)]) == 0
    bom = json.loads(out.read_text(encoding="utf-8"))
    assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.5"
    assert {c["name"] for c in bom["components"]} >= {"marked", "DOMPurify", "KaTeX"}


def test_repo_manifest_is_current(vm):
    root = SCRIPT.parent.parent
    assert vm.check(root, root / "template" / "vendor" / "MANIFEST.json") == 0
