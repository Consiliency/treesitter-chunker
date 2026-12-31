"""Factory for creating language-specific metadata extractors."""

from typing import Any, ClassVar

from chunker.interfaces.metadata import ComplexityAnalyzer, MetadataExtractor

from .languages import (
    CMetadataExtractor,
    CppMetadataExtractor,
    CSharpMetadataExtractor,
    GoMetadataExtractor,
    JavaMetadataExtractor,
    JavaScriptComplexityAnalyzer,
    JavaScriptMetadataExtractor,
    KotlinMetadataExtractor,
    PhpMetadataExtractor,
    PythonComplexityAnalyzer,
    PythonMetadataExtractor,
    RubyMetadataExtractor,
    RustMetadataExtractor,
    SwiftMetadataExtractor,
    TypeScriptComplexityAnalyzer,
    TypeScriptMetadataExtractor,
)


# These read what they need for a chunk and for the chunks inside it in the same walks. A
# class of another package can replace the methods that this depends on, so it does not.
_READING_AHEAD: tuple[type, ...] = (
    CMetadataExtractor,
    CppMetadataExtractor,
    GoMetadataExtractor,
    JavaScriptComplexityAnalyzer,
    JavaScriptMetadataExtractor,
    PythonComplexityAnalyzer,
    PythonMetadataExtractor,
    RustMetadataExtractor,
    TypeScriptComplexityAnalyzer,
    TypeScriptMetadataExtractor,
)


def reading_ahead(*parts: Any) -> list[Any]:
    """Return those of the extractors and analyzers that can read ahead."""
    return [part for part in parts if any(type(part) is c for c in _READING_AHEAD)]


class MetadataExtractorFactory:
    """Factory for creating language-specific metadata extractors."""

    # Registry of language-specific extractors
    _extractors: ClassVar[dict[str, type[MetadataExtractor]]] = {
        "python": PythonMetadataExtractor,
        "javascript": JavaScriptMetadataExtractor,
        "typescript": TypeScriptMetadataExtractor,
        "tsx": TypeScriptMetadataExtractor,  # TSX uses same extractor
        "jsx": JavaScriptMetadataExtractor,  # JSX uses same extractor
        "rust": RustMetadataExtractor,
        "go": GoMetadataExtractor,
        "c": CMetadataExtractor,
        "cpp": CppMetadataExtractor,
        # Signature-only extractors (treesitter-chunker#354).
        "java": JavaMetadataExtractor,
        "csharp": CSharpMetadataExtractor,
        "c_sharp": CSharpMetadataExtractor,
        "kotlin": KotlinMetadataExtractor,
        "swift": SwiftMetadataExtractor,
        "php": PhpMetadataExtractor,
        "ruby": RubyMetadataExtractor,
    }

    _analyzers: ClassVar[dict[str, type[ComplexityAnalyzer]]] = {
        "python": PythonComplexityAnalyzer,
        "javascript": JavaScriptComplexityAnalyzer,
        "typescript": TypeScriptComplexityAnalyzer,
        "tsx": TypeScriptComplexityAnalyzer,
        "jsx": JavaScriptComplexityAnalyzer,
    }

    @classmethod
    def create_extractor(cls, language: str) -> MetadataExtractor | None:
        """
        Create a metadata extractor for the given language.

        Args:
            language: Programming language name

        Returns:
            MetadataExtractor instance or None if language not supported
        """
        extractor_class = cls._extractors.get(language.lower())
        if extractor_class:
            # Pass language to the extractor constructor
            return extractor_class(language.lower())
        return None

    @classmethod
    def create_analyzer(cls, language: str) -> ComplexityAnalyzer | None:
        """
        Create a complexity analyzer for the given language.

        Args:
            language: Programming language name

        Returns:
            ComplexityAnalyzer instance or None if language not supported
        """
        analyzer_class = cls._analyzers.get(language.lower())
        if analyzer_class:
            return analyzer_class()
        return None

    @classmethod
    def create_both(
        cls,
        language: str,
    ) -> tuple[MetadataExtractor | None, ComplexityAnalyzer | None]:
        """
        Create both metadata extractor and complexity analyzer.

        Args:
            language: Programming language name

        Returns:
            Tuple of (MetadataExtractor, ComplexityAnalyzer) or (None, None)
        """
        return cls.create_extractor(language), cls.create_analyzer(language)

    @classmethod
    def is_supported(cls, language: str) -> bool:
        """
        Check if language is supported for metadata extraction.

        Args:
            language: Programming language name

        Returns:
            True if language is supported
        """
        return language.lower() in cls._extractors

    @classmethod
    def supported_languages(cls) -> list[str]:
        """
        Get list of supported languages.

        Returns:
            List of supported language names
        """
        return sorted(cls._extractors.keys())
