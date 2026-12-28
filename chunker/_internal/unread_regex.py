"""Find TypeScript code that the grammar hides in a regular expression.

TypeScript reads ``f<T> / b() / (x)`` as two divisions. The grammar reads two
comparisons and the regular expression ``/ b() /``, without an error, so the call
``b()`` is missing from every result (Consiliency/treesitter-chunker#1063).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

_LANGUAGES = frozenset({"typescript", "tsx"})
# A ">" and then a "/", which can also start a comment. The bytes from 0x80 on
# cover spaces outside ASCII.
_CANDIDATE = re.compile(rb"(?<!=)>[\s\x80-\xff]*/")
_COMMENTS = frozenset({"comment", "html_comment"})
# Each check parses the file again. Later candidates count as unread without a check.
_MAX_CHECKS = 20


def _regexes(root: Any) -> Iterator[Any]:
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "regex":
            yield node
        else:
            stack.extend(reversed(node.children))


def _previous_token(node: Any) -> Any:
    """Return the token before a node, without comments."""
    while node is not None:
        sibling = node.prev_sibling
        while sibling is not None and sibling.type in _COMMENTS:
            sibling = sibling.prev_sibling
        if sibling is not None:
            while sibling.children:
                sibling = sibling.children[-1]
            return sibling
        node = node.parent
    return None


def unread_regexes(
    source: bytes, language: str | None, root: Any = None
) -> list[dict[str, int]]:
    """Return the spans of regular expressions that TypeScript reads as code.

    ``root`` is the syntax tree of ``source``, if the caller has it. To check a
    regular expression after a ``>``, its first ``/`` is replaced by ``*``, which has
    the same precedence and cannot start a regular expression. If the ``>`` then
    closes type arguments, TypeScript reads a division.
    """
    if language not in _LANGUAGES or _CANDIDATE.search(source) is None:
        return []
    from chunker.parser import get_parser

    parser = get_parser(language)
    if root is None:
        root = parser.parse(source).root_node
    spans: list[dict[str, int]] = []
    checks = 0
    for regex in _regexes(root):
        token = _previous_token(regex)
        if token is None or token.type not in {">", ">>", ">>>"}:
            continue
        checks += 1
        if checks <= _MAX_CHECKS:
            start = regex.start_byte
            other = parser.parse(source[:start] + b"*" + source[start + 1 :]).root_node
            closing = other.descendant_for_byte_range(
                token.end_byte - 1, token.end_byte
            )
            if (
                closing is None
                or closing.parent is None
                or closing.parent.type != "type_arguments"
            ):
                continue
        spans.append(
            {
                "byte_end": regex.end_byte,
                "byte_start": regex.start_byte,
                "end_line": regex.end_point[0] + 1,
                "start_line": regex.start_point[0] + 1,
            }
        )
    return spans
