"""Single source of truth for where the portal reads its UI and writes its generated data.

Layout (default)::

    <project>/.portal/            portal_dir  (gitignored; cache, llms.txt, llms-full.txt)
    <project>/.portal/data/       data_dir    (graph.json, *.js wrappers, FTS index, ...)
    <ui_dir>/                     read-only static front-end shipped with the package

The UI directory is package data (``knowledge_portal._ui``, built from the repository's ``template/``
folder) and is NEVER a write target. Generated files always go to the data directory.

Data directory precedence: explicit argument (``--data-dir`` / ``scan --output``) > env ``PORTAL_DATA_DIR``
> ``<project>/.portal/data``. No other module should compute these paths: call :func:`resolve_paths`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Mapping

from knowledge_portal.core.log import get_logger

_log = get_logger(__name__)

ENV_DATA_DIR = "PORTAL_DATA_DIR"
PORTAL_DIRNAME = ".portal"
DATA_DIRNAME = "data"
UI_PACKAGE = "knowledge_portal._ui"
_UI_MARKER = "dashboard.html"


@dataclass(frozen=True)
class PortalPaths:
    """Resolved locations for one portal instance."""

    project_dir: Path
    ui_dir: Path
    data_dir: Path
    portal_dir: Path

    @property
    def llms_path(self) -> Path:
        return self.portal_dir / "llms.txt"

    @property
    def llms_full_path(self) -> Path:
        return self.portal_dir / "llms-full.txt"

    @property
    def views_data_dir(self) -> Path:
        """Optional mirror served as /views/data/* (generated, never inside ui_dir)."""
        return self.portal_dir / "views" / "data"

    @property
    def cache_path(self) -> Path:
        return self.portal_dir / ".portal-cache.json"


def portal_dir_for(data_dir: Path) -> Path:
    """Directory holding llms*.txt and the incremental cache for a given data dir.

    ``<x>/data`` -> ``<x>``; any other name (or a data dir directly under the filesystem root)
    keeps these files inside the data dir itself so nothing is written next to an arbitrary directory.
    """
    data_dir = Path(data_dir)
    parent = data_dir.parent
    if data_dir.name == DATA_DIRNAME and parent != parent.parent:
        return parent
    return data_dir


def _is_ui_dir(path: Path) -> bool:
    return (path / _UI_MARKER).is_file()


def resolve_ui_dir() -> Path:
    """Locate the packaged front-end: importlib.resources first, then the repository ``template/``."""
    try:
        from importlib import resources

        candidate = Path(str(resources.files(UI_PACKAGE)))
        if _is_ui_dir(candidate):
            return candidate
    except (ImportError, ModuleNotFoundError, TypeError, ValueError, OSError):
        _log.debug("packaged UI directory not found via importlib.resources", exc_info=True)
    # Source checkout: knowledge_portal/core/paths.py -> <repo>/template
    checkout = Path(__file__).resolve().parents[2] / "template"
    if _is_ui_dir(checkout):
        return checkout
    return checkout  # best effort; the server reports a clear error when files are missing


def resolve_paths(
    project_dir: str | os.PathLike[str] | None = None,
    data_dir: str | os.PathLike[str] | None = None,
    ui_dir: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> PortalPaths:
    """Resolve all portal paths. ``data_dir`` is the explicit flag value; ``env`` defaults to ``os.environ``."""
    environ = os.environ if env is None else env
    project = Path(project_dir if project_dir is not None else Path.cwd()).expanduser().resolve()
    if data_dir:
        data = Path(data_dir).expanduser().resolve()
    elif environ.get(ENV_DATA_DIR):
        data = Path(environ[ENV_DATA_DIR]).expanduser().resolve()
    else:
        data = project / PORTAL_DIRNAME / DATA_DIRNAME
    ui = Path(ui_dir).expanduser().resolve() if ui_dir else resolve_ui_dir()
    return PortalPaths(project_dir=project, ui_dir=ui, data_dir=data, portal_dir=portal_dir_for(data))
