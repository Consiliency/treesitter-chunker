# Performance Guide

Correctness tests compare repeated streaming output with eager fixture parsing.
They do not enforce wall-clock variance on shared hosts. The existing streaming
benchmark records per-file timing samples and variance in seconds squared as
informational metadata; its duration is the sum of per-file means for one logical
pass. Run performance
comparisons under controlled host load, and keep those observations separate
from content, ordering and line-bound correctness.

Performance depends on source size, language, grammar availability, storage and
worker count. Measure your workload; this guide makes no fixed speedup or memory
multiplier claim.

## Process metrics without psutil

psutil is a required dependency, so this fallback applies only when it cannot
be imported. The metrics collector then reports `process_cpu_time` from
`os.times()` on every platform. Peak process memory comes from `getrusage()` on
Linux and macOS, and `GetProcessMemoryInfo()` on Windows. The
`process_memory_peak` value is in bytes on all three platforms; it measures
peak resident memory (the peak working set on Windows), rather than current
RSS or Python allocations.

## Large-file quality check

The large-file test parses 5,000 generated Python functions in an isolated
process and checks their actual JSON export: complete ordered contents,
distinct IDs, kinds and file attribution. It keeps the existing 500 MiB
post-chunk RSS limit. RSS is sampled after chunking; it is not peak memory.
These checks run before timing is considered. Default correctness runs print
chunk/export times, visible with `-s`, `-rP` or on failure, without classifying
slow covered execution as wrong output.

For an explicit controlled check, use a quiet host, disable coverage and run:

```bash
CHUNKER_CONTROLLED_PERFORMANCE=1 uv run --locked --all-extras pytest tests/test_performance_advanced.py::TestScalabilityLimits::test_very_large_file_handling --no-cov -q -s
```

This retains the existing targets: chunking below ten seconds, JSON export
below five seconds, and post-chunk RSS below 500 MiB. The command reports both
timing failures together and rejects active coverage for controlled timing.
Measurements include host CPU use before the workload; retain them with the
source/environment snapshot. Passing this workload is not a throughput
guarantee for other inputs or machines.

## Multiprocess scaling check

pytest's `-n` option bounds only the test processes, not the worker pools the
performance tests start. Those tests therefore never size a pool from the
host's core count: ordinary runs request at most two workers. The scaling test
requires two workers to be more than 30% faster than one, using uncached parsing
and the best of three runs. In a CI environment (`GITHUB_ACTIONS=true`, or `CI`
set to `true` or `1`) it only requires two workers to be faster than one, and
reports the 30% result as a warning (owner decision, treesitter-chunker#660).

The 4-worker check needs four workers to be more than twice as fast as one, and
it applies that bar only when psutil reports at least four physical cores.
It runs only when an admitted run sets `CHUNKER_PERF_ADMITTED_SCALING=1`;
otherwise pytest reports it as skipped. The variable also admits the four-worker
sizing test in `tests/test_parallel.py`. A high core count is not admission. CI
sets the variable for the nightly and manual full tier, and release validation
sets it for its full tier. All of these run on dedicated hosted runners. On a
shared host, set it only for a run that has confirmed headroom, and run that
test serially:

```bash
CHUNKER_PERF_ADMITTED_SCALING=1 uv run --locked --all-extras pytest tests/test_performance_advanced.py::TestConcurrentPerformance::test_multiprocess_scaling_four_workers -q -rs
```

## Parser reuse

`get_parser(language)` reuses a parser owned by the calling thread. It does not
cache a file's extracted chunks. For exclusive temporary parsing, use
`acquire_parser(language)` as a context manager. See [parser concurrency](performance-guide/parser-concurrency.md).

Python and JavaScript grammars are installed with the package; in versions
after 8.0.0, TypeScript and TSX grammars are too. Prefetch any other grammars you
need before measuring so network downloads do not obscure parsing costs:

```bash
python -c "import tree_sitter_language_pack as p; p.prefetch(['rust', 'go'])"
```

## AST Caching

The publicly exported `ASTCache` stores **chunk lists in SQLite**, rather than
live Tree-sitter AST objects. `chunk_file()` does not consult this cache
automatically. The parallel APIs enable caching by default (`use_cache=True`)
at `~/.cache/treesitter-chunker/ast_cache.db`; pass `cache_dir=` to use a
private directory instead, or `use_cache=False` to disable caching.

```python
from pathlib import Path
from chunker import ASTCache, chunk_file

path = Path("example.py").resolve()
cache = ASTCache(cache_dir=Path(".cache/chunks"))
chunks = cache.get_cached_chunks(path, "python")
if chunks is None:
    chunks = chunk_file(path, "python")
    cache.cache_chunks(path, "python", chunks)
print(cache.get_cache_stats())
# Invalidate a file, or omit the argument to invalidate all cached entries.
# Pass the path in the form used to store it; relative and absolute paths differ.
cache.invalidate_cache(path)
```

Statistics contain `total_files`, `total_size_bytes` and `cache_db_size`. The
first two count entries, so a file cached in both extraction modes counts twice.
There are no hit-rate counters, `max_size` constructor argument, TTL or LRU
eviction. Cache validation checks the file's hash and modification time. Each
entry is also keyed by an extraction identity
([treesitter-chunker#358](https://github.com/Consiliency/treesitter-chunker/issues/358)):

- the extraction mode, passed as `extraction="core"` (the default, for
  `chunk_file()`) or `extraction="streaming"` (for `chunk_file_streaming()`);
- the installed `treesitter-chunker`, `tree-sitter` and
  `tree-sitter-language-pack` versions;
- the selected grammar's ABI version, node-kind count, symbol name and
  provenance, such as `official:tree-sitter-python@0.25.0` or
  `official:treesitter-chunker-typescript-grammar@0.2.0`;
- a fingerprint of the effective language configuration and the metadata
  extractor and analyzer classes. Configuration *state* is fingerprinted by
  value, including state changed at runtime: chunk and ignore types, rules and
  their metadata. Classes are identified only by name, not by their code.

A runtime patch to chunker code is not detected, for example replacing a
method or property on a configuration class or patching a `chunker` helper.
Call `invalidate_cache()` after one.

In a standard install only Python and JavaScript are cached, and in versions after 8.0.0
also TypeScript and TSX. Without a reliable identity the cache is bypassed entirely:
nothing is read or written, every request is extracted, and `cache_chunks()` returns
`False`.

- **Grammar provenance.** For a pinned local grammar, the parallel cache can use
  the SHA-256 of its admitted private copy. The export and returned language
  table must both belong to that image, and its declared libraries must all be
  recognized platform runtimes. Ordinary 64-bit x86 and Arm grammar builds can
  qualify on Linux and macOS. Extra libraries, custom library search paths,
  universal macOS binaries, unrecognized images and Windows DLLs bypass the
  cache. Parsing still works. Changing a qualifying image gives it a distinct
  cache entry. A language with a required grammar package always has provenance:
  the wheel and its version, or the SHA-256 of a custom library. Pack
  grammars, the BAML companion and other grammars loaded in place from the
  installed wheel bypass reads and writes in the chunk cache. Boundary IR's
  separate incremental cache uses the installed BAML companion version in its key.
- **Unfingerprintable configuration.** This covers a configuration or extractor
  class defined outside the `chunker` package, and configuration state without
  a stable value: a function, an object whose attributes cannot be read, state
  that refers back to itself, or nesting too deep to fingerprint.

Core and streaming entries for one file coexist. Writing an entry removes the
same file's entries for that language and mode under any other identity.
Entries for files that are never written again stay until `invalidate_cache()`.
Installs or configurations that share one cache directory therefore replace
each other's entries and re-extract; give each its own `cache_dir=`.

Automatic parallel stores hash the bytes they extract. An edit during extraction
can return chunks from that in-flight snapshot. The next call after the edit
checks the current file. Eligible cold streaming workers each need temporary
disk space up to the size of their source file. If scratch storage is
unavailable, the worker uses ordinary streaming and skips the cache write.
Manual callers of `cache_chunks()` must keep the path representative of the
supplied chunks through the store.

Cache version 3.1 refreshes version 3.0 entries on first use for each eligible
file, language and extraction mode. Development builds can reuse earlier
entries when both the distribution and cache compatibility versions stay the
same after extraction changes. Call `invalidate_cache()` or use a separate `cache_dir` when
running unreleased changes.

**Upgrading from cache version 2.0.** Version 3.0 stores entries in a new
`chunk_cache_v3` table. Entries written by earlier releases stay in the legacy
`file_cache` table of the same `ast_cache.db`; they are never read, so the
first run after upgrading re-extracts each file. Older releases that share the
file keep using their own table. Once no older release uses the directory,
delete `ast_cache.db` to reclaim the legacy space.

The legacy `benchmarks.comprehensive_suite` cache scenario and
`benchmarks.example_benchmark.demo_cached_chunking` use explicit SQLite
lookups/stores in disposable private caches by default. Their optional
`cache_dir` inputs preserve a caller-owned cache when these methods are called
directly. The comprehensive scenario reports hits, misses and chunk counts;
the demo reports warm hits, chunk counts and cached-file totals. Both report
observations with either default or explicit cache roots. The comprehensive
suite's generic `run_all` teardown treats paths returned by a custom scenario
setup as disposable; do not supply a persistent cache through that setup.
The comprehensive scenario modifies its input to
measure invalidation; supply a disposable fixture copy. It invalidates only
that selected input, preserving unrelated entries. Timings and speedups remain
informational, without a correctness threshold.

## Incremental Boundary IR

Boundary IR has a separate persistent cache:

```bash
treesitter-chunker boundary src/ --lang python --incremental --cache-dir .cache/boundary > boundary.json
treesitter-chunker boundary src/ --lang python --incremental --cache-dir .cache/boundary > boundary.json
treesitter-chunker boundary src/ --lang python --incremental --cache-dir .cache/boundary --force-rebuild
```

Cold runs populate records. Warm runs reuse valid records and recompute changed
files and impacted neighbors. Keys include content, language, grammar/runtime
fingerprint, tool/schema versions and extraction options. Malformed records
are recomputed. Without `--include-timings`, output for an unchanged snapshot
remains canonical and identical between cold and warm runs. Cache statistics
are excluded from stdout JSON.

The Python `DefaultChunkCache` stores chunks in `.chunker_cache` by default.
Reuse requires matching versions of Chunker, Tree-sitter, the language pack,
and the grammar packages, including the optional BAML and PL/pgSQL companions.
An entry without that version information is a cache miss. Backups exported by
this cache record the same versions. An older backup without those versions
requires rebuilding its entries from source.

## Parallel Processing

The Python parallel APIs use a process pool. Use `num_workers`, not
`max_workers`, and `extensions`, not a glob `pattern`. Without `num_workers`,
the pool has one worker per logical CPU (at most 61 on Windows); set it on
shared machines. `use_streaming=True` selects streaming extraction. Results map
`Path` objects to lists of chunks. Put calls behind a main guard for platforms
that start workers by importing the script.

Save this as `parallel_example.py` and run it with files under `src/`:

```python
from chunker.parallel import chunk_directory_parallel, chunk_files_parallel

if __name__ == "__main__":
    results = chunk_files_parallel(
        ["example.py"], "python", num_workers=2, use_cache=False
    )
    directory_results = chunk_directory_parallel(
        "src/", "python", extensions=[".py"], num_workers=2, use_cache=False
    )
    for path, chunks in directory_results.items():
        print(path, len(chunks))
```

`chunker.chunk_directory` aliases `chunk_directory_parallel`. Default extensions
come from language mappings. Worker failures can appear as empty chunk lists;
inspect reported errors before treating results as complete. Parallelism has
startup and serialization costs and may be slower for small workloads.

The CLI `batch --parallel N` uses threads; it is a different interface from the
Python process-pool helpers. Without the option, it uses `parallel_workers` from
the [configuration](configuration.md), or the CPU count. See
[CLI Reference](cli-reference.md) for selecting batch input.

## Streaming Large Files

```python
from chunker import chunk_file_streaming

for chunk in chunk_file_streaming("example.py", "python"):
    print(chunk.node_type, chunk.start_line, chunk.end_line)
```

Streaming yields chunks lazily and memory-maps the source, but still parses a
whole syntax tree. It does not provide bounded-memory parsing, a read-buffer
`chunk_size` option, or arbitrary stream input. Turning its result into a list
retains all chunks in memory. For PostgreSQL files (`postgres`) and R Markdown, it
copies the source into memory and builds all chunks before it yields the first one.

PostgreSQL and R Markdown files give the same chunks in both modes when both use
the same path for the IDs. Streaming uses `str(Path(path))`, and `chunk_file()` uses
`str(path)` by default. For other files, streaming uses the core node-selection
predicate, but does not repeat:

- some per-language type and span rewrites, such as those for C++ methods and R
  assignments;
- most merged or synthesized chunks, such as Julia comments joined to their
  definition, MATLAB scripts and Vue component definitions;
- extracted metadata and dependencies.

`include_retrieval_metadata=True` adds retrieval metadata and `symbol_id` in both modes.
Except for PostgreSQL and R Markdown, streaming then differs in these points:

- `signature_text` is `None`, and `symbol` can be another name than in `chunk_file()`,
  because streaming does not store signatures.
- `symbol_id` comes from the name in the signature, as in `chunk_file()`, or else from the
  name of the definition. It is `None` for chunks without either, where `chunk_file()` can
  use the name or type of a parent, and for chunks that contain invalid UTF-8 or the
  character U+FFFD. The template markers of Svelte have one in both modes.

Types, spans and IDs can therefore differ. Byte offsets and IDs also differ
after bytes that are not valid UTF-8: `chunk_file()` replaces them before
parsing, and streaming keeps the offsets of the file. R Markdown is an
exception: both replace such bytes, and count offsets from the start of the
code block. Treat the two outputs as
different extraction modes and compare real fixtures before switching. Do not
mix them in one index assuming equivalence. The cache keeps the modes apart; if
you call `ASTCache` yourself, pass `extraction="streaming"` when you store and
look up streaming chunks.

## Benchmarking

The `benchmarks` modules named in this guide are in the source checkout, not in
the installed package.

`benchmarks.benchmark.PerformanceBenchmark.run_all_benchmarks()` uses current
sequential and parallel APIs, with pools of 2, 4 and 8 workers. Its cached
benchmark explicitly reads and writes SQLite chunk records: the cold pass
includes lookup, parsing and population; the warm pass counts a hit only when
lookup returns cached chunks. It retains one logical file/chunk count per pass.
Durations and the observed cold/warm ratio are informational, with no promised
speedup. Cache identity limitations described above still apply.

The default benchmark cache uses the shared home SQLite database. Running the
cached benchmark invalidates all records for its input paths, including streaming
ones, and writes new core records, so it can affect later cached parallel calls.

Run this from a directory containing `example.py`. It measures repeated direct
parsing, not SQLite cache hits:

```python
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
import platform
from chunker import chunk_file

path = Path("example.py")
chunk_file(path, "python")  # Warm grammar loading and parser initialization.
times = []
for _ in range(10):
    start = perf_counter()
    chunks = chunk_file(path, "python")
    times.append(perf_counter() - start)
print({
    "python": platform.python_version(),
    "platform": platform.platform(),
    "chunker": version("treesitter-chunker"),
    "tree_sitter": version("tree-sitter"),
    "grammar_pack": version("tree-sitter-language-pack"),
    "source_bytes": path.stat().st_size,
    "chunks": len(chunks),
    "median_seconds": median(times),
})
```

For comparisons, record the source snapshot, hardware, worker count, cache
state and output equivalence. Compare uncached sequential and parallel runs
with the parallel API's `use_cache=False`; sequential `chunk_file` does not accept
that option. Measure explicit caching separately. Record multiple runs
and peak resident memory; do not infer a speedup from a single warm run.
