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
_MAX_REPLACEMENTS = 5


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


def _closes_type_arguments(parser: Any, source: bytes, regex: Any, end: int) -> bool:
    """Tell whether the ``>`` before ``end`` closes type arguments for TypeScript.

    The first ``/`` of the regular expression after it is replaced by ``*``, which has
    the same precedence and cannot start a regular expression. Then the file is parsed
    again. In ``f<T> / g<U> / b / (x)``, the first ``/`` now starts a regular expression
    that contains the ``>``, so it is replaced as well.
    """
    copy = bytearray(source)
    for _ in range(_MAX_REPLACEMENTS):
        copy[regex.start_byte] = ord("*")
        root = parser.parse(bytes(copy)).root_node
        node = root.descendant_for_byte_range(end - 1, end)
        while node is not None and node.type != "regex":
            if node.type == "type_arguments":
                return True
            if node.type == "binary_expression":
                return False
            node = node.parent
        if node is None:
            return False
        regex = node
    return True


def unread_regexes(
    source: bytes, language: str | None, root: Any = None
) -> list[dict[str, int]]:
    """Return the spans of regular expressions that TypeScript reads as code.

    ``root`` is the syntax tree of ``source``, if the caller has it.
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
        # TypeScript does not read type arguments before "/=".
        if source.startswith(b"/=", regex.start_byte):
            continue
        token = _previous_token(regex)
        if token is None or token.type not in {">", ">>", ">>>"}:
            continue
        # In <T>/re/, a type assertion, the ">" is not an operator.
        if token.parent is None or token.parent.type != "binary_expression":
            continue
        checks += 1
        if checks <= _MAX_CHECKS and not _closes_type_arguments(
            parser, source, regex, token.end_byte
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
