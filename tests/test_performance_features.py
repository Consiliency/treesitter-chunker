"""Tests for performance optimization features."""

import random
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from chunker.core import chunk_file, chunk_text
from chunker.parser import get_parser
from chunker.performance.cache.lru import LRUCache
from chunker.performance.cache.manager import CacheManager
from chunker.performance.cache.multi_level import MultiLevelCache
from chunker.performance.enhanced_chunker import EnhancedChunker
from chunker.performance.optimization.batch import BatchProcessor
from chunker.performance.optimization.incremental import IncrementalParser
from chunker.performance.optimization.memory_pool import MemoryPool
from chunker.performance.optimization.monitor import PerformanceMonitor
from chunker.types import CodeChunk

# Mark all tests in this module as integration tests
pytestmark = pytest.mark.integration


class TestLRUCache:
    """Test LRU cache implementation."""

    @classmethod
    def test_basic_operations(cls):
        """Test basic get/put operations."""
        cache = LRUCache(max_size=3)
        cache.put("key1", "value1")
        assert cache.get("key1") == "value1"
        assert cache.get("nonexistent") is None
        assert cache.size() == 1

    @classmethod
    def test_lru_eviction(cls):
        """Test LRU eviction policy."""
        cache = LRUCache(max_size=3)
        cache.put("key1", "value1")
        cache.put("key2", "value2")
        cache.put("key3", "value3")
        cache.get("key1")
        cache.put("key4", "value4")
        assert cache.get("key1") == "value1"
        assert cache.get("key2") is None
        assert cache.get("key3") == "value3"
        assert cache.get("key4") == "value4"

    @classmethod
    def test_ttl_expiration(cls):
        """Test TTL expiration."""
        cache = LRUCache(max_size=10)
        cache.put("key1", "value1", ttl_seconds=1)
        assert cache.get("key1") == "value1"
        time.sleep(1.1)
        assert cache.get("key1") is None

    @classmethod
    def test_statistics(cls):
        """Test cache statistics."""
        cache = LRUCache(max_size=10)
        cache.put("key1", "value1")
        cache.get("key1")
        cache.get("key1")
        cache.get("key2")
        stats = cache.get_stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 1
        assert stats["hit_rate"] == 2 / 3
        assert stats["size"] == 1


class TestMultiLevelCache:
    """Test multi-level cache implementation."""

    @classmethod
    def test_cache_routing(cls):
        """Test that keys are routed to correct cache levels."""
        cache = MultiLevelCache()
        cache.put("ast:file.py:hash", "ast_data")
        cache.put("chunk:file.py:hash", "chunk_data")
        cache.put("query:pattern", "query_data")
        cache.put("unknown:key", "other_data")
        assert cache.get("ast:file.py:hash") == "ast_data"
        assert cache.get("chunk:file.py:hash") == "chunk_data"
        assert cache.get("query:pattern") == "query_data"
        assert cache.get("unknown:key") == "other_data"

    @classmethod
    def test_pattern_invalidation(cls):
        """Test pattern-based invalidation."""
        cache = MultiLevelCache()
        cache.put("ast:file1.py:hash1", "data1")
        cache.put("ast:file2.py:hash2", "data2")
        cache.put("chunk:file1.py:hash1", "chunks1")
        cache.put("chunk:file2.py:hash2", "chunks2")
        count = cache.invalidate_pattern("ast:file1.py:*")
        assert count == 1
        assert cache.get("ast:file1.py:hash1") is None
        assert cache.get("ast:file2.py:hash2") == "data2"
        assert cache.get("chunk:file1.py:hash1") == "chunks1"

    @classmethod
    def test_statistics_aggregation(cls):
        """Test statistics aggregation across levels."""
        cache = MultiLevelCache()
        cache.put("ast:key", "value")
        cache.get("ast:key")
        cache.get("ast:missing")
        cache.put("chunk:key", "value")
        cache.get("chunk:key")
        stats = cache.get_stats()
        assert stats["total_hits"] == 2
        assert stats["total_misses"] == 1
        assert stats["overall_hit_rate"] == 2 / 3


class TestCacheManager:
    """Test cache manager implementation."""

    @classmethod
    def test_ast_caching(cls):
        """Test AST caching functionality."""
        manager = CacheManager()
        mock_ast = Mock()
        manager.cache_ast("file.py", "hash123", mock_ast, "python", 10.5)
        cached = manager.get_cached_ast("file.py", "hash123")
        assert cached is not None
        assert cached["ast"] == mock_ast
        assert cached["language"] == "python"
        assert cached["parse_time_ms"] == 10.5
        assert manager.get_cached_ast("file.py", "different_hash") is None

    @classmethod
    def test_chunk_caching(cls):
        """Test chunk caching functionality."""
        manager = CacheManager()
        chunks = [
            CodeChunk(
                language="python",
                file_path="test.py",
                node_type="function_definition",
                start_line=1,
                end_line=5,
                byte_start=0,
                byte_end=100,
                parent_context="",
                content="def test(): pass",
            ),
        ]
        manager.cache_chunks("test.py", "hash456", chunks)
        cached = manager.get_cached_chunks("test.py", "hash456")
        assert cached == chunks

    @classmethod
    def test_file_invalidation(cls):
        """Test invalidating all caches for a file."""
        manager = CacheManager()
        manager.cache_ast("test.py", "hash1", Mock(), "python", 5.0)
        manager.cache_chunks("test.py", "hash1", [])
        manager.put("query:test.py:pattern", "result")
        manager.put("metadata:test.py:info", "metadata")
        count = manager.invalidate_file("test.py")
        assert count >= 4
        assert manager.get_cached_ast("test.py", "hash1") is None
        assert manager.get_cached_chunks("test.py", "hash1") is None
        assert manager.get("query:test.py:pattern") is None
        assert manager.get("metadata:test.py:info") is None

    @classmethod
    @pytest.mark.parametrize(
        ("path", "other"), [("[slug].py", "s.py"), ("a*.py", "ab.py")]
    )
    def test_file_invalidation_matches_literal_path(cls, path, other):
        manager = CacheManager()
        for name in (path, other):
            manager.cache_ast(name, "hash1", Mock(), "python", 5.0)
            manager.cache_chunks(name, "hash1", [])
            manager.cache_chunks(name, "hash2", [])
            manager.put(f"query:{name}:pattern", "result")
            manager.put(f"metadata:{name}:info", "metadata")

        assert manager.invalidate_file(path) == 5
        assert manager.get_cached_ast(path, "hash1") is None
        assert manager.get_cached_chunks(path, "hash1") is None
        assert manager.get_cached_chunks(path, "hash2") is None
        assert manager.get(f"query:{path}:pattern") is None
        assert manager.get(f"metadata:{path}:info") is None
        assert manager.size() == 5
        assert manager.get_cached_chunks(other, "hash1") == []

    @classmethod
    @pytest.mark.parametrize("source_hash", ["hash1", "sha256:e3b0", "a%3Ab"])
    def test_file_invalidation_with_colons(cls, source_hash):
        manager = CacheManager()
        for path in ("a.py", "a.py:backup.py"):
            manager.cache_ast(path, source_hash, Mock(), "python", 5.0)
            manager.cache_chunks(path, source_hash, [])
        assert manager.invalidate_file("a.py") == 2
        assert manager.get_cached_ast("a.py", source_hash) is None
        assert manager.get_cached_chunks("a.py", source_hash) is None
        assert manager.get_cached_ast("a.py:backup.py", source_hash) is not None
        assert manager.get_cached_chunks("a.py:backup.py", source_hash) == []


class TestIncrementalParser:
    """Test incremental parsing functionality."""

    @classmethod
    def test_change_detection(cls):
        """Test detecting changes between sources."""
        parser = IncrementalParser()
        old_source = b"line 1\nline 2\nline 3\n"
        new_source = b"line 1\nmodified line 2\nline 3\n"
        changes = parser.detect_changes(old_source, new_source)
        assert len(changes) > 0

    @classmethod
    def test_change_detection_preserves_original_byte_offsets(cls):
        incremental = IncrementalParser()
        old = b"# \xff\nx = 1\n"
        new = b"# \xff\nx = 23\n"
        assert incremental.detect_changes(old, new) == [(4, 10, 11, (1, 0))]

    @classmethod
    def test_no_changes(cls):
        """Test when sources are identical."""
        parser = IncrementalParser()
        source = b"line 1\nline 2\nline 3\n"
        changes = parser.detect_changes(source, source)
        assert len(changes) == 0 or all(
            old_end == new_end for _, old_end, new_end, _ in changes
        )

    @classmethod
    def test_multiple_edits_match_fresh_tree(cls):
        parser = get_parser("python")
        old = b"def f():\n    return 1\n\ndef g():\n    return 2\n\ndef h():\n    return 3\n"
        new = (
            'def f():\n    if True:\n        return "café"\n\n'
            "def go():\n    return 2\ndef h():\n    return 3\n"
        ).encode()
        incremental = IncrementalParser()
        edits = incremental.detect_changes(old, new)
        assert len(edits) == 3
        tree = incremental.parse_incremental(
            parser.parse(old), new, edits, language="python"
        )
        fresh = parser.parse(new)
        middle = tree.root_node.named_children[1]
        assert (middle.start_byte, middle.end_byte, middle.text) == (
            46,
            68,
            b"def go():\n    return 2",
        )
        assert middle.range == fresh.root_node.named_children[1].range
        assert str(tree.root_node) == str(fresh.root_node)

    @classmethod
    @pytest.mark.parametrize(
        ("offset", "point"), [(2, (0, 2)), (3, (0, 3)), (4, (1, 0)), (6, (2, 0))]
    )
    def test_points_use_lf_rows_and_byte_columns(cls, offset, point):
        assert IncrementalParser._calculate_point("é\r\nx\n".encode(), offset) == point

    @classmethod
    @pytest.mark.parametrize("enhanced", [False, True])
    def test_insertion_at_chunk_start_shifts_bytes(cls, tmp_path, enhanced):
        old_source = b"def f():\n    pass\n"
        new_source = b"# note\n" + old_source
        incremental = IncrementalParser()
        parser = get_parser("python")
        old_tree = parser.parse(old_source)
        old_chunks = chunk_text(
            old_source.decode(), "python", "a.py", include_retrieval_metadata=True
        )
        assert old_chunks[0].metadata and old_chunks[0].definition_id
        if enhanced:
            # These chunks have empty IDs, which must stay empty.
            path = tmp_path / "a.py"
            path.write_bytes(old_source)
            old_chunks = EnhancedChunker().chunk_file(path, "python")
            assert not old_chunks[0].file_id
        edits = incremental.detect_changes(old_source, new_source)
        new_tree = incremental.parse_incremental(
            old_tree, new_source, edits, language="python"
        )
        (kept,) = incremental.update_chunks(old_chunks, old_tree, new_tree, edits)
        assert (kept.byte_start, kept.byte_end) == (7, 24)
        assert new_source[kept.byte_start : kept.byte_end] == b"def f():\n    pass"
        assert asdict(kept) == {
            **asdict(old_chunks[0]),
            "byte_start": 7,
            "byte_end": 24,
        }


class TestMemoryPool:
    """Test memory pool functionality."""

    @classmethod
    def test_parser_acquisition_is_thread_local_not_pooled(cls):
        """Parsers are NO LONGER pooled — they are acquired thread-locally.

        SCALE SL-1 (C1 fix): pooling one tree-sitter Parser and handing it to
        multiple threads is the shared-parser segfault. ``acquire_parser`` now
        short-circuits to the thread-local ``get_parser``; within one thread it
        returns that thread's own parser, but the pool never stores/counts it,
        so there is no ``parser:python`` pool entry.
        """
        pool = MemoryPool(max_pool_size=5)
        parser1 = pool.acquire_parser("python")
        assert parser1 is not None
        pool.release_parser(parser1, "python")  # no-op: parsers are thread-owned
        parser2 = pool.acquire_parser("python")
        # Same thread → same thread-local parser.
        assert parser2 is parser1
        # But the pool does NOT actually pool parsers (would re-introduce
        # sharing): nothing is ever stored, so pooled size stays 0.
        assert pool.size("parser:python") == 0
        stats = pool.get_stats().get("parser:python", {})
        # Nothing is retained in the pool (pooled/size 0) even though acquisition
        # may be counted — the invariant is that no Parser is ever stored/shared.
        assert stats.get("pooled", 0) == 0

    @classmethod
    def test_parser_pool_size_stays_zero(cls):
        """Parsers are never pooled, so the parser pool size is always 0
        regardless of how many are acquired/released (SCALE SL-1)."""
        pool = MemoryPool(max_pool_size=2)
        parsers = [pool.acquire_parser("python") for _ in range(3)]
        for p in parsers:
            pool.release_parser(p, "python")
        assert pool.size("parser:python") == 0

    @classmethod
    def test_warm_up_does_not_pool_parsers(cls):
        """Warming a parser pool is a no-op — a shared warm parser would leak
        one thread's parser to another (SCALE SL-1)."""
        pool = MemoryPool(max_pool_size=10)
        pool.warm_up("parser:python", 3)
        assert pool.size("parser:python") == 0
        stats = pool.get_stats().get("parser:python", {})
        assert stats.get("pooled", 0) == 0


class TestPerformanceMonitor:
    """Test performance monitoring."""

    @classmethod
    def test_operation_timing(cls):
        """Test timing operations."""
        monitor = PerformanceMonitor()
        op_id = monitor.start_operation("test_op")
        time.sleep(0.1)
        duration = monitor.end_operation(op_id)
        assert duration >= 100
        metrics = monitor.get_metrics()
        assert "operation.test_op" in metrics
        assert metrics["operation.test_op"]["count"] == 1
        assert metrics["operation.test_op"]["mean"] >= 100

    @classmethod
    def test_metric_recording(cls):
        """Test recording custom metrics."""
        monitor = PerformanceMonitor()
        monitor.record_metric("file_size", 1000)
        monitor.record_metric("file_size", 2000)
        monitor.record_metric("file_size", 3000)
        metrics = monitor.get_metrics()
        assert metrics["file_size"]["count"] == 3
        assert metrics["file_size"]["mean"] == 2000
        assert metrics["file_size"]["min"] == 1000
        assert metrics["file_size"]["max"] == 3000

    @classmethod
    def test_context_manager(cls):
        """Test context manager for timing."""
        monitor = PerformanceMonitor()
        with monitor.measure("test_operation"):
            time.sleep(0.05)
        metrics = monitor.get_metrics()
        assert "operation.test_operation" in metrics
        assert metrics["operation.test_operation"]["mean"] >= 50


class TestBatchProcessor:
    """Test batch processing functionality."""

    @classmethod
    def test_priority_queue(cls):
        """Test priority-based processing."""
        processor = BatchProcessor(max_workers=1)
        processor.add_file("low_priority.py", priority=1)
        processor.add_file("high_priority.py", priority=10)
        processor.add_file("medium_priority.py", priority=5)
        assert processor.pending_count() == 3

    @classmethod
    def test_duplicate_prevention(cls):
        """Test that duplicates are prevented."""
        processor = BatchProcessor()
        processor.add_file("test.py", priority=5)
        processor.add_file("test.py", priority=10)
        assert processor.pending_count() == 1

    @classmethod
    def test_batch_size(cls):
        """Test batch size limits."""
        processor = BatchProcessor(max_workers=1)
        for i in range(10):
            processor.add_file(f"file_{i}.py")
        with patch.object(processor, "_process_file", return_value=[]):
            results = processor.process_batch(batch_size=5, parallel=False)
        assert len(results) <= 5
        assert processor.pending_count() == 5

    @classmethod
    @pytest.mark.parametrize(
        ("suffix", "language", "source", "expected"),
        [
            (
                ".ts",
                "typescript",
                "interface A { a: string }\n"
                "function f(x: unknown): string { return (x as A).a; }\n",
                [
                    ("interface_declaration", "interface A { a: string }", 0, 25),
                    (
                        "function_declaration",
                        "function f(x: unknown): string { return (x as A).a; }",
                        26,
                        79,
                    ),
                ],
            ),
            (
                ".tsx",
                "tsx",
                "interface Props { label: string }\n"
                "function View(props: Props) { return <span>{props.label}</span>; }\n",
                [
                    (
                        "interface_declaration",
                        "interface Props { label: string }",
                        0,
                        33,
                    ),
                    (
                        "function_declaration",
                        "function View(props: Props) { return <span>{props.label}</span>; }",
                        34,
                        100,
                    ),
                    ("jsx_element", "<span>{props.label}</span>", 71, 97),
                ],
            ),
        ],
    )
    def test_batch_uses_typescript_and_tsx_grammars(
        cls, tmp_path, suffix, language, source, expected
    ):
        path = tmp_path / f"example{suffix}"
        path.write_bytes(source.encode("utf-8"))
        processor = BatchProcessor(max_workers=1)
        processor.add_file(str(path))
        chunks = processor.process_batch(parallel=False)[str(path)]

        assert [
            (c.node_type, c.content, c.byte_start, c.byte_end) for c in chunks
        ] == expected
        assert [asdict(c) for c in chunks] == [
            asdict(c) for c in chunk_file(path, language)
        ]


class TestEnhancedChunker:
    """Test enhanced chunker with all optimizations."""

    @classmethod
    @pytest.mark.parametrize("edit", [b"", b"interface B {}\n"])
    @pytest.mark.parametrize("method", ["chunk_file", "chunk_file_incremental"])
    def test_change_of_language_for_a_path(cls, tmp_path, method, edit):
        path = tmp_path / "a.ts"
        path.write_bytes(b"interface A { x: string }\nfunction f() {}\n")
        chunker = EnhancedChunker()
        chunker.chunk_file(path, "javascript")
        path.write_bytes(edit + path.read_bytes())
        chunks = getattr(chunker, method)(path, "typescript")
        fresh = EnhancedChunker().chunk_file(path, "typescript")
        assert [asdict(c) for c in chunks] == [asdict(c) for c in fresh]
        assert "interface_declaration" in {c.node_type for c in chunks}

    @classmethod
    def test_caching_behavior(cls):
        """Test that caching works correctly."""
        with tempfile.NamedTemporaryFile(
            encoding="utf-8",
            mode="w",
            suffix=".py",
            delete=False,
        ) as f:
            f.write("def test(): pass")
            test_file = Path(f.name)
        try:
            chunker = EnhancedChunker()
            chunks1 = chunker.chunk_file(test_file, "python")
            chunks2 = chunker.chunk_file(test_file, "python")
            assert chunks1 == chunks2
            stats = chunker.get_stats()
            cache_stats = stats["cache"]
            assert cache_stats["total_hits"] > 0
        finally:
            test_file.unlink()

    @classmethod
    def test_cache_invalidation(cls):
        """Test cache invalidation."""
        with tempfile.NamedTemporaryFile(
            encoding="utf-8",
            mode="w",
            suffix=".py",
            delete=False,
        ) as f:
            f.write("def test(): pass")
            test_file = Path(f.name)
        try:
            chunker = EnhancedChunker()
            chunks1 = chunker.chunk_file(test_file, "python")
            chunker.invalidate_file(test_file)
            chunks2 = chunker.chunk_file(test_file, "python")
            assert chunks1 == chunks2
        finally:
            test_file.unlink()

    @classmethod
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            (
                "def f():\n    pass\n\ndef g():\n    pass\n",
                [
                    ("def f():\n    pass", 1, 2, 0, 17),
                    ("def g():\n    pass", 4, 5, 19, 36),
                ],
            ),
            ("# café\n\ndef f():\n    pass\n", [("def f():\n    pass", 3, 4, 9, 26)]),
        ],
    )
    def test_edits_outside_chunks_match_fresh_and_cached(
        cls, tmp_path, source, expected
    ):
        path = tmp_path / "example.py"
        path.write_bytes(b"def f():\n    pass\n")
        chunker = EnhancedChunker()
        chunker.chunk_file(path, "python")
        path.write_bytes(source.encode())

        edited = chunker.chunk_file_incremental(path, "python")
        cached = chunker.chunk_file(path, "python")
        assert (
            [
                (c.content, c.start_line, c.end_line, c.byte_start, c.byte_end)
                for c in edited
            ],
            [
                (c.content, c.start_line, c.end_line, c.byte_start, c.byte_end)
                for c in cached
            ],
        ) == (expected, expected)
        fresh = EnhancedChunker(enable_incremental=False).chunk_file(path, "python")
        assert [asdict(c) for c in edited] == [asdict(c) for c in fresh]
        assert [asdict(c) for c in cached] == [asdict(c) for c in fresh]

    @classmethod
    def test_python_cr_only_uses_physical_lines_and_bytes(cls, tmp_path):
        path = tmp_path / "example.py"
        chunker = EnhancedChunker()
        lf = b'\ndef f():\n    return "caf\xc3\xa9"\n\ndef g():\n    pass\n'
        path.write_bytes(lf)
        chunker.chunk_file(path, "python")
        source = lf.replace(b"\n", b"\r")
        path.write_bytes(source)
        fresh_core = chunk_text(source.decode(), "python")
        expected = [
            ('def f():\r    return "café"', 2, 3, 1, 28),
            ("def g():\r    pass", 5, 6, 30, 47),
        ]
        for chunks in (
            chunker.chunk_file_incremental(path, "python"),
            chunker.chunk_file(path, "python"),
            chunker.chunk_file(path, "python", force_reparse=True),
            fresh_core,
        ):
            assert [
                (c.content, c.start_line, c.end_line, c.byte_start, c.byte_end)
                for c in chunks
            ] == expected
            assert all(
                source[c.byte_start : c.byte_end] == c.content.encode() for c in chunks
            )

        path.write_bytes(lf)
        assert [asdict(c) for c in chunker.chunk_file_incremental(path, "python")] == [
            asdict(c) for c in EnhancedChunker().chunk_file(path, "python")
        ]

    @classmethod
    def test_reverting_source_uses_original_cached_tree(cls, tmp_path):
        path = tmp_path / "example.py"
        chunker = EnhancedChunker(CacheManager(chunk_size=1))
        source = b"def f():\n    pass\n"
        path.write_bytes(source)
        expected = [asdict(c) for c in chunker.chunk_file(path, "python")]
        path.write_bytes(b"# moving the original offsets\n" + source)
        chunker.chunk_file_incremental(path, "python")
        path.write_bytes(source)
        assert [asdict(c) for c in chunker.chunk_file(path, "python")] == expected

    @classmethod
    @pytest.mark.parametrize(
        ("language", "suffix"), [("python", ".py"), ("javascript", ".js")]
    )
    def test_seeded_edits_match_fresh_and_cached_chunks(
        cls, tmp_path, language, suffix
    ):
        path = tmp_path / f"example{suffix}"
        rng = random.Random(1039)
        chunker = EnhancedChunker(CacheManager(chunk_size=1))
        fresh_chunker = EnhancedChunker(enable_incremental=False)
        variants = [1] * 6
        for step in range(101):
            if step:
                for index in rng.sample(range(len(variants)), 1 + (step - 1) % 3):
                    variants[index] = (
                        rng.choice([0, step + 1]) if variants[index] else step + 1
                    )
            parts = []
            for index, value in enumerate(variants):
                if language == "python":
                    parts.append(f"# slot {index}\n")
                    if value:
                        parts.append(f"class C{index}:\n    def run(self):\n")
                        if value % 2:
                            parts.append("        # added café comment\n")
                        parts.append(f'        return "café {value}"\n')
                else:
                    parts.append(f"// slot {index}\n")
                    if value:
                        parts.append(f"class C{index} {{\n  run() {{\n")
                        if value % 2:
                            parts.append("    // added café comment\n")
                        parts.append(f'    return "café {value}";\n  }}\n}}\n')
            source = "".join(parts).encode()
            path.write_bytes(source)
            fresh = fresh_chunker.chunk_file(path, language, force_reparse=True)
            actual = chunker.chunk_file_incremental(path, language)
            cached = chunker.chunk_file(path, language)
            assert [asdict(c) for c in actual] == [asdict(c) for c in fresh], step
            assert [asdict(c) for c in cached] == [asdict(c) for c in fresh], step
            assert all(
                source[c.byte_start : c.byte_end] == c.content.encode() for c in actual
            )

    @classmethod
    def test_warm_up_does_not_pool_parsers(cls):
        """warm_up must not pool parsers (SCALE SL-1: parsers are thread-local;
        a shared warm pool would leak one thread's parser to another). It should
        complete without error and without creating parser pool entries."""
        chunker = EnhancedChunker()
        chunker.warm_up(["python", "javascript"])  # no-op for parsers, no error
        pool_stats = chunker._pool.get_stats()
        # No parser is actually pooled (thread-local), whether or not a
        # zero-count stats entry exists.
        assert pool_stats.get("parser:python", {}).get("pooled", 0) == 0
        assert pool_stats.get("parser:javascript", {}).get("pooled", 0) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
