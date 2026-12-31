"""Streaming support for large file processing.

Streams ``CodeChunk`` objects from a file without materializing the full chunk
list. The memory-mapped traversal shares language predicates, declaration
selection and Svelte template markers with the regular file walker.

Classes:
    StreamingChunker: Stream chunks from a file using memory-mapped I/O.
    FileMetadata: Metadata about a processed file.

Functions:
    chunk_file_streaming: Stream chunks from a file.
    compute_file_hash: Compute SHA256 hash of a file.
    get_file_metadata: Get metadata about a file.
"""

from __future__ import annotations

import hashlib
import mmap
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ._internal.chunk_parse import parse_chunk_source
from ._internal.file_utils import FileMetadata as _CacheFileMetadata
from .core import (
    _build_retrieval_metadata,
    _chunk_file_text,
    _chunk_postgres,
    _extract_definition_name,
    _extract_signature,
    _is_r_markdown,
    _lone_cr_parse_copy,
    _chunk_line_offsets,
    _physical_row,
    _route_symbol_name,
    _select_declaration,
    _svelte_control_flow_chunks,
    resolve_chunk_predicates,
)
from .exceptions import ParsingError
from .languages import language_config_registry
from .metadata import MetadataExtractorFactory
from .parser import get_parser
from .types import CodeChunk, compute_symbol_id

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from tree_sitter import Node, Parser


@dataclass
class FileMetadata:
    path: str
    size: int
    hash: str
    mtime: float


def compute_file_hash(file_path: Path | str, chunk_size: int = 8192) -> str:
    """Compute SHA256 hash of a file.

    Args:
        file_path: Path to the file
        chunk_size: Size of chunks to read (default: 8192)
    """
    file_path = Path(file_path)
    hash_obj = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            hash_obj.update(chunk)
    return hash_obj.hexdigest()


def get_file_metadata(file_path: Path | str) -> FileMetadata:
    """Get metadata about a file."""
    file_path = Path(file_path)
    stat = file_path.stat()
    return FileMetadata(
        path=str(file_path),
        size=stat.st_size,
        hash=compute_file_hash(file_path),
        mtime=stat.st_mtime,
    )


class StreamingChunker:
    """Stream chunks from a file, yielding each as its node is visited.

    The regular and streaming walkers share declaration selection and Svelte
    template markers. Streaming builds path-based IDs as it visits each node,
    keeping only the active ancestor chain for parent links. PostgreSQL and
    R Markdown files are the exception: all their chunks are built before the
    first one is yielded.
    """

    def __init__(self, language: str):
        self.language = language
        self._extractor = MetadataExtractorFactory.create_extractor(language)

    @property
    def parser(self) -> Parser:
        # Fetch the caller thread's own parser each access. get_parser() is
        # thread-local by construction (PARSER phase), so a StreamingChunker
        # instance shared across threads never hands one Parser to two threads.
        return get_parser(self.language)

    def _walk_streaming(
        self,
        node: Node,
        mmap_data: mmap.mmap | bytes,
        file_path: str,
        parent_ctx: str | None = None,
        parent_chunk: CodeChunk | None = None,
        parent_route: list[str] | None = None,
        parent_qualified_route: list[str] | None = None,
        include_retrieval_metadata: bool = False,
        should_chunk: Callable[[str], bool] | None = None,
        should_ignore: Callable[[str], bool] | None = None,
        line_offsets: Sequence[int] | None = None,
    ) -> Iterator[CodeChunk]:
        """Yield chunks as they're found without building a full list in memory.

        ``mmap_data`` is the byte buffer ``node`` was parsed from (an ``mmap`` or
        a ``bytes`` object — ``vfs_chunker`` calls this directly as
        ``chunker._walk_streaming(root, content, path)``). ``should_chunk`` is
        the per-language chunk predicate. Both predicates are resolved at the
        top of the walk; ignored nodes stop traversal just as they do in
        ``chunk_file``. A list has the nodes that come next, so a deep tree
        cannot exceed Python's recursion limit.
        """
        if line_offsets is None:
            line_offsets = _chunk_line_offsets(mmap_data, self.language)
        if should_chunk is None or should_ignore is None:
            default_chunk, default_ignore = resolve_chunk_predicates(self.language)
            if should_chunk is None:
                should_chunk = default_chunk
            if should_ignore is None:
                should_ignore = default_ignore
        context = (
            parent_ctx,
            parent_chunk,
            parent_route or [],
            parent_qualified_route or [],
        )
        pending = [(node, context)]
        while pending:
            node, context = pending.pop()
            parent_ctx, parent_chunk, parent_route, parent_qualified_route = context
            if self.language == "svelte" and node.type in {"document", "source_file"}:
                for marker in _svelte_control_flow_chunks(
                    mmap_data, bool(line_offsets), file_path
                ):
                    if include_retrieval_metadata:
                        marker.metadata = _build_retrieval_metadata(marker)
                        marker.symbol_id = compute_symbol_id(
                            self.language, file_path, "template"
                        )
                    yield marker
            if should_ignore(node.type) or (
                self.language in {"ruby", "python"} and not node.is_named
            ):
                continue

            selection = _select_declaration(
                node, mmap_data, self.language, should_chunk
            )
            if selection is not None:
                kind, end_node = selection
                # Extract content from the memory-mapped (or bytes) source.
                text = mmap_data[node.start_byte : end_node.end_byte].decode(
                    "utf-8",
                    errors="strict" if self.language == "baml" else "replace",
                )
                current_route = [*parent_route, kind]
                start_line = node.start_point[0] + 1
                def_name = _extract_definition_name(node, mmap_data, self.language)
                if def_name:
                    qualified_name = f"{kind}:{def_name}"
                else:
                    qualified_name = f"{kind}:anon@{start_line}"
                current_qualified_route = [*parent_qualified_route, qualified_name]
                chunk = CodeChunk(
                    language=self.language,
                    file_path=file_path,
                    node_type=kind,
                    start_line=(
                        _physical_row(line_offsets, node.start_byte)
                        if line_offsets
                        else start_line
                    ),
                    end_line=(
                        _physical_row(line_offsets, end_node.end_byte)
                        if line_offsets
                        else end_node.end_point[0] + 1
                    ),
                    byte_start=node.start_byte,
                    byte_end=end_node.end_byte,
                    parent_context=parent_ctx or "",
                    content=text,
                    parent_chunk_id=(parent_chunk.node_id if parent_chunk else None),
                    parent_route=current_route,
                    qualified_route=current_qualified_route,
                )
                if include_retrieval_metadata:
                    chunk.metadata = _build_retrieval_metadata(chunk)
                    name = self._symbol_name(node, mmap_data, chunk)
                    if name:
                        chunk.symbol_id = compute_symbol_id(
                            self.language, file_path, name
                        )
                yield chunk
                # Pre-order: this chunk is the parent of its own descendants, so
                # parent links are resolved in a single pass (no second materialized
                # pass needed).
                parent_ctx = node.type
                parent_chunk = chunk
                parent_route = current_route
                parent_qualified_route = current_qualified_route

            context = (parent_ctx, parent_chunk, parent_route, parent_qualified_route)
            pending.extend([(child, context) for child in reversed(node.children)])

    def _symbol_name(
        self, node: Node, source: mmap.mmap | bytes, chunk: CodeChunk
    ) -> str | None:
        """Return the name that ``chunk_file()`` makes the symbol ID from.

        This is None if the chunk has no name of its own: ``metadata["symbol"]`` can
        then be the name or type of a parent. It is also None if the chunk contains
        U+FFFD: ``chunk_file()`` replaces invalid UTF-8 by it, so names can differ.
        """
        if "\ufffd" in chunk.content:
            return None
        signature = None
        if self._extractor is not None:
            try:
                signature = _extract_signature(
                    self._extractor, node, cast("bytes", source), self.language
                )
            except UnicodeDecodeError:  # For example in a decorator before the node.
                return None
        if signature is not None and signature.name:
            return signature.name
        return _route_symbol_name(chunk.qualified_route[-1])

    def chunk_file_streaming(
        self,
        path: Path,
        include_retrieval_metadata: bool = False,
    ) -> Iterator[CodeChunk]:
        """Stream chunks from a file using memory-mapped I/O.

        Unknown/unsupported languages raise ``LanguageNotFoundError`` (from the
        thread-local ``get_parser`` via ``self.parser``) — an explicit error,
        never a silent empty result.
        """
        # Check if file is empty
        if path.stat().st_size == 0:
            return

        with (
            Path(path).open("rb") as f,
            mmap.mmap(
                f.fileno(),
                0,
                access=mmap.ACCESS_READ,
            ) as mmap_data,
        ):
            yield from self._chunk_mapping(mmap_data, path, include_retrieval_metadata)

    def _chunk_mapping(
        self, mmap_data: mmap.mmap, path: Path, include_retrieval_metadata: bool = False
    ) -> Iterator[CodeChunk]:
        if self.language == "postgres":
            yield from _chunk_postgres(
                mmap_data[:],
                str(path),
                include_retrieval_metadata=include_retrieval_metadata,
            )
            return
        if _is_r_markdown(path, self.language):
            yield from _chunk_file_text(
                mmap_data[:].decode("utf-8", errors="replace"),
                path,
                self.language,
                str(path),
                False,
                include_retrieval_metadata,
            )
            return
        should_chunk, should_ignore = resolve_chunk_predicates(self.language)
        if self.language == "baml":
            mmap_data[:].decode("utf-8")
        # CR-only Python parses a CR->LF copy with identical offsets; the
        # walk still slices the raw mapped bytes (treesitter-chunker#471).
        parse_copy = _lone_cr_parse_copy(mmap_data, self.language)
        tree = parse_chunk_source(
            self.parser, mmap_data if parse_copy is None else parse_copy, self.language
        )
        root = tree.root_node
        config = language_config_registry.get(self.language)
        if config and config.strict_parse and root.has_error:
            raise ParsingError(self.language, "syntax error in source")
        yield from self._walk_streaming(
            root,
            mmap_data,
            str(path),
            include_retrieval_metadata=include_retrieval_metadata,
            should_chunk=should_chunk,
            should_ignore=should_ignore,
        )


_COPY_BLOCK_SIZE = 1024 * 1024


def _can_snapshot_streaming(path: Path) -> bool:
    info = path.stat()
    return stat.S_ISREG(info.st_mode) and info.st_size > 0


def _streaming_snapshot(
    path: Path, language: str
) -> tuple[list[CodeChunk], _CacheFileMetadata] | None:
    """Copy in bounded blocks. Return None if private storage is unavailable."""
    # The lookup may have raced a replacement. Apply the public reader's
    # stat-zero shortcut and ordinary handling of special files at capture.
    if not _can_snapshot_streaming(path):
        return None
    digest = hashlib.sha256()
    size = 0
    try:
        snapshot = tempfile.TemporaryFile(mode="w+b", buffering=0)
    except OSError:
        return None
    with snapshot:
        with path.open("rb") as source:
            if os.fstat(source.fileno()).st_size == 0:
                return None
            # Some regular pseudo-files allow reads but reject mapping. Keep
            # ordinary streaming's source error. Never access the live map.
            mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ).close()
            while block := source.read(_COPY_BLOCK_SIZE):
                try:
                    if snapshot.write(block) != len(block):
                        return None
                except OSError:
                    return None
                digest.update(block)
                size += len(block)
            mtime = os.fstat(source.fileno()).st_mtime
        metadata = _CacheFileMetadata(path, size, digest.hexdigest(), mtime)
        if not size:
            return [], metadata
        try:
            snapshot.flush()
            mapping = mmap.mmap(snapshot.fileno(), 0, access=mmap.ACCESS_READ)
        except OSError:
            return None
        with mapping:
            chunks = list(StreamingChunker(language)._chunk_mapping(mapping, path))
        return chunks, metadata


def chunk_file_streaming(
    path: str | Path,
    language: str,
    include_retrieval_metadata: bool = False,
) -> Iterator[CodeChunk]:
    """Stream chunks from a file without loading everything into memory."""
    chunker = StreamingChunker(language)
    yield from chunker.chunk_file_streaming(
        Path(path),
        include_retrieval_metadata=include_retrieval_metadata,
    )
