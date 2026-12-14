"""Go parser."""

from __future__ import annotations

import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class GoParser(ParserBase):
    """Go parser."""

    def parse_go(self, content: str, rel_path: str) -> None:
        """Extract structs, interfaces, functions and imports from Go source."""
        lines = content.splitlines()
        type_pattern = re.compile(r"^\s*type\s+([A-Za-z0-9_]+)\s+(struct|interface)")
        fn_pattern = re.compile(r"^\s*func\s+(?:\((?:[A-Za-z0-9_*\s]+)\)\s+)?([A-Za-z0-9_]+)\s*\(")

        for idx, line in enumerate(lines, start=1):
            m_t = type_pattern.search(line)
            if m_t:
                name, kind = m_t.group(1), m_t.group(2)
                t_id = f"go_{kind}_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": t_id,
                        "label": name,
                        "type": kind,
                        "lang": "go",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"Go {kind}",
                    }
                )
                continue

            m_fn = fn_pattern.search(line)
            if m_fn:
                name = m_fn.group(1)
                f_id = f"go_fn_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": f_id,
                        "label": f"{name}()",
                        "type": "function",
                        "lang": "go",
                        "path": rel_path,
                        "line": idx,
                        "doc": "Go Function/Method",
                    }
                )
