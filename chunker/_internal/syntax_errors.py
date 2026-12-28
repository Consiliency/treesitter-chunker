"""Find the first syntax error of a parsed file."""

from __future__ import annotations

from typing import Any


def first_syntax_error(root: Any) -> Any:
    """Return the first ``ERROR`` or missing node under ``root``, or ``None``."""
    node = root if root.has_error else None
    while node is not None and not (node.is_error or node.is_missing):
        node = next((child for child in node.children if child.has_error), None)
    return node
