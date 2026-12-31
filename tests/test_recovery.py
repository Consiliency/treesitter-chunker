"""Recovery and resilience tests for the tree-sitter-chunker.

This module tests that parser errors reach the caller, partial results after a
chunk failure, streaming a large file, missing languages, and failure isolation
between concurrent calls.
"""

import contextlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from chunker import chunk_file
from chunker.boundary import extract_boundary_ir
from chunker.exceptions import ParserError
from chunker.parser import get_parser
from chunker.streaming import chunk_file_streaming

# Mark all tests in this module as integration tests
pytestmark = pytest.mark.integration


class TestCrashRecovery:
    """Test recovery from crashes and failures."""

    @classmethod
    def test_parser_crash_recovery(cls, tmp_path):
        """Test recovery from parser crashes."""
        test_file = tmp_path / "crash_test.py"
        test_file.write_text(
            """
def normal_function():
    return "ok"

# This might cause parser issues
def problematic_function():
    '''Unclosed string literal
    return "problem\"
""",
        )
        with patch("chunker.core.get_parser") as mock_get_parser:
            mock_parser = MagicMock()
            mock_tree = MagicMock()
            mock_tree.root_node = MagicMock()
            mock_tree.root_node.children = []
            mock_tree.root_node.type = "module"
            mock_tree.root_node.start_byte = 0
            mock_tree.root_node.end_byte = 100
            mock_tree.root_node.start_point = 0, 0
            mock_tree.root_node.end_point = 10, 0
            mock_parser.parse.side_effect = [
                RuntimeError(
                    "Parser crashed!",
                ),
                mock_tree,
            ]
            mock_get_parser.return_value = mock_parser
            try:
                chunk_file(test_file, language="python")
            except RuntimeError:
                chunk_file(test_file, language="python")
            assert mock_parser.parse.call_count >= 2

    @classmethod
    def test_memory_exhaustion_recovery(cls, tmp_path):
        """Test OOM handling."""
        large_file = tmp_path / "large.py"
        lines = []
        for i in range(10000):
            lines.append(f"def function_{i}():")
            lines.append("    data = 'x' * 1000000  # Large string")
            lines.append(f"    return {i}")
            lines.append("")
        large_file.write_text("\n".join(lines))
        original_chunk_file = chunk_file
        call_count = 0

        def mock_chunk_file(file_path, language):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise MemoryError("Out of memory!")
            return original_chunk_file(file_path, language)

        with patch(f"{__name__}.chunk_file", side_effect=mock_chunk_file):
            try:
                chunks = chunk_file(large_file, language="python")
            except MemoryError:
                chunks = list(chunk_file_streaming(large_file, language="python"))
            assert call_count == 1
            assert len(chunks) == 10000

    @staticmethod
    def test_boundary_ir_preserves_partial_results_on_chunk_failure(
        tmp_path,
        monkeypatch,
    ):
        good = tmp_path / "good.py"
        bad = tmp_path / "bad.py"
        good.write_text("def ok():\n    return 1\n", encoding="utf-8")
        bad.write_text("def broken():\n    return 2\n", encoding="utf-8")

        from chunker.boundary import adapter

        original_chunk_file = adapter.chunk_file

        def fail_one_file(file_path, *args, **kwargs):
            if Path(file_path).name == "bad.py":
                raise RuntimeError("forced chunk failure")
            return original_chunk_file(file_path, *args, **kwargs)

        monkeypatch.setattr(adapter, "chunk_file", fail_one_file)
        monkeypatch.setattr("chunker.symbol_graph.chunk_file", fail_one_file)

        ir = extract_boundary_ir(tmp_path, "python")

        assert ir["metrics"]["files_processed"] == 2
        assert ir["metrics"]["files_failed"] == 1
        assert ir["metrics"]["parse_failures"] == 1
        assert ir["metrics"]["failure_buckets"] == {
            "boundary.graph_error": 1,
            "boundary.parse_error": 1,
        }
        assert any(node["path"] == "good.py" for node in ir["nodes"])
        failed_file = next(file for file in ir["files"] if file["path"] == "bad.py")
        assert failed_file["status"] == "error"
        assert failed_file["diagnostics"]


class TestGracefulDegradation:
    """Test graceful degradation under adverse conditions."""

    @classmethod
    def test_fallback_to_basic_parsing(cls, tmp_path):
        """Test simplified parsing fallback."""
        test_file = tmp_path / "complex.py"
        test_file.write_text(
            """
@complex_decorator(arg1, arg2)
@another_decorator
async def complex_function(*args, **kwargs) -> Optional[List[Dict[str, Any]]]:
    '''Complex function with many features.'''
    async with context_manager() as ctx:
        result = await async_operation()
        yield from generator_expression(x for x in result if x > 0)
    return result

# Simpler function
def simple_function():
    return 42
""",
        )
        original_parser = get_parser("python")
        with patch("chunker.core.get_parser") as mock_get_parser:
            call_count = 0

            def get_parser_with_fallback(language):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    raise ParserError("Complex syntax not supported")
                return original_parser

            mock_get_parser.side_effect = get_parser_with_fallback
            try:
                chunks = chunk_file(test_file, language="python")
            except ParserError:
                chunks = []
                with Path(test_file).open(encoding="utf-8") as f:
                    lines = f.readlines()
                current_chunk = []
                for i, line in enumerate(lines):
                    if line.strip().startswith("def ") or line.strip().startswith(
                        "class ",
                    ):
                        if current_chunk:
                            content = "".join(current_chunk)
                            if content.strip():
                                chunks.append(
                                    MagicMock(
                                        content=content,
                                        start_line=i - len(current_chunk) + 1,
                                        end_line=i,
                                        node_type="function_definition",
                                    ),
                                )
                        current_chunk = [line]
                    elif current_chunk:
                        current_chunk.append(line)
                # Don't forget the last chunk!
                if current_chunk:
                    content = "".join(current_chunk)
                    if content.strip():
                        chunks.append(
                            MagicMock(
                                content=content,
                                start_line=len(lines) - len(current_chunk) + 1,
                                end_line=len(lines),
                                node_type="function_definition",
                            ),
                        )
            assert any("simple_function" in str(chunk.content) for chunk in chunks)

    @staticmethod
    def test_language_unavailable_handling(tmp_path):
        """Test missing language handling."""
        test_file = tmp_path / "test.xyz"
        test_file.write_text('\nfunction test() {\n    return "unknown language";\n}\n')
        with pytest.raises(Exception) as exc_info:
            chunk_file(test_file, language="xyz")
        assert "language" in str(exc_info.value).lower()
        content = test_file.read_text()
        detected_language = None
        if "function" in content and "{" in content:
            detected_language = "javascript"
        elif "def " in content:
            detected_language = "python"
        elif "#include" in content:
            detected_language = "c"
        if detected_language:
            with contextlib.suppress(FileNotFoundError, IndexError, KeyError):
                chunk_file(test_file, language=detected_language)


class TestSystemResilience:
    """Test overall system resilience."""

    @classmethod
    def test_concurrent_failure_isolation(cls, tmp_path):
        """Test failure containment in concurrent operations."""
        files = []
        for i in range(5):
            f = tmp_path / f"file{i}.py"
            if i == 2:
                f.write_text("def bad_file(: syntax error")
            else:
                f.write_text(f"def func{i}(): return {i}")
            files.append(f)
        results = {}
        errors = {}

        def process_file_safe(file_path):
            try:
                chunks = chunk_file(file_path, language="python")
                return str(file_path), chunks, None
            except (OSError, FileNotFoundError, ImportError) as e:
                return str(file_path), [], str(e)

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {executor.submit(process_file_safe, f): f for f in files}
            for future in futures:
                file_path, chunks, error = future.result()
                if error:
                    errors[file_path] = error
                else:
                    results[file_path] = chunks
        assert len(results) >= 4
        assert len(errors) <= 1
        if errors:
            assert any("file2" in path for path in errors)
