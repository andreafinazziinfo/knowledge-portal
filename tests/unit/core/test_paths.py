"""PortalPaths resolution: flag > env > <project>/.portal/data; UI dir from package data or source checkout."""

from __future__ import annotations

from pathlib import Path

from knowledge_portal.core import paths as P
from knowledge_portal.core.paths import portal_dir_for, resolve_paths, resolve_ui_dir


def test_default_is_project_local_dot_portal(tmp_path):
    p = resolve_paths(project_dir=tmp_path, env={})
    assert p.project_dir == tmp_path.resolve()
    assert p.data_dir == tmp_path.resolve() / ".portal" / "data"
    assert p.portal_dir == tmp_path.resolve() / ".portal"
    assert p.llms_path == p.portal_dir / "llms.txt"
    assert p.llms_full_path == p.portal_dir / "llms-full.txt"
    assert p.views_data_dir == p.portal_dir / "views" / "data"


def test_env_overrides_default_and_flag_overrides_env(tmp_path):
    env = {"PORTAL_DATA_DIR": str(tmp_path / "from-env" / "data")}
    assert resolve_paths(project_dir=tmp_path, env=env).data_dir == (tmp_path / "from-env" / "data").resolve()
    flag = tmp_path / "from-flag" / "data"
    p = resolve_paths(project_dir=tmp_path, data_dir=flag, env=env)
    assert p.data_dir == flag.resolve()
    assert p.portal_dir == flag.resolve().parent


def test_non_data_named_dir_keeps_llms_inside_it(tmp_path):
    custom = tmp_path / "graph-out"
    p = resolve_paths(project_dir=tmp_path, data_dir=custom, env={})
    assert p.portal_dir == custom.resolve()  # never writes next to an arbitrary directory
    assert portal_dir_for(Path("/data")) == Path("/data")  # filesystem-root parent is not used


def test_process_environment_is_used_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "envdata"))
    assert resolve_paths(project_dir=tmp_path).data_dir == (tmp_path / "envdata").resolve()


def test_ui_dir_source_checkout_falls_back_to_repo_template(monkeypatch):
    monkeypatch.setattr("importlib.resources.files", lambda _pkg: (_ for _ in ()).throw(ModuleNotFoundError("x")))
    # The fallback is relative to the imported package (<repo>/template for a checkout, site-packages/template
    # for a wheel), not to the tests' own location: the release workflow runs this suite against the wheel.
    assert resolve_ui_dir() == Path(P.__file__).resolve().parents[2] / "template"


def test_ui_dir_prefers_installed_package_data(tmp_path, monkeypatch):
    ui = tmp_path / "site-packages" / "knowledge_portal" / "_ui"
    ui.mkdir(parents=True)
    (ui / "dashboard.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr("importlib.resources.files", lambda _pkg: ui)
    assert resolve_ui_dir() == ui
    assert resolve_paths(project_dir=tmp_path, env={}).ui_dir == ui.resolve()


def test_ui_dir_explicit_override(tmp_path):
    assert resolve_paths(project_dir=tmp_path, ui_dir=tmp_path / "ui", env={}).ui_dir == (tmp_path / "ui").resolve()


def test_installed_package_exposes_ui():
    # Works for editable installs (finder maps knowledge_portal._ui -> template/) and wheels alike.
    assert (resolve_ui_dir() / "dashboard.html").is_file()
    assert P.UI_PACKAGE == "knowledge_portal._ui"
