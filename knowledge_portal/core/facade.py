"""Helper for facade modules that re-export names from implementation modules."""

from __future__ import annotations

import sys
import types
from collections.abc import Sequence
from typing import Any


def install_forwarding(facade_name: str, implementations: Sequence[types.ModuleType]) -> None:
    """Make attribute assignment on module ``facade_name`` also update the implementation modules defining it.

    Embedders and tests patch module-level state through the historical module path
    (``monkeypatch.setattr(server, "_ENGINE_TTL_SEC", 0)``). After a split, the code reading that state lives in
    another module, so the facade forwards the assignment to every implementation module that has the name.
    """

    class _FacadeModule(types.ModuleType):
        """Module type whose ``__setattr__`` forwards to the implementation modules."""

        def __setattr__(self, name: str, value: Any) -> None:
            """Set ``name`` on the facade and on every implementation module that defines it."""
            super().__setattr__(name, value)
            for mod in implementations:
                if name in vars(mod):
                    setattr(mod, name, value)

    sys.modules[facade_name].__class__ = _FacadeModule
