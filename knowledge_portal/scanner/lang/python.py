"""Python (ast) parser."""

from __future__ import annotations

from knowledge_portal.core import astcache
import ast
import re
from pathlib import Path

from knowledge_portal.core.log import get_logger
from knowledge_portal.scanner.lang.base import ParserBase, sanitize_id

logger = get_logger(__name__)


class PythonParser(ParserBase):
    """Python (ast) parser."""

    @staticmethod
    def _first_str_arg(dec: ast.Call) -> str | None:
        """Return the first positional string argument of a decorator call, if any."""
        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
            return dec.args[0].value
        return None

    def _route_info(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[bool, str | None, str | None]:
        """Check for route decorators or entrypoints -> (is_endpoint, http_method, route_path)."""
        route_path: str | None = None
        http_method: str | None = None
        is_endpoint = False
        for dec in getattr(node, "decorator_list", []):
            if not isinstance(dec, ast.Call):
                continue
            if isinstance(dec.func, ast.Attribute):
                attr_name = dec.func.attr.lower()
                if attr_name in ["get", "post", "put", "delete", "patch"]:
                    is_endpoint = True
                    http_method = attr_name.upper()
                    if self._first_str_arg(dec) is not None:
                        route_path = self._first_str_arg(dec)
                elif attr_name in ["route", "endpoint"]:
                    is_endpoint = True
                    http_method = "ANY"
                    if self._first_str_arg(dec) is not None:
                        route_path = self._first_str_arg(dec)
            elif isinstance(dec.func, ast.Name):
                dec_name = dec.func.id.lower()
                if "route" in dec_name or "endpoint" in dec_name:
                    is_endpoint = True
                    http_method = "ANY"
                    if self._first_str_arg(dec) is not None:
                        route_path = self._first_str_arg(dec)
        return is_endpoint, http_method, route_path

    def _calls_and_tables(self, node: ast.AST) -> tuple[set[str], set[str]]:
        """Analyze internal calls and SQL table access within a function."""
        called_funcs: set[str] = set()
        tables_accessed: set[str] = set()
        for sub in astcache.walk(node):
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
                    for tbl in self.db_tables:
                        if re.search(rf"\b{re.escape(tbl)}\b", val_lower):
                            tables_accessed.add(tbl)
        return called_funcs, tables_accessed

    @staticmethod
    def _is_cli_entrypoint(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """Return True for conventional CLI entrypoint names or ``command`` decorators."""
        return node.name in ["main", "cli", "run", "serve", "scan", "export"] or any(
            "command" in getattr(d, "id", getattr(d, "attr", "")).lower() for d in getattr(node, "decorator_list", [])
        )

    def _python_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, rel_path: str) -> None:
        """Record a function node and, for routes / CLI entrypoints, its process flow."""
        f_id = f"py_fn_{sanitize_id(rel_path)}_{node.name}"
        doc = ast.get_docstring(node) or ""
        lineno = getattr(node, "lineno", 1)
        self.nodes.append(
            {
                "id": f_id,
                "label": f"{node.name}()",
                "type": "function",
                "lang": "python",
                "path": rel_path,
                "line": lineno,
                "doc": doc,
            }
        )

        is_endpoint, http_method, route_path = self._route_info(node)
        called_funcs, tables_accessed = self._calls_and_tables(node)
        base_flow = {
            "id": f"flow_{sanitize_id(rel_path)}_{node.name}",
            "entrypoint": {"file": rel_path, "function": node.name, "line": lineno},
            "call_chain": sorted(list(called_funcs))[:10],
            "tables_accessed": sorted(list(tables_accessed)),
        }

        if is_endpoint:
            self.process_flows.append(
                {
                    "id": base_flow["id"],
                    "name": f"{http_method} {route_path or '/' + node.name}",
                    "category": "api_route",
                    "route": route_path or f"/{node.name}",
                    "method": http_method,
                    "entrypoint": base_flow["entrypoint"],
                    "call_chain": base_flow["call_chain"],
                    "tables_accessed": base_flow["tables_accessed"],
                    "description": doc or f"API Route handler {node.name}",
                }
            )
        elif self._is_cli_entrypoint(node):
            self.process_flows.append(
                {
                    "id": base_flow["id"],
                    "name": f"Flow: {node.name}()",
                    "category": "cli_command",
                    "route": None,
                    "method": None,
                    "entrypoint": base_flow["entrypoint"],
                    "call_chain": base_flow["call_chain"],
                    "tables_accessed": base_flow["tables_accessed"],
                    "description": doc or f"Command/Entrypoint {node.name}()",
                }
            )

    @staticmethod
    def _import_from_target(node: ast.ImportFrom, rel_dir: str) -> str:
        """Resolve a ``from x import y`` statement to a slash-separated module path."""
        base_mod = (node.module or "").replace(".", "/")
        if node.level and node.level > 0:
            parts = [p for p in rel_dir.split("/") if p]
            up = max(0, len(parts) - (node.level - 1))
            prefix = "/".join(parts[:up])
            return f"{prefix}/{base_mod}".strip("/") if base_mod else prefix
        return base_mod

    def parse_python(self, content: str, rel_path: str) -> None:
        """Extract classes, functions, import edges and process flows from Python source."""
        try:
            tree = astcache.parse(content)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            logger.debug("skipping unparsable Python file %s", rel_path, exc_info=True)
            return

        rel_dir = str(Path(rel_path).parent).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""

        for node in astcache.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.edges.append(
                        {
                            "source": rel_path,
                            "target": alias.name.replace(".", "/"),
                            "type": "imports",
                            "lang": "python",
                        }
                    )
            elif isinstance(node, ast.ImportFrom):
                target = self._import_from_target(node, rel_dir)
                if target:
                    self.edges.append(
                        {
                            "source": rel_path,
                            "target": target,
                            "type": "imports",
                            "lang": "python",
                        }
                    )
            elif isinstance(node, ast.ClassDef):
                c_id = f"py_cls_{sanitize_id(rel_path)}_{node.name}"
                self.nodes.append(
                    {
                        "id": c_id,
                        "label": node.name,
                        "type": "class",
                        "lang": "python",
                        "path": rel_path,
                        "line": getattr(node, "lineno", 1),
                        "doc": ast.get_docstring(node) or "",
                    }
                )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._python_function(node, rel_path)
