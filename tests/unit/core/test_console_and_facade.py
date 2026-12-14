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
