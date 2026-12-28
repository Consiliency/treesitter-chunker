"""Find the first syntax error of a parsed file."""

from __future__ import annotations

from typing import Any


def first_syntax_error(root: Any) -> Any:
    """Return the first ``ERROR`` or missing node under ``root``, or ``None``.

    The tree does not show some missing tokens, such as a line end. Then this is the
    smallest node that contains the error.
    """
    if not root.has_error:
        return None
    node = root
    while not (node.is_error or node.is_missing):
        child = next((child for child in node.children if child.has_error), None)
        if child is None:
            break
        node = child
    return node
