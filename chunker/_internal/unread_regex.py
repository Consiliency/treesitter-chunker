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
_LONE_CR = re.compile(rb"\r(?!\n)")
_COMMENTS = frozenset({"comment", "html_comment"})
_OPERATORS = frozenset({">", ">>", ">>>"})
_OPERATIONS = frozenset(
    {"await_expression", "binary_expression", "unary_expression", "update_expression"}
)
_WITHOUT_TYPE_ARGUMENTS = frozenset(
    {"++", "--", "as_expression", "satisfies_expression"}
)
_IMPORT_TYPE = re.compile(rb"""\bimport\s*\(\s*(?:"[^"\n]*"|'[^'\n]*')\s*\)""")
# Each check parses the file again. Later candidates count as unread without a check.
_MAX_CHECKS = 20
_MAX_REPLACEMENTS = 5


def _regexes_after_operator(root: Any) -> Iterator[tuple[Any, int]]:
    """Yield each regular expression after ``>``, ``>>`` or ``>>>`` with its end."""
    stack: list[tuple[Any, str | None]] = [(root, None)]
    operator_end: int | None = None
    while stack:
        node, parent_type = stack.pop()
        if node.type in _COMMENTS:
            continue
        children = node.children
        if node.type != "regex" and children:
            stack.extend((child, node.type) for child in reversed(children))
            continue
        if node.type == "regex" and operator_end is not None:
            yield node, operator_end
        # In <T>/re/, a type assertion, the ">" is not an operator.
        is_operator = node.type in _OPERATORS and parent_type == "binary_expression"
        operator_end = node.end_byte if is_operator else None


def _has_logical_operator(node: Any) -> bool:
    """Tell whether the grammar read ``&&`` or ``||`` as two operators of a type."""
    stack = [node]
    previous = None
    while stack:
        node = stack.pop()
        if node.children:
            stack.extend(reversed(node.children))
            continue
        if (
            previous is not None
            and node.type in {"&", "|"}
            and node.type == previous.type
            and node.start_byte == previous.end_byte
        ):
            return True
        previous = node
    return False


def _reads_type_arguments(type_arguments: Any) -> bool:
    """Tell whether TypeScript reads these type arguments as well.

    The grammar also reads them in ``a < b.c && d > e``, and after ``a++`` and
    ``a as number``.
    """
    if _has_logical_operator(type_arguments):
        return False
    node = type_arguments.prev_sibling
    while node is not None and node.type in _COMMENTS:
        node = node.prev_sibling
    if node is None:
        return True
    while node.type in _OPERATIONS:
        node = node.children[-1]
    return node.type not in _WITHOUT_TYPE_ARGUMENTS


def _hides_code(parser: Any, source: bytes, regex: Any, end: int) -> bool:
    """Tell whether TypeScript probably reads a division, not this ``regex``.

    ``end`` is the end of the ``>`` before it. The first ``/`` is replaced by ``*``,
    which has the same precedence and cannot start a regular expression. Then the file
    is parsed again: the ``>`` has to close type arguments.
    In ``f<T> / g<U> / b / (x)``, the first ``/`` now starts a regular expression that
    contains the ``>``, so it is replaced as well.
    """
    # The grammar cannot read type arguments such as import("x").T<U>, and it does not
    # end a line at a lone CR.
    copy = bytearray(
        _IMPORT_TYPE.sub(
            lambda match: b"i" + b"_" * (len(match[0]) - 1),
            _LONE_CR.sub(b"\n", source),
        )
    )
    for _ in range(_MAX_REPLACEMENTS):
        copy[regex.start_byte] = ord("*")
        root = parser.parse(bytes(copy)).root_node
        node = root.descendant_for_byte_range(end - 1, end)
        closes = False
        while node is not None and node.type != "regex":
            if node.type == "type_arguments":
                closes = _reads_type_arguments(node)
                if not closes:
                    return False
            elif node.type == "binary_expression" and not closes:
                return False
            node = node.parent
        if node is None:
            return closes
        regex = node
    return True


def unread_regexes(
    source: bytes, language: str | None, root: Any = None
) -> list[dict[str, int]]:
    """Return the spans of regular expressions that TypeScript probably reads as code.

    ``root`` is the syntax tree of ``source``, if the caller has it.
    """
    if language not in _LANGUAGES or _CANDIDATE.search(source) is None:
        return []
    from chunker.core import _line_ending_offsets, _physical_row
    from chunker.parser import get_parser

    parser = get_parser(language)
    if root is None:
        root = parser.parse(source).root_node
    # The parser does not count a lone CR as a line end.
    line_ends = _line_ending_offsets(source)
    spans: list[dict[str, int]] = []
    checks = 0
    for regex, end in _regexes_after_operator(root):
        # TypeScript does not read type arguments before "/=".
        if source.startswith(b"/=", regex.start_byte):
            continue
        checks += 1
        if checks <= _MAX_CHECKS and not _hides_code(parser, source, regex, end):
            continue
        spans.append(
            {
                "byte_end": regex.end_byte,
                "byte_start": regex.start_byte,
                "end_line": _physical_row(line_ends, regex.end_byte - 1),
                "start_line": _physical_row(line_ends, regex.start_byte),
            }
        )
    return spans
