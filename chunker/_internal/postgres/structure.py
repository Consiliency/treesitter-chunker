"""Find the objects and routine bodies that a PostgreSQL file creates.

The language pack's ``postgres`` grammar reads whole statements but leaves a
quoted routine body as one string token. This module turns its tree into plain
records: what each CREATE statement names, and where each body is, so that a
later step can parse the bodies on their own.

Every span is a pair of byte offsets into the original file.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from chunker._internal.postgres.syntax import parse_sql
from chunker.parser import acquire_parser

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tree_sitter import Node

    from chunker._internal.postgres.prepare import PreparedSql, SqlLiteral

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
    # The name that PostgreSQL looks up: a plain word in lower case, but a quoted
    # name or string in its own case. A long name is not cut to 63 bytes. None
    # when a routine needs a LANGUAGE clause and has none or two, or when psql
    # fills in the name or PostgreSQL rejects it.
    language: str | None
    # The text between the delimiters: quotes, dollar tags, BEGIN ATOMIC and
    # END, or the RETURN keyword (which leaves an expression).
    span: PgSpan
    delimiter: BodyDelimiter
    # As in SqlLiteral. When False, offsets found by parsing the string's value
    # would point at the wrong place in the file.
    exact: bool
    # Whether nothing in the statement but this body can call a function. False if
    # that is not certain.
    only_code: bool


@dataclass(frozen=True, slots=True)
class PgStatement:
    """One statement that creates none of the objects in `PgStructure.symbols`."""

    # The statement, without its semicolon.
    span: PgSpan
    is_do_block: bool


@dataclass(frozen=True, slots=True)
class PgStructure:
    """What one file creates, in file order."""

    symbols: tuple[PgSymbol, ...]
    bodies: tuple[PgBody, ...]
    # Where the file was not read in full: one span for each ERROR or MISSING
    # node (empty if MISSING), each `alternative` or `unterminated` span of the
    # prepared text, each of its `maybe_data`, and each body that is not in
    # `bodies`, such as a second one of the same routine. The grammar accepts some statements that PostgreSQL
    # rejects, such as a DO without a body, and those have no span here.
    errors: tuple[PgSpan, ...]
    # Every other statement that the grammar found. CREATE SCHEMA is left out if
    # it holds a CREATE that is in `symbols`.
    statements: tuple[PgStatement, ...]
    # Each CREATE SCHEMA left out of `statements`. Its name, and what it holds
    # besides those CREATE statements, is in no other record.
    schemas: tuple[PgSpan, ...] = ()
    # The psql variables that can stand for a name, or for any other part of a
    # statement that is not one value. Also `PreparedSql.maybe_variables`, which are
    # read as SQL.
    unknown_names: tuple[PgSpan, ...] = ()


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

# The first word of each option that names no function. SUPPORT and TRANSFORM are
# not here, and neither is an option that a later grammar may add.
_PLAIN_OPTIONS = frozenset(
    {"kw_as", "kw_called", "kw_cost", "kw_external", "kw_immutable", "kw_language"}
    | {"kw_leakproof", "kw_not", "kw_parallel", "kw_returns", "kw_rows"}
    | {"kw_security", "kw_stable", "kw_strict", "kw_volatile", "kw_window"}
    | {"FunctionSetResetClause"}
)

# The parts of a routine that these checks do not look at: the body and the options.
_OTHER_CHECKS = _OPTION_LISTS | {"opt_routine_body"}
_EXPRESSIONS = frozenset({"a_expr", "a_expr_prec", "b_expr", "b_expr_prec", "c_expr"})
_SIMPLE = _EXPRESSIONS | {"AexprConst", "columnref"}

# A psql variable that is all of one of these nodes is taken for a value.
_VALUES = frozenset({"columnref", "var_value", "zone_value"})
# But not in these, where a constant makes no sense and a column does.
_COLUMN_LISTS = frozenset(
    {"sort_clause", "group_clause", "distinct_clause", "opt_partition_clause"}
)

_NAME_NODES = frozenset(
    {"qualified_name", "any_name", "func_name", "name", "opt_single_name"}
)


def read_structure(prepared: PreparedSql) -> PgStructure:
    """Read the objects, routine bodies and syntax errors in a PostgreSQL file.

    Bad SQL never raises: what could be read is returned, and `errors` shows
    where the grammar gave up. EXPLAIN ANALYZE CREATE TABLE and SELECT INTO are
    not reported, although both create a table.

    Takes the result of prepare_sql, which tells where strings start and end. A
    caller also needs its `spans` to know what was skipped.

    Raises:
        LanguageNotFoundError: If the `postgres` grammar is not available
        ParserError: If its parser cannot be created
    """
    with acquire_parser("postgres") as parser:
        root = parse_sql(parser, prepared.text)
    assert root is not None

    symbols: list[PgSymbol] = []
    bodies: list[PgBody] = []
    statements: list[PgStatement] = []
    schemas: list[PgSpan] = []
    errors = [
        PgSpan(span.start, span.end)
        for span in prepared.spans
        if span.kind in ("alternative", "unterminated")
    ]
    errors += [PgSpan(start, end) for start, end in prepared.maybe_data]
    for node in _statements(root):
        # The last entry may be the statement that this node is in.
        inside = bool(statements) and statements[-1].span.end >= node.end_byte
        if node.type in ("toplevel_stmt", "stmt"):
            if not inside:
                statements.append(PgStatement(_span(node), is_do_block=False))
            continue
        symbol = None
        if node.type != "DoStmt":
            symbol = _read_symbol(node, prepared)
            if symbol is None:
                continue
            symbols.append(symbol)
        if inside:
            around = statements.pop().span
            if around != _span(node):
                schemas.append(around)
        if symbol is None:
            statements.append(PgStatement(_span(node), is_do_block=True))
        elif symbol.kind not in ("function", "procedure"):
            continue
        body, unread = _read_body(node, symbol, prepared)
        if body is not None:
            bodies.append(body)
        errors.extend(unread)
    errors.extend(_errors(root))
    errors.sort(key=lambda span: span.start)
    return PgStructure(
        tuple(symbols),
        tuple(bodies),
        tuple(errors),
        tuple(statements),
        tuple(schemas),
        tuple(_unknown_names(root, prepared)),
    )


def _statements(root: Node) -> Iterator[Node]:
    """Yield the CREATE and DO statements that run when the file runs.

    Before them come the `toplevel_stmt` and `stmt` nodes that they are in. A
    statement of another kind has only those. Near a syntax error, one of the two
    can be missing.
    """
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "DoStmt" or node.type in _STATEMENTS:
            yield node
        elif node.type in _CONTAINERS:
            if node.type in ("toplevel_stmt", "stmt"):
                yield node
            stack.extend(reversed(node.children))


def _errors(root: Node) -> Iterator[PgSpan]:
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            yield _span(node)
        if node.has_error:
            stack.extend(reversed(node.children))


def _unknown_names(root: Node, prepared: PreparedSql) -> Iterator[PgSpan]:
    """Yield the variables that prepare_sql did not replace with a value.

    It puts a string for :'name', and a name for most others. The tree shows where
    such a name is a whole expression, so that it can be a value just as well.
    """
    source, text = prepared.source, prepared.text
    names = {}
    for span in prepared.spans:
        if span.kind == "variable" and source[span.start + 1] not in b"'{":
            # Digits or quotes in its place are a value too. Spaces are not.
            if text[span.start] not in b"1'":
                names[span.start] = span.end
    starts = list(names)
    values = set()
    stack = [(root, False)] if names else []
    while stack:
        node, in_columns = stack.pop()
        start = node.start_byte
        index = bisect_left(starts, start)
        if index == len(starts) or starts[index] >= node.end_byte:
            continue
        if (
            node.type in _VALUES
            and names.get(start) == node.end_byte
            and text[start] == ord("_")
            and not in_columns
        ):
            values.add(start)
            continue
        in_columns = in_columns or node.type in _COLUMN_LISTS
        stack.extend((child, in_columns) for child in node.children)
    unknown = [item for item in names.items() if item[0] not in values]
    for start, end in sorted([*unknown, *prepared.maybe_variables]):
        yield PgSpan(start, end)


def _read_symbol(node: Node, prepared: PreparedSql) -> PgSymbol | None:
    source = prepared.source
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
        language = _declared_language(node, prepared)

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


def _language_nodes(node: Node) -> list[Node]:
    """Return the string or word after each LANGUAGE."""
    words = []
    for option in _options(node):
        value = _child(option.children, "NonReservedWord_or_Sconst")
        if value is not None and value.children:
            word = value.children[0]
            words.append(word.children[0] if word.type == "Sconst" else word)
    return words


def _declared_language(node: Node, prepared: PreparedSql) -> str | None:
    words = _language_nodes(node)
    if len(words) != 1:
        # PostgreSQL rejects two, even if they are the same.
        return None
    (word,) = words
    literal = prepared.literals.get(word.start_byte)
    if literal is not None:
        name = literal.value
    elif _has_variable(word, prepared):
        name = None
    else:
        name = prepared.source[word.start_byte : word.end_byte]
        name = (
            name[1:-1].replace(b'""', b'"') if name.startswith(b'"') else name.lower()
        )
    return _decode(name) if name else None


def _has_variable(node: Node, prepared: PreparedSql) -> bool:
    spans = prepared.spans
    index = bisect_left(spans, node.start_byte, key=lambda span: span.start)
    return index < len(spans) and spans[index].start < node.end_byte


def _read_body(
    node: Node, symbol: PgSymbol | None, prepared: PreparedSql
) -> tuple[PgBody | None, list[PgSpan]]:
    """Return the first body, and what else is in its place.

    PostgreSQL rejects a second body, but the grammar does not.
    """
    language = _declared_language(node, prepared)
    if node.type == "DoStmt" and not _language_nodes(node):
        language = "plpgsql"
    body = None
    unread = []
    for option in _options(node):
        # A DO block has its string directly in the option; a routine has AS.
        holder = _child(option.children, "func_as") or option
        strings = [
            child
            for child in holder.children
            # The grammar invents an empty string where it expected one.
            if child.type == "Sconst" and child.start_byte != child.end_byte
        ]
        if language == "c":
            # The second is the name of the function in the library.
            del strings[1:]
        for string in strings:
            literal = prepared.literals.get(string.start_byte)
            if body is None and literal and string.end_byte == literal.end:
                body = _string_body(
                    literal, symbol, language, prepared.source, _is_only_code(node)
                )
            else:
                unread.append(_span(string))

    routine = _child(node.children, "opt_routine_body")
    span = _atomic_span(routine) if routine is not None else None
    if span is not None and (body or unread):
        unread.append(span)
    elif span is not None:
        if not _language_nodes(node):
            # PostgreSQL takes a body written this way as SQL.
            language = "sql"
        body = PgBody(symbol, language, span, "atomic", True, _is_only_code(node))
    return body, unread


def _is_only_code(node: Node) -> bool:
    """Say whether nothing but the body of a routine or DO block calls a function.

    True only if each option is a known one, each default value a constant, and each
    modifier of a type, as in `numeric(10, 2)` and `geometry(Point)`, a constant or name.
    """
    for option in _options(node):
        word = option.children[0]
        if word.type == "common_func_opt_item":
            word = word.children[0]
        if option.type == "createfunc_opt_item" and word.type not in _PLAIN_OPTIONS:
            return False
    for child in node.children:
        if child.type not in _OTHER_CHECKS and not _is_simple(child):
            return False
    arguments = _child(node.children, "func_args_with_defaults")
    if arguments is None:
        return True
    return all(
        argument.child_count == 1 or _is_constant(argument.children[-1])
        for argument in _descend(arguments, _ARGUMENT_LISTS)
        if argument.type == "func_arg_with_default"
    )


def _is_simple(root: Node) -> bool:
    """Say whether each expression here is a constant or name, or a cast of one."""
    stack = [root]
    while stack:
        children = stack.pop().children
        for child in children:
            if child.type in _EXPRESSIONS:
                parts = [part.type for part in child.children]
                is_cast = len(parts) == 3 and parts[1] == "::"
                if not is_cast and (len(parts) != 1 or parts[0] not in _SIMPLE):
                    return False
        stack.extend(children)
    return True


def _is_constant(value: Node) -> bool:
    """Say whether an expression is one constant, with or without a cast."""
    while value.type != "AexprConst":
        children = value.children
        is_cast = len(children) == 3 and children[1].type == "::"
        if len(children) != 1 and not is_cast:
            return False
        value = children[0]
    return True


def _string_body(
    literal: SqlLiteral,
    symbol: PgSymbol | None,
    language: str | None,
    source: bytes,
    only_code: bool,
) -> PgBody:
    dollar = source[literal.start : literal.start + 1] == b"$"
    return PgBody(
        symbol,
        language,
        PgSpan(literal.content_start, literal.content_end),
        "dollar" if dollar else "quoted",
        literal.exact,
        only_code,
    )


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
