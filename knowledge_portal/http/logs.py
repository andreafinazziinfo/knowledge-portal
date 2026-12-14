"""Request logging: the JSON access log (PORTAL_ACCESS_LOG) and structured error lines, via ``logging``.

Both streams keep the historical format (one JSON object per line): access entries go to stdout, error entries
(``"level": "error"``) to stderr. Handlers resolve ``sys.stdout``/``sys.stderr`` at emit time, so stream
redirection (tests, supervisors) keeps working. Tracebacks are available at DEBUG on the package logger.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time

from knowledge_portal.core.log import get_logger

_log = get_logger(__name__)
_ACCESS_LOGGER = "knowledge_portal.access"
_ERROR_LOGGER = "knowledge_portal.http.errors"


class _LiveStreamHandler(logging.Handler):
    """Writes bare messages to the current ``sys.stdout`` or ``sys.stderr`` (looked up on every emit)."""

    def __init__(self, stream_name: str) -> None:
        super().__init__()
        self._stream_name = stream_name

    def emit(self, record: logging.LogRecord) -> None:
        """Write the formatted message and flush."""
        try:
            stream = getattr(sys, self._stream_name)
            stream.write(record.getMessage() + "\n")
            stream.flush()
        except (OSError, ValueError):
            self.handleError(record)


def _dedicated_logger(name: str, stream_name: str, level: int) -> logging.Logger:
    """A non-propagating logger that writes its bare messages to the named standard stream."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.addHandler(_LiveStreamHandler(stream_name))
        logger.setLevel(level)
        logger.propagate = False
    return logger


def log_access(client: str, method: str, path: str, message: str) -> None:
    """Emit one JSON access-log line unless PORTAL_ACCESS_LOG is not ``1``."""
    if os.environ.get("PORTAL_ACCESS_LOG", "1") != "1":
        return
    entry = {"ts": round(time.time(), 3), "client": client, "method": method, "path": path, "msg": message}
    _dedicated_logger(_ACCESS_LOGGER, "stdout", logging.INFO).info(json.dumps(entry))


def log_error(method: str, path: str, exc: BaseException) -> None:
    """Report an unexpected request-handling error as a JSON line on stderr (traceback at DEBUG)."""
    entry = {
        "ts": round(time.time(), 3),
        "level": "error",
        "method": method,
        "path": path,
        "error": f"{type(exc).__name__}: {exc}",
    }
    _dedicated_logger(_ERROR_LOGGER, "stderr", logging.ERROR).error(json.dumps(entry))
    _log.debug("request error", exc_info=exc)
