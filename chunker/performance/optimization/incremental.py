"""Incremental parsing implementation using Tree-sitter's capabilities."""

import difflib
import logging

from tree_sitter import Parser, Tree

from chunker.interfaces.performance import (
    IncrementalParser as IncrementalParserInterface,
)
from chunker.interfaces.performance import _EditRange
from chunker.parser import get_parser, list_languages
from chunker.types import CodeChunk

logger = logging.getLogger(__name__)


class IncrementalParser(IncrementalParserInterface):
    """Support for incremental parsing of file changes using Tree-sitter."""

    def __init__(self):
        """Initialize incremental parser."""
        # Reverse map from a tree-sitter ``Language`` object to its registered
        # name, populated lazily as trees of new languages are encountered.
        # NOTE: we deliberately do NOT cache ``Parser`` instances here — parsers
        # are stateful and incremental parsing runs under concurrency, so each
        # re-parse acquires its parser fresh via the thread-local ``get_parser``
        # lease (IF-0-PARSER-1) instead of sharing one cached Parser.
        self._language_names: dict[object, str] = {}
        logger.info("Initialized IncrementalParser")

    def parse_incremental(
        self,
        old_tree: Tree,
        source: bytes,
        changed_ranges: list[_EditRange],
        language: str | None = None,
    ) -> Tree:
        """Parse incrementally based on changes.

        Tree-sitter supports incremental parsing by providing edit information
        about what changed in the source code.

        Args:
            old_tree: Previous parse tree
            source: New source code
            changed_ranges: Edits from detect_changes, in old-source coordinates
            language: Optional language name. When omitted the language is
                detected from ``old_tree`` so the re-parse uses the tree's REAL
                grammar (never a hardcoded default).

        Returns:
            New parse tree
        """
        if not old_tree or not hasattr(old_tree, "root_node"):
            raise ValueError("Invalid old_tree provided")
        parser = self._get_parser_for_tree(old_tree, language)
        old_root = old_tree.root_node
        old_source = old_root.text
        if old_source is None or any(
            start < old_root.start_byte or end > old_root.end_byte
            for start, end, _, _ in changed_ranges
        ):
            # The root can omit leading whitespace. Without the replaced bytes
            # we cannot compute the old end point for an edit in that prefix.
            return parser.parse(source)

        # Edit right to left to keep earlier old-source coordinates valid.
        # Only the slice in the final source needs the shift from earlier edits.
        shift = sum(new_end - old_end for _, old_end, new_end, _ in changed_ranges)
        for start_byte, old_end_byte, new_end_byte, start_point in reversed(
            changed_ranges
        ):
            shift -= new_end_byte - old_end_byte
            removed = old_source[
                start_byte - old_root.start_byte : old_end_byte - old_root.start_byte
            ]
            inserted = source[start_byte + shift : new_end_byte + shift]
            old_tree.edit(
                start_byte=start_byte,
                old_end_byte=old_end_byte,
                new_end_byte=new_end_byte,
                start_point=start_point,
                old_end_point=self._point_after(start_point, removed),
                new_end_point=self._point_after(start_point, inserted),
            )
        new_tree = parser.parse(source, old_tree)
        logger.debug("Incremental parse completed. Changes: %s", len(changed_ranges))
        return new_tree

    def detect_changes(
        self,
        old_source: bytes,
        new_source: bytes,
    ) -> list[_EditRange]:
        """Detect changed ranges between sources.

        Uses difflib to find the differences and converts them to Tree-sitter
        edit format.

        Args:
            old_source: Previous source code
            new_source: New source code

        Returns:
            Edits ordered by start_byte. Each contains (start_byte, old_end_byte,
            start_byte + replacement length in bytes, start_point).
        """
        old_lines = old_source.splitlines(keepends=True)
        new_lines = new_source.splitlines(keepends=True)
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        changes = []
        start_byte = 0
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            old_end_byte = start_byte + sum(map(len, old_lines[old_start:old_end]))
            if tag != "equal":
                new_end_byte = start_byte + sum(map(len, new_lines[new_start:new_end]))
                start_point = self._calculate_point(old_source, start_byte)
                changes.append((start_byte, old_end_byte, new_end_byte, start_point))
            start_byte = old_end_byte
        logger.debug("Detected %s change ranges", len(changes))
        return changes

    def update_chunks(
        self,
        old_chunks: list[CodeChunk],
        _old_tree: Tree,
        _new_tree: Tree,
        changed_ranges: list[_EditRange],
    ) -> list[CodeChunk]:
        """Update chunks based on incremental changes.

        Returns chunks outside the changed byte ranges, with shifted byte
        offsets. Line numbers and chunk IDs are carried over. A complete
        result requires extracting chunks from the new tree.

        Args:
            old_chunks: Previous chunks
            _old_tree: Previous parse tree
            _new_tree: New parse tree
            changed_ranges: Ranges that changed

        Returns:
            Updated chunk list
        """
        if not changed_ranges:
            return old_chunks
        affected_chunk_ids = set()
        for chunk in old_chunks:
            for start_byte, old_end_byte, _new_end_byte, _ in changed_ranges:
                if chunk.byte_start < old_end_byte and chunk.byte_end > start_byte:
                    affected_chunk_ids.add(chunk.chunk_id)
                    break

        logger.info(
            "Incremental update: %d chunks affected out of %d",
            len(affected_chunk_ids),
            len(old_chunks),
        )

        updated_chunks = []
        for chunk in old_chunks:
            if chunk.chunk_id not in affected_chunk_ids:
                updated_chunk = self._adjust_chunk_offsets(chunk, changed_ranges)
                updated_chunks.append(updated_chunk)
            else:
                logger.debug("Chunk %s needs re-parsing", chunk.chunk_id)
        return updated_chunks

    def _get_parser_for_tree(
        self,
        tree: Tree,
        language: str | None = None,
    ) -> Parser:
        """Acquire a parser for the tree's REAL language.

        The language is taken from the explicit ``language`` argument when
        provided, otherwise detected from the tree itself. The parser is
        acquired fresh from the thread-local ``get_parser`` lease
        (IF-0-PARSER-1) rather than a shared cached instance, because
        incremental parsing may run concurrently.
        """
        resolved = language or self._detect_language(tree)
        return get_parser(resolved)

    def _detect_language(self, tree: Tree) -> str:
        """Resolve the registered language name for ``tree``.

        Reverse-maps the tree's ``Language`` object to its registered name by
        comparing against the available languages. Never falls back to a
        hardcoded default: an unresolvable tree raises rather than silently
        re-parsing with the wrong grammar.
        """
        tree_language = getattr(tree, "language", None)
        if tree_language is None:
            raise ValueError("Cannot determine language: tree has no language")

        cached = self._language_names.get(tree_language)
        if cached is not None:
            return cached

        for name in list_languages():
            try:
                candidate = get_parser(name).language
            except Exception as exc:  # noqa: BLE001 - skip unloadable grammars
                logger.debug("Skipping language %s during detection: %s", name, exc)
                continue
            if candidate == tree_language:
                self._language_names[tree_language] = name
                return name

        raise ValueError(
            "Could not determine the language of the provided tree; "
            "refusing to fall back to a default grammar",
        )

    @staticmethod
    def _calculate_point(source: bytes, byte_offset: int) -> tuple[int, int]:
        """Calculate row and column from byte offset.

        Args:
            source: Source code
            byte_offset: Byte position

        Returns:
            Tuple of (row, column)
        """
        if byte_offset <= 0:
            return 0, 0
        return (
            source.count(b"\n", 0, byte_offset),
            min(byte_offset, len(source)) - (source.rfind(b"\n", 0, byte_offset) + 1),
        )

    @classmethod
    def _point_after(cls, start_point: tuple[int, int], text: bytes) -> tuple[int, int]:
        row, column = cls._calculate_point(text, len(text))
        start_row, start_column = start_point
        return start_row + row, column if row else start_column + column

    @classmethod
    def _adjust_chunk_offsets(
        cls,
        chunk: CodeChunk,
        changed_ranges: list[_EditRange],
    ) -> CodeChunk:
        """Adjust chunk byte offsets based on changes.

        Args:
            chunk: Original chunk
            changed_ranges: List of changes

        Returns:
            Chunk with adjusted offsets
        """
        byte_adjustment = 0
        for start_byte, old_end_byte, new_end_byte, _ in changed_ranges:
            if start_byte <= chunk.byte_start:
                byte_adjustment += new_end_byte - old_end_byte
        if byte_adjustment != 0:
            return CodeChunk(
                language=chunk.language,
                file_path=chunk.file_path,
                node_type=chunk.node_type,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                byte_start=chunk.byte_start + byte_adjustment,
                byte_end=chunk.byte_end + byte_adjustment,
                parent_context=chunk.parent_context,
                content=chunk.content,
                chunk_id=chunk.chunk_id,
                parent_chunk_id=chunk.parent_chunk_id,
                references=chunk.references,
                dependencies=chunk.dependencies,
            )
        return chunk
