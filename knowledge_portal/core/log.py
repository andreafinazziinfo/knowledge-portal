"""Logging for knowledge-portal (stdlib only).

Library code gets a logger with ``get_logger(__name__)`` and never calls ``print``. Output goes to stderr,
so it never mixes with MCP JSON-RPC on stdout. Configure with:

* ``PORTAL_LOG_LEVEL``: DEBUG, INFO, WARNING (default), ERROR
* ``PORTAL_LOG_FORMAT``: ``text`` (default) or ``json`` (one JSON object per line)

Failures that a generator or analyzer swallows to keep a scan going must be logged at WARNING with the
exception (``logger.warning("...", exc_info=True)``) instead of ``except Exception: pass``.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time

_ROOT = "knowledge_portal"
_STATE = {"configured": False}


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str | None = None, fmt: str | None = None, *, force: bool = False) -> None:
    """Configure the package logger once (idempotent unless ``force``)."""
    if _STATE["configured"] and not force:
        return
    level_name = (level or os.environ.get("PORTAL_LOG_LEVEL") or "WARNING").upper()
    fmt_name = (fmt or os.environ.get("PORTAL_LOG_FORMAT") or "text").lower()
    handler = logging.StreamHandler(sys.stderr)
    if fmt_name == "json":
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger(_ROOT)
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(getattr(logging, level_name, logging.WARNING))
    root.propagate = False
    _STATE["configured"] = True


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the ``knowledge_portal`` namespace, configuring logging on first use."""
    configure_logging()
    if name != _ROOT and not name.startswith(_ROOT + "."):
        name = f"{_ROOT}.{name}"
    return logging.getLogger(name)
