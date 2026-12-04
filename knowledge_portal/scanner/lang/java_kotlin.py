"""Java / Kotlin parser."""

from __future__ import annotations

import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class JavaKotlinParser(ParserBase):
    """Java / Kotlin parser."""

    def parse_java_kotlin(self, content: str, rel_path: str) -> None:
        """Extract classes, interfaces, functions and imports from Java/Kotlin source."""
        lines = content.splitlines()
        type_pattern = re.compile(
            r"^\s*(?:public|protected|private)?\s*(?:abstract|final|open|data)?\s*(class|interface|enum|record)\s+([A-Za-z0-9_]+)"
        )
        fn_pattern = re.compile(
            r"^\s*(?:public|protected|private|override)?\s*(?:fun\s+|[A-Za-z0-9_<>\[\]]+\s+)([A-Za-z0-9_]+)\s*\("
        )

        for idx, line in enumerate(lines, start=1):
            m_t = type_pattern.search(line)
            if m_t:
                kind, name = m_t.group(1), m_t.group(2)
                t_id = f"jvm_{kind}_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": t_id,
                        "label": name,
                        "type": kind,
                        "lang": "java",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"JVM {kind}",
                    }
                )
                continue

            m_fn = fn_pattern.search(line)
            if m_fn:
                name = m_fn.group(1)
                if name not in ["if", "for", "while", "catch", "synchronized"]:
                    f_id = f"jvm_fn_{sanitize_id(rel_path)}_{name}"
                    self.nodes.append(
                        {
                            "id": f_id,
                            "label": f"{name}()",
                            "type": "function",
                            "lang": "java",
                            "path": rel_path,
                            "line": idx,
                            "doc": "JVM Method",
                        }
                    )
