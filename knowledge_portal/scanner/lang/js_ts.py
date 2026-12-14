"""TypeScript / JavaScript / Vue parsers."""

from __future__ import annotations

import os
import re
from pathlib import Path

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id
from knowledge_portal.scanner.treesitter import _try_treesitter_extract


class JsTsParser(ParserBase):
    """TypeScript / JavaScript / Vue parsers."""

    def parse_typescript_javascript(self, content: str, rel_path: str) -> None:
        """Extract classes, Pinia stores, functions, routes and import edges from TypeScript/JavaScript."""
        ts_lang = "typescript" if rel_path.endswith((".ts", ".tsx")) else "javascript"
        ok_ts, ts_nodes = _try_treesitter_extract(content, rel_path, ts_lang)
        if ok_ts:
            self.nodes.extend(ts_nodes)
        lines = content.splitlines()
        cls_pattern = re.compile(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(class|interface)\s+([A-Za-z0-9_]+)"
        )
        pinia_pattern = re.compile(
            r"^\s*(?:export\s+)?const\s+(use[A-Za-z0-9_]*Store)\s*=\s*defineStore\s*\(\s*['\"]([^'\"]+)['\"]"
        )
        func_pattern = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z0-9_]+)\s*\(")
        const_fn_pattern = re.compile(r"^\s*export\s+const\s+([A-Za-z0-9_]+)\s*=\s*(?:async\s*)?\(")
        import_pattern = re.compile(r"import\s+.*?from\s+['\"]([^'\"]+)['\"]")
        route_pattern = re.compile(r"(?:app|router)\.(get|post|put|delete|patch)\s*\(\s*['\"]([^'\"]+)['\"]")

        for idx, line in enumerate(lines, start=1):
            m_cls = cls_pattern.search(line)
            if m_cls:
                kind, name = m_cls.group(1), m_cls.group(2)
                c_id = f"ts_{kind}_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": c_id,
                        "label": name,
                        "type": kind,
                        "lang": "typescript",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"TypeScript {kind}",
                    }
                )
                continue

            m_pinia = pinia_pattern.search(line)
            if m_pinia:
                store_var, store_id = m_pinia.group(1), m_pinia.group(2)
                p_id = f"ts_store_{sanitize_id(rel_path)}_{store_var}"
                self.nodes.append(
                    {
                        "id": p_id,
                        "label": f"🏪 {store_var}",
                        "type": "store",
                        "lang": "typescript",
                        "path": rel_path,
                        "line": idx,
                        "doc": f"Pinia Store ('{store_id}')",
                    }
                )
                continue

            m_fn = func_pattern.search(line) or const_fn_pattern.search(line)
            if m_fn:
                name = m_fn.group(1)
                f_id = f"ts_fn_{sanitize_id(rel_path)}_{name}"
                self.nodes.append(
                    {
                        "id": f_id,
                        "label": f"{name}()",
                        "type": "function",
                        "lang": "typescript",
                        "path": rel_path,
                        "line": idx,
                        "doc": "TypeScript Function",
                    }
                )

            m_rt = route_pattern.search(line)
            if m_rt:
                m_method = m_rt.group(1).upper()
                m_path = m_rt.group(2)
                self.process_flows.append(
                    {
                        "id": f"flow_ts_{sanitize_id(rel_path)}_{idx}",
                        "name": f"{m_method} {m_path}",
                        "category": "api_route",
                        "route": m_path,
                        "method": m_method,
                        "entrypoint": {"file": rel_path, "function": f"route_{m_method.lower()}", "line": idx},
                        "call_chain": [],
                        "tables_accessed": [],
                        "description": f"Express/TypeScript Route {m_method} {m_path}",
                    }
                )

            m_imp = import_pattern.search(line)
            if m_imp:
                imp_target = m_imp.group(1)
                if imp_target.startswith("."):
                    target_rel = os.path.normpath(os.path.join(os.path.dirname(rel_path), imp_target)).replace(
                        "\\", "/"
                    )
                    self.edges.append({"source": rel_path, "target": target_rel, "type": "imports"})

    def parse_vue(self, content: str, rel_path: str) -> None:
        """Extract the component node and import edges from a Vue single-file component."""
        script_match = re.search(r"<script[^>]*>(.*?)</script>", content, re.DOTALL)
        comp_name = Path(rel_path).stem
        comp_id = f"vue_comp_{sanitize_id(rel_path)}_{comp_name}"
        self.nodes.append(
            {
                "id": comp_id,
                "label": f"📦 <{comp_name}/>",
                "type": "component",
                "lang": "vue",
                "path": rel_path,
                "line": 1,
                "doc": "Vue 3 Component",
            }
        )
        if script_match:
            self.parse_typescript_javascript(script_match.group(1), rel_path)
