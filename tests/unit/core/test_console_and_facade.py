"""core.console writes to the live streams; core.facade forwards attribute assignment."""

import sys
import types

from knowledge_portal.core.console import emit
from knowledge_portal.core.facade import install_forwarding


def test_emit_stdout_and_stderr(capsys):
    emit("hello")
    emit("oops", err=True)
    out = capsys.readouterr()
    assert out.out == "hello\n" and out.err == "oops\n"


def test_install_forwarding_updates_owner_modules(monkeypatch):
    owner = types.ModuleType("fx_owner")
    owner.VALUE = 1  # type: ignore[attr-defined]
    facade = types.ModuleType("fx_facade")
    facade.VALUE = 1  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fx_facade", facade)
    install_forwarding("fx_facade", (owner,))
    facade.VALUE = 2  # type: ignore[attr-defined]
    facade.OTHER = 3  # type: ignore[attr-defined]
    assert owner.VALUE == 2  # type: ignore[attr-defined]
    assert not hasattr(owner, "OTHER")


def test_install_deprecated_facade_warns_forwards_and_restores(monkeypatch):
    import warnings

    import pytest

    from knowledge_portal.core.facade import install_deprecated_facade

    owner = types.ModuleType("knowledge_portal.fx_owner")
    owner.VALUE = 1  # type: ignore[attr-defined]
    facade = types.ModuleType("fx_dep_facade")
    facade.real = "kept"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "knowledge_portal.fx_owner", owner)
    monkeypatch.setitem(sys.modules, "fx_dep_facade", facade)
    install_deprecated_facade(
        "fx_dep_facade", {"knowledge_portal.fx_owner": ("VALUE",)}, {"jsn": "json:", "dumps": "json:dumps"}, public=("real",)
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert facade.real == "kept"  # type: ignore[attr-defined]
    with pytest.warns(DeprecationWarning, match=r"fx_dep_facade\.VALUE is deprecated.*removed in 2\.0.*knowledge_portal\.fx_owner") as rec:
        assert facade.VALUE == 1  # type: ignore[attr-defined]
    assert rec[0].filename == __file__
    with pytest.warns(DeprecationWarning):
        assert facade.jsn.dumps is facade.dumps  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        facade.nothing  # type: ignore[attr-defined]  # noqa: B018
    assert "VALUE" in dir(facade) and facade.__all__ == ["real"]  # type: ignore[attr-defined]
    with pytest.warns(DeprecationWarning):
        monkeypatch.setattr(facade, "VALUE", 5)
    assert owner.VALUE == 5  # type: ignore[attr-defined]
    monkeypatch.undo()
    assert owner.VALUE == 1  # type: ignore[attr-defined]
