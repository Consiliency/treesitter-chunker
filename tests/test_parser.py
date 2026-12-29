"""Tests for the refactored parser module."""

import os
import subprocess
import sys
import tempfile
from unittest.mock import patch

import pytest
from tree_sitter import Parser

import chunker.parser
from chunker import (
    LanguageNotFoundError,
    ParserConfig,
    clear_cache,
    get_language_info,
    get_parser,
    list_languages,
    return_parser,
)
from chunker.parser import acquire_parser
from chunker._internal.registry import LanguageMetadata
from chunker.exceptions import ParserConfigError
from tests.test_language_pack import (
    _UNICODE_492_CASES,
    _assert_unicode_492_tree,
    _isolate_default_492,
)


def test_parser_point_reads_beyond_small_integer_range():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from chunker import get_parser\n"
            "root = get_parser('python').parse(b'\\n' * 300 + b' ' * 300 + b'x').root_node\n"
            "point = root.named_children[0].start_point\n"
            "for _ in range(1_000):\n"
            "    assert point.row == 300\n"
            "    assert point.column == 300\n",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("language", "source", "case"),
    _UNICODE_492_CASES,
    ids=[item[2] for item in _UNICODE_492_CASES],
)
@pytest.mark.parametrize("leased", [False, True])
def test_492_public_unicode_grammar(
    monkeypatch, tmp_path, language, source, case, leased
):
    from chunker.parser import acquire_parser

    _isolate_default_492(monkeypatch, tmp_path)
    if leased:
        with acquire_parser(language) as parser:
            _assert_unicode_492_tree(parser.parse(source.encode("utf-8")), source)
    else:
        _assert_unicode_492_tree(
            get_parser(language).parse(source.encode("utf-8")), source
        )


class TestParserAPI:
    """Test the main parser API functions."""

    @staticmethod
    def test_get_parser_basic():
        """Test basic parser retrieval."""
        parser = get_parser("python")
        assert isinstance(parser, Parser)

    @staticmethod
    def test_get_parser_invalid_language():
        """Test error handling for invalid language."""
        with pytest.raises(LanguageNotFoundError) as exc_info:
            get_parser("nonexistent")
        assert "nonexistent" in str(exc_info.value)
        assert exc_info.value.language == "nonexistent"
        assert "python" in exc_info.value.available

    @staticmethod
    def test_list_languages():
        """Test listing available languages."""
        languages = list_languages()
        assert isinstance(languages, list)
        assert len(languages) > 0
        assert "python" in languages
        assert "rust" in languages
        assert all(isinstance(lang, str) for lang in languages)

    @staticmethod
    def test_get_language_info():
        """Test getting language metadata."""
        info = get_language_info("python")
        assert isinstance(info, LanguageMetadata)
        assert info.name == "python"
        assert info.symbol_name == "tree_sitter_python"
        assert isinstance(info.has_scanner, bool)

    @classmethod
    def test_parser_with_config(cls):
        """Test parser with configuration."""
        config = ParserConfig()
        parser = get_parser("python", config)
        assert isinstance(parser, Parser)

    @classmethod
    def test_invalid_config(cls):
        """Test invalid parser configuration."""
        config = ParserConfig(timeout_ms=-1)
        with pytest.raises(ParserConfigError):
            get_parser("python", config)

    @staticmethod
    def test_return_parser():
        """Test returning parser to pool."""
        parser = get_parser("python")
        return_parser("python", parser)

    @staticmethod
    def test_clear_cache():
        """Test clearing parser cache."""
        get_parser("python")
        clear_cache()
        parser2 = get_parser("python")
        assert isinstance(parser2, Parser)

    @staticmethod
    def test_acquire_parser_disables_dot_graphs_before_reuse():
        """Public lease release flushes and disables DOT tracing before reuse."""
        clear_cache()
        initial_source = b"n = 2\n"
        next_source = b"def other():\n    return 99\n"
        sentinel = b"# caller-ok\n"

        with tempfile.TemporaryFile("w+b") as trace_file:
            with acquire_parser("python") as first:
                first.print_dot_graphs(os.dup(trace_file.fileno()))
                first_tree = first.parse(initial_source)
                assert first_tree.root_node.text == initial_source
                assert not first_tree.root_node.has_error

            trace_file.seek(0)
            after_first = trace_file.read()
            assert b"digraph" in after_first
            assert after_first.count(b'label="new_parse"') == 1
            assert b"function_definition" not in after_first

            with acquire_parser("python") as second:
                assert second is first
                try:
                    second_tree = second.parse(next_source)
                    assert second_tree.root_node.text == next_source
                    assert not second_tree.root_node.has_error
                finally:
                    second.print_dot_graphs(None)

            trace_file.seek(0)
            after_second = trace_file.read()
            assert after_second == after_first
            assert after_second.count(b'label="new_parse"') == 1
            assert b"function_definition" not in after_second

            trace_file.seek(0, os.SEEK_END)
            trace_file.write(sentinel)
            trace_file.flush()
            trace_file.seek(0)
            assert trace_file.read() == after_first + sentinel


class TestParserCaching:
    """Test parser caching behavior."""

    @staticmethod
    def test_parser_reuse():
        """Test that parsers are reused from cache."""
        parsers = [get_parser("python") for _ in range(3)]
        assert all(isinstance(p, Parser) for p in parsers)

    @staticmethod
    def test_multiple_languages():
        """Cache multiple wheel-backed grammars without downloading a pack."""
        for lang in ("python", "javascript"):
            parser = get_parser(lang)
            assert isinstance(parser, Parser)


class TestBackwardCompatibility:
    """Test backward compatibility with old API."""

    @staticmethod
    def test_old_import_still_works():
        """Test that old import pattern still works."""
        from chunker.parser import get_parser

        parser = get_parser("python")
        assert isinstance(parser, Parser)


class TestErrorHandling:
    """Test error handling scenarios."""

    @staticmethod
    @patch("chunker.parser._state.default_library_path")
    def test_missing_library_uses_language_pack_fallback(mock_path):
        """Test missing combined library still allows language-pack fallback."""
        mock_path.exists.return_value = False
        mock_path.__str__.return_value = "/fake/path/lib.so"
        chunker.parser._state.registry = None
        chunker.parser._state.factory = None
        parser = get_parser("python")
        assert isinstance(parser, Parser)

    @staticmethod
    def test_language_metadata_not_found():
        """Test error when requesting metadata for invalid language."""
        with pytest.raises(LanguageNotFoundError):
            get_language_info("nonexistent")


class TestParserFactory:
    """Test ParserFactory functionality."""

    @staticmethod
    def test_factory_stats():
        """Test factory statistics."""
        chunker.parser._state.initialize()
        if chunker.parser._state.factory:
            stats = chunker.parser._state.factory.get_stats()
            assert "total_parsers_created" in stats
            assert "cache_size" in stats
            assert "pools" in stats


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
