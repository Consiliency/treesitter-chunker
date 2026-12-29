"""Wrapper for tree-sitter-language-pack integration.

This module provides a fallback source of pre-compiled grammars
via the tree-sitter-language-pack PyPI package. Version 1.20 exposes 371
languages and downloads their parser libraries into a versioned cache on first
use, without requiring local grammar compilation.

Resolution order in LanguageRegistry:
1. Compiled grammar in package data directory
2. Compiled grammar in user cache
3. Required grammar wheels (Python, JavaScript, TypeScript and TSX), then the
   language pack (this module)
4. Raise LanguageNotFoundError with guidance
"""

from __future__ import annotations

import logging
from importlib import import_module
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from tree_sitter import Language

logger = logging.getLogger(__name__)


class RequiredGrammar(NamedTuple):
    """A pinned grammar distribution that chunker itself depends on."""

    distribution: str
    version: str
    module: str
    function: str = "language"


# Languages that load from their own wheel and never from the language pack.
# Keep the pins in step with pyproject.toml.
REQUIRED_GRAMMARS = {
    "python": RequiredGrammar("tree-sitter-python", "0.25.0", "tree_sitter_python"),
    "javascript": RequiredGrammar(
        "tree-sitter-javascript", "0.25.0", "tree_sitter_javascript"
    ),
    "typescript": RequiredGrammar(
        "treesitter-chunker-typescript-grammar",
        "0.1.0",
        "treesitter_chunker_typescript_grammar",
        "language_typescript",
    ),
    "tsx": RequiredGrammar(
        "treesitter-chunker-typescript-grammar",
        "0.1.0",
        "treesitter_chunker_typescript_grammar",
        "language_tsx",
    ),
}

# Cached state to avoid repeated import attempts
_pack_available: bool | None = None
_pack_module: object | None = None

# The 1.20 COBOL grammar loops in native code on malformed input. Keep it out of
# chunker's runtime surface until an upstream pack release fixes that behavior.
UNSAFE_PACK_LANGUAGES = frozenset({"cobol"})

_COMMON_LANGUAGE_NAMES = (
    "python",
    "javascript",
    "typescript",
    "tsx",
    "rust",
    "go",
    "java",
    "c",
    "cpp",
    "csharp",
    "ruby",
    "php",
    "bash",
    "html",
    "css",
    "json",
    "yaml",
    "toml",
    "markdown",
    "sql",
    "swift",
    "kotlin",
    "scala",
    "dart",
    "lua",
    "elixir",
    "haskell",
    "ocaml",
    "r",
    "julia",
)


def is_language_pack_available() -> bool:
    """Check if tree-sitter-language-pack is installed and functional.

    Returns:
        True if the language pack is available for use
    """
    global _pack_available, _pack_module

    if _pack_available is not None:
        return _pack_available

    try:
        import tree_sitter_language_pack

        _pack_module = tree_sitter_language_pack
        _pack_available = True
        logger.debug("tree-sitter-language-pack is available")
    except Exception as exc:
        # A damaged pack can raise anything on import. The required grammars and
        # local libraries do not need it.
        _pack_available = False
        if (
            isinstance(exc, ModuleNotFoundError)
            and exc.name == "tree_sitter_language_pack"
        ):
            logger.debug("tree-sitter-language-pack is not installed")
        else:
            logger.warning("tree-sitter-language-pack could not be imported: %s", exc)

    return _pack_available


class PackAcquisitionTimeoutError(TimeoutError):
    """The native pack reached its fixed HTTP acquisition deadline."""


def get_language_from_pack(name: str) -> Language | None:
    """Get a required grammar from its wheel, or any other from the language pack.

    Args:
        name: Language name (e.g., "python", "rust")

    Returns:
        tree_sitter.Language object if found, None otherwise

    Raises:
        ParserInitError: If a required grammar wheel is missing or broken.
    """
    required = REQUIRED_GRAMMARS.get(name)
    if required is not None:
        from tree_sitter import Language, Parser

        from chunker.exceptions import ParserInitError

        try:
            module = import_module(required.module)
            language = Language(getattr(module, required.function)())
            Parser(language)
            return language
        except Exception as exc:
            # A damaged module can raise anything on import.
            raise ParserInitError(
                name,
                f"Required {required.distribution}=={required.version} could not be "
                f"loaded: {exc}. "
                "Reinstall the declared grammar distribution; the language-pack "
                "grammar is not a compatible recovery path.",
            ) from exc
    if not is_language_pack_available():
        return None
    if name in UNSAFE_PACK_LANGUAGES:
        logger.warning("Refusing unsafe language-pack grammar '%s'", name)
        return None

    try:
        import tree_sitter_language_pack

        # The pack uses lowercase names, but some have different conventions
        # Try the name as-is first, then try normalization
        lang = tree_sitter_language_pack.get_language(name)
        logger.debug("Loaded language '%s' from language pack", name)
        return lang
    except tree_sitter_language_pack.DownloadError as exc:
        if str(exc).endswith(": timeout: global"):
            from chunker.prewarm import _platform_key

            try:
                artifact = f"parsers-{_platform_key()}.tar.zst"
            except RuntimeError:
                artifact = "the platform parser bundle"
            if str(exc).startswith(
                (
                    "Download error: Failed to fetch manifest",
                    "Download error: Failed to read manifest body",
                )
            ):
                artifact = f"parsers.json (manifest for {artifact})"
            raise PackAcquisitionTimeoutError(
                f"The native language-pack 60-second download deadline expired for {artifact}. "
                "Run treesitter-chunker setup prewarm --deadline 300, then retry."
            ) from exc
        logger.warning("Error loading '%s' from language pack: %s", name, exc)
        return None
    except LookupError:
        # Language not found in the pack
        logger.debug("Language '%s' not found in language pack", name)
        return None
    except Exception as e:
        logger.warning("Error loading '%s' from language pack: %s", name, e)
        return None


def list_pack_languages() -> list[str]:
    """List all languages available in the tree-sitter-language-pack.

    Returns:
        List of available language names, empty if pack not available
    """
    if not is_language_pack_available():
        return []

    try:
        from typing import get_args

        import tree_sitter_language_pack

        # The package exposes SupportedLanguage as a Literal type with all language names
        if hasattr(tree_sitter_language_pack, "SupportedLanguage"):
            languages = list(get_args(tree_sitter_language_pack.SupportedLanguage))
            if languages:
                return [
                    language
                    for language in languages
                    if language not in UNSAFE_PACK_LANGUAGES
                ]
        # Fallback: try to import and list from the internal module
        if hasattr(tree_sitter_language_pack, "LANGUAGES"):
            languages = list(tree_sitter_language_pack.LANGUAGES.keys())
            if languages:
                return [
                    language
                    for language in languages
                    if language not in UNSAFE_PACK_LANGUAGES
                ]
        # Some pack builds can load languages by name but cannot enumerate them.
        # Keep list operations side-effect-light: do not eagerly load many binary
        # grammar modules just to report fallback availability.
        return [
            language
            for language in _COMMON_LANGUAGE_NAMES
            if language not in UNSAFE_PACK_LANGUAGES
        ]
    except Exception as e:
        logger.warning("Error listing languages from pack: %s", e)
        return []


class LanguagePackProvider:
    """Provider interface for tree-sitter-language-pack.

    This class wraps the language pack functionality to provide
    a consistent interface for the LanguageRegistry.
    """

    def __init__(self) -> None:
        """Initialize the provider."""
        self._available: bool | None = None

    def is_available(self) -> bool:
        """Check if the language pack is available.

        Returns:
            True if the language pack can be used
        """
        if self._available is None:
            self._available = is_language_pack_available()
        return self._available

    def get_language(self, name: str) -> Language | None:
        """Get a language from the pack.

        Args:
            name: Language name

        Returns:
            Language object if found, None otherwise
        """
        return get_language_from_pack(name)

    def list_languages(self) -> list[str]:
        """List available languages.

        Returns:
            List of language names
        """
        return list_pack_languages()
