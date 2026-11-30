"""Parse chunk input with tree offsets relative to its physical bytes."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    import mmap

    from tree_sitter import Parser, Tree


def parse_chunk_source(
    parser: Parser, source: bytes | mmap.mmap, language: str
) -> Tree:
    """Work around the Dockerfile grammar's handling of CRLF continuations."""
    if language != "dockerfile" or source.find(b"\r\n") < 0:
        # The binding accepts mmap's buffer directly despite its bytes-only stub.
        return parser.parse(cast("bytes", source))

    # bytes and mmap both support slicing; only bytes has replace/count.
    raw = source[:]
    tree = parser.parse(raw.replace(b"\r\n", b"\n"))
    row = 0
    previous = 0
    for match in re.finditer(b"\r\n", raw):
        offset = match.start()
        row += raw.count(b"\n", previous, offset)
        column = offset - (raw.rfind(b"\n", previous, offset) + 1)
        previous = offset
        # Replace the LF. A pure insertion would attach the CR to a node
        # ending just before that LF and give the instruction a trailing CR.
        tree.edit(
            start_byte=offset,
            old_end_byte=offset + 1,
            new_end_byte=offset + 2,
            start_point=(row, column),
            old_end_point=(row + 1, 0),
            new_end_point=(row + 1, 0),
        )
    return tree
