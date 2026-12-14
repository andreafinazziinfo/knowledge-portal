"""Engine base: constructor and cached JSON artifact loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge_portal.indexer.fts_engine import FtsSearchEngine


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

    def _load_json(self, filename: str) -> Any:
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
                except Exception:
                    return None
        return None
