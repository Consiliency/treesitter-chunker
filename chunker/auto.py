"""Zero-configuration API for language detection and chunking.

This module provides a simple, zero-config interface for chunking code files
with automatic language detection and text fallback. It uses grammars that an
installed, admitted source provides and never downloads or builds one.
"""

from __future__ import annotations

import re
import warnings
from importlib.metadata import version as distribution_version
from io import StringIO
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from .chunker import chunk_file_with_token_limit, chunk_text_with_token_limit
from ._internal.registry import baml_companion_available
from ._internal.sql_setting import sql_language
from .contracts.auto_contract import AutoChunkResult, ZeroConfigContract
from .core import (
    _decode_errors,
    chunk_file,
    chunk_text,
    ensure_regular_file,
    resolve_chunk_predicates,
)
from .exceptions import (
    BamlExtraRequiredError,
    ChunkerError,
    LanguageNotFoundError,
    ParserError,
)
from .fallback.sliding_window_fallback import SlidingWindowFallback
from .languages import language_config_registry
from .parser import get_parser

if TYPE_CHECKING:
    from .contracts.registry_contract import UniversalRegistryContract
    from .types import CodeChunk


def _has_chunk_rules(language: str) -> bool:
    # Configured languages own their empty-result policy, including custom rules.
    if language_config_registry.get(language) is not None:
        return True
    grammar = get_parser(language).language
    if grammar is None:
        return True
    select, ignore = resolve_chunk_predicates(language)
    return any(
        grammar.node_kind_is_visible(i)
        and (kind := grammar.node_kind_for_id(i))
        and select(kind)
        and not ignore(kind)
        for i in range(grammar.node_kind_count)
    )


def _extraction_result(
    chunks: list[CodeChunk],
    language: str,
    unruled_source: str | None,
    file_path: Path | None = None,
) -> AutoChunkResult:
    metadata = {"file_path": str(file_path)} if file_path is not None else {}
    if (
        not chunks
        and unruled_source
        and not unruled_source.isspace()
        and "\0" not in unruled_source
    ):
        windows = []
        start_line = 1
        # Universal newline boundaries, retaining the original line endings.
        with StringIO(unruled_source, newline="") as source:
            for lines in batched(source, 50, strict=False):
                end_line = start_line + len(lines) - 1
                windows.append(
                    {
                        "content": "".join(lines),
                        "type": "fallback_lines",
                        "start_line": start_line,
                        "end_line": end_line,
                        "metadata": {"fallback_reason": "no_chunk_rules"},
                    }
                )
                start_line = end_line + 1
        metadata["fallback_reason"] = "no_chunk_rules"
        return AutoChunkResult(windows, language, False, True, metadata)

    chunk_dicts = []
    for chunk in chunks:
        item: dict[str, Any] = {
            "content": chunk.content,
            "type": chunk.node_type,
            "start_line": chunk.start_line,
            "end_line": chunk.end_line,
        }
        if getattr(chunk, "metadata", None):
            item["metadata"] = chunk.metadata
        chunk_dicts.append(item)
    metadata["tree_sitter_version"] = distribution_version("tree-sitter")
    return AutoChunkResult(chunk_dicts, language, False, False, metadata)


class ZeroConfigAPI(ZeroConfigContract):
    """Zero-configuration API for automatic chunking.

    This class provides a simple interface that:
    - Detects languages from file extensions and content
    - Uses grammars from installed, admitted sources (package-supplied, or
      local grammars under their pins); it never downloads or builds one
    - Falls back to text chunking for unavailable grammars and for nonblank,
      NUL-free sources when an unruled grammar yields no chunks
    """

    EXTENSION_MAP: ClassVar[dict[str, str]] = {
        ".baml": "baml",  # Provided by the optional BAML companion.
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "tsx",  # JSX needs the tsx grammar (typescript cannot parse it)
        ".java": "java",
        ".c": "c",
        ".h": "c",
        ".cc": "cpp",
        ".cpp": "cpp",
        ".cxx": "cpp",
        ".hpp": "cpp",
        ".rs": "rust",
        ".go": "go",
        ".rb": "ruby",
        ".php": "php",
        ".cs": "csharp",
        ".swift": "swift",
        ".kt": "kotlin",
        ".scala": "scala",
        ".r": "r",
        ".lua": "lua",
        ".jl": "julia",
        ".sh": "bash",
        ".bash": "bash",
        ".zsh": "bash",
        ".ps1": "powershell",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".json": "json",
        ".xml": "xml",
        ".html": "html",
        ".css": "css",
        ".scss": "css",
        ".sql": "sql",
        ".md": "markdown",
        ".rst": "rst",
        ".tex": "latex",
        ".vim": "vim",
        ".el": "elisp",
        ".clj": "clojure",
        ".ex": "elixir",
        ".exs": "elixir",
        ".erl": "erlang",
        ".hrl": "erlang",
        ".fs": "fsharp",
        ".fsx": "fsharp",
        ".ml": "ocaml",
        ".mli": "ocaml",
        ".pl": "perl",
        ".pm": "perl",
        ".dart": "dart",
        ".zig": "zig",
        ".nim": "nim",
        ".v": "verilog",
        ".vhdl": "vhdl",
        ".m": "matlab",
        ".f90": "fortran",
        ".f95": "fortran",
        ".cob": "cobol",
        ".pas": "pascal",
        ".asm": "asm",
        ".s": "asm",
    }
    SHEBANG_PATTERNS: ClassVar[dict[str, str]] = {
        "python[0-9.]*": "python",
        "ruby": "ruby",
        "node|nodejs": "javascript",
        "perl": "perl",
        "bash|sh": "bash",
        "zsh": "bash",
        "fish": "bash",
        "php": "php",
        "lua": "lua",
        "julia": "julia",
        "Rscript": "r",
    }

    def __init__(self, registry: UniversalRegistryContract):
        """Initialize the zero-config API.

        Args:
            registry: Universal language registry instance
        """
        self.registry = registry
        self._fallback_chunker = SlidingWindowFallback()

    def ensure_language(
        self,
        language: str,
        version: str | None = None,
    ) -> bool:
        """Report whether a language is available for use.

        Nothing is downloaded, built or updated: a grammar that is not
        installed and admitted stays unavailable until it is built with the
        grammar commands and pinned (user-config ``trusted-artifacts.json``
        or ``--trusted-artifacts``).

        Args:
            language: Language name
            version: Specific version required

        Returns:
            True if language is ready to use
        """
        if language == "baml":
            return baml_companion_available()
        # The automatic download-and-build is retired (maintainer decision,
        # 2026-11-01, extending M2 of treesitter-chunker#362): this only
        # reports whether an installed, admitted grammar is available. A
        # recorded install (registry metadata) is not enough: its output may
        # lack a pin, so the registry must actually provide a parser.
        if not self._has_admitted_parser(language):
            return False
        if version:
            return self.registry.get_language_version(language) == version
        return True

    def _has_admitted_parser(self, language: str) -> bool:
        """Return whether the registry provides a parser for ``language``."""
        try:
            parser = self.registry.get_parser(language)
        except (LanguageNotFoundError, ParserError, ValueError):
            # LanguageNotFoundError: no installed, admitted source.
            # ParserError: for example ParserInitError from a pinned grammar
            # that fails to load; availability stays a yes/no answer.
            # ValueError: registries that report "not available" this way
            # (the contract stub), or an incompatible grammar.
            return False
        return parser is not None

    def auto_chunk_file(
        self,
        file_path: str | Path,
        language: str | None = None,
        token_limit: int | None = None,
    ) -> AutoChunkResult:
        """Automatically chunk a file, recovering text for grammars without chunk rules.

        Args:
            file_path: Path to file
            language: Override language detection
            token_limit: Optional token limit for structural chunks

        Returns:
            Chunking result with metadata
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise ValueError(f"File not found: {file_path}")
        # Shebang detection and the fallback chunker open the file; reject
        # FIFOs and devices first (treesitter-chunker#435).
        ensure_regular_file(file_path)
        if not language:
            detected = self.detect_language(file_path)
            if not detected:
                content = file_path.read_text(encoding="utf-8", errors="replace")
                code_chunks = self._fallback_chunker.chunk_text(content, str(file_path))
                chunks = []
                for chunk in code_chunks:
                    chunk_dict = {
                        "content": chunk.content,
                        "type": chunk.node_type,
                        "start_line": chunk.start_line,
                        "end_line": chunk.end_line,
                    }
                    if hasattr(chunk, "metadata") and chunk.metadata:
                        chunk_dict["metadata"] = chunk.metadata
                    chunks.append(chunk_dict)
                return AutoChunkResult(
                    chunks=chunks,
                    language="unknown",
                    grammar_downloaded=False,
                    fallback_used=True,
                    metadata={"file_path": str(file_path)},
                )
            language = detected
        # Nothing is downloaded or built automatically (M2 of
        # treesitter-chunker#362), so this is always False.
        grammar_downloaded = False
        if language == "baml" and not baml_companion_available():
            raise BamlExtraRequiredError
        extracted = None
        unruled_source = None
        try:
            if self.registry.is_language_installed(language):
                if not _has_chunk_rules(language):
                    unruled_source = file_path.read_text(
                        encoding="utf-8",
                        errors=_decode_errors(language),
                        newline="",
                    )
                    if token_limit:
                        # Same raw text chunk_file_with_token_limit reads
                        # (newline="", treesitter-chunker#758).
                        extracted = chunk_text_with_token_limit(
                            unruled_source,
                            language,
                            token_limit,
                            file_path=str(file_path),
                        )
                    else:
                        extracted = chunk_text(
                            unruled_source, language, file_path=str(file_path)
                        )
                    if language == "postgres":
                        # Plain-text chunks show U+FFFD for bytes that are not UTF-8.
                        unruled_source = unruled_source.encode(
                            errors="surrogateescape"
                        ).decode(errors="replace")
                elif token_limit:
                    extracted = chunk_file_with_token_limit(
                        file_path,
                        language,
                        max_tokens=token_limit,
                    )
                else:
                    extracted = chunk_file(file_path, language)
                # Built inside the handler, as before, so a failed runtime
                # version lookup falls back like any other read error.
                return _extraction_result(
                    extracted, language, unruled_source, file_path
                )
        except (LanguageNotFoundError, ParserError, OSError, IndexError):
            if language == "baml":
                raise
        content = file_path.read_text(encoding="utf-8", errors="replace")
        code_chunks = self._fallback_chunker.chunk_text(
            content,
            str(file_path),
        )
        chunks = []
        for chunk in code_chunks:
            chunk_dict = {
                "content": chunk.content,
                "type": chunk.node_type,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
            }
            if hasattr(chunk, "metadata") and chunk.metadata:
                chunk_dict["metadata"] = chunk.metadata
            chunks.append(chunk_dict)
        return AutoChunkResult(
            chunks=chunks,
            language=language,
            grammar_downloaded=grammar_downloaded,
            fallback_used=True,
            metadata={
                "file_path": str(file_path),
                "fallback_reason": "tree_sitter_failed",
            },
        )

    def detect_language(self, file_path: str | Path) -> str | None:
        """Detect the language of a file.

        Args:
            file_path: Path to file

        Returns:
            Detected language name or None
        """
        file_path = Path(file_path)

        # Check extension first
        lang = self._detect_by_extension(file_path)
        if lang:
            return lang

        # Check shebang
        lang = self._detect_by_shebang(file_path)
        if lang:
            return lang

        # Check special filenames
        return ZeroConfigAPI._detect_by_filename(file_path)

    def _detect_by_extension(self, file_path: Path) -> str | None:
        """Detect language by file extension."""
        suffix = file_path.suffix.lower()
        if suffix == ".baml":
            return "baml" if baml_companion_available() else None
        language = self.EXTENSION_MAP.get(suffix)
        return sql_language(file_path) if language == "sql" else language

    def _detect_by_shebang(self, file_path: Path) -> str | None:
        """Detect language by shebang line."""
        try:
            with file_path.open("rb") as f:
                first_line = f.readline()
                if first_line.startswith(b"#!"):
                    shebang = first_line.decode(
                        "utf-8",
                        errors="ignore",
                    ).strip()
                    for pattern, lang in self.SHEBANG_PATTERNS.items():
                        if re.search(pattern, shebang):
                            return lang
        except (FileNotFoundError, OSError):
            pass
        return None

    @staticmethod
    def _detect_by_filename(file_path: Path) -> str | None:
        """Detect language by special filenames."""
        filename_map = {
            "Makefile": "makefile",
            "Dockerfile": "dockerfile",
            "CMakeLists.txt": "cmake",
            "Cargo.toml": "toml",
        }

        lang = filename_map.get(file_path.name)
        if lang:
            return lang

        if file_path.name.endswith(".gemspec"):
            return "ruby"
        if file_path.name == "package.json":
            return "json"
        return None

    def chunk_text(
        self,
        text: str,
        language: str,
        token_limit: int | None = None,
        include_retrieval_metadata: bool = False,
    ) -> AutoChunkResult:
        """Chunk text with installed, admitted grammars or text fallback.

        Nothing is downloaded or built: the text is parsed with a grammar an
        installed, admitted source provides. An unruled grammar that yields no
        chunks uses line fallback for nonblank, NUL-free text.

        Args:
            text: Text content to chunk
            language: Language of the text
            token_limit: Optional token limit for structural chunks
            include_retrieval_metadata: Enrich structural chunks for retrieval

        Returns:
            Chunking result
        """
        if not text:
            raise ValueError("Text cannot be empty")
        if not language:
            raise ValueError("Language must be specified for text chunking")
        # Nothing is downloaded or built automatically (M2 of
        # treesitter-chunker#362), so this is always False.
        grammar_downloaded = False
        if language == "baml" and not baml_companion_available():
            raise BamlExtraRequiredError
        extracted = None
        unruled_source = None
        try:
            if self.registry.is_language_installed(language):
                if token_limit:
                    extracted = chunk_text_with_token_limit(
                        text,
                        language,
                        max_tokens=token_limit,
                        include_retrieval_metadata=include_retrieval_metadata,
                    )
                else:
                    extracted = chunk_text(
                        text,
                        language,
                        include_retrieval_metadata=include_retrieval_metadata,
                    )
                if not extracted and not _has_chunk_rules(language):
                    unruled_source = text
                return _extraction_result(extracted, language, unruled_source)
        except (LanguageNotFoundError, ParserError, IndexError, KeyError):
            if language == "baml":
                raise
        code_chunks = self._fallback_chunker.chunk_in_memory(text)
        chunks = []
        for chunk in code_chunks:
            chunk_dict = {
                "content": chunk.content,
                "type": chunk.node_type,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
            }
            if hasattr(chunk, "metadata") and chunk.metadata:
                chunk_dict["metadata"] = chunk.metadata
            chunks.append(chunk_dict)
        return AutoChunkResult(
            chunks=chunks,
            language=language,
            grammar_downloaded=grammar_downloaded,
            fallback_used=True,
            metadata={"fallback_reason": "tree_sitter_failed"},
        )

    def list_supported_extensions(self) -> dict[str, list[str]]:
        """List all supported file extensions.

        Returns:
            Dict mapping language to extensions
        """
        language_extensions: dict[str, list[str]] = {}
        for ext, lang in self.EXTENSION_MAP.items():
            if lang == "baml" and not baml_companion_available():
                continue
            if lang not in language_extensions:
                language_extensions[lang] = []
            language_extensions[lang].append(ext)
        if baml_companion_available():
            language_extensions["baml"] = [".baml"]
        for exts in language_extensions.values():
            exts.sort()
        return language_extensions

    def get_chunker_for_language(
        self,
        language: str,
        auto_download: bool | None = None,
    ) -> Any:
        """Get a chunker instance for a specific language.

        Args:
            language: Language name
            auto_download: Deprecated and ignored (grammars are no longer
                downloaded automatically); passing it warns

        Returns:
            Configured chunker instance
        """
        if auto_download is not None:
            warnings.warn(
                "get_chunker_for_language(auto_download=...) is deprecated and has "
                "no effect: grammars are no longer downloaded or built "
                "automatically. Build one with the grammar commands, then pin it "
                "in the user-config pin file or with --trusted-artifacts.",
                DeprecationWarning,
                stacklevel=2,
            )
        parser = self.registry.get_parser(language)
        if not parser:
            raise ChunkerError(f"No parser available for language: {language}")

        class LanguageChunker:
            def __init__(self, lang: str):
                self.language = lang

            def chunk_file(
                self,
                file_path: str | Path,
                include_retrieval_metadata: bool = False,
            ) -> list[Any]:
                return chunk_file(
                    file_path,
                    self.language,
                    include_retrieval_metadata=include_retrieval_metadata,
                )

            def chunk_text(
                self,
                text: str,
                include_retrieval_metadata: bool = False,
            ) -> list[Any]:
                return chunk_text(
                    text,
                    self.language,
                    include_retrieval_metadata=include_retrieval_metadata,
                )

        return LanguageChunker(language)

    def preload_languages(self, languages: list[str]) -> dict[str, bool]:
        """Report which languages are available (nothing is installed).

        Args:
            languages: List of languages to preload

        Returns:
            Dict of language -> availability (True only when admitted)
        """
        results = {}
        for language in languages:
            results[language] = self.ensure_language(language)
        return results
