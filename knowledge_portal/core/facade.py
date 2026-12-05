"""Helper for facade modules that re-export names from implementation modules."""

from __future__ import annotations

import importlib
import sys
import types
import warnings
from collections.abc import Mapping, Sequence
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


#: Release in which the deprecated facade names are removed (shown in every ``DeprecationWarning``).
REMOVAL_VERSION = "2.0"


def _deprecated(facade: str, name: str, target: str) -> str:
    """Build the ``DeprecationWarning`` message for ``name`` imported from the legacy module ``facade``."""
    return (
        f"{facade}.{name} is deprecated and will be removed in {REMOVAL_VERSION}; "
        f"import it from {target} instead (see docs/ARCHITECTURE.md, 'Public API')."
    )


def _resolve(module: str, attr: str | None, name: str) -> Any:
    """Return ``attr`` of ``module`` (the module itself when ``attr`` is None); None for a missing optional stdlib module."""
    try:
        mod = importlib.import_module(module)
    except ImportError:
        if attr is None and module in _OPTIONAL_MODULES:
            return None
        raise
    if attr is None:
        return mod
    try:
        return getattr(mod, attr)
    except AttributeError:
        return importlib.import_module(f"{module}.{attr}")  # attribute is a not-yet-imported submodule


_OPTIONAL_MODULES = frozenset({"tomllib"})


def install_deprecated_facade(
    facade_name: str,
    forward: Mapping[str, Sequence[str]],
    aliases: Mapping[str, str] | None = None,
    public: Sequence[str] | None = None,
) -> None:
    """Turn module ``facade_name`` into a lazy, deprecated alias of the modules that now implement its names.

    ``forward`` maps an implementation module to the names it provides under the same name; ``aliases`` maps a
    legacy name to ``"module:attr"`` (``"module:"`` means the module object itself). Importing one of these names
    from the facade (``from knowledge_portal.mcp_budget import estimate_tokens``) emits a ``DeprecationWarning``
    attributed to the importing code (stacklevel 2) and returns the live object of the implementation module.
    Importing the facade itself, the names in ``public`` (real attributes of the facade; they also become its ``__all__`` when given) and the CLI /
    ``python -m`` entry points never warn. Assigning to a deprecated name keeps working: it is forwarded to the
    implementation modules that define it (see :func:`install_forwarding`).
    """
    targets: dict[str, tuple[str, str | None]] = {}
    for module, names in forward.items():
        for name in names:
            targets[name] = (module, name)
    for name, spec in (aliases or {}).items():
        module, _, attr = spec.partition(":")
        targets[name] = (module, attr or None)
    impl_modules = sorted({m for m, a in targets.values() if a is not None and m.startswith("knowledge_portal.")})
    facade = sys.modules[facade_name]

    def __getattr__(name: str) -> Any:
        """Resolve a deprecated legacy name lazily and warn (PEP 562)."""
        target = targets.get(name)
        if target is None:
            raise AttributeError(f"module {facade_name!r} has no attribute {name!r}")
        module, attr = target
        warnings.warn(
            _deprecated(facade_name, name, f"{module}" if attr in (None, name) else f"{module}.{attr}"),
            DeprecationWarning,
            stacklevel=2,
        )
        return _resolve(module, attr, name)

    def __dir__() -> list[str]:
        """List the public names plus the deprecated legacy names."""
        return sorted(set(vars(facade)) | set(targets))

    saved: dict[tuple[str, str], Any] = {}  # (implementation module, name) -> value before the first patch

    class _DeprecatedFacade(types.ModuleType):
        """Module type whose assignments are forwarded to the implementation modules (patching compat)."""

        def __setattr__(self, name: str, value: Any) -> None:
            """Set ``name`` on the facade and on every implementation module that defines it."""
            super().__setattr__(name, value)
            if name in targets:
                for mod_name in impl_modules:
                    mod = sys.modules.get(mod_name)
                    if mod is not None and name in vars(mod):
                        saved.setdefault((mod_name, name), vars(mod)[name])
                        setattr(mod, name, value)

        def __delattr__(self, name: str) -> None:
            """Undo a forwarded assignment (``monkeypatch.undo`` deletes the instance attribute it created)."""
            for key in [k for k in saved if k[1] == name]:
                setattr(sys.modules[key[0]], name, saved.pop(key))
            if name in vars(self):
                super().__delattr__(name)

    facade.__getattr__ = __getattr__  # type: ignore[method-assign]
    facade.__dir__ = __dir__  # type: ignore[method-assign]
    if public is not None:
        facade.__dict__["__all__"] = list(public)
    facade.__class__ = _DeprecatedFacade
