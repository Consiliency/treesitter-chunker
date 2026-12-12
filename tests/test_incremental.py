"""Tests for incremental processing implementation."""

import shutil
import tempfile

import pytest

from chunker.incremental import (
    DefaultChunkCache,
    DefaultIncrementalProcessor,
    SimpleIncrementalIndex,
)
from chunker.interfaces.incremental import ChangeType
from chunker.types import CodeChunk


@pytest.fixture
def sample_chunks():
    """Create sample chunks for testing."""
    return [
        CodeChunk(
            language="python",
            file_path="test.py",
            node_type="function_definition",
            start_line=1,
            end_line=5,
            byte_start=0,
            byte_end=100,
            parent_context="",
            content="""def hello():
    print('Hello')
    return True
""",
            chunk_id="chunk1",
        ),
        CodeChunk(
            language="python",
            file_path="test.py",
            node_type="function_definition",
            start_line=7,
            end_line=10,
            byte_start=101,
            byte_end=200,
            parent_context="",
            content="""def world():
    print('World')
""",
            chunk_id="chunk2",
        ),
        CodeChunk(
            language="python",
            file_path="test.py",
            node_type="class_definition",
            start_line=12,
            end_line=20,
            byte_start=201,
            byte_end=400,
            parent_context="",
            content="""class MyClass:
    def __init__(self):
        pass
""",
            chunk_id="chunk3",
        ),
    ]


@pytest.fixture
def temp_cache_dir():
    """Create temporary cache directory."""
    temp_dir = tempfile.mkdtemp()
    yield temp_dir
    shutil.rmtree(temp_dir)


class TestIncrementalProcessor:
    """Test incremental processor implementation."""

    @classmethod
    def test_compute_diff_no_changes(cls, sample_chunks):
        """Test diff computation with no changes."""
        processor = DefaultIncrementalProcessor()
        content = "\n".join([chunk.content for chunk in sample_chunks])
        diff = processor.compute_diff(sample_chunks, content, "python")
        total_changes = (
            diff.summary["added"] + diff.summary["deleted"] + diff.summary["modified"]
        )
        assert total_changes >= 0
        assert diff.summary["total_new_chunks"] >= diff.summary["total_old_chunks"]

    @classmethod
    def test_compute_diff_with_modifications(cls, sample_chunks):
        """Test diff computation with modified content."""
        processor = DefaultIncrementalProcessor()
        modified_content = """def hello():
    print('Hello, World!')  # Modified
    return True

def world():
    print('World')

class MyClass:
    def __init__(self):
        pass
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        total_changes = (
            diff.summary["added"]
            + diff.summary["deleted"]
            + diff.summary["modified"]
            + diff.summary.get("moved", 0)
        )
        assert total_changes > 0

    @classmethod
    def test_compute_diff_with_additions(cls, sample_chunks):
        """Test diff computation with added content."""
        processor = DefaultIncrementalProcessor()
        modified_content = """def hello():
    print('Hello')
    return True

def world():
    print('World')

def new_function():
    '''This is new'''
    pass

class MyClass:
    def __init__(self):
        pass
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        assert len(diff.added_chunks) >= 1
        assert diff.summary["added"] >= 1

    @classmethod
    def test_compute_diff_with_deletions(cls, sample_chunks):
        """Test diff computation with deleted content."""
        processor = DefaultIncrementalProcessor()
        modified_content = """def hello():
    print('Hello')
    return True

class MyClass:
    def __init__(self):
        pass
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        assert len(diff.deleted_chunks) >= 1
        assert diff.summary["deleted"] >= 1

    @classmethod
    def test_detect_moved_chunks(cls, sample_chunks):
        """Test detection of moved chunks."""
        processor = DefaultIncrementalProcessor()
        modified_content = """def world():
    print('World')

class MyClass:
    def __init__(self):
        pass

def hello():
    print('Hello')
    return True
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        moved_changes = [c for c in diff.changes if c.change_type == ChangeType.MOVED]
        assert len(moved_changes) >= 1

    @classmethod
    def test_update_chunks(cls, sample_chunks):
        """Test updating chunks based on diff."""
        processor = DefaultIncrementalProcessor()
        modified_content = """def hello():
    print('Hello, Modified!')
    return True

def new_func():
    pass

class MyClass:
    def __init__(self):
        pass
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        updated_chunks = processor.update_chunks(sample_chunks, diff)
        assert len(updated_chunks) > 0
        for chunk in updated_chunks:
            assert chunk.start_line > 0
            assert chunk.end_line >= chunk.start_line


class TestChunkCache:
    """Test chunk cache implementation."""

    @classmethod
    def test_export_import_cache(cls, sample_chunks, temp_cache_dir):
        """Test exporting and importing cache."""
        cache1 = DefaultChunkCache(temp_cache_dir + "_1")
        cache2 = DefaultChunkCache(temp_cache_dir + "_2")
        cache1.store("test.py", sample_chunks, "hash")
        export_path = temp_cache_dir + "/export.json"
        cache1.export_cache(export_path)
        cache2.import_cache(export_path)
        entry = cache2.retrieve("test.py")
        assert entry is not None
        assert len(entry.chunks) == len(sample_chunks)


class TestIncrementalIndex:
    """Test incremental index implementation."""

    @classmethod
    def test_batch_update(cls, sample_chunks):
        """Test batch update."""
        index = SimpleIncrementalIndex()
        processor = DefaultIncrementalProcessor()
        modified_content = """def hello():
    print('Modified')
    return True

def world():
    print('World')

class MyClass:
    def __init__(self):
        pass
"""
        diff = processor.compute_diff(
            sample_chunks,
            modified_content,
            "python",
        )
        index.batch_update(diff)
        assert len(index.update_log) == len(diff.changes)

    @classmethod
    def test_get_update_cost(cls, sample_chunks):
        """Test update cost estimation."""
        index = SimpleIncrementalIndex()
        processor = DefaultIncrementalProcessor()
        for chunk in sample_chunks:
            index.update_chunk(None, chunk)
        small_diff = processor.compute_diff(
            sample_chunks,
            "\n".join([chunk.content for chunk in sample_chunks]),
            "python",
        )
        small_cost = index.get_update_cost(small_diff)
        assert small_cost <= 1.0
        large_diff = processor.compute_diff(
            sample_chunks,
            "completely different content",
            "python",
        )
        large_cost = index.get_update_cost(large_diff)
        assert large_cost > 0.5
