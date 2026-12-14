"""C / C++ parser."""

from __future__ import annotations

import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class CppParser(ParserBase):
    """C / C++ parser."""

    def parse_cpp_c(self, content: str, rel_path: str) -> None:
        """Extract classes, structs, functions and ``#include`` edges from C/C++ source."""
        lines = content.splitlines()
        cls_pattern = re.compile(r"^\s*(?:class|struct)\s+([A-Za-z0-9_]+)\s*(?::\s*[^{]*)?\{?")
        fn_pattern = re.compile(
            r"^\s*(?:(?:virtual|static|inline|explicit)\s+)*[A-Za-z0-9_:<>&*]+\s+([A-Za-z0-9_]+)\s*\([^)]*\)\s*(?:const)?\s*(?:\{.*)?$"
        )

        for idx, line in enumerate(lines, start=1):
            m_c = cls_pattern.search(line)
            if m_c:
                name = m_c.group(1)
                c_id = f"cpp_cls_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": c_id,
                        "label": name,
                        "type": "class",
                        "lang": "cpp",
                        "path": rel_path,
                        "line": idx,
                        "doc": "C/C++ Class/Struct",
                    }
                )
                continue

            m_f = fn_pattern.search(line)
            if m_f:
                name = m_f.group(1)
                if name not in ["if", "for", "while", "switch"]:
                    f_id = f"cpp_fn_{sanitize_id(rel_path)}_{name}"
                    self.nodes.append(
                        {
                            "id": f_id,
                            "label": f"{name}()",
                            "type": "function",
                            "lang": "cpp",
                            "path": rel_path,
                            "line": idx,
                            "doc": "C/C++ Function",
                        }
                    )
