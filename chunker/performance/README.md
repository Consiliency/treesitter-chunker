# Performance Module

The performance module provides in-memory caching, incremental parsing, batch processing and monitoring for Tree-sitter parsing and chunking.

## Features

### 1. Multi-Level Caching

The caching system provides multiple levels of caching for different data types:

- **AST Cache**: Stores parsed Abstract Syntax Trees
- **Chunk Cache**: Stores generated code chunks
- **Query Cache**: For your own query results, stored with `cache.put("query:<file>:<key>", value)`
- **Metadata Cache**: For your own file metadata, stored with `cache.put("metadata:<file>:<key>", value)`

```python
from chunker.performance.cache.manager import CacheManager

# Initialize cache manager
cache = CacheManager(
    ast_size=100,      # Max AST entries
    chunk_size=1000,   # Max chunk entries
    query_size=500,    # Max query entries
    metadata_size=500  # Max metadata entries
)

# Cache operations
cache.cache_ast(file_path, source_hash, ast, language, parse_time_ms)
cached = cache.get_cached_ast(file_path, source_hash)  # dict or None
cached_ast = cached["ast"] if cached else None

# Invalidate entries for the path as stored, including literal brackets.
cache.invalidate_file(file_path)
```

### 2. Incremental Parsing

Leverages Tree-sitter's incremental parsing capabilities to efficiently handle file changes:

```python
from chunker.performance.optimization.incremental import IncrementalParser

parser = IncrementalParser()

# Detect changes between versions (both sources are bytes)
changes = parser.detect_changes(old_source, new_source)

# Parse incrementally
new_tree = parser.parse_incremental(old_tree, new_source, changes)

# Get the old chunks outside the edited byte ranges
kept_chunks = parser.update_chunks(old_chunks, old_tree, new_tree, changes)
```

`detect_changes` reports edits in the original source's coordinate space.
`parse_incremental` applies them from the end of the file toward the start.

`update_chunks` returns the old chunks outside the edited byte ranges. It
adjusts their byte offsets and carries over their line numbers and chunk IDs. Extract
chunks from the new tree to get all chunks and their current lines and IDs.

### 3. Memory Pooling

Gives access to parsers. A parser belongs to one thread and is never pooled: `acquire_parser` returns the parser of the calling thread, and `release_parser` puts nothing into the pool:

```python
from chunker.performance.optimization.memory_pool import MemoryPool

pool = MemoryPool()

# Acquire and release parsers
parser = pool.acquire_parser("python")
# Use parser...
pool.release_parser(parser, "python")
```

`warm_up` has no effect for parsers, and neither has `EnhancedChunker.warm_up`. `get_stats()` counts how often parsers are acquired, and released with `release_parser`; their `created`, `pooled` and `in_use` are always 0.

The pool reuses two other resource types: `acquire("byte_buffer")` gives a `bytearray` of 1 MiB filled with zeros, and `acquire("chunk_list")` an empty list. Stop using a resource after `release(resource)`. If the pool has room, it clears the list or zeroes the buffer and keeps it for reuse. It discards resources when full and buffers whose size differs from 1 MiB.

### 4. Performance Monitoring

Tracks and reports performance metrics:

```python
from chunker.performance.optimization.monitor import PerformanceMonitor

monitor = PerformanceMonitor()

# Time operations
with monitor.measure('parse_file'):
    # Perform operation
    pass

# Record custom metrics
monitor.record_metric('file_size', 1024)

# Get statistics
stats = monitor.get_metrics()
print(monitor.get_summary())
```

The statistics cover the last 1000 values of each metric.

### 5. Batch Processing

Efficiently processes multiple files with priority support:

```python
from chunker.performance.optimization.batch import BatchProcessor

processor = BatchProcessor(max_workers=4)

# Add files with priority
processor.add_file("important.py", priority=10)
processor.add_file("normal.py", priority=5)

# Process batch
results = processor.process_batch(batch_size=20, parallel=True)

# Process entire directory
results = processor.process_directory("/path/to/code", pattern="**/*.py")
```

The processor chooses Python, JavaScript, TypeScript, TSX, C, C++ or Rust by file
extension. It uses the TypeScript grammar for `.ts` and the TSX grammar for
`.tsx`. It skips files with other extensions.

A processor handles each path once. Call `processor.reset_processed()` to process the same files again.

### 6. Core Framework and System Optimizer

System metrics, budgets and benchmarking are described in [core/README.md](core/README.md). `SystemOptimizer` in `chunker.performance.optimization.system_optimizer` changes settings of the running process, such as garbage collection thresholds, CPU affinity and the default socket timeout.

## Enhanced Chunker

The `EnhancedChunker` combines caching, incremental parsing and performance monitoring:

```python
from chunker.performance.enhanced_chunker import EnhancedChunker

# Initialize with incremental parsing
chunker = EnhancedChunker(
    enable_incremental=True
)

# Parse with caching
chunks = chunker.chunk_file("file.py", "python")

# Parse incrementally after changes
chunks = chunker.chunk_file_incremental("file.py", "python")

# Get performance statistics
stats = chunker.get_stats()
```

Its chunks are not identical to those of `chunker.core.chunk_file`: `metadata`, `file_id`, `symbol_id` and `definition_id` are not filled, and `chunk_id` and `node_id` differ. PostgreSQL files are passed to `chunker.core.chunk_file` and are not cached.

On a changed file, `chunk_file_incremental` reuses Tree-sitter syntax when
possible, then extracts chunks from the whole updated tree. It caches the
result for both file methods. If either version of the file has CRLF in a
Dockerfile or a lone CR in Python, it parses from scratch to handle the line
endings. Python chunk content and byte spans still use the original bytes.
Use `chunk_file(path, language, force_reparse=True)` to refresh both caches
from a fresh parse.

## Performance Benchmarks

Run benchmarks from the repository root to measure performance improvements:

```bash
# Cache performance
python benchmarks/performance/benchmark_caching.py

# Incremental parsing
python benchmarks/performance/benchmark_incremental.py

# Batch processing
python benchmarks/performance/benchmark_batch.py
```

## Profiling Tools

Profile the chunker from the repository root to identify bottlenecks:

```bash
# Run profiling suite
python profiling/profile_chunker.py
```

## Configuration Tips

1. **Cache Sizes**: Adjust based on available memory and codebase size
2. **Workers**: Set `BatchProcessor(max_workers=...)` based on concurrent processing needs
3. **Batch Sizes**: Balance between memory usage and parallelism
4. **TTL Settings**: Fixed at 1 hour for ASTs and 30 minutes for chunks; `cache.put()` takes `ttl_seconds` for your own entries

## Thread Safety

- Caches, performance monitors and the batch queue guard their data with locks
- Parsers are not shared: each thread gets its own
- `EnhancedChunker` keeps its incremental state without a lock: do not process the same file from several threads with one instance

## Memory Considerations

- `cache.memory_usage()` is a rough lower bound: it does not include the contents of trees and chunks
- Each cache drops its least recently used entry when it exceeds its size limit
- `EnhancedChunker` also keeps the source, tree and chunks of every file for incremental parsing, without a limit: call `chunker.clear_caches()` in long-running processes
- Use `cache.evict_expired()` to clean up expired entries
- Clear caches periodically with `cache.clear()` if needed
