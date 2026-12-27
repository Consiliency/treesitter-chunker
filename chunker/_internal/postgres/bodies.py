"""Read which tables and functions the routine bodies of a PostgreSQL file use.

A PL/pgSQL body is parsed with the optional ``treesitter_chunker_plpgsql_grammar``
package, which finds the statements but keeps the SQL in them as plain text. Each
piece of that SQL is then parsed with the ``postgres`` grammar, as is a whole
``LANGUAGE sql`` body.

Every span is a pair of byte offsets into the original file.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from importlib.metadata import distributions
from typing import TYPE_CHECKING, Literal, NamedTuple

from tree_sitter import Language, Parser

from chunker._internal.postgres.prepare import prepare_sql
from chunker._internal.postgres.structure import (
    PgBody,
    PgSpan,
    PgStructure,
    _child,
    _decode,
    _descend,
    _name_parts,
    _options,
    read_structure,
)
from chunker.parser import acquire_parser

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tree_sitter import Node

    from chunker._internal.postgres.prepare import PreparedSql, SkippedSpan

ReferenceKind = Literal["read", "write", "call"]
UnreadReason = Literal[
    "unsupported_language",
    "body_syntax_error",
    "embedded_sql_error",
    "inexact_offsets",
    "too_large",
    "grammar_missing",
]


@dataclass(frozen=True, slots=True)
class PgReference:
    """One place where a body names a table or a function.

    Every reference is unresolved. Name and schema are copied from the SQL being
    parsed, after decoding any string around it. The span is in the original file.
    Nothing here says which object they stand for, or whether there is one.

    - ``read``: a table or view in a query, in ``COPY ... TO``, after ``LIKE`` in
      CREATE TABLE, after ``REFERENCES``, or after ``FROM`` in CREATE STATISTICS.
    - ``write``: the target of INSERT, UPDATE, DELETE, MERGE, TRUNCATE, ``COPY ...
      FROM`` or SELECT INTO. Also a table, view, sequence or index that any other
      statement names, such as ``CREATE TABLE t``, ``ALTER TABLE t``, ``LOCK t`` or
      ``DROP INDEX i``.
    - ``call``: a function or procedure that is called, or that any other
      statement names, such as ``DROP FUNCTION f`` or ``CREATE TRIGGER``.

    ``named_only`` tells the uses from the mere names among them.

    A name that could also mean something else is reported, because a missing
    reference is worse than an extra one. For example, a trigger function can
    read a transition table, which looks like any other table.

    Not reported, although a body can depend on them:

    - Types, even when the type is the row of a table, as in ``t%ROWTYPE``,
      ``t.c%TYPE`` and ``NULL::t``.
    - Functions behind an operator or cast, or called like a column, as in
      ``t.f`` for ``f(t)``.
    - Syntax that never calls a function by its name, such as COALESCE, CAST and
      ``SUBSTRING(x FROM 1)``. It can only stand for one that PostgreSQL has built
      in, and so can ``JSON_OBJECT``, even with a plain list of arguments.
    - Names in a string, as in ``nextval('s')`` or ``'t'::regclass``, unless the
      string is the whole SQL of an EXECUTE.
    - Functions that a statement gives to the object it defines or alters: in the
      option list of an aggregate, operator, type or text search object, after
      ``HANDLER``, ``INLINE``, ``VALIDATOR`` or ``SUPPORT``, and after ``FROM`` in
      CREATE CONVERSION.
    - Indexes in a statement about their table or materialized view: ``CREATE
      INDEX i ON t``, ``CLUSTER t USING i``, ``CLUSTER i ON t``, and ``CLUSTER ON
      i`` or ``USING INDEX i`` after ALTER.
    - New names: after ``RENAME TO`` or ``SEQUENCE NAME``, and of the function,
      procedure or aggregate that a CREATE statement makes.
    """

    # The body in PgStructure.bodies that holds the reference, even if it lies in
    # another DO block or function inside that body.
    body: PgBody
    kind: ReferenceKind
    name: str
    # Everything before the last dot, or None when the name has no dot.
    schema: str | None
    # The whole name, with its schema.
    span: PgSpan
    # True if the statement only names or stores the name, as in DROP FUNCTION f.
    # False if running it can call the function, or read or change the rows.
    named_only: bool


@dataclass(frozen=True, slots=True)
class PgDynamicSql:
    """An EXECUTE of SQL that the body does not spell out in one string.

    What that SQL uses is unknown. ``EXECUTE name`` in SQL, which runs a prepared
    statement, counts as one too.
    """

    body: PgBody
    # The expression after EXECUTE, or the name of the prepared statement.
    span: PgSpan


@dataclass(frozen=True, slots=True)
class PgUnread:
    """A body, or a part of one, whose references are not reported.

    - ``unsupported_language``: neither ``sql`` nor ``plpgsql``, or not known.
    - ``grammar_missing``: PL/pgSQL, but its grammar is not installed.
    - ``body_syntax_error``: the grammar cannot read the body, or psql puts the value
      of a variable here or skips a branch of an ``\\if``. Only BEGIN ATOMIC and RETURN
      bodies can have the last two, and the text around them is read.
    - ``embedded_sql_error``: the same for SQL inside a PL/pgSQL body or EXECUTE.
    - ``inexact_offsets``: escapes in the string hide where its text is in the file.
    - ``too_large``: more than eight strings that hold code lie in each other.
    """

    body: PgBody
    span: PgSpan
    reason: UnreadReason


@dataclass(frozen=True, slots=True)
class PgReferences:
    """What the bodies of one file use, each part in file order.

    A body was read in full only if `unread` has no entry for it. Even then, what
    it runs through an entry in `dynamic` is unknown.
    """

    references: tuple[PgReference, ...]
    dynamic: tuple[PgDynamicSql, ...]
    unread: tuple[PgUnread, ...]


# After a syntax error, the time to parse can grow with the square of the length.
# So the parse of a text at least this long stops at the first one. That is not
# done for a shorter text, because it makes the parse of valid text slower.
_STOP_AT_ERROR_FROM = 4096
# How deep bodies, and strings for EXECUTE, may lie in each other. The innermost
# text is prepared and parsed again on every level.
_MAX_LEVEL = 8

# What the grammar has directly below these is read, not written.
_READS = frozenset(
    {"table_ref", "simple_select", "TableLikeClause"}
    | {"ConstraintElem", "ColConstraintElem"},
)
# Directly below these are aliases, constraints, types, or the function that is
# being created.
_NOT_USED = frozenset(
    {"locked_rels_list", "constraints_set_list"}
    | {"CreateFunctionStmt", "DefineStmt", "AexprConst"},
)
# Where a statement only names an object, and does not run a function or touch rows:
# nowhere, everywhere, or everywhere but in the parts that it runs at once.
_Naming = Literal["nowhere", "everywhere", "outside_code"]
# These run nothing of what they contain, but for the exceptions below. For example,
# CREATE VIEW and CREATE TRIGGER only store it. A statement that is not here counts as
# one that uses its names: it is worse to miss a use than to report one too many.
_ONLY_NAMING = frozenset(
    {"CommentStmt", "SecLabelStmt", "GrantStmt", "RevokeStmt", "LockStmt"}
    | {"DropStmt", "RemoveFuncStmt", "RemoveAggrStmt"}
    | {"RenameStmt", "AlterOwnerStmt", "AlterObjectSchemaStmt"}
    | {"AlterObjectDependsStmt", "AlterFunctionStmt", "AlterSeqStmt"}
    | {"AlterExtensionContentsStmt", "AlterOpFamilyStmt", "AlterPolicyStmt"}
    | {"AlterPublicationStmt", "AlterPropGraphStmt", "CreateStmt"}
    | {"CreateForeignTableStmt", "ImportForeignSchemaStmt", "CreateSeqStmt"}
    | {"CreateDomainStmt", "CreateStatsStmt", "CreateCastStmt", "CreateOpClassStmt"}
    | {"CreateTransformStmt", "CreateTrigStmt", "CreateEventTrigStmt"}
    | {"CreatePolicyStmt", "CreatePublicationStmt", "CreatePropGraphStmt"}
    | {"CreateFunctionStmt", "RuleStmt", "ViewStmt"},
)
# These can also run expressions, and read the table after REFERENCES, for the rows
# that are already there.
_NAMING_AND_RUNNING = frozenset({"AlterTableStmt", "IndexStmt"})
_CODE_IN_THOSE = frozenset(
    {"a_expr", "func_expr_windowless", "ConstraintElem", "ColConstraintElem"},
)
# PostgreSQL computes the bounds of a partition at once, and also what is constant in a
# partition key, a generated column or an exclusion constraint, such as f(1) in a + f(1).
# In a routine that the body creates, each statement counts by itself.
_CODE_ANYWHERE = frozenset({"PartitionBoundSpec", "PartitionSpec", "opt_routine_body"})
_CONSTRAINTS = frozenset({"ConstraintElem", "ColConstraintElem"})
_COMPUTED_CONSTRAINTS = frozenset({"kw_generated", "kw_exclude"})
# These only hold relations.
_RELATION_HOLDERS = frozenset(
    {"relation_expr", "extended_relation_expr", "qualified_name_list"},
)
_RELATIONS = frozenset({"qualified_name"})
_FUNCTIONS = frozenset({"func_name", "function_with_argtypes"})
# These have special syntax, with a list node of its own. With any other arguments,
# PostgreSQL looks for a function of that name. In func_expr_common_subexpr of its
# gram.y, these are the only two: the rest gets no function or a name in pg_catalog.
_CALLED_BY_NAME = {"kw_overlay": "overlay_list", "kw_substring": "substr_list"}
# The grammar takes ``= ANY (array)`` for a call, and ``SELECT (a)`` in it too. A real
# function with one of these names needs quotes.
_NOT_FUNCTIONS = frozenset({b"any", b"all", b"some", b"select", b"values", b"with"})
# The grammar does not know these words before a subquery. Without the word, the rest
# has the same names. The group is for other uses of the word: as a name after a
# dot, and in GRANT ALL (column).
_ARRAY_QUERY = re.compile(
    rb"(\.\s*+\w++|\b(?:grant|revoke|for)\s++all\b)|(?<![\w$\x80-\xff])(?:any|all|some)"
    rb"(?=\s*+\([\s(]*+(?:select|table|values|with)\b)",
    re.IGNORECASE,
)
# An any_name after one of these is a relation, and after the last two a column.
_COLUMN_WORDS = frozenset({"kw_column", "kw_by"})
_RELATION_WORDS = _COLUMN_WORDS | {
    "kw_on",
    "kw_table",
    "kw_view",
    "kw_sequence",
    "kw_index",
}

# These can stand between the word and the name.
_FILLERS = frozenset({"kw_concurrently", "kw_if", "kw_exists"})
_ANY_NAMES = frozenset({"any_name", "any_name_list"})
_WITH = frozenset({"with_clause", "opt_with_clause"})
_CTE_LISTS = frozenset({"cte_list"})

_DOUBLED_QUOTE = re.compile(rb"''")
_QUOTED_NAME = re.compile(rb'"(?:[^"]|"")*+"')
# The scanner of the PL/pgSQL grammar does not know every white space.
_SPACES = bytes.maketrans(b"\f\v", b"  ")
_DOLLAR_IN_NAME = re.compile(rb"(?<=[\w$])\$|\$(?!\d)")
# The patterns below are for the result of _simplify.
_CURSOR_CALL = re.compile(rb"\s*+\w++\s*+(?:\(|\Z)")
_TOKEN = re.compile(rb"\w++|[^\s\w]")
# The space at the end is the closing quote of the last name, if it has one.
_VARIABLE = rb"(?:\$\d++|[a-z_]\w*+)(?:\s*+\.\s*+[a-z_]\w*+)*+"
_INTO = re.compile(
    rb"into\b\s*+(?:strict\b\s*+)?%b(?:\s*+,\s*+%b)*+ ?" % (_VARIABLE, _VARIABLE),
    re.IGNORECASE,
)


class _Text(NamedTuple):
    """Text to read, and where it is in the file."""

    prepared: PreparedSql
    # Turns an offset in the prepared text into one in the file.
    to_file: Callable[[int], int]
    # The reason to give for SQL that does not parse.
    reason: UnreadReason
    level: int

    def span(self, start: int, end: int) -> PgSpan:
        return PgSpan(self.to_file(start), self.to_file(end))


class _Form(NamedTuple):
    """What to put around a piece of SQL to get whole statements."""

    before: bytes = b""
    after: bytes = b""
    # Whether the piece starts with the name of a cursor.
    cursor: bool = False


_STATEMENT = _Form()
_EXPRESSION = _Form(b"SELECT ")
_ARGUMENT = _Form(b"SELECT f(", b")")
_CURSOR = _Form(b"SELECT ", cursor=True)
_ATOMIC = _Form(b"CREATE FUNCTION f() BEGIN ATOMIC ", b" END")
# Where the PL/pgSQL grammar has a whole statement: directly below these nodes, after
# these words, and after the last two without its first word. Everywhere else it has
# an expression or a list of them.
_WITH_STATEMENTS = frozenset({"stmt_execsql", "for_query"})
_BEFORE_QUERY = frozenset({"kw_for", "kw_is", "kw_query"})
_FIRST_WORDS = frozenset({"kw_call", "kw_do"})
# Only in these does PL/pgSQL have an INTO of its own.
_WITH_INTO = frozenset({"stmt_execsql", "stmt_dynexecute"})


class _Visit(NamedTuple):
    """A step of the walk to a node, with what holds for the names in it."""

    node: Node
    kind: ReferenceKind | None
    naming: _Naming


class _Bind(NamedTuple):
    """A step of the walk that puts a CTE in scope (1) or takes it out (-1)."""

    name: bytes
    change: int


def read_references(prepared: PreparedSql, structure: PgStructure) -> PgReferences:
    """Read which tables and functions the routine bodies in a file use.

    Takes the results of prepare_sql and read_structure for the same file. Bad SQL
    never raises. What was not read in a body is in `unread`. A routine whose body
    could not be found is not: see `structure.errors`.

    Raises:
        LanguageNotFoundError: If the `postgres` grammar is not available
        ParserError: If its parser cannot be created
    """
    with acquire_parser("postgres") as sql_parser:
        reader = _Reader(sql_parser, _plpgsql_parser())
        file = _Text(prepared, lambda offset: offset, "body_syntax_error", 0)
        for body in structure.bodies:
            reader.owner = body
            reader.read_body(body, file)
    return PgReferences(
        tuple(sorted(reader.references, key=_start)),
        tuple(sorted(reader.dynamic, key=_start)),
        tuple(sorted(reader.unread, key=_start)),
    )


def _start(entry: PgReference | PgDynamicSql | PgUnread) -> int:
    return entry.span.start


def _plpgsql_parser() -> Parser | None:
    language = plpgsql_language()
    return Parser(language) if language else None


def plpgsql_language() -> Language | None:
    """Return the PL/pgSQL grammar, or None if its package is not installed.

    A package that is installed but damaged is an error: to install it would do nothing.
    """
    try:
        from treesitter_chunker_plpgsql_grammar import language_plpgsql
    except ImportError:
        if any(distributions(name="treesitter-chunker-plpgsql-grammar")):
            raise
        return None
    return Language(language_plpgsql())


class _Reader:
    """Collects what the bodies of one file use."""

    # The body in `structure.bodies` that is being read.
    owner: PgBody

    def __init__(self, sql_parser: Parser, plpgsql_parser: Parser | None) -> None:
        self.sql_parser = sql_parser
        self.plpgsql_parser = plpgsql_parser
        self.references: list[PgReference] = []
        self.dynamic: list[PgDynamicSql] = []
        self.unread: list[PgUnread] = []

    def skip(self, span: PgSpan, reason: UnreadReason) -> None:
        self.unread.append(PgUnread(self.owner, span, reason))

    def read_body(self, body: PgBody, text: _Text) -> None:
        start, end = body.span.start, body.span.end
        if body.delimiter != "atomic":
            self.read_string(text, start, end, body.exact, body.language)
        elif body.language != "sql":
            self.skip(text.span(start, end), "unsupported_language")
        else:
            code = text.prepared.text[start:end].rstrip()
            is_block = text.prepared.text[start - 6 : start].lower() == b"atomic"
            if self.read_sql(text, start, code, _ATOMIC if is_block else _EXPRESSION):
                # Unlike the strings around other bodies, psql reads this text.
                for gap in _gaps(text.prepared, start, end):
                    self.skip(text.span(gap.start, gap.end), "body_syntax_error")

    def read_string(
        self,
        outer: _Text,
        start: int,
        end: int,
        exact: bool,
        language: str | None,
        reason: UnreadReason = "body_syntax_error",
    ) -> None:
        """Read the body, or the SQL for EXECUTE, in the content of a string."""
        whole = outer.span(start, end)
        if language not in {"sql", "plpgsql"}:
            self.skip(whole, "unsupported_language")
            return
        if outer.level == _MAX_LEVEL:
            self.skip(whole, "too_large")
            return
        value = outer.prepared.source[start:end]
        # The offsets in the value of each quote that is doubled in the file.
        quotes: list[int] = []
        if not exact:
            found = _DOUBLED_QUOTE.finditer(value)
            quotes = [quote.start() - index for index, quote in enumerate(found)]
            value = value.replace(b"''", b"'")
            if value != _value(outer.prepared, start):
                self.skip(whole, "inexact_offsets")
                return

        def to_file(offset: int) -> int:
            return outer.to_file(start + offset + bisect_left(quotes, offset))

        prepared = prepare_sql(value, psql=False)
        text = _Text(prepared, to_file, reason, outer.level + 1)
        if prepared.spans:
            # A quote or comment in it is never closed.
            self.skip(whole, reason)
        elif language == "plpgsql" and self.plpgsql_parser is None:
            # Last, because the package does not help with the other reasons.
            self.skip(whole, "grammar_missing")
        elif language == "plpgsql":
            self.read_plpgsql(text)
        else:
            self.read_sql(text, 0, prepared.text, _STATEMENT)

    def read_plpgsql(self, text: _Text) -> None:
        assert self.plpgsql_parser is not None
        code = _simplify(text.prepared)
        root = _parse(self.plpgsql_parser, code)
        if root is None:
            self.skip(text.span(0, len(code)), text.reason)
            return
        text = text._replace(reason="embedded_sql_error")
        nodes = [root]
        while nodes:
            node = nodes.pop()
            self.read_pieces(text, code, node)
            nodes.extend(node.children)

    def read_pieces(self, text: _Text, code: bytes, node: Node) -> None:
        """Read the SQL directly below one node of a PL/pgSQL body."""
        word = ""
        word_start = 0
        in_parens = False
        for child in node.children:
            if child.type != "sql_expression":
                word, word_start = child.type, child.start_byte
                in_parens = in_parens or word == "("
                continue
            start = word_start if word in _FIRST_WORDS else child.start_byte
            if text.prepared.text[start - 1 : start] == b'"':
                # _simplify puts a space in place of the quote before a name, and
                # no SQL comes right after another name.
                start -= 1
            sql = bytearray(text.prepared.text[start : child.end_byte].rstrip())
            end = start + len(sql)
            if word == "kw_execute":
                literal = text.prepared.literals.get(start)
                is_name = text.prepared.text[start : start + 1] == b'"'
                if literal and literal.end == end and not is_name:
                    self.read_string(
                        text,
                        literal.content_start,
                        literal.content_end,
                        literal.exact,
                        "sql",
                        "embedded_sql_error",
                    )
                    continue
                self.dynamic.append(PgDynamicSql(self.owner, text.span(start, end)))
            if node.type in _WITH_INTO and (
                into := _find_into(code[start:end], node.type)
            ):
                # PostgreSQL also puts spaces here before it parses the SQL.
                sql[slice(*into)] = b" " * (into[1] - into[0])
            if (
                node.type in _WITH_STATEMENTS
                or word in _BEFORE_QUERY
                or word in _FIRST_WORDS
            ):
                form = _STATEMENT
            elif in_parens:
                # An argument for a cursor, which can have a name, as in "k := 1".
                form = _ARGUMENT
            else:
                form = _EXPRESSION
            if node.type == "for_query" and _CURSOR_CALL.match(code, start, end):
                # FOR r IN c(1) LOOP: c is a cursor unless this is a statement.
                forms = [form, _CURSOR]
            else:
                forms = [form]
            self.read_sql(text, start, bytes(sql), *forms, one=True)

    def read_sql(
        self, text: _Text, start: int, sql: bytes, *forms: _Form, one: bool = False
    ) -> bool:
        """Read SQL from `start` in the text, in the first form that parses.

        With `one`, it must be one statement. Return whether a form does.
        """

        def blank(match: re.Match[bytes]) -> bytes:
            return match.group(1) or b" " * len(match.group())

        # The second is for the few statements that need the word to parse.
        for code in dict.fromkeys((_ARRAY_QUERY.sub(blank, sql), sql)):
            for form in forms:
                root = _parse(self.sql_parser, form.before + code + form.after)
                if root and not (one and _statement_count(root) != 1):
                    self.walk(root, text, start - len(form.before), form)
                    return True
        self.skip(text.span(start, start + len(sql)), text.reason)
        return False

    def read_routine(self, text: _Text, start: int, end: int) -> None:
        """Read the body of a DO or CREATE FUNCTION statement inside a body."""
        prepared = prepare_sql(text.prepared.source[start:end], psql=False)
        structure = read_structure(prepared)
        inner = text._replace(
            prepared=prepared,
            to_file=lambda offset: text.to_file(start + offset),
            reason="body_syntax_error",
        )
        for body in structure.bodies:
            self.read_body(body, inner)
        if structure.errors or not structure.bodies:
            self.skip(text.span(start, end), text.reason)

    def walk(self, root: Node, text: _Text, base: int, form: _Form) -> None:
        """Record every name in a tree whose first byte is at `base` in the text."""
        source = text.prepared.source
        first = base + len(form.before) + form.cursor
        in_scope: Counter[bytes] = Counter()

        def key(part: Node) -> bytes:
            return _lookup_key(
                text.prepared, base + part.start_byte, base + part.end_byte
            )

        def add(kind: ReferenceKind | None, parts: list[Node], naming: _Naming) -> None:
            if not kind or not parts or base + parts[0].start_byte < first:
                return
            if kind == "read" and len(parts) == 1 and in_scope[key(parts[0])]:
                return
            start, name = base + parts[0].start_byte, base + parts[-1].start_byte
            end = base + parts[-1].end_byte
            if kind == "call" and source[start:end].lower() in _NOT_FUNCTIONS:
                return
            if next(_gaps(text.prepared, start, end), None):
                # The name has a psql variable, which is in `unread`.
                return
            schema = (
                _decode(source[start : base + parts[-2].end_byte])
                if len(parts) > 1
                else None
            )
            self.references.append(
                PgReference(
                    self.owner,
                    kind,
                    _decode(source[name:end]),
                    schema,
                    text.span(start, end),
                    naming != "nowhere",
                )
            )

        # Each node with the kind of a relation there, or None if a name there is
        # not used.
        todo: list[_Visit | _Bind] = [_Visit(root, None, "nowhere")]
        # Whether the last word in the list of a publication was TABLES IN SCHEMA.
        # A name without a word of its own continues what is before it.
        in_schemas = False
        while todo:
            step = todo.pop()
            if isinstance(step, _Bind):
                in_scope[step.name] += step.change
                continue
            node, kind, naming = step
            if node.type in _RELATIONS:
                add(kind, _name_parts(node), naming)
            elif node.type == "PublicationObjSpec":
                if node.children[0].type.startswith("kw_"):
                    in_schemas = node.children[0].type == "kw_tables"
                if not in_schemas:
                    add(kind, _name_parts(node), naming)
            elif node.type in _FUNCTIONS:
                add(kind and "call", _name_parts(node), naming)
            elif node.type == "func_expr_common_subexpr":
                word = node.children[0]
                special = _CALLED_BY_NAME.get(word.type)
                if special and not _child(node.children, special):
                    add("call", [word], naming)
            elif node.type == "ExecuteStmt":
                name = _child(node.children, "name")
                if name:
                    start, end = base + name.start_byte, base + name.end_byte
                    if not next(_gaps(text.prepared, start, end), None):
                        span = text.span(start, end)
                        self.dynamic.append(PgDynamicSql(self.owner, span))
            elif node.type == "DoStmt" or node.type == "CreateFunctionStmt":
                start, end = base + node.start_byte, base + node.end_byte
                if not _child(node.children, "opt_routine_body"):
                    self.read_routine(text, start, end)
                elif any(_child(item.children, "func_as") for item in _options(node)):
                    # Two bodies are an error. The one that is not a string can hold
                    # many more such routines, so do not parse it again.
                    self.skip(text.span(start, end), text.reason)
            naming = _naming_below(node, naming)
            for parts in _other_relations(node):
                add("write", parts, naming)
            kind = _kind_below(node, kind)
            todo.extend(reversed(_steps(node, kind, naming, key)))


def _parse(parser: Parser, code: bytes) -> Node | None:
    """Return the root of the tree, or None if the text has a syntax error."""
    if len(code) < _STOP_AT_ERROR_FROM:
        root = parser.parse(code).root_node
        return None if root.has_error else root

    failed = False

    def log(_kind: object, message: str) -> None:
        # Logged when no way to go on without an error is left. Nothing else tells
        # this before the end of the parse.
        nonlocal failed
        failed = failed or message.startswith("resume")

    parser.logger = log
    try:
        root = parser.parse(
            lambda offset, _position: code[offset : offset + 1024],
            progress_callback=lambda _offset, _has_error: failed,
        ).root_node
    except ValueError:
        # Stopped by the callback.
        parser.reset()
        return None
    finally:
        del parser.logger
    return None if root.has_error else root


def _value(prepared: PreparedSql, content_start: int) -> bytes | None:
    """Return the value of the quoted string whose content starts here."""
    # The opening quote can have a prefix: E or U&.
    for size in (1, 2, 3):
        literal = prepared.literals.get(content_start - size)
        if literal:
            return literal.value
    return None


def _gaps(prepared: PreparedSql, start: int, end: int) -> Iterator[SkippedSpan]:
    """Yield what psql replaces or leaves out between two offsets."""
    spans = prepared.spans
    index = bisect_left(spans, start, key=lambda span: span.start)
    while index < len(spans) and spans[index].start < end:
        if spans[index].kind != "command":
            yield spans[index]
        index += 1


def _simplify(prepared: PreparedSql) -> bytes:
    """Replace what the PL/pgSQL grammar misreads with the same number of bytes.

    It takes text in a string with escapes for code, does not know quoted names, and
    ends some words at a dollar sign.
    """
    text = bytearray(prepared.text)
    for literal in prepared.literals.values():
        if text[literal.start : literal.start + 1] != b'"':
            size = literal.end - literal.start
            text[literal.start : literal.end] = b"'" + b" " * (size - 2) + b"'"
    code = _QUOTED_NAME.sub(
        lambda name: b" " + b"_" * (len(name.group()) - 2) + b" ", text
    )
    return _DOLLAR_IN_NAME.sub(b"_", code).translate(_SPACES)


def _find_into(piece: bytes, statement: str) -> tuple[int, int] | None:
    """Find the INTO clause that PL/pgSQL takes out of a statement.

    Like PostgreSQL, take the first INTO: in EXECUTE the first outside parentheses,
    and elsewhere the first that does not belong to INSERT, MERGE or IMPORT FOREIGN
    SCHEMA. PostgreSQL knows INSERT and MERGE only by the word before INTO, so
    ``SELECT merge INTO t`` makes a table. It does not if a variable has that name,
    which is not checked here.
    """
    piece = piece.lower()
    execute = statement == "stmt_dynexecute"
    if b"into" not in piece or (not execute and re.match(rb"import\b", piece)):
        return None
    depth = 0
    before = previous = b""
    for token in _TOKEN.finditer(piece):
        word = token.group()
        depth += (word in {b"(", b"["}) - (word in {b")", b"]"})
        if word == b"into" and (
            depth == 0
            if execute
            else before == b"." or previous not in {b"insert", b"merge"}
        ):
            into = _INTO.match(piece, token.start())
            return into.span() if into else None
        before, previous = previous, word
    return None


def _statement_count(root: Node) -> int:
    return sum(child.type == "toplevel_stmt" for child in root.children)


def _lookup_key(prepared: PreparedSql, start: int, end: int) -> bytes:
    """Return a name as PostgreSQL compares it."""
    literal = prepared.literals.get(start)
    name = prepared.source[start:end]
    if literal and literal.value is not None:
        name = literal.value
    elif name.startswith(b'"'):
        name = name[1:-1].replace(b'""', b'"')
    else:
        name = name.lower()
    size = 63
    while 60 < size < len(name) and 0x80 <= name[size] < 0xC0:
        # PostgreSQL does not cut a character in two.
        size -= 1
    return name[:size]


def _kind_below(node: Node, kind: ReferenceKind | None) -> ReferenceKind | None:
    """Say how a relation directly below the node is used."""
    if node.type in _RELATION_HOLDERS:
        return kind
    if node.type in _NOT_USED:
        return None
    if node.type == "CopyStmt":
        direction = _child(node.children, "copy_from")
        return "read" if direction and _child(direction.children, "kw_to") else "write"
    return "read" if node.type in _READS else "write"


def _naming_below(node: Node, naming: _Naming) -> _Naming:
    """Say where in the node a name is only a name."""
    if node.type in _ONLY_NAMING:
        return "everywhere"
    if node.type in _NAMING_AND_RUNNING:
        return "outside_code"
    if node.type in _CODE_ANYWHERE:
        return "nowhere"
    if node.type in _CONSTRAINTS and node.children[0].type in _COMPUTED_CONSTRAINTS:
        return "nowhere"
    if naming == "outside_code" and node.type in _CODE_IN_THOSE:
        return "nowhere"
    return naming


def _steps(
    node: Node,
    kind: ReferenceKind | None,
    naming: _Naming,
    key: Callable[[Node], bytes],
) -> list[_Visit | _Bind]:
    """Return the children, with steps that put the CTEs of a WITH in scope.

    A CTE is in scope in the rest of its statement: also in its own query and in
    those before it with RECURSIVE, but otherwise only in what follows it.
    """
    children = node.children
    clause = next((child for child in children if child.type in _WITH), None)
    if clause is None:
        # PostgreSQL calls the function after TABLESAMPLE to read the query, so also when
        # it only stores the query. It does not compute the arguments then.
        sampling = node.type == "tablesample_clause"
        return [
            _Visit(
                child,
                kind,
                "nowhere" if sampling and child.type == "func_name" else naming,
            )
            for child in children
        ]
    clause = _child(clause.children, "with_clause") or clause
    ctes = [
        cte for cte in _descend(clause, _CTE_LISTS) if cte.type == "common_table_expr"
    ]
    names = [
        [key(name)] if (name := _child(cte.children, "name")) else [] for cte in ctes
    ]
    recursive = _child(clause.children, "kw_recursive") is not None
    steps: list[_Visit | _Bind] = []
    if recursive:
        steps += [_Bind(name, 1) for cte in names for name in cte]
    for cte, bound in zip(ctes, names, strict=True):
        steps.append(_Visit(cte, kind, naming))
        if not recursive:
            steps += [_Bind(name, 1) for name in bound]
    steps += [
        _Visit(child, kind, naming) for child in children if child.type not in _WITH
    ]
    steps += [_Bind(name, -1) for cte in names for name in cte]
    return steps


def _other_relations(node: Node) -> Iterator[list[Node]]:
    """Yield the names below a node that the grammar only calls any_name."""
    word = ""
    for child in node.children:
        if child.type == "object_type_any_name":
            word = child.children[-1].type
        elif child.type.startswith("kw_") and child.type not in _FILLERS:
            word = child.type
        elif child.type in _ANY_NAMES and word in _RELATION_WORDS:
            for name in _descend(child, _ANY_NAMES):
                if name.type == "any_name":
                    parts = _name_parts(name)
                    yield parts[:-1] if word in _COLUMN_WORDS else parts
