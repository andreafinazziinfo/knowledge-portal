"""Rust parser."""

from __future__ import annotations

import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class RustParser(ParserBase):
    """Rust parser."""

    def parse_rust(self, content: str, rel_path: str) -> None:
        """Extract structs, enums, traits, functions and ``use`` edges from Rust source."""
        lines = content.splitlines()
        decl_pattern = re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?(struct|enum|trait)\s+([A-Za-z0-9_]+)")
        fn_pattern = re.compile(r"^\s*(?:pub(?:\([^)]+\))?\s+)?(?:async\s+)?fn\s+([A-Za-z0-9_]+)")

        for idx, line in enumerate(lines, start=1):
            m_d = decl_pattern.search(line)
            if m_d:
                kind, name = m_d.group(1), m_d.group(2)
                d_id = f"rs_{kind}_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": d_id,
                        "label": name,
                        "type": kind,
                        "lang": "rust",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"Rust {kind}",
                    }
                )
                continue

            m_fn = fn_pattern.search(line)
            if m_fn:
                name = m_fn.group(1)
                f_id = f"rs_fn_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": f_id,
                        "label": f"{name}()",
                        "type": "function",
                        "lang": "rust",
                        "path": rel_path,
                        "line": idx,
                        "doc": "Rust Function",
                    }
                )
