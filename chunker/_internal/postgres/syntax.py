"""Parse prepared SQL around specific gaps in the language-pack grammar."""

from __future__ import annotations

import re
from bisect import bisect_right
from typing import TYPE_CHECKING, Literal, NamedTuple

from chunker._internal.postgres.prepare import (
    _OTHER_TOKEN,
    _QUOTED_NAME_STOP,
    _SQL_TOKENS,
    _STRING_STOP,
    _STRING_STOPS,
    _quote_end,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tree_sitter import Node, Parser, Tree

# After an error, parsing can take quadratic time. Body reads need no partial tree.
_STOP_AT_ERROR_FROM = 4096
_TOKEN = re.compile(
    _SQL_TOKENS + rb" | (?P<operator>[~!@#^&|`?+*/%<>=-]++)" + _OTHER_TOKEN,
    re.VERBOSE | re.DOTALL,
)
_CANDIDATE = re.compile(rb"\b(?:merge|any|all|some|not)\b", re.IGNORECASE)
_MATH_OPS = frozenset(
    {b"=", b"<>", b"!=", b"<", b">", b"<=", b">=", b"+", b"-", b"*", b"/", b"%", b"^"}
)
_QUANTIFIERS = frozenset({b"any", b"all", b"some"})
_QUERY_SUFFIXES = _MATH_OPS | {b"::", b"collate"}
_QUERY = frozenset({b"select", b"table", b"values", b"with"})
_BOOLEAN_OPS = frozenset({b"and", b"or"})
_EXPRESSION_END = _BOOLEAN_OPS | {b")", b",", b";"}
# PostgreSQL 18 reserved and type/function keywords cannot start a column reference.
# The pack can treat some of them as identifiers inside a parenthesized expression.
_NOT_COLUMN_NAMES = frozenset(
    b"""
    all analyse analyze and any array as asc asymmetric authorization binary both
    case cast check collate collation column concurrently constraint create cross
    current_catalog current_date current_role current_schema current_time
    current_timestamp current_user default deferrable desc distinct do else end
    except fetch for foreign freeze from full grant group having ilike in initially
    inner intersect into is isnull join lateral leading left like limit localtime
    localtimestamp natural not notnull offset on only or order outer overlaps placing
    primary references returning right select session_user similar some symmetric
    system_user table tablesample then to trailing union unique user using variadic
    verbose when where window with
    """.split()
)


class _Token(NamedTuple):
    kind: str
    word: bytes
    start: int
    end: int


class _Repair(NamedTuple):
    kind: Literal["merge", "quantifier", "query_operand", "not"]
    start: int
    before: bytes
    end: int
    after: bytes = b""
    query_start: int = 0


def parse_tree(
    parser: Parser, code: bytes, *, stop_at_error: bool = False
) -> Tree | None:
    """Keep syntax errors unless a large input can stop at its first error."""
    if not stop_at_error or len(code) < _STOP_AT_ERROR_FROM:
        return parser.parse(code)

    failed = False

    def log(_kind: object, message: str) -> None:
        nonlocal failed
        failed = failed or message.startswith("resume")

    parser.logger = log
    try:
        return parser.parse(
            lambda offset, _position: code[offset : offset + 1024],
            progress_callback=lambda _offset, _has_error: failed,
        )
    except ValueError:
        # Stopped by the callback.
        parser.reset()
        return None
    finally:
        del parser.logger


def parse_sql(parser: Parser, code: bytes) -> Node:
    """Return a tree in the original coordinates, including any unrepaired errors."""
    original = parser.parse(code).root_node
    return (repair_sql(parser, code) or original) if original.has_error else original


def repair_sql(parser: Parser, code: bytes, *, body: bool = False) -> Node | None:
    """Try the guarded repairs after the caller has tried the original spelling."""
    partial = None
    if _CANDIDATE.search(code):
        repairs = list(_repairs(code))
        root = _parse_repairs(parser, code, repairs, stop_at_error=body)
        if root is not None:
            partial = root
            if not root.has_error:
                return root
        if body:
            # v10.0.0 also read some array expressions that start with a subquery
            # by blanking the quantifier. Keep that form available in bodies.
            fallback = list(_repairs(code, blank_quantifiers=True))
            if fallback != repairs:
                root = _parse_repairs(parser, code, fallback, stop_at_error=True)
                if root is not None and not root.has_error:
                    return root
    return partial


def _parse_repairs(
    parser: Parser, code: bytes, repairs: list[_Repair], *, stop_at_error: bool
) -> Node | None:
    # An apparent repair can be in another construct, such as WHEN matched
    # THEN inside a CASE. Keep it only if the parser used it as intended.
    while repairs:
        expanded, markers, insertions = _insert(code, repairs)
        tree = parse_tree(parser, expanded, stop_at_error=stop_at_error)
        if tree is None:
            break
        root = tree.root_node
        kept = [
            repair
            for repair, start in zip(repairs, markers, strict=True)
            if _recognized(root, start, repair.kind)
        ]
        if len(kept) == len(repairs):
            _restore_offsets(tree, expanded, insertions)
            return tree.root_node
        repairs = kept
    return None


def _tokens(code: bytes) -> Iterator[_Token]:
    """Read tokens with the preparation scanner's spelling and quote rules."""
    position = 0
    while match := _TOKEN.match(code, position):
        kind = match.lastgroup
        assert kind is not None
        start, position = match.span()
        if kind == "space":
            continue
        token = match.group()
        if kind == "dollar":
            close = code.find(token, position)
            if close == -1:
                return
            position = close + len(token)
        elif kind in {"quoted_name", "string"}:
            if kind == "quoted_name":
                stop = _QUOTED_NAME_STOP
            else:
                stop = _STRING_STOPS.get(token[:1].lower(), _STRING_STOP)
            end = _quote_end(code, stop, position)
            if end is None:
                return
            position = end
        word = b"" if kind in {"quoted_name", "string", "dollar"} else token.lower()
        yield _Token(kind, word, start, position)


def _repairs(code: bytes, *, blank_quantifiers: bool = False) -> Iterator[_Repair]:
    tokens = [*_tokens(code), _Token("end", b";", len(code), len(code))]
    words = [token.word for token in tokens]
    parens: dict[int, int] | None = None
    seen_merge = False
    for i, token in enumerate(tokens[:-1]):
        word = token.word
        if word == b";":
            seen_merge = False
        elif word == b"merge":
            seen_merge = True
        elif seen_merge and word == b"when":
            then = _merge_then(words, i + 1)
            if then is not None:
                start = tokens[then].start
                yield _Repair("merge", start, b"AND TRUE ", start)
        elif word in _QUANTIFIERS and i:
            query = i + 1
            while words[query] == b"(":
                query += 1
            if query > i + 1 and words[query] in _QUERY:
                if parens is None:
                    parens = _closing_parens(words)
                close = parens.get(i + 1)
                if close is None:
                    continue
                previous = tokens[i - 1]
                if (blank_quantifiers or words[close + 1] in _QUERY_SUFFIXES) and (
                    previous.kind == "operator"
                    or previous.word in {b"like", b"ilike", b")"}
                ):
                    # A cast or arithmetic operator can follow the predicate.
                    # The pack can read the query as an ordinary right operand.
                    yield _Repair(
                        "query_operand",
                        token.start,
                        b"",
                        token.end,
                        query_start=tokens[i + 1].start,
                    )
                elif previous.word in _MATH_OPS:
                    # This spelling takes the grammar's quantified-subquery production,
                    # where a bare math operator can take its function-call production.
                    yield _Repair(
                        "quantifier", previous.start, b" OPERATOR(", previous.end, b")"
                    )
        elif word == b"not" and i and words[i - 1] == b"=":
            end = i + 1
            if (
                tokens[end].kind in {"word", "quoted_name", "parameter"}
                and words[end] not in _NOT_COLUMN_NAMES
            ):
                end += 1
                while words[end] == b"." and tokens[end + 1].kind in {
                    "word",
                    "quoted_name",
                }:
                    end += 2
                if words[end] in _EXPRESSION_END and not (
                    words[end] in _BOOLEAN_OPS and words[end + 1] in _BOOLEAN_OPS
                ):
                    # The stack of boolean and comparison expressions can cause the
                    # grammar to read NOT as a name. Group just a simple operand.
                    yield _Repair("not", token.start, b"(", tokens[end - 1].end, b")")


def _merge_then(words: list[bytes], i: int) -> int | None:
    if words[i : i + 1] == [b"matched"]:
        i += 1
    elif words[i : i + 2] == [b"not", b"matched"]:
        i += 2
        if words[i : i + 1] == [b"by"] and words[i + 1 : i + 2] in (
            [b"source"],
            [b"target"],
        ):
            i += 2
    else:
        return None
    return i if words[i : i + 1] == [b"then"] else None


def _closing_parens(words: list[bytes]) -> dict[int, int]:
    opens: list[int] = []
    pairs = {}
    for index, word in enumerate(words):
        if word == b"(":
            opens.append(index)
        elif word == b")" and opens:
            pairs[opens.pop()] = index
    return pairs


def _recognized(root: Node, start: int, kind: str) -> bool:
    leaf = root.descendant_for_byte_range(start, start + 1)
    if leaf is None or leaf.start_byte != start or (parent := leaf.parent) is None:
        return False
    if kind == "merge":
        return (
            leaf.type == "kw_and"
            and parent.type == "opt_merge_when_condition"
            and parent.parent is not None
            and parent.parent.type == "merge_when_clause"
            and not parent.parent.has_error
        )
    if kind == "quantifier":
        quantifier = parent.next_named_sibling
        query = quantifier.next_named_sibling if quantifier else None
        return (
            parent.type == "subquery_Op"
            and quantifier is not None
            and quantifier.type == "sub_type"
            and query is not None
            and query.type in {"select_with_parens", "a_expr"}
            and not query.has_error
        )
    if kind == "query_operand":
        return leaf.type == "(" and _is_query_operand(parent)
    operand = parent.parent
    comparison = operand.parent if operand else None
    inner = leaf.next_sibling
    negate = inner.child(0) if inner and inner.child_count else None
    return (
        leaf.type == "("
        and parent.type == "c_expr"
        and negate is not None
        and negate.type == "kw_not"
        and operand is not None
        and operand.prev_sibling is not None
        and operand.prev_sibling.type == "="
        and comparison is not None
        and comparison.type == "a_expr"
        and comparison.child_count == 3
        and not comparison.has_error
    )


def _is_query_operand(query: Node) -> bool:
    """Check that the query is the first part of a binary operator's right operand."""
    if query.type not in {"select_with_parens", "c_expr"} or query.has_error:
        return False
    term: Node | None = query
    while term is not None and term.start_byte == query.start_byte:
        if term.type in {"b_expr", "b_expr_prec"}:
            return False
        operator = term.prev_sibling
        if operator is not None:
            left = operator.prev_sibling
            if left is not None and left.type == "kw_not":
                left = left.prev_sibling
            return (
                (
                    operator.type.encode() in _MATH_OPS
                    or operator.type in {"kw_like", "kw_ilike", "qual_Op"}
                )
                and left is not None
                and left.type in {"a_expr", "a_expr_prec"}
                and term.parent is not None
                and term.parent.type in {"a_expr", "a_expr_prec"}
            )
        term = term.parent
    return False


def _insert(
    code: bytes, repairs: list[_Repair]
) -> tuple[bytes, list[int], list[tuple[int, int]]]:
    edits = []
    masked: bytearray | None = None
    for index, repair in enumerate(repairs):
        if repair.kind == "query_operand":
            if masked is None:
                masked = bytearray(code)
            masked[repair.start : repair.end] = b" " * (repair.end - repair.start)
            edits.append((repair.query_start, b"", index))
        else:
            edits.append((repair.start, repair.before, index))
            if repair.after:
                edits.append((repair.end, repair.after, -1))
    if masked is not None:
        code = bytes(masked)
    pieces: list[bytes] = []
    markers = [0] * len(repairs)
    insertions = []
    previous = added = 0
    for position, text, index in sorted(edits):
        start = position + added
        if index >= 0:
            markers[index] = start + len(text) - len(text.lstrip())
        pieces.extend((code[previous:position], text))
        added += len(text)
        if text:
            insertions.append((start, position + added))
        previous = position
    pieces.append(code[previous:])
    return b"".join(pieces), markers, insertions


def _restore_offsets(
    tree: Tree, expanded: bytes, insertions: list[tuple[int, int]]
) -> None:
    """Remove the synthetic bytes from every node's coordinates."""
    lines = [0, *(match.end() for match in re.finditer(b"\n", expanded))]
    for start, end in reversed(insertions):
        row = bisect_right(lines, start) - 1
        column = start - lines[row]
        tree.edit(
            start, end, start, (row, column), (row, column + end - start), (row, column)
        )
