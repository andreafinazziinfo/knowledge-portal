#!/usr/bin/env python3
"""Check that relative links/images in README.md and docs/GALLERY.md resolve (stdlib only)."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
bad = 0
for rel in ("README.md", "docs/GALLERY.md"):
    f = ROOT / rel
    n = 0
    for m in re.finditer(r"!?\[[^\]]*\]\(([^)\s]+)\)", f.read_text(encoding="utf-8")):
        tgt = m.group(1)
        if re.match(r"[a-z]+:|#", tgt):
            continue
        n += 1
        if not (f.parent / tgt.split("#")[0]).exists():
            print(f"BROKEN {rel}: {tgt}")
            bad += 1
    print(f"{rel}: {n} relative links checked")
sys.exit(1 if bad else 0)
