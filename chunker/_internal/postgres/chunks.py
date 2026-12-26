"""Turn a PostgreSQL file into chunks: one for each statement, in file order.

The chunks come from the records of :func:`read_structure`, not from a walk over
the syntax tree as in other languages. That walk would need the tree of the
prepared text and knowledge of which nodes are statements, and both are in the
``structure`` module already.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from chunker._internal.postgres.prepare import prepare_sql
from chunker._internal.postgres.structure import read_structure
from chunker.core import _line_ending_offsets, _physical_row
from chunker.types import CodeChunk

if TYPE_CHECKING:
    from chunker._internal.postgres.structure import PgSpan, PgSymbol


def postgres_chunks(source: bytes, extract_metadata: bool = True) -> list[CodeChunk]:
    """Return the chunks of a PostgreSQL file, without a file path.

    Text that the grammar cannot read gets no chunk of its own, and bad SQL never
    raises.
    An empty file, a file with only comments and a file without any readable
    statement therefore give an empty list.

    Raises:
        LanguageNotFoundError: If the `postgres` grammar is not available
        ParserError: If its parser cannot be created
    """
    structure = read_structure(prepare_sql(source))
    items: list[tuple[PgSpan, str, PgSymbol | None]] = [
        (symbol.span, f"create_{symbol.kind}_statement", symbol)
        for symbol in structure.symbols
    ]
    items += [
        (
            statement.span,
            "do_statement" if statement.is_do_block else "statement",
            None,
        )
        for statement in structure.statements
    ]
    items.sort(key=lambda item: item[0].start)

    line_ends = _line_ending_offsets(source)
    chunks = []
    for span, node_type, symbol in items:
        start_line = _physical_row(line_ends, span.start)
        name = _route_name(symbol) if symbol else None
        chunks.append(
            CodeChunk(
                language="postgres",
                file_path="",
                node_type=node_type,
                start_line=start_line,
                end_line=_physical_row(line_ends, span.end),
                byte_start=span.start,
                byte_end=span.end,
                parent_context="",
                content=source[span.start : span.end].decode("utf-8", "replace"),
                parent_route=[node_type],
                qualified_route=[f"{node_type}:{name or f'anon@{start_line}'}"],
                metadata=_metadata(symbol) if symbol and extract_metadata else {},
            )
        )
    return chunks


def _route_name(symbol: PgSymbol) -> str | None:
    """Return the name that tells an object from others of its kind.

    Functions may share a name if their argument types differ, and triggers and
    policies if they are on different tables.
    """
    if symbol.name is None:
        return None
    name = f"{symbol.schema}.{symbol.name}" if symbol.schema else symbol.name
    if symbol.kind in ("function", "procedure"):
        return f"{name}({', '.join(symbol.argument_types)})"
    # A statement with a syntax error can lack its table.
    if symbol.kind in ("trigger", "policy") and symbol.table:
        return f"{name} ON {symbol.table}"
    return name


def _metadata(symbol: PgSymbol) -> dict[str, Any]:
    if symbol.name is None:
        return {}
    metadata: dict[str, Any] = {"symbol": symbol.name}
    if symbol.kind in ("function", "procedure"):
        metadata["signature"] = {
            "name": symbol.name,
            "parameters": list(symbol.argument_types),
            "return_type": symbol.return_type,
        }
    return metadata
