"""Engine base: constructor and cached JSON artifact loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.indexer.fts_engine import FtsSearchEngine

logger = get_logger(__name__)


class EngineBase:
    """Engine base: constructor and cached JSON artifact loader."""

    def __init__(
        self,
        project_dir: Path,
        data_dir: Path,
        portal_url: str = "http://127.0.0.1:8000",
    ) -> None:
        self.project_dir = project_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.portal_url = portal_url.rstrip("/")
        self._cache: dict[str, Any] = {}
        self._fts = FtsSearchEngine(self.data_dir)

    @staticmethod
    def _read_json_object(path: Path) -> dict[str, Any]:
        """Parse a JSON artifact that is documented to be an object (raises OSError / ValueError on bad input)."""
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def _load_json(self, filename: str) -> Any:
        """Load and cache a JSON artifact from the data dir (or ``views/data``); None when missing or unreadable."""
        if filename in self._cache:
            return self._cache[filename]
        candidates = [
            self.data_dir / filename,
            self.data_dir.parent / "views" / "data" / filename,
        ]
        for path in candidates:
            if path.exists() and path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    self._cache[filename] = data
                    return data
                except (OSError, ValueError):
                    logger.warning("cannot read JSON artifact %s", path, exc_info=True)
                    return None
        return None
