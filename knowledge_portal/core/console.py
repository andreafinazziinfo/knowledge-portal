"""User-facing console output for library code that is not the CLI itself (no ``print`` outside cli.py)."""

from __future__ import annotations

import sys


def emit(message: str = "", *, err: bool = False) -> None:
    """Write ``message`` plus a newline to stdout (or stderr) and flush, like ``print(..., flush=True)``."""
    stream = sys.stderr if err else sys.stdout
    stream.write(message + "\n")
    stream.flush()
