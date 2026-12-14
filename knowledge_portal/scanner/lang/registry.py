"""Registry: file extension -> PolyglotScanner parser method name."""

from __future__ import annotations

EXTENSION_PARSERS: dict[str, str] = {
    ".py": "parse_python",
    ".ts": "parse_typescript_javascript",
    ".js": "parse_typescript_javascript",
    ".vue": "parse_vue",
    ".go": "parse_go",
    ".rs": "parse_rust",
    ".cpp": "parse_cpp_c",
    ".c": "parse_cpp_c",
    ".h": "parse_cpp_c",
    ".hpp": "parse_cpp_c",
    ".cc": "parse_cpp_c",
    ".cxx": "parse_cpp_c",
    ".java": "parse_java_kotlin",
    ".kt": "parse_java_kotlin",
    ".cs": "parse_csharp",
    ".sql": "parse_sql",
}
