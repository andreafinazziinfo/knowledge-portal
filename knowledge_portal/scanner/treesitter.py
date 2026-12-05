"""Optional tree-sitter extraction helper for the polyglot scanner."""

from __future__ import annotations

import importlib
from typing import Any

from knowledge_portal.core.log import get_logger
from knowledge_portal.scanner.lang.base import sanitize_id

logger = get_logger(__name__)

_GRAMMAR_MODULES: dict[str, tuple[str, str]] = {
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "javascript": ("tree_sitter_javascript", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "go": ("tree_sitter_go", "language"),
    "java": ("tree_sitter_java", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
}

_TARGET_TYPES = {
    "function_declaration": "function",
    "method_definition": "method",
    "class_declaration": "class",
    "interface_declaration": "interface",
    "function_item": "function",
    "struct_item": "struct",
    "impl_item": "class",
    "method_declaration": "method",
    "type_spec": "struct",
}


def _try_treesitter_extract(content: str, rel_path: str, lang: str) -> tuple[bool, list[dict[str, Any]]]:
    """Optional tree-sitter AST extraction when the [treesitter] extra is installed.

    Returns ``(True, extracted_nodes)`` if tree-sitter parsed the file, else ``(False, [])``.
    """
    try:
        from tree_sitter import Language, Parser
    except ImportError:
        return False, []

    spec = _GRAMMAR_MODULES.get(lang)
    if not spec:
        return False, []
    source = content.encode("utf-8", errors="ignore")
    try:
        gram_mod = importlib.import_module(spec[0])
        lang_fn = getattr(gram_mod, spec[1])
        parser = Parser(Language(lang_fn()))
        tree = parser.parse(source)
    except Exception:  # grammar packages and tree-sitter versions raise many unrelated error types
        logger.debug("tree-sitter unavailable for %s (%s)", rel_path, lang, exc_info=True)
        return False, []

    extracted: list[dict[str, Any]] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type in _TARGET_TYPES:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                sym = source[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="ignore").strip()
                if sym:
                    extracted.append(
                        {
                            "id": f"ts_{lang}_{sanitize_id(rel_path)}_{sanitize_id(sym)}",
                            "label": sym,
                            "type": _TARGET_TYPES[node.type],
                            "lang": lang,
                            "path": rel_path,
                            "parser": "tree-sitter",
                        }
                    )
        stack.extend(node.children)
    return (len(extracted) > 0), extracted
