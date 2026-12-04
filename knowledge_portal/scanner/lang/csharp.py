"""C# parser."""

from __future__ import annotations

import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class CSharpParser(ParserBase):
    """C# parser."""

    def parse_csharp(self, content: str, rel_path: str) -> None:
        """Extract classes, interfaces, methods and ``using`` edges from C# source."""
        lines = content.splitlines()
        type_pattern = re.compile(
            r"^\s*(?:public|internal|private)?\s*(?:static|abstract|sealed)?\s*(class|interface|record|struct)\s+([A-Za-z0-9_]+)"
        )
        fn_pattern = re.compile(
            r"^\s*(?:public|private|protected|internal)\s+(?:async\s+)?[A-Za-z0-9_<>\[\]]+\s+([A-Za-z0-9_]+)\s*\("
        )

        for idx, line in enumerate(lines, start=1):
            m_t = type_pattern.search(line)
            if m_t:
                kind, name = m_t.group(1), m_t.group(2)
                t_id = f"cs_{kind}_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": t_id,
                        "label": name,
                        "type": kind,
                        "lang": "csharp",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"C# {kind}",
                    }
                )
                continue

            m_fn = fn_pattern.search(line)
            if m_fn:
                name = m_fn.group(1)
                f_id = f"cs_fn_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": f_id,
                        "label": f"{name}()",
                        "type": "function",
                        "lang": "csharp",
                        "path": rel_path,
                        "line": idx,
                        "doc": "C# Method",
                    }
                )
