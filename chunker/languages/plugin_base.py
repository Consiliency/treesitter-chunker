"""Plugin system base classes for tree-sitter-chunker.

This module provides the plugin interface that wraps around the language
configuration system from Phase 2.1.
"""

from __future__ import annotations

import logging
import subprocess
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, SupportsIndex, cast, overload

from chunker._internal.chunk_parse import parse_chunk_source
from chunker.types import CodeChunk

from .base import PluginConfig

if TYPE_CHECKING:
    from pathlib import Path

    from tree_sitter import Node, Parser

    from chunker.boundary import SemanticResolver

    from .base import LanguageConfig
logger = logging.getLogger(__name__)


class _FileOffsetBytes(bytes):
    """One node's bytes, sliced with offsets into the whole file."""

    _file_offset: int

    def __new__(cls, text: bytes, file_offset: int) -> _FileOffsetBytes:
        self = super().__new__(cls, text)
        self._file_offset = file_offset
        return self

    @overload
    def __getitem__(self, key: SupportsIndex, /) -> int: ...

    @overload
    def __getitem__(self, key: slice, /) -> bytes: ...

    def __getitem__(self, key: SupportsIndex | slice, /) -> int | bytes:
        if not isinstance(key, slice):
            return super().__getitem__(key)
        start, stop = (
            bound if bound is None else max(bound - self._file_offset, 0)
            for bound in (key.start, key.stop)
        )
        return super().__getitem__(slice(start, stop, key.step))


class _ChunkSource(bytes):
    """A chunk's text as ordinary bytes, plus a view that takes file offsets."""

    by_file_offset: _FileOffsetBytes


def name_source(source: bytes) -> bytes:
    """Return the source that `get_node_name` can slice with node offsets.

    `source` is usually the whole file and is returned unchanged. When it comes
    from `get_context_for_children` it holds only the chunk's text.
    """
    return source.by_file_offset if isinstance(source, _ChunkSource) else source


class LanguagePlugin(ABC):
    """Abstract base class for language-specific chunking plugins.

    This wraps around the LanguageConfig system to provide backward
    compatibility with the plugin architecture.
    """

    PLUGIN_API_VERSION = "1.0"

    def __init__(self, config: PluginConfig | None = None):
        self.config = config or PluginConfig()
        self._parser: Parser | None = None
        self._parser_injected: bool = False
        self._language_config: LanguageConfig | None = None
        self._validate_plugin()

    @staticmethod
    @property
    @abstractmethod
    def language_name() -> str:
        """Return the language identifier (e.g., 'python', 'rust')."""

    @staticmethod
    @property
    @abstractmethod
    def supported_extensions() -> set[str]:
        """Return set of file extensions this plugin handles (e.g., {'.py', '.pyi'})."""

    @property
    def chunk_node_types(self) -> set[str]:
        """Return set of tree-sitter node types to chunk."""
        if self.config.chunk_types:
            return self.config.chunk_types
        return self.default_chunk_types

    @staticmethod
    @property
    @abstractmethod
    def default_chunk_types() -> set[str]:
        """Return default set of node types to chunk for this language."""

    @property
    def plugin_version(self) -> str:
        """Return the plugin version. Override in subclasses."""
        return "1.0.0"

    @property
    def minimum_api_version(self) -> str:
        """Return minimum required API version. Override if needed."""
        return "1.0"

    @property
    def plugin_metadata(self) -> dict[str, Any]:
        """Return plugin metadata. Override to add custom metadata."""

        def _resolve(value: Any) -> Any:
            # Handle @staticmethod @property patterns gracefully
            try:
                if isinstance(value, (set, list, tuple)):
                    return value
                if isinstance(value, str):
                    return value
                if callable(value):
                    return value()
            except Exception:
                return value
            return value

        extensions = _resolve(self.supported_extensions)
        if isinstance(extensions, property):
            try:
                extensions = extensions.fget(self) if extensions.fget else []
            except Exception:
                extensions = []
        chunk_types = _resolve(self.default_chunk_types)
        if isinstance(chunk_types, property):
            try:
                chunk_types = chunk_types.fget(self) if chunk_types.fget else []
            except Exception:
                chunk_types = []
        return {
            "name": self.__class__.__name__,
            "language": _resolve(self.language_name),
            "version": self.plugin_version,
            "api_version": self.minimum_api_version,
            "extensions": list(extensions) if extensions is not None else [],
            "chunk_types": list(chunk_types) if chunk_types is not None else [],
        }

    def set_parser(self, parser: Parser) -> None:
        """Set the tree-sitter parser for this plugin."""
        self._parser = parser
        self._parser_injected = True

    def process_node(
        self,
        node: Node,
        source: bytes,
        file_path: str,
        parent_context: str | None = None,
    ) -> CodeChunk | None:
        """
        Process a single node into a chunk.

        Args:
            node: Tree-sitter node to process
            source: Source code bytes
            file_path: Path to the source file
            parent_context: Context from parent node (e.g., class name for methods)

        Returns:
            CodeChunk if node should be chunked, None otherwise
        """
        if node.type not in self.chunk_node_types:
            return None
        chunk = self.create_chunk(node, source, file_path, parent_context)
        if chunk and self.should_include_chunk(chunk):
            return chunk
        return None

    def create_chunk(
        self,
        node: Node,
        source: bytes,
        file_path: str,
        parent_context: str | None = None,
    ) -> CodeChunk:
        """Create a CodeChunk from a node. Can be overridden for custom behavior."""
        content = source[node.start_byte : node.end_byte].decode(
            "utf-8",
            errors="replace",
        )
        return CodeChunk(
            language=self.language_name,
            file_path=file_path,
            node_type=node.type,
            start_line=node.start_point[0] + 1,
            end_line=node.end_point[0] + 1,
            byte_start=node.start_byte,
            byte_end=node.end_byte,
            parent_context=parent_context or "",
            content=content,
        )

    def should_include_chunk(self, chunk: CodeChunk) -> bool:
        """Apply filters to determine if chunk should be included."""
        lines = chunk.end_line - chunk.start_line + 1
        if lines < self.config.min_chunk_size:
            return False
        return not (self.config.max_chunk_size and lines > self.config.max_chunk_size)

    def semantic_resolvers(self) -> tuple[SemanticResolver, ...]:
        """Return optional semantic resolvers exposed by this plugin."""
        return ()

    def walk_tree(
        self,
        node: Node,
        source: bytes,
        file_path: str,
        parent_context: str | None = None,
    ) -> list[CodeChunk]:
        """
        Recursively walk the tree and extract chunks.

        Args:
            node: Current tree-sitter node
            source: Source code bytes
            file_path: Path to the source file
            parent_context: Context from parent node

        Returns:
            List of CodeChunk objects
        """
        chunks: list[CodeChunk] = []
        chunk = self.process_node(node, source, file_path, parent_context)
        if chunk:
            chunks.append(chunk)
            parent_context = self.get_context_for_children(node, chunk)
        for child in node.children:
            chunks.extend(self.walk_tree(child, source, file_path, parent_context))
        return chunks

    @staticmethod
    def get_context_for_children(_node: Node, chunk: CodeChunk) -> str:
        """
        Get context string to pass to children nodes.
        Can be overridden for language-specific context building.
        """
        return chunk.node_type

    @staticmethod
    def _node_source(node: Node, chunk: CodeChunk) -> bytes:
        """Return the chunk's text for looking up the name of `node`.

        Custom `get_node_name` methods see ordinary bytes. Built-in ones slice
        with file offsets, so they go through `name_source`.
        """
        source = _ChunkSource(chunk.content.encode("utf-8"))
        text: bytes = source
        # Offsets only fit the chunk's text if it is as long as the node's.
        # Replaced invalid UTF-8 or a widened chunk makes it longer.
        if node.text is not None and len(node.text) != len(text):
            text = node.text
        source.by_file_offset = _FileOffsetBytes(text, node.start_byte)
        return source

    def chunk_file(self, file_path: Path) -> list[CodeChunk]:
        """Parse a file and return chunks."""
        source = file_path.read_bytes()
        tree = parse_chunk_source(
            self._thread_safe_parser(), source, cast("str", self.language_name)
        )
        return self.walk_tree(tree.root_node, source, str(file_path))

    def _thread_safe_parser(self) -> Parser:
        """Return a parser owned by the calling thread.

        A plugin instance is cached globally (plugin_manager._instances) and thus
        shared across threads, so its stored `self._parser` must NOT be used for
        production parsing — that would run one Parser on multiple threads
        (segfault). Production instances are never injected, so they fetch the
        calling thread's own thread-local parser via `get_parser` (PARSER phase),
        and any failure PROPAGATES — it must never fail open to the shared parser.

        The only path that uses the stored parser is an EXPLICIT single-threaded
        test injection via `set_parser()` (e.g. custom test grammars like zig/julia
        that the factory registry cannot provide), gated on `self._parser_injected`.
        """
        if self._parser_injected and self._parser is not None:
            return self._parser
        from chunker.parser import get_parser

        # language_name is an abstract @property (str) whose base def omits self,
        # so mypy infers Callable[[], str]; at runtime it is the str value.
        return get_parser(cast("str", self.language_name))

    @staticmethod
    @abstractmethod
    def get_node_name(node: Node, source: bytes) -> str | None:
        """
        Extract a human-readable name from a node (e.g., function name).
        Used for better context building.
        """

    def _validate_plugin(self) -> None:
        """Validate plugin compatibility and requirements."""
        if not self._is_api_compatible():
            raise RuntimeError(
                f"Plugin {self.__class__.__name__} requires API version {self.minimum_api_version} but system provides {self.PLUGIN_API_VERSION}",
            )
        try:
            _ = self.language_name
            _ = self.supported_extensions
            _ = self.default_chunk_types
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError(
                f"Plugin {self.__class__.__name__} failed validation: {e}",
            ) from e
        logger.debug(
            "Plugin %s v%s validated successfully for language '%s'",
            self.__class__.__name__,
            self.plugin_version,
            self.language_name,
        )

    def _is_api_compatible(self) -> bool:
        """Check if plugin is compatible with current API version."""

        def parse_version(version: str) -> tuple[int, int]:
            """Parse version string to tuple of (major, minor)."""
            parts = version.split(".")
            major = int(parts[0])
            minor = int(parts[1]) if len(parts) > 1 else 0
            return major, minor

        current_version = parse_version(self.PLUGIN_API_VERSION)
        required_version = parse_version(self.minimum_api_version)
        return (
            current_version[0] == required_version[0]
            and current_version[1] >= required_version[1]
        )
