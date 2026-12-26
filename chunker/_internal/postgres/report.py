"""Say what a PostgreSQL file creates and uses, and what of it was not read.

Boundary IR builds its records from this report. A consumer checks rules such as
"nothing here writes to this table" with them, and a missing entry makes such a rule
pass by mistake. So whatever the other modules did not read must be in ``unread``, and
``references_read`` must be False for a statement that can use more than is listed.
"""

from __future__ import annotations

import sys
from bisect import bisect_left, bisect_right
from importlib.metadata import distributions, version
from pathlib import Path
from typing import TYPE_CHECKING, Any

from chunker._internal.postgres.bodies import (
    PgReferences,
    plpgsql_language,
    read_references,
)
from chunker._internal.postgres.prepare import prepare_sql
from chunker._internal.postgres.structure import PgSpan, read_structure
from chunker.core import _line_ending_offsets, _physical_row
from chunker.parser import acquire_parser

if TYPE_CHECKING:
    from collections.abc import Callable

    from tree_sitter import Language

    from chunker._internal.postgres.prepare import PreparedSql
    from chunker._internal.postgres.structure import PgStructure, PgSymbol

_PLPGSQL_MODULE = "treesitter_chunker_plpgsql_grammar"
_PLPGSQL_PACKAGE = "treesitter-chunker-plpgsql-grammar"
_EDGE_TYPES = {"read": "reads", "write": "writes", "call": "calls"}


def postgres_report(source: bytes, *, fail_fast: bool = False) -> dict[str, Any]:
    """Return what is in a file, as values that JSON can hold.

    - ``statements``: one entry for each chunk of the file, in the same order, with its
      span, the ``kind`` of the node and the ``sql`` for its metadata.
    - ``references``: what the routine bodies use. ``statement`` is an index.
    - ``unread``: what was not read, and the ``reason``.
    - ``skipped``: what is not SQL: psql commands, variables and COPY data.

    An error while the bodies are read is raised only with ``fail_fast``. Otherwise the
    file has no references, and ``unread`` has a ``reader_failed``.
    """
    prepared = prepare_sql(source)
    structure = read_structure(prepared)
    unread: list[dict[str, Any]] = []
    is_known = True
    try:
        found = read_references(prepared, structure)
    except Exception as exc:
        if fail_fast:
            raise
        is_known = False
        found = PgReferences((), (), ())
        unread.append({"reason": "reader_failed", "exception": type(exc).__name__})

    line_ends = _line_ending_offsets(source)

    def at(span: PgSpan) -> dict[str, int]:
        return {
            "byte_start": span.start,
            "byte_end": span.end,
            "start_line": _physical_row(line_ends, span.start),
            # The line of the last byte, as for the calls of other languages.
            "end_line": _physical_row(line_ends, max(span.start, span.end - 1)),
        }

    def text(span: PgSpan) -> str:
        return source[span.start : span.end].decode(errors="replace")

    symbols = {symbol.span: symbol for symbol in structure.symbols}
    others = {
        item.span: "do_statement" if item.is_do_block else "statement"
        for item in structure.statements
    }
    spans = sorted([*symbols, *others], key=lambda span: span.start)
    starts = [span.start for span in spans]

    def statement_of(span: PgSpan) -> int:
        return bisect_right(starts, span.start) - 1

    unread += [
        {"reason": "syntax_error", "location": at(span)} for span in structure.errors
    ]
    unread += [
        {
            "reason": item.reason,
            "location": at(item.span),
            "language": item.body.language,
            "statement": statement_of(item.body.span),
        }
        for item in found.unread
    ]
    with_body = {statement_of(body.span) for body in structure.bodies}
    unread += [
        {"reason": "body_missing", "location": at(span), "statement": index}
        for index, span in enumerate(spans)
        if index not in with_body and _needs_body(symbols.get(span), others.get(span))
    ]
    unread += [
        {"reason": "schema_elements", "location": at(span)}
        for span in structure.schemas
    ]
    unread += [
        {"reason": "psql_variable", "location": at(span)}
        for span in structure.unknown_names
    ]
    unread += [
        {"reason": "psql_gexec", "location": at(PgSpan(span.start, span.end))}
        for span in prepared.spans
        if span.command == "gexec"
    ]
    try:
        source.decode()
    except UnicodeDecodeError as exc:
        # The names with these bytes are not in the output as they are in the file.
        location = at(PgSpan(exc.start, exc.end))
        unread.append({"reason": "invalid_utf8", "location": location})
        is_known = False
    complete = (
        _read_in_full(prepared, structure, found, spans, statement_of)
        if is_known
        else set()
    )

    references = [
        {
            "statement": statement_of(item.body.span),
            "type": _EDGE_TYPES[item.kind],
            "reference": f"{item.schema}.{item.name}" if item.schema else item.name,
            "location": at(item.span),
            "sql": {"schema": item.schema, "name": item.name},
        }
        for item in found.references
    ]
    references += [
        {
            "statement": statement_of(item.body.span),
            "type": "executes",
            "reference": text(item.span),
            "location": at(item.span),
        }
        for item in found.dynamic
    ]
    statements = []
    for index, span in enumerate(spans):
        symbol = symbols.get(span)
        sql: dict[str, Any] = _symbol_metadata(symbol) if symbol else {}
        sql["references_read"] = index in complete
        statements.append(
            {
                "span": [span.start, span.end],
                "kind": symbol.kind if symbol else others[span],
                "sql": sql,
            }
        )
    return {
        "statements": statements,
        "references": references,
        "unread": unread,
        "skipped": [
            {
                "kind": span.kind,
                **({"command": span.command} if span.kind == "command" else {}),
                **at(PgSpan(span.start, span.end)),
            }
            for span in prepared.spans
            if span.kind in ("command", "variable", "copy_data")
        ],
    }


def _needs_body(symbol: PgSymbol | None, other: str | None) -> bool:
    if symbol:
        return symbol.kind in ("function", "procedure")
    return other == "do_statement"


def _symbol_metadata(symbol: PgSymbol) -> dict[str, Any]:
    name = symbol.name_span
    return {
        "schema": symbol.schema,
        "name": symbol.name,
        "name_span": [name.start, name.end] if name else None,
        "argument_types": list(symbol.argument_types),
        "return_type": symbol.return_type,
        "language": symbol.language,
        "table": symbol.table,
        "function": symbol.function,
    }


def _read_in_full(
    prepared: PreparedSql,
    structure: PgStructure,
    found: PgReferences,
    spans: list[PgSpan],
    statement_of: Callable[[PgSpan], int],
) -> set[int]:
    """Return the statements whose every reference is in ``found``.

    These are only functions, procedures and DO blocks: those with a body that was read
    in full, and with nothing outside it that can call a function. Text that could not
    be read, or that psql changes, may not touch the statement either.
    """
    bodies = {
        statement_of(body.span) for body in structure.bodies if body.only_code
    } - {statement_of(item.body.span) for item in found.unread}
    errors = _Spans(
        [(span.start, span.end) for span in structure.errors]
        # On another path through an "\if", psql can read all after this differently.
        + [(start, len(prepared.text)) for start, _ in prepared.maybe_data[:1]]
    )
    skipped = _Spans(
        [(span.start, span.end) for span in prepared.spans]
        + [(span.start, span.end) for span in structure.unknown_names]
    )
    variables = _Spans(
        [(span.start, span.end) for span in prepared.spans if span.kind == "variable"]
    )
    read = set()
    for index in bodies:
        span = spans[index]
        before = spans[index - 1].end if index else 0
        after = spans[index + 1].start if index + 1 < len(spans) else len(prepared.text)
        # Up to the semicolon, because an unread option can follow the last one.
        semicolon = prepared.text.find(b";", span.end, after)
        end = after if semicolon < 0 else semicolon
        # A variable right before the statement is a part of it, and can hold any SQL.
        start = max(before, prepared.text.rfind(b";", before, span.start) + 1)
        if (
            not errors.touch(before, end)
            and not skipped.touch(span.start + 1, end - 1)
            and not variables.touch(start, span.start)
        ):
            read.add(index)
    return read


class _Spans:
    """Spans that may overlap, to ask whether one touches a range."""

    def __init__(self, spans: list[tuple[int, int]]) -> None:
        self.starts: list[int] = []
        self.ends: list[int] = []
        for start, end in sorted(spans):
            if self.ends and start <= self.ends[-1]:
                self.ends[-1] = max(end, self.ends[-1])
            else:
                self.starts.append(start)
                self.ends.append(end)

    def touch(self, start: int, end: int) -> bool:
        index = bisect_left(self.ends, start)
        return index < len(self.ends) and self.starts[index] <= end


def postgres_grammar_versions() -> str:
    """Name the grammars that read a `postgres` file, for cache keys and `run`.

    The versions of both grammars come from the grammars that were loaded, and that of
    the PL/pgSQL package from the metadata next to its module, if it is there.
    """
    try:
        with acquire_parser("postgres") as parser:
            sql = _semantic_version(parser.language)
    except Exception:
        # The file itself gets the error when it is read.
        sql = "missing"
    try:
        language = plpgsql_language()
    except Exception:
        # Installed, but not usable with this tree-sitter.
        return f"grammar={sql}:plpgsql={_plpgsql_package_version()}:plpgsql-grammar=unusable"
    if language is None:
        return f"grammar={sql}:plpgsql=missing"
    return (
        f"grammar={sql}:plpgsql={_plpgsql_package_version()}:"
        f"plpgsql-grammar={_semantic_version(language)}"
    )


def _semantic_version(language: Language | None) -> str:
    parts = language.semantic_version if language else None
    return ".".join(map(str, parts)) if parts else "unknown"


def _plpgsql_package_version() -> str:
    # Do not import the module here: an error in that is one way to get here.
    try:
        file = getattr(sys.modules.get(_PLPGSQL_MODULE), "__file__", None)
        if file:
            folder = str(Path(file).parent.parent)
            for package in distributions(name=_PLPGSQL_PACKAGE, path=[folder]):
                return package.version or "unknown"
        return version(_PLPGSQL_PACKAGE) or "unknown"
    except Exception:
        # Not there, or damaged.
        return "unknown"
