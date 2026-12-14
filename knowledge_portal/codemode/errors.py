"""Exceptions raised by the Code Mode sandbox."""

from __future__ import annotations


class CodeModeSecurityError(ValueError):
    """Raised when a Code Mode script attempts a disallowed operation."""


class CodeModeLimitError(RuntimeError):
    """Raised when a Code Mode script exceeds step or output limits."""
