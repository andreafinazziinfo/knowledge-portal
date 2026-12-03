#!/usr/bin/env python3
"""Thin wrapper around knowledge_portal.sanitize (the keyword list is not stored in the repo)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from knowledge_portal.sanitize import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
