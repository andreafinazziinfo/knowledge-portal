"""Python (ast) parser."""

from __future__ import annotations

import ast
from pathlib import Path
import re

from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id


class PythonParser(ParserBase):
    """Python (ast) parser."""

    def parse_python(self, content: str, rel_path: str):
        try:
            tree = ast.parse(content)
        except Exception:
            return

        rel_dir = str(Path(rel_path).parent).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mod_path = alias.name.replace(".", "/")
                    self.edges.append({
                        "source": rel_path,
                        "target": mod_path,
                        "type": "imports",
                        "lang": "python",
                    })
            elif isinstance(node, ast.ImportFrom):
                base_mod = (node.module or "").replace(".", "/")
                if node.level and node.level > 0:
                    parts = [p for p in rel_dir.split("/") if p]
                    up = max(0, len(parts) - (node.level - 1))
                    prefix = "/".join(parts[:up])
                    target = f"{prefix}/{base_mod}".strip("/") if base_mod else prefix
                else:
                    target = base_mod
                if target:
                    self.edges.append({
                        "source": rel_path,
                        "target": target,
                        "type": "imports",
                        "lang": "python",
                    })
            elif isinstance(node, ast.ClassDef):
                c_id = f"py_cls_{sanitize_id(rel_path)}_{node.name}"
                self.nodes.append({
                    "id": c_id,
                    "label": node.name,
                    "type": "class",
                    "lang": "python",
                    "path": rel_path,
                    "line": getattr(node, "lineno", 1),
                    "doc": ast.get_docstring(node) or ""
                })
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                f_id = f"py_fn_{sanitize_id(rel_path)}_{node.name}"
                doc = ast.get_docstring(node) or ""
                lineno = getattr(node, "lineno", 1)
                self.nodes.append({
                    "id": f_id,
                    "label": f"{node.name}()",
                    "type": "function",
                    "lang": "python",
                    "path": rel_path,
                    "line": lineno,
                    "doc": doc
                })

                # Check for route decorators or entrypoints
                route_path = None
                http_method = None
                is_endpoint = False

                for dec in getattr(node, "decorator_list", []):
                    if isinstance(dec, ast.Call):
                        if isinstance(dec.func, ast.Attribute):
                            attr_name = dec.func.attr.lower()
                            if attr_name in ["get", "post", "put", "delete", "patch"]:
                                is_endpoint = True
                                http_method = attr_name.upper()
                                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                                    route_path = dec.args[0].value
                            elif attr_name in ["route", "endpoint"]:
                                is_endpoint = True
                                http_method = "ANY"
                                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                                    route_path = dec.args[0].value
                        elif isinstance(dec.func, ast.Name):
                            dec_name = dec.func.id.lower()
                            if "route" in dec_name or "endpoint" in dec_name:
                                is_endpoint = True
                                http_method = "ANY"
                                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                                    route_path = dec.args[0].value

                # Analyze internal calls and SQL table access within function
                called_funcs = set()
                tables_accessed = set()

                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        if isinstance(sub.func, ast.Name):
                            called_funcs.add(sub.func.id)
                        elif isinstance(sub.func, ast.Attribute):
                            called_funcs.add(sub.func.attr)
                    elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        val_lower = sub.value.lower()
                        if any(k in val_lower for k in ["select ", "insert into", "update ", "from ", "delete from"]):
                            tbl_matches = re.findall(r"(?:from|into|update|join)\s+([a-zA-Z0-9_]+)", val_lower)
                            for t in tbl_matches:
                                if t not in ["where", "set", "select", "values"]:
                                    tables_accessed.add(t)
                            for tbl in self.db_tables.keys():
                                if re.search(rf"\b{re.escape(tbl)}\b", val_lower):
                                    tables_accessed.add(tbl)

                if is_endpoint:
                    self.process_flows.append({
                        "id": f"flow_{sanitize_id(rel_path)}_{node.name}",
                        "name": f"{http_method} {route_path or '/' + node.name}",
                        "category": "api_route",
                        "route": route_path or f"/{node.name}",
                        "method": http_method,
                        "entrypoint": {
                            "file": rel_path,
                            "function": node.name,
                            "line": lineno
                        },
                        "call_chain": sorted(list(called_funcs))[:10],
                        "tables_accessed": sorted(list(tables_accessed)),
                        "description": doc or f"API Route handler {node.name}"
                    })
                elif node.name in ["main", "cli", "run", "serve", "scan", "export"] or any("command" in getattr(d, "id", getattr(d, "attr", "")).lower() for d in getattr(node, "decorator_list", [])):
                    self.process_flows.append({
                        "id": f"flow_{sanitize_id(rel_path)}_{node.name}",
                        "name": f"Flow: {node.name}()",
                        "category": "cli_command",
                        "route": None,
                        "method": None,
                        "entrypoint": {
                            "file": rel_path,
                            "function": node.name,
                            "line": lineno
                        },
                        "call_chain": sorted(list(called_funcs))[:10],
                        "tables_accessed": sorted(list(tables_accessed)),
                        "description": doc or f"Command/Entrypoint {node.name}()"
                    })
