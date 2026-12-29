"""Custom exception hierarchy for the tree-sitter chunker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path


BAML_COMPANION_VERSIONS = ("0.1.0", "0.2.0")


class ChunkerError(Exception):
    """Base exception for all chunker errors."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            detail_str = ", ".join(f"{k}={v}" for k, v in self.details.items())
            return f"{self.message} ({detail_str})"
        return self.message


class LanguageError(ChunkerError):
    """Base class for language-related errors."""


class BamlExtraRequiredError(LanguageError):
    """Raised when explicit BAML parsing needs the optional grammar."""

    def __init__(self, installed_version: str | None = None):
        if installed_version is None:
            message = "BAML grammar unavailable; install with pip install treesitter-chunker[baml]"
        else:
            supported = " or ".join(BAML_COMPANION_VERSIONS)
            message = (
                f"BAML grammar companion {supported} required; installed {installed_version}. "
                "Install with pip install treesitter-chunker[baml]"
            )
        super().__init__(message)
        self._installed_version = installed_version

    def __reduce__(
        self,
    ) -> tuple[type[BamlExtraRequiredError], tuple[str | None], dict[str, Any]]:
        return (type(self), (self._installed_version,), self.__dict__)


class LanguageNotFoundError(LanguageError):
    """Raised when requested language is not available."""

    def __init__(self, language: str, available: list[str], cause: str | None = None):
        message = f"Language '{language}' not found"
        if available:
            message += f". Available languages: {', '.join(sorted(available))}"
        else:
            message += ". No languages available (check library compilation)"
        if cause:
            # For example local candidates that lacked a pin, or a defective
            # user-config pin file (native validation contract).
            message += f"\n\n{cause}"

        # Add user guidance for common scenarios
        guidance = self._get_user_guidance(language, available)
        if guidance:
            message += f"\n\n{guidance}"

        super().__init__(message, {"requested": language, "available": available})
        self.language = language
        self.available = available
        self.cause = cause

    def __reduce__(
        self,
    ) -> tuple[
        type[LanguageNotFoundError], tuple[str, list[str], str | None], dict[str, Any]
    ]:
        return (type(self), (self.language, self.available, self.cause), self.__dict__)

    def _get_user_guidance(self, language: str, available: list[str]) -> str:
        """Provide user guidance based on the error context.

        Follows the IF-0-P20-ERRORS interface contract:
        - Include fix instructions for tree-sitter-language-pack
        - Include grammar compilation alternative
        - Show available language count
        - Include documentation link
        """
        guidance_parts = []

        # Show available language count if any
        if available:
            guidance_parts.append(f"Available languages: {len(available)}")
        else:
            guidance_parts.append("Available languages: 0 (fresh install detected)")

        # Primary fix: Install tree-sitter-language-pack
        guidance_parts.append("\n🔧 To fix this:")
        guidance_parts.append(
            "   1. Install tree-sitter-language-pack:\n"
            "      pip install tree-sitter-language-pack",
        )
        guidance_parts.append(
            "   2. Or build a supported grammar with\n"
            f"      treesitter-chunker setup grammars {language}\n"
            "   Pin the compiled library's approved SHA-256 in the user-config "
            "trusted-artifacts.json. See Approved pins in the grammar guide:\n"
            "   https://github.com/Consiliency/treesitter-chunker/blob/main/docs/grammar_management.md#approved-pins",
        )

        # Check if this is a common language that should be available
        common_languages = {
            "python",
            "javascript",
            "rust",
            "go",
            "c",
            "cpp",
            "java",
            "csharp",
            "typescript",
            "ruby",
            "php",
            "kotlin",
            "swift",
            "dart",
        }

        if language.lower() in common_languages:
            if not available:
                guidance_parts.append(
                    "\n💡 This appears to be a common language that should be available.",
                )
                guidance_parts.append(
                    "   The tree-sitter-language-pack includes support for this language.",
                )

        # Add troubleshooting tips
        guidance_parts.append("\n💡 Troubleshooting tips:")
        guidance_parts.append(
            "   - Verify the language name is correct (check for typos)",
        )
        guidance_parts.append(
            "   - Check if the language uses a different name (e.g., 'csharp' vs 'c_sharp')",
        )
        guidance_parts.append(
            "   - Ensure the grammar is compatible with your tree-sitter version",
        )

        # Add documentation link
        guidance_parts.append(
            "\nSee: https://github.com/Consiliency/treesitter-chunker#grammars",
        )

        return "\n".join(guidance_parts)


class LanguageLoadError(LanguageError):
    """Raised when language fails to load from library."""

    def __init__(self, language: str, reason: str):
        message = f"Failed to load language '{language}': {reason}"

        # Add user guidance for common loading issues
        guidance = self._get_loading_guidance(language, reason)
        if guidance:
            message += f"\n\n{guidance}"

        super().__init__(message, {"language": language, "reason": reason})
        self.language = language
        self.reason = reason

    def __reduce__(
        self,
    ) -> tuple[type[LanguageLoadError], tuple[str, str], dict[str, Any]]:
        return (type(self), (self.language, self.reason), self.__dict__)

    def _get_loading_guidance(self, language: str, reason: str) -> str:
        """Provide user guidance for language loading failures."""
        guidance_parts = []

        # Common loading failure patterns and solutions
        if "symbol" in reason.lower():
            guidance_parts.append("🔧 This appears to be a symbol/library issue:")
            guidance_parts.append(
                "   1. The grammar library may be corrupted or incomplete",
            )
            guidance_parts.append("   2. Try recompiling the grammar from source")
            guidance_parts.append(
                "   3. Check if the grammar is compatible with your tree-sitter version",
            )

        elif "version" in reason.lower():
            guidance_parts.append(
                "🔧 This appears to be a version compatibility issue:",
            )
            guidance_parts.append(
                "   1. The grammar may be compiled for a different tree-sitter version",
            )
            guidance_parts.append(
                "   2. Try recompiling the grammar with your current tree-sitter",
            )
            guidance_parts.append("   3. Check grammar compatibility matrix")

        elif "permission" in reason.lower() or "access" in reason.lower():
            guidance_parts.append("🔧 This appears to be a permission issue:")
            guidance_parts.append("   1. Check file permissions on the grammar library")
            guidance_parts.append("   2. Ensure the .so file is readable by your user")
            guidance_parts.append("   3. Try running with appropriate permissions")

        else:
            guidance_parts.append("🔧 General troubleshooting steps:")
            guidance_parts.append(
                "   1. Verify the grammar library file exists and is not corrupted",
            )
            guidance_parts.append("   2. Check if the grammar source is up to date")
            guidance_parts.append("   3. Try recompiling the grammar from source")
            guidance_parts.append("   4. Check system compatibility (architecture, OS)")

        # Add specific guidance for the language
        guidance_parts.append(f"\n💡 For {language} specifically:")
        guidance_parts.append("   - Check if the grammar repository has recent updates")
        guidance_parts.append(
            "   - Verify the grammar supports your target language version",
        )
        guidance_parts.append(
            "   - Consider using a different grammar version if available",
        )

        return "\n".join(guidance_parts)


class ParserError(ChunkerError):
    """Base class for parser-related errors."""


class ParserInitError(ParserError):
    """Raised when parser initialization fails."""

    def __init__(self, language: str, reason: str):
        super().__init__(
            f"Failed to initialize parser for '{language}': {reason}",
            {"language": language, "reason": reason},
        )
        self.language = language
        self.reason = reason

    def __reduce__(
        self,
    ) -> tuple[type[ParserInitError], tuple[str, str], dict[str, Any]]:
        return (type(self), (self.language, self.reason), self.__dict__)


class ParserConfigError(ParserError):
    """Raised when parser configuration is invalid."""

    def __init__(self, config_name: str, value: Any, reason: str):
        super().__init__(
            f"Invalid parser configuration '{config_name}' = {value}: {reason}",
            {"config_name": config_name, "value": value, "reason": reason},
        )
        self.config_name = config_name
        self.value = value
        self.reason = reason

    def __reduce__(
        self,
    ) -> tuple[type[ParserConfigError], tuple[str, Any, str], dict[str, Any]]:
        return (type(self), (self.config_name, self.value, self.reason), self.__dict__)


class LibraryError(ChunkerError):
    """Base class for shared library errors."""


class LibraryNotFoundError(LibraryError):
    """Raised when .so file is missing."""

    def __init__(self, path: Path):
        message = f"Shared library not found at {path}"

        # Add user guidance for missing libraries
        guidance = self._get_library_guidance(path)
        if guidance:
            message += f"\n\n{guidance}"

        super().__init__(
            message,
            {
                "path": str(path),
                "recovery": "Run 'python scripts/build_lib.py' to compile grammars",
            },
        )
        self.path = path

    def __reduce__(
        self,
    ) -> tuple[type[LibraryNotFoundError], tuple[Path], dict[str, Any]]:
        return (type(self), (self.path,), self.__dict__)

    def _get_library_guidance(self, path: Path) -> str:
        """Provide user guidance for missing library files."""
        guidance_parts = []

        # Check if this is a package grammar directory
        if "chunker/data/grammars/build" in str(path):
            guidance_parts.append(
                "🔧 This is a package grammar library that should be available:",
            )
            guidance_parts.append("   1. The grammar libraries may not be compiled yet")
            guidance_parts.append(
                "   2. Check if the package was built with grammar support",
            )
            guidance_parts.append(
                "   3. Try reinstalling the package or building from source",
            )

        # Check if this is a user grammar directory
        elif "cache" in str(path) or "home" in str(path):
            guidance_parts.append("🔧 This is a user-installed grammar library:")
            guidance_parts.append("   1. The grammar may not be installed yet")
            guidance_parts.append(
                "   2. Try installing the grammar using the CLI tools",
            )
            guidance_parts.append("   3. Check if the grammar source is available")

        # General guidance
        guidance_parts.append("\n💡 To resolve this issue:")
        guidance_parts.append(
            "   1. Verify the grammar source exists in the grammars/ directory",
        )
        guidance_parts.append("   2. Compile the grammar to a .so library")
        guidance_parts.append(
            "   3. Ensure the .so file is placed in the correct directory",
        )

        # Add troubleshooting tips
        guidance_parts.append("\n🔍 Troubleshooting steps:")
        guidance_parts.append(
            "   - Check if the grammar repository exists in grammars/",
        )
        guidance_parts.append("   - Verify the grammar can be compiled successfully")
        guidance_parts.append("   - Check file permissions and directory access")
        guidance_parts.append("   - Ensure the grammar is compatible with your system")

        return "\n".join(guidance_parts)


class LibraryLoadError(LibraryError):
    """Raised when shared library fails to load."""

    def __init__(self, path: Path, reason: str):
        recovery = (
            "Use 'ldd' to inspect missing shared-library dependencies, then run "
            "'python scripts/build_lib.py' to rebuild grammars"
        )
        super().__init__(
            f"Failed to load shared library {path}: {reason}. {recovery}",
            {"path": str(path), "reason": reason, "recovery": recovery},
        )
        self.path = path
        self.reason = reason

    def __reduce__(
        self,
    ) -> tuple[type[LibraryLoadError], tuple[Path, str], dict[str, Any]]:
        return (type(self), (self.path, self.reason), self.__dict__)


class ParsingError(ChunkerError):
    """Raised when code parsing fails due to grammar compatibility issues."""

    def __init__(self, language: str, reason: str, code_sample: str | None = None):
        message = f"Failed to parse {language} code: {reason}"

        # Add user guidance for parsing failures
        guidance = self._get_parsing_guidance(language, reason, code_sample)
        if guidance:
            message += f"\n\n{guidance}"

        super().__init__(
            message,
            {"language": language, "reason": reason, "code_sample": code_sample},
        )
        self.language = language
        self.reason = reason
        self.code_sample = code_sample

    def __reduce__(
        self,
    ) -> tuple[type[ParsingError], tuple[str, str, str | None], dict[str, Any]]:
        return (
            type(self),
            (self.language, self.reason, self.code_sample),
            self.__dict__,
        )

    def _get_parsing_guidance(
        self,
        language: str,
        reason: str,
        code_sample: str | None = None,
    ) -> str:
        """Provide user guidance for parsing failures."""
        guidance_parts = []

        # Common parsing failure patterns and solutions
        if "syntax" in reason.lower():
            guidance_parts.append("🔧 This appears to be a syntax compatibility issue:")
            guidance_parts.append(
                "   1. Your code may use syntax not supported by the current grammar",
            )
            guidance_parts.append(
                "   2. The grammar may be outdated for your language version",
            )
            guidance_parts.append(
                "   3. Try updating the grammar or using compatible syntax",
            )

        elif "version" in reason.lower():
            guidance_parts.append(
                "🔧 This appears to be a version compatibility issue:",
            )
            guidance_parts.append(
                "   1. Your code may use features from a newer language version",
            )
            guidance_parts.append(
                "   2. The grammar may not support the language version you're using",
            )
            guidance_parts.append(
                "   3. Consider updating the grammar or using an older language version",
            )

        elif "feature" in reason.lower() or "construct" in reason.lower():
            guidance_parts.append(
                "🔧 This appears to be a feature compatibility issue:",
            )
            guidance_parts.append(
                "   1. Your code uses language features not yet supported by the grammar",
            )
            guidance_parts.append("   2. The grammar may be incomplete or experimental")
            guidance_parts.append(
                "   3. Try simplifying the code or using supported features",
            )

        else:
            guidance_parts.append("🔧 General parsing troubleshooting:")
            guidance_parts.append(
                "   1. Check if your code uses standard, supported syntax",
            )
            guidance_parts.append(
                "   2. Verify the grammar supports your language version",
            )
            guidance_parts.append("   3. Consider updating the grammar if available")

        # Add specific guidance for the language
        guidance_parts.append(f"\n💡 For {language} specifically:")
        guidance_parts.append(
            "   - Check if the grammar supports your language version",
        )
        guidance_parts.append("   - Verify the grammar is up to date")
        guidance_parts.append(
            "   - Consider using a different grammar version if available",
        )

        # Add code-specific guidance if sample provided
        if code_sample:
            guidance_parts.append("\n🔍 Code analysis:")
            guidance_parts.append("   - Review the code for non-standard syntax")
            guidance_parts.append(
                "   - Check for language features that may not be supported",
            )
            guidance_parts.append("   - Consider simplifying complex constructs")

        # Add recovery steps
        guidance_parts.append("\n🛠️ Recovery options:")
        guidance_parts.append("   1. Try updating the grammar to a newer version")
        guidance_parts.append(
            "   2. Use alternative syntax that's more widely supported",
        )
        guidance_parts.append(
            "   3. Check if there are grammar forks with better support",
        )
        guidance_parts.append("   4. Report the issue to the grammar maintainers")

        return "\n".join(guidance_parts)


class ConfigurationError(ChunkerError):
    """Raised when configuration loading or parsing fails.

    This exception provides clear context about where the error occurred
    (file path) and what went wrong (invalid JSON, missing file, etc.).
    """

    def __init__(self, message: str, path: str | None = None):
        details = {}
        if path:
            details["path"] = str(path)
        super().__init__(message, details)
        self.path = path

    def __reduce__(
        self,
    ) -> tuple[type[ConfigurationError], tuple[str, str | None], dict[str, Any]]:
        return (type(self), (self.message, self.path), self.__dict__)


class IncrementalCachePlacementError(ValueError):
    """An incremental Boundary IR cache directory violates source-root rules."""


class NonRegularFileError(ChunkerError):
    """Raised when a source path is not a regular file.

    FIFOs, character and block devices, sockets and directories are rejected
    before they are opened: opening a FIFO for reading blocks, and a blocking
    read on a held-open pipe cannot reliably be interrupted by SIGINT
    (treesitter-chunker#435). Symlinks are followed, so a link to a regular
    file is accepted.
    """

    def __init__(self, path: str | Path, kind: str):
        if kind == "directory":
            hint = "To chunk a directory, pass it to the batch command instead."
        else:
            hint = "Save the input to a regular file first."
        message = f"{path} is not a regular file ({kind}). {hint}"
        super().__init__(message)
        self.path = str(path)
        self.kind = kind

    def __reduce__(self) -> tuple[type[NonRegularFileError], tuple[str, str]]:
        # The default Exception pickling calls ``cls(*self.args)``, which only
        # holds the message. Rebuild from (path, kind) so the error survives a
        # process pool round trip (chunk_files_parallel).
        return (type(self), (self.path, self.kind))


class TrustedArtifactsError(ChunkerError):
    """Raised when a native-grammar pin file is missing, unreadable or defective.

    A defective pin file grants no local trust: nothing in it is used. The
    parse path continues without pins (package-supplied grammars keep working)
    and grammar commands exit 2. See the native validation contract.
    """

    def __init__(self, path: str | Path, defect: str):
        message = f"Trusted artifacts file {path}: {defect}"
        super().__init__(message)
        self.path = str(path)
        self.defect = defect

    def __reduce__(self) -> tuple[type[TrustedArtifactsError], tuple[str, str]]:
        return (type(self), (self.path, self.defect))


__all__ = [
    "ChunkerError",
    "ConfigurationError",
    "LanguageError",
    "LanguageLoadError",
    "LanguageNotFoundError",
    "LibraryError",
    "LibraryLoadError",
    "LibraryNotFoundError",
    "NonRegularFileError",
    "ParserConfigError",
    "ParserError",
    "ParserInitError",
    "ParsingError",
    "TrustedArtifactsError",
]
