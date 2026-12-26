"""Find the objects and routine bodies that a PostgreSQL file creates.

The language pack's ``postgres`` grammar reads whole statements but leaves a
quoted routine body as one string token. This module turns its tree into plain
records: what each CREATE statement names, and where each body is, so that a
later step can parse the bodies on their own.

Every span is a pair of byte offsets into the original file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from chunker._internal.postgres.grammar_text import to_grammar_text
from chunker.parser import acquire_parser

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tree_sitter import Node

SymbolKind = Literal[
    "function",
    "procedure",
    "table",
    "view",
    "materialized_view",
    "trigger",
    "policy",
    "type",
    "domain",
    "index",
]
BodyDelimiter = Literal["dollar", "quoted", "atomic"]


@dataclass(frozen=True, slots=True)
class PgSpan:
    """Half-open byte range in the original file."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class PgSymbol:
    """One object created by a CREATE statement.

    Text fields are copied from the file, so quotes and letter case are kept.
    Bytes that are not UTF-8 become U+FFFD; the spans still find the original.
    """

    kind: SymbolKind
    # None only for an index that PostgreSQL will name itself.
    name: str | None
    # Everything before the last dot, or None when the name has no dot.
    schema: str | None
    # The statement, without its semicolon.
    span: PgSpan
    # The name alone, without its schema.
    name_span: PgSpan | None
    # Routines: types of the input arguments, which is what tells overloads
    # apart. OUT arguments and RETURNS TABLE columns are not part of that.
    argument_types: tuple[str, ...] = ()
    return_type: str | None = None
    # Routines: as in PgBody, but None when the statement has no LANGUAGE.
    language: str | None = None
    # Triggers, policies and indexes: the table they belong to.
    table: str | None = None
    # Triggers: the function they execute.
    function: str | None = None


@dataclass(frozen=True, slots=True)
class PgBody:
    """The body of a function, a procedure or a DO block."""

    # None for a DO block, which has no name.
    symbol: PgSymbol | None
    # Lower case, without quotes. None when a routine needs a LANGUAGE clause
    # and has none.
    language: str | None
    # The text between the delimiters: quotes, dollar tags, BEGIN ATOMIC and
    # END, or the RETURN keyword (which leaves an expression).
    span: PgSpan
    delimiter: BodyDelimiter
    # False when the bytes in `span` are not the body text itself, because the
    # string has escapes or continues in a second literal. The span then covers
    # all of it, quotes in the middle included. Offsets found by
    # parsing the unescaped text would then point at the wrong place.
    exact: bool


@dataclass(frozen=True, slots=True)
class PgStructure:
    """What one file creates, in file order."""

    symbols: tuple[PgSymbol, ...]
    bodies: tuple[PgBody, ...]
    # One span for each ERROR or MISSING node; MISSING spans are empty. The
    # grammar accepts some statements that PostgreSQL rejects, such as a DO
    # without a body, and those have no span here.
    errors: tuple[PgSpan, ...]


# Statement node -> (keyword child that must be present, kind). The keyword
# tells apart statements that share a node type: DefineStmt is also CREATE
# AGGREGATE or OPERATOR, and ExecuteStmt is also a plain EXECUTE.
_STATEMENTS: dict[str, tuple[tuple[str, SymbolKind], ...]] = {
    "CreateFunctionStmt": (("kw_function", "function"), ("kw_procedure", "procedure")),
    "CreateStmt": (("kw_table", "table"),),
    "CreateAsStmt": (("kw_table", "table"),),
    "ExecuteStmt": (("kw_table", "table"),),
    "CreateForeignTableStmt": (("kw_table", "table"),),
    "ViewStmt": (("kw_view", "view"),),
    "CreateMatViewStmt": (("kw_view", "materialized_view"),),
    "CreateTrigStmt": (("kw_trigger", "trigger"),),
    "CreatePolicyStmt": (("kw_policy", "policy"),),
    "DefineStmt": (("kw_type", "type"),),
    "CreateDomainStmt": (("kw_domain", "domain"),),
    "IndexStmt": (("kw_index", "index"),),
}

# The nodes between the file and its statements. Looking only here keeps large
# data files cheap, and leaves out CREATE inside a BEGIN ATOMIC body and under
# EXPLAIN. EXPLAIN ANALYZE does run the statement, but is not how a file defines
# a table, so it is left out too.
_CONTAINERS = frozenset(
    {
        "source_file",
        "toplevel_stmt",
        "stmt",
        "CreateSchemaStmt",
        "OptSchemaEltList",
        "schema_stmt",
        "ERROR",
    }
)

# Nodes that only hold other nodes on the way to the ones we want.
_DOTTED = frozenset({"indirection", "indirection_el", "attrs"})
_RELATIONS = frozenset({"relation_expr", "extended_relation_expr"})
_ARGUMENT_LISTS = frozenset({"func_args_with_defaults_list", "func_arg_with_default"})
_OPTION_LISTS = frozenset(
    {"opt_createfunc_opt_list", "createfunc_opt_list", "dostmt_opt_list"}
)

_NAME_NODES = frozenset(
    {"qualified_name", "any_name", "func_name", "name", "opt_single_name"}
)
_STRING_NODES = frozenset(
    {"string_literal", "escape_string_literal", "dollar_quoted_string"}
)

# PostgreSQL joins two string literals when only whitespace with a newline, or
# line comments, are between them. Possessive repeats keep this linear on text
# such as "-- -- -- --".
_GAP = rb"(?:[^\S\r\n]++|--[^\r\n]*+)*+[\r\n](?:\s++|--[^\r\n]*+)*+"
_NEXT_PART = re.compile(_GAP + rb"'(?:[^']++|'')*+'")
_NEXT_ESCAPED_PART = re.compile(_GAP + rb"'(?:[^'\\]++|\\.|'')*+'", re.DOTALL)
_JOIN = re.compile(rb"'" + _GAP + rb"'")


def read_structure(source: bytes) -> PgStructure:
    """Read the objects, routine bodies and syntax errors in a PostgreSQL file.

    Bad SQL never raises: what could be read is returned, and `errors` shows
    where the grammar gave up. EXPLAIN ANALYZE CREATE TABLE and SELECT INTO are
    not reported, although both create a table.

    Raises:
        LanguageNotFoundError: If the `postgres` grammar is not available
        ParserError: If its parser cannot be created
    """
    with acquire_parser("postgres") as parser:
        root = parser.parse(to_grammar_text(source)).root_node

    symbols: list[PgSymbol] = []
    bodies: list[PgBody] = []
    for node in _statements(root):
        if node.type == "DoStmt":
            body = _read_body(node, None, source)
        else:
            symbol = _read_symbol(node, source)
            if symbol is None:
                continue
            symbols.append(symbol)
            if symbol.kind not in ("function", "procedure"):
                continue
            body = _read_body(node, symbol, source)
        if body is not None:
            bodies.append(body)
    return PgStructure(tuple(symbols), tuple(bodies), tuple(_errors(root)))


def _statements(root: Node) -> Iterator[Node]:
    """Yield the CREATE and DO statements that run when the file runs."""
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "DoStmt" or node.type in _STATEMENTS:
            yield node
        elif node.type in _CONTAINERS:
            stack.extend(reversed(node.children))


def _errors(root: Node) -> Iterator[PgSpan]:
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            yield _span(node)
        if node.has_error:
            stack.extend(reversed(node.children))


def _read_symbol(node: Node, source: bytes) -> PgSymbol | None:
    children = node.children
    types = {child.type for child in children}
    kind = next((k for word, k in _STATEMENTS[node.type] if word in types), None)
    if kind is None:
        return None

    name = _name_node(children)
    parts = _name_parts(name)
    # The grammar invents an empty name when one is missing. Only an index may
    # go without a name.
    if not parts and (name is not None or kind != "index"):
        return None
    name_span = _span(parts[-1]) if parts else None
    schema = (
        _decode(source[parts[0].start_byte : parts[-2].end_byte])
        if len(parts) > 1
        else None
    )

    argument_types: tuple[str, ...] = ()
    return_type = language = None
    if kind in ("function", "procedure"):
        argument_types = tuple(_argument_types(children, source))
        return_type = _return_type(children, source)
        language = _declared_language(node, source)

    return PgSymbol(
        kind=kind,
        name=_text(parts[-1], source) if parts else None,
        schema=schema,
        span=_span(node),
        name_span=name_span,
        argument_types=argument_types,
        return_type=return_type,
        language=language,
        table=(
            _table(children, source) if kind in ("trigger", "policy", "index") else None
        ),
        function=(
            _text(_child(children, "func_name"), source) if kind == "trigger" else None
        ),
    )


def _name_node(children: list[Node]) -> Node | None:
    """Return the node naming the created object, or None for an unnamed index."""
    for child in children:
        if child.type in _NAME_NODES:
            return child
        if child.type in ("create_as_target", "create_mv_target"):
            return _child(child.children, "qualified_name")
        if child.type == "kw_on":
            # What follows ON is the table. An index with a name has it before.
            return None
    return None


def _name_parts(name: Node | None) -> list[Node]:
    """Return the identifiers of a dotted name, first to last."""
    if name is None:
        return []
    parts = [
        node
        for node in _descend(name, _DOTTED)
        if node.type in ("ColId", "attr_name", "type_function_name")
    ]
    if any(part.start_byte == part.end_byte for part in parts):
        return []
    return parts


def _argument_types(children: list[Node], source: bytes) -> Iterator[str]:
    arguments = _child(children, "func_args_with_defaults")
    if arguments is None:
        return
    for argument in _descend(arguments, _ARGUMENT_LISTS):
        if argument.type != "func_arg":
            continue
        mode = _child(argument.children, "arg_class")
        if mode is not None:
            words = {word.type for word in mode.children}
            # INOUT may also be written IN OUT.
            if "kw_out" in words and "kw_in" not in words:
                continue
        argument_type = _text(_child(argument.children, "func_type"), source)
        if argument_type is not None:
            yield argument_type


def _return_type(children: list[Node], source: bytes) -> str | None:
    plain = _child(children, "func_return")
    if plain is not None:
        return _text(plain, source)
    # RETURNS TABLE (...) has no node of its own.
    start = _child(children, "kw_table")
    if start is None:
        return None
    after = children[children.index(start) :]
    end = _child(after, ")") or after[-1]
    return _decode(source[start.start_byte : end.end_byte])


def _table(children: list[Node], source: bytes) -> str | None:
    on = _child(children, "kw_on")
    if on is None:
        return None
    # An index wraps the table's name to allow ONLY and a trailing star.
    for child in children[children.index(on) :]:
        for node in _descend(child, _RELATIONS):
            if node.type == "qualified_name":
                return _text(node, source)
    return None


def _options(node: Node) -> Iterator[Node]:
    """Yield the LANGUAGE, AS and other clauses of a routine or DO block."""
    for child in node.children:
        for option in _descend(child, _OPTION_LISTS):
            if option.type in ("createfunc_opt_item", "dostmt_opt_item"):
                yield option


def _language_node(node: Node) -> Node | None:
    """Return the string or word after LANGUAGE."""
    for option in _options(node):
        value = _child(option.children, "NonReservedWord_or_Sconst")
        if value is not None and value.children:
            word = value.children[0]
            return word.children[0] if word.type == "Sconst" else word
    return None


def _declared_language(node: Node, source: bytes) -> str | None:
    word = _language_node(node)
    if word is None:
        return None
    raw = source[word.start_byte : _string_end(word, source)]
    if word.type == "dollar_quoted_string":
        raw = raw.split(b"$", 2)[2].rsplit(b"$", 2)[0]
    elif word.type in _STRING_NODES:
        # A backslash escape stays as written: no language name needs one.
        raw = _JOIN.sub(b"", raw[raw.index(b"'") + 1 : -1])
    return _decode(raw).strip('"').lower() or None


def _string_end(literal: Node, source: bytes) -> int:
    """Return where a string ends, with the parts that continue it.

    The grammar sees each part as a string of its own.
    """
    end = literal.end_byte
    if literal.type == "string_literal":
        part = _NEXT_PART
    elif literal.type == "escape_string_literal":
        part = _NEXT_ESCAPED_PART
    else:
        return end
    while (match := part.match(source, end)) is not None:
        end = match.end()
    return end


def _read_body(node: Node, symbol: PgSymbol | None, source: bytes) -> PgBody | None:
    language = _declared_language(node, source)
    word = _language_node(node)
    # The grammar may take the second part of the language for the body.
    language_span = (
        range(word.start_byte, _string_end(word, source)) if word is not None else ()
    )
    for option in _options(node):
        # A DO block has its string directly in the option; a routine has AS.
        holder = _child(option.children, "func_as") or option
        string = _child(holder.children, "Sconst")
        literal = string.children[0] if string and string.children else None
        if (
            literal is not None
            and literal.type in _STRING_NODES
            # The grammar puts an empty node where it expected a string.
            and not literal.is_missing
            and literal.start_byte not in language_span
        ):
            if language is None and node.type == "DoStmt":
                language = "plpgsql"
            return _string_body(literal, symbol, language, source)

    routine = _child(node.children, "opt_routine_body")
    span = _atomic_span(routine) if routine is not None else None
    if span is None:
        return None
    # PostgreSQL takes a body written this way as SQL without being told.
    return PgBody(symbol, language or "sql", span, "atomic", True)


def _string_body(
    literal: Node, symbol: PgSymbol | None, language: str | None, source: bytes
) -> PgBody:
    start, end = literal.start_byte, literal.end_byte
    if literal.type == "dollar_quoted_string":
        tag = source.index(b"$", start + 1) + 1 - start
        # Two different tags can look the same in the text that was parsed.
        exact = source[start : start + tag] == source[end - tag : end]
        span = PgSpan(start + tag, end - tag)
        return PgBody(symbol, language, span, "dollar", exact)

    end = _string_end(literal, source)
    exact = end == literal.end_byte and source[start - 2 : start].upper() != b"U&"
    escapes = [b"''"]
    if literal.type == "escape_string_literal":
        start += 1  # the E
        escapes.append(b"\\")
    start, end = start + 1, end - 1
    exact = exact and all(source.find(escape, start, end) < 0 for escape in escapes)
    return PgBody(symbol, language, PgSpan(start, end), "quoted", exact)


def _atomic_span(routine: Node) -> PgSpan | None:
    begin = _child(routine.children, "kw_atomic")
    end = _child(routine.children, "kw_end")
    if begin is not None and end is not None:
        return PgSpan(begin.end_byte, end.start_byte)
    statement = _child(routine.children, "ReturnStmt")
    value = _child(statement.children, "a_expr") if statement is not None else None
    return _span(value) if value is not None else None


def _descend(root: Node, through: frozenset[str]) -> Iterator[Node]:
    """Yield `root` and the nodes below it in file order.

    Below the root's own children, only `through` nodes are entered. The grammar
    nests a list one level for each item, so this must not recurse.
    """
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        if node is root or node.type in through:
            stack.extend(reversed(node.children))


def _child(children: list[Node], kind: str) -> Node | None:
    return next((child for child in children if child.type == kind), None)


def _span(node: Node) -> PgSpan:
    return PgSpan(node.start_byte, node.end_byte)


def _text(node: Node | None, source: bytes) -> str | None:
    if node is None or node.start_byte == node.end_byte:
        return None
    return _decode(source[node.start_byte : node.end_byte])


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")
