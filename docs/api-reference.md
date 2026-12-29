# Tree-sitter Chunker API Reference

## Overview

Tree-sitter Chunker provides a comprehensive API for semantically chunking source code files using Tree-sitter parsers. The library features dynamic language discovery, efficient parser caching, plugin architecture, parallel processing, and multiple export formats.

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [Core APIs](#core-apis)
  - [chunk_file](#chunk_file)
  - [CodeChunk](#codechunk)
  - [Other entry points](#other-entry-points)
  - [Python symbol lookup](#python-symbol-lookup)
  - [JavaScript reference lookup](#javascript-reference-lookup)
  - [JavaScript parent context](#javascript-parent-context)
- [Parser Management](#parser-management)
  - [get_parser](#get_parser)
  - [list_languages](#list_languages)
  - [get_language_info](#get_language_info)
  - [acquire_parser](#acquire_parser)
  - [return_parser](#return_parser)
  - [clear_cache](#clear_cache)
  - [ParserConfig](#parserconfig)
- [Plugin System](#plugin-system)
  - [PluginManager](#pluginmanager)
  - [LanguagePlugin](#languageplugin)
  - [PluginConfig](#pluginconfig)
  - [get_plugin_manager](#get_plugin_manager)
- [Configuration](#configuration)
  - [ChunkerConfig](#chunkerconfig)
- [Performance Features](#performance-features)
  - [ASTCache](#astcache)
  - [chunk_files_parallel](#chunk_files_parallel)
  - [chunk_directory_parallel](#chunk_directory_parallel)
  - [chunk_file_streaming](#chunk_file_streaming)
  - [StreamingChunker](#streamingchunker)
  - [ParallelChunker](#parallelchunker)
- [Export Formats](#export-formats)
  - [JSON Export](#json-export)
  - [JSONL Export](#jsonl-export)
  - [Parquet Export](#parquet-export)
- [Exception Handling](#exception-handling)
- [Thread Safety](#thread-safety)
- [Performance Optimization](#performance-optimization)

## Installation

Python 3.14 or newer is required.

```bash
# Install from PyPI (recommended)
pip install treesitter-chunker

# With visualization tools (requires graphviz)
pip install "treesitter-chunker[viz]"

# With the BAML grammar
pip install "treesitter-chunker[baml]"

# With the PL/pgSQL grammar for PostgreSQL files (versions after 8.0.0)
pip install "treesitter-chunker[postgres]"

# With all other optional dependencies, including the development tools
pip install "treesitter-chunker[all]"
```

The main wheel is pure Python. The Python and JavaScript grammars are installed with it;
in versions after 8.0.0, the TypeScript and TSX grammars are too. The pinned grammar
pack supplies the other parsers and may download them on first use; prefetch for offline
operation. See [packaging](packaging.md) for platform requirements.

### Development Installation

If you want to contribute or need the latest development version:

```bash
# Clone the repository
git clone https://github.com/Consiliency/treesitter-chunker.git
cd treesitter-chunker

# Install the locked project environment
uv sync --locked --all-extras
```

## Quick Start

Run this with a real `example.py` fixture. All process-worker setup and exports
are under the main guard so spawn/forkserver workers do not repeat them.

```python
from pathlib import Path
from chunker import chunk_file
from chunker.plugin_manager import get_plugin_manager
from chunker.parallel import chunk_files_parallel
from chunker.exporters import ParquetExporter

if __name__ == "__main__":
    chunks = chunk_file("example.py", "python")

    # Explicit plugin path; core chunk_file does not use registered plugins
    manager = get_plugin_manager()
    plugin_chunks = manager.chunk_file(Path("example.py"), "python")

    results = chunk_files_parallel(
        ["example.py"], "python", num_workers=2, use_cache=False
    )
    ParquetExporter().export(chunks, "output.parquet")
```

## Core APIs

### chunk_file

```python
chunk_file(
    path: str | Path,
    language: str,
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False,
    identity_path: str | None = None,
) -> list[CodeChunk]
```

Parse a file and extract semantic code chunks. This is the main function for extracting meaningful code blocks from source files.

**Parameters:**
- `path` (str | Path): Path to the file to chunk
- `language` (str): Programming language of the file
- `extract_metadata` (bool): Fill `metadata` and `dependencies`
- `include_retrieval_metadata` (bool): Add fields for retrieval to `metadata`, such as `qualified_name` and `semantic_text`
- `identity_path` (str | None): Path to use instead of `path` in `file_path` and the chunk IDs

Versions after 8.0.0 chunk PostgreSQL files by statement with the language
`"postgres"`; `"sql"` selects the generic SQL grammar. See
[PostgreSQL chunks](chunk-identity.md#postgresql).

**Returns:**
- `list[CodeChunk]`: List of extracted code chunks

**Raises:**
- `LanguageNotFoundError`: If the language is not available
- `BamlExtraRequiredError`: If the language is `baml` and the `baml` extra is not installed
- `FileNotFoundError`: If the file does not exist
- `NonRegularFileError`: If `path` is a directory, FIFO, device or socket
- `ParserError`: If parser initialization fails
- `ParsingError`: If BAML source has a syntax error

**Example:**
```python
from chunker.core import chunk_file

chunks = chunk_file("src/main.py", "python")
for chunk in chunks:
    print(f"{chunk.node_type} at lines {chunk.start_line}-{chunk.end_line}")
```

### CodeChunk

```python
@dataclass
class CodeChunk:
    language: str
    file_path: str
    node_type: str
    start_line: int
    end_line: int
    byte_start: int
    byte_end: int
    parent_context: str
    content: str
    chunk_id: str = ""
    parent_chunk_id: str | None = None
    references: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    node_id: str = ""
    file_id: str = ""
    symbol_id: str | None = None
    parent_route: list[str] = field(default_factory=list)
    qualified_route: list[str] = field(default_factory=list)
    definition_id: str = ""
```

Represents a semantic chunk of code extracted from a file.

**Attributes:**
- `language` (str): Programming language
- `file_path` (str): Path to the source file
- `node_type` (str): Type of syntax node (e.g., "function_definition", "class_definition")
- `start_line` (int): Starting line number (1-indexed)
- `end_line` (int): Ending line number (1-indexed)
- `byte_start` (int): Starting byte offset in the file
- `byte_end` (int): Ending byte offset in the file
- `parent_context` (str): Node type of the enclosing chunk (e.g., "class_definition" for a Python method), or an empty string. Chunks from the plugin manager can hold a name instead (e.g., "MyClass")
- `content` (str): The actual code content
- `chunk_id` (str): Unique identifier for the chunk (auto-generated if not provided)
- `parent_chunk_id` (str | None): ID of the parent chunk if nested
- `references` (list[str]): Not filled by `chunk_file()`
- `dependencies` (list[str]): Sorted names of symbols that the chunk uses, not chunk IDs
- `metadata` (dict[str, Any]): Extracted details such as signature, docstring and calls; see [metadata extraction](metadata-extraction.md)
- `node_id` (str): Same value as `chunk_id` in extracted chunks
- `file_id` (str): ID derived from the file path
- `symbol_id` (str | None): ID derived from language, file path and a name. `chunk_file()` uses the name in `metadata["signature"]`, or `metadata["symbol"]` with `include_retrieval_metadata=True`; it is `None` without such a name, for example for a Python class by default. Streaming needs `include_retrieval_metadata=True` for it, except for PostgreSQL. It uses the same name: that in the signature, or else that of the definition. It does not store the signature, so the name can differ from `metadata["symbol"]`. It is `None` for more chunks, see the [performance guide](performance-guide.md)
- `parent_route` (list[str]): Node types from the outermost enclosing chunk to this one
- `qualified_route` (list[str]): The same route with names (e.g., `["class_definition:MyClass", "function_definition:add"]`)
- `definition_id` (str): ID that stays the same when only the body changes; see [chunk identity](chunk-identity.md)

**Methods:**
- `generate_id() -> str`: Generate an ID from file path, language, route, byte offset and content

### Other entry points

These functions can be imported from `chunker`:

- `chunk_text(text, language, file_path="")` chunks a string. It also accepts
  `extract_metadata` and `include_retrieval_metadata`.
- `chunk_text_with_token_limit(text, language, max_tokens)` and
  `count_chunk_tokens(chunk, model="gpt-4")` work with token budgets. The variant
  for files is `chunker.chunker.chunk_file_with_token_limit`. See
  [token limits](token_limits.md).
- `extract_boundary_ir(path, language=None, *, include_dirs=())` returns the Boundary
  IR of a file or repository as a dictionary. Use `include_dirs=("build",)` to scan
  matching directories below the selected root. Accepted names are `archive`,
  `build` and `dist`. Other names and paths raise `ValueError`,
  and a single string raises `TypeError`. See the
  [Boundary IR specification](interface-boundary-spec.md).

### Python symbol lookup

`find_symbol_definition(symbol_name, scope_node, ast)` returns the first syntactic binding in the owning lexical scope. The API takes a scope and has no use-position argument.

```python
from chunker import get_parser
from chunker.context.factory import ContextFactory

root = get_parser("python").parse(b"import os, sys").root_node
resolver = ContextFactory.create_symbol_resolver("python")
statement = resolver.find_symbol_definition("sys", root, root)
assert statement == resolver.find_symbol_definition("os", root, root)
assert statement.type == "import_statement" and statement.start_byte == 0
```

Import and unpacking results span their statement. Loop, with, exception, walrus and splat targets span the bound identifier. The companion `get_symbol_type` inspects a node's parent and can return `unknown` for a statement result. Reference lookup searches by spelling across the supplied tree and excludes unpacking targets, splat parameters and walrus targets.

If the module has no binding for a name, Python lookup can return the assignment, function definition, class definition, or import statement in a function that declares the name `global`. The site must be the only explicit binding of that module name in the file and must lie outside conditionals, loops, `try`, and `match`. Multiple writes, even within one function, give `None`. Names Python sets itself, such as `__name__` in a module or `__module__` in a class body, also give `None`. A result identifies where calling the function could create the name. The function may never run.

### JavaScript reference lookup

The resolver returned by `ContextFactory.create_symbol_resolver("javascript")` finds references by spelling across the supplied tree. It excludes declared binding targets in parameters, catch clauses, loop declarations and destructuring. A bare loop write such as `for (x of xs)` remains a reference to `x`. So do rest writes such as `[...x] = xs` and renamed property writes such as `({key: x} = obj)`.

### JavaScript parent context

Call `ContextFactory.create_context_extractor("javascript").extract_parent_context(node, root, source)` to get enclosing scope signatures in outer-to-inner order. Each item includes the scope node and its one-based starting line. Generator declarations and expressions retain the original spelling of their signature, including internal line endings.

## Parser Management

### get_parser

```python
get_parser(language: str, config: Optional[ParserConfig] = None) -> Parser
```

Get a parser instance for the specified language with optional configuration. Default parsers are owned by the calling thread; configured calls create fresh, uncached parsers.

**Parameters:**
- `language` (str): The name of the language (e.g., "python", "javascript", "rust")
- `config` (Optional[ParserConfig]): Optional parser configuration

**Returns:**
- `Parser`: A configured tree-sitter parser instance

**Raises:**
- `LanguageNotFoundError`: If the language is not available
- `BamlExtraRequiredError`: If the language is `baml` and the `baml` extra is not installed
- `ParserError`: If parser initialization fails or `config` is not valid

### list_languages

```python
list_languages() -> List[str]
```

List registered parser languages. Parser availability and verified semantic
extraction are separate; see [language coverage](language-coverage.md).

**Returns:**
- `List[str]`: Sorted list of available language names

**Example:**
```python
languages = list_languages()
print(languages)  # Availability depends on the installed grammars
```

### get_language_info

```python
get_language_info(language: str) -> LanguageMetadata
```

Get metadata about a specific language, including the ABI version of its grammar, its capabilities and the number of node types.

**Parameters:**
- `language` (str): The name of the language

**Returns:**
- `LanguageMetadata`: Language metadata object with detailed information

**Raises:**
- `LanguageNotFoundError`: If the language is not available

### acquire_parser

```python
acquire_parser(language: str, config: Optional[ParserConfig] = None) -> ParserLease
```

Lease a parser for exclusive use. Import it from `chunker.parser`; `chunker`
does not export it. The end of the `with` block releases the parser:

```python
from chunker.parser import acquire_parser

with acquire_parser("python") as parser:
    tree = parser.parse(b"x = 1")
```

### return_parser

```python
return_parser(language: str, parser: Parser) -> None
```

Compatibility no-op for thread-owned parsers. Use `acquire_parser()` as a
context manager when a parser must return to the shared idle pool. See
[parser concurrency](performance-guide/parser-concurrency.md).

### clear_cache

```python
clear_cache() -> None
```

Clear the parser cache. This forces all parsers to be recreated on next request. Useful for freeing memory or ensuring fresh parser instances.

### ParserConfig

```python
@dataclass
class ParserConfig:
    timeout_ms: Optional[int] = None
    included_ranges: Optional[List[tree_sitter.Range]] = None
    logger: Optional[Any] = None
```

Configuration options for parser instances.

Invalid option types, negative timeouts and unsupported timeout/logger requests
raise `ParserConfigError` before factory language lookup, including requests for
unavailable languages. Range elements are checked when Tree-sitter applies the ranges.

**Attributes:**
- `timeout_ms`: Applied only on runtimes exposing the legacy timeout API.
  Any explicit value, including zero, raises `ParserConfigError` on the pinned
  0.26.1 runtime. Omit this option there; no parse deadline is provided.
- `included_ranges`: List of Tree-sitter `Range` objects for partial parsing
- `logger`: Any non-`None` value raises `ParserConfigError`. Configure Python
  application logging separately; this field does not attach a parser logger.

## Plugin System

### PluginManager

```python
from pathlib import Path
from chunker import PluginManager, PluginConfig

manager = PluginManager()
manager.load_builtin_plugins()
print(manager.registry.list_languages())
chunks = manager.chunk_file(
    Path("example.py"), "python", config=PluginConfig(min_chunk_size=1)
)
```

`load_plugins_from_directory(Path(...))` discovers and registers plugins from
a directory. Register a class explicitly with `manager.registry.register(cls)`.
`get_plugin(language, config=None)` returns a plugin instance. The constructor
takes no configuration object; pass a `PluginConfig` to the consuming method.

### LanguagePlugin

```python
class LanguagePlugin(ABC):
    @property
    @abstractmethod
    def language_name(self) -> str
    
    @property
    @abstractmethod
    def supported_extensions(self) -> Set[str]
    
    @property
    @abstractmethod
    def default_chunk_types(self) -> Set[str]
    
    @staticmethod
    @abstractmethod
    def get_node_name(node: Node, source: bytes) -> Optional[str]
```

Abstract base class for language plugins. All language plugins must inherit from this class.

**Built-in Plugins:** `load_builtin_plugins()` registers plugins for `c`,
`c_sharp`, `clojure`, `cpp`, `dart`, `dockerfile`, `elixir`, `haskell`,
`javascript`, `julia`, `kotlin`, `matlab`, `nasm`, `ocaml`, `php`, `python`,
`r`, `rust`, `scala`, `sql`, `svelte`, `swift`, `typescript`, `vue`, `wat` and
`zig`. For a language without a plugin, such as Go, Java or Ruby,
`get_plugin()` raises `ValueError`; use `chunk_file()` from `chunker` instead.

### PluginConfig

```python
@dataclass
class PluginConfig:
    enabled: bool = True
    chunk_types: Optional[Set[str]] = None
    min_chunk_size: int = 1
    max_chunk_size: int | None = None
    custom_options: Dict[str, Any] = field(default_factory=dict)
```

Configuration for individual plugins.

**Attributes:**
- `enabled`: Application selection flag; the manager does not enforce it
- `chunk_types`: Override default chunk types
- `min_chunk_size`: Minimum chunk size in lines
- `max_chunk_size`: Maximum chunk size in lines
- `custom_options`: Plugin-specific options

### get_plugin_manager

```python
get_plugin_manager() -> PluginManager
```

Get the global plugin manager instance (singleton).

**Example:**
```python
from chunker.plugin_manager import get_plugin_manager

manager = get_plugin_manager()  # Built-ins are already loaded

# List available plugins
plugins = manager.registry.list_languages()
print(sorted(plugins))  # ['c', 'c_sharp', 'clojure', 'cpp', ...]
```

## Configuration

### ChunkerConfig

```python
class ChunkerConfig:
    def __init__(self, config_path: Optional[Path] = None, use_env_vars: bool = True)
    def load(self, config_path: Path) -> None
    def save(self, config_path: Optional[Path] = None) -> None
    def set_plugin_config(self, language: str, config: PluginConfig) -> None
    def get_plugin_config(self, language: str) -> PluginConfig
    
    @classmethod
    def find_config(cls, start_path: Optional[Path] = None) -> Optional[Path]
```

Configuration manager supporting TOML, YAML, and JSON formats. By default,
loading a file expands `${VAR}` references and applies `CHUNKER_*` environment
variables; `use_env_vars=False` turns both off. `find_config()` starts in the
current directory if `start_path` is omitted.

**Supported Formats:**
- `.toml` - TOML configuration
- `.yaml` / `.yml` - YAML configuration
- `.json` - JSON configuration

For file schemas, discovery and actual consumers, see
[Configuration](configuration.md). CLI `.chunkerrc` settings and
`ChunkerConfig` plugin settings are separate interfaces.

## Performance Features

### ASTCache

`from chunker import ASTCache` exposes a SQLite cache of **chunk lists**:

```python
from pathlib import Path
from chunker import ASTCache, chunk_file

path = Path("example.py").resolve()
cache = ASTCache(Path(".cache/chunks"))
chunks = cache.get_cached_chunks(path, "python")
if chunks is None:
    chunks = chunk_file(path, "python")
    cache.cache_chunks(path, "python", chunks)
print(cache.get_cache_stats())
```

`get_cached_chunks()` and `cache_chunks()` take a keyword-only
`extraction="core"` (chunks from `chunk_file()`) or `extraction="streaming"`
(chunks from `chunk_file_streaming()`). An entry is returned only for the same
mode, runtime/grammar pairing and language configuration. Without a reliable
identity, `get_cached_chunks()` returns `None` and `cache_chunks()` stores
nothing and returns `False`. Python and JavaScript have an identity, in versions
after 8.0.0 also TypeScript and TSX. A pinned local grammar on Linux or macOS can
have one. Language-pack
grammars and the BAML companion have none. See
[performance](performance-guide.md#ast-caching).
`get_cache_stats()` returns `total_files` (stored entries), `total_size_bytes`
and `cache_db_size`. `invalidate_cache(path)` removes a file's entries for every
mode; `invalidate_cache()` removes all entries.
There is no `max_size`, `get_stats()` or LRU/TTL policy. Direct `chunk_file()`
does not use this cache automatically.

Parallel helpers default to `use_cache=True` and
`~/.cache/treesitter-chunker/ast_cache.db`. Pass `cache_dir=` to
`ParallelChunker`, `chunk_files_parallel` or `chunk_directory_parallel` to keep
the cache in a private directory, or `use_cache=False` to disable it.
Automatic stores bind chunks to the source bytes used for extraction. A cold
streaming worker copies the source to private temporary storage and falls back
to uncached streaming if scratch storage is unavailable. Cache version 3.1
refreshes each eligible file, language and mode on first use after upgrade. With
manual `cache_chunks()` calls, keep the path representative of the supplied
chunks until the store completes.

### chunk_files_parallel

Import from `chunker.parallel`. Returns `dict[Path, list[CodeChunk]]` using a
**process pool**, with `num_workers`, `use_cache`, `use_streaming` and
`cache_dir` options:

```python
from chunker.parallel import chunk_files_parallel

if __name__ == "__main__":
    results = chunk_files_parallel(
        ["example.py"], "python", num_workers=2, use_cache=False
    )
    for path, chunks in results.items():
        print(path, len(chunks))
```

Keep the `if __name__ == "__main__":` guard around calls to
`chunk_files_parallel`, `chunk_directory_parallel` and `ParallelChunker` in a
script. macOS and Windows already start workers with `spawn`, and from Python
3.14 Linux defaults to `forkserver`. `spawn` re-imports the main module in each
worker, and `forkserver` imports it once in its server process. Without the
guard, that import re-runs the call, and Python prints a `RuntimeError` about
the bootstrapping phase to stderr. Under the 3.14 Linux forkserver, the call
then raises in the caller (for example `ConnectionResetError`). Under `spawn` it
returns empty chunk lists.

### chunk_directory_parallel

Import from `chunker.parallel`, or use its alias `chunker.chunk_directory`.
Accepts `extensions=[".py"]`, `num_workers`, `use_cache`, `use_streaming` and
`cache_dir`.
It recurses through the directory; it does not accept `pattern` or `show_progress`.

### chunk_file_streaming

Import from `chunker` or `chunker.streaming`. Takes `path`, `language` and
`include_retrieval_metadata=False`; yields `CodeChunk` objects. It memory-maps
source and parses a whole tree, then yields chunks lazily. For `postgres` and
R Markdown, all chunks are built before the first one is yielded. It does not
accept a read-buffer `chunk_size`. See [performance](performance-guide.md) for language
parity limitations.

### StreamingChunker

Import from `chunker.streaming`. Construct with `StreamingChunker(language)`;
call `chunk_file_streaming(Path(...), include_retrieval_metadata=False)`. There
is no `process_stream()` method.

### ParallelChunker

Import from `chunker.parallel`. Construct with `language`, `num_workers`,
`use_cache`, `use_streaming` and optional `timeout_seconds` and `cache_dir`.
Methods are `chunk_files_parallel(list[Path])` and
`chunk_directory_parallel(Path, extensions=None)`. Time spent submitting
files counts against the timeout. When the budget expires, the caller collects
available results and stops waiting for outstanding work. An already running
worker can continue after the call returns. Failed and timed-out files are
reported individually with empty chunk lists.

## Export Formats

### JSON Export

```python
from chunker.export import JSONExporter, SchemaType

exporter = JSONExporter(schema_type=SchemaType.FLAT)
exporter.export(chunks, "output.json", compress=True, indent=2)  # writes output.json.gz

# Available schema types:
# - SchemaType.FLAT: Simple flat structure
# - SchemaType.NESTED: Nested hierarchy with child chunks inside their parent
# - SchemaType.MINIMAL: Only ID, type, file, line range and content
# - SchemaType.FULL: Flat chunks plus summary metadata and relationships
```

**JSONExporter Methods:**
```python
class JSONExporter:
    def __init__(self, schema_type: SchemaType = SchemaType.FLAT)
    def export(self, chunks: list[CodeChunk], output: Union[str, Path, IO[str]], 
               compress: bool = False, indent: Optional[int] = 2) -> None
    def export_to_string(self, chunks: list[CodeChunk], indent: Optional[int] = 2) -> str
```

### JSONL Export

```python
from chunker.export import JSONLExporter

exporter = JSONLExporter(schema_type=SchemaType.FLAT)
exporter.export(chunks, "output.jsonl", compress=True)  # writes output.jsonl.gz

# Streaming export for large datasets
exporter.stream_export(chunk_iterator, "large_output.jsonl")
```

**JSONLExporter Methods:**
```python
class JSONLExporter:
    def __init__(self, schema_type: SchemaType = SchemaType.FLAT)
    def export(self, chunks: list[CodeChunk], output: Union[str, Path, IO[str]], 
               compress: bool = False) -> None
    def stream_export(self, chunks_generator: Iterator[CodeChunk],
                        output: Union[str, Path, IO[str]], compress: bool = False) -> None
```

### Parquet Export

Use a dedicated directory for partitioned datasets, not a file with a suffix.
Re-exporting into an existing dataset with a different partition specification
raises an error; use a fresh directory.

```python
from chunker.exporters import ParquetExporter

exporter = ParquetExporter(
    columns=["language", "file_path", "node_type", "content"],
    partition_by=["language"],
    compression="snappy"
)
exporter.export(chunks, "partitioned_output/")

# Export with custom schema
ParquetExporter(partition_by=["language", "node_type"]).export(chunks, "output_dir/")
```

**ParquetExporter Methods:**
```python
class ParquetExporter:
    def __init__(self, columns: Optional[List[str]] = None,
                 partition_by: Optional[List[str]] = None,
                 compression: str = "snappy")
    def export(self, chunks: List[CodeChunk], output_path: Union[str, Path]) -> None
    def export_streaming(self, chunks_iterator: Iterator[CodeChunk],
                        output_path: Union[str, Path], batch_size: int = 1000) -> None
```

`export_streaming()` writes one file and ignores `partition_by`. Columns that
`columns` leaves out stay in that file as nulls.

**Compression Options:**
- `"snappy"` - Fast compression (default)
- `"gzip"` - Higher compression ratio
- `"brotli"` - Best compression ratio
- `"lz4"` - Fastest compression
- `"zstd"` - Good balance of speed and ratio
- `None` - No compression

## Exception Handling

The main exceptions are listed here. Import them from `chunker.exceptions`, which
also has a few more specific subclasses.

### Base Exception

```python
class ChunkerError(Exception):
    """Base exception for all chunker errors"""
```

### Language Errors

```python
class LanguageError(ChunkerError):
    """Base class for language-related errors"""

class LanguageNotFoundError(LanguageError):
    """Raised when requested language is not available"""

class BamlExtraRequiredError(LanguageError):
    """Raised when BAML parsing needs the optional `baml` extra"""
```

### Parser Errors

```python
class ParserError(ChunkerError):
    """Base class for parser-related errors"""

class ParserInitError(ParserError):
    """Raised when parser initialization fails"""

class ParserConfigError(ParserError):
    """Raised when parser configuration is invalid or unsupported"""
```

### Library Errors

```python
class LibraryError(ChunkerError):
    """Base class for shared library errors"""

class LibraryNotFoundError(LibraryError):
    """Kept for compatibility; the library does not raise it"""
```

### File and Source Errors

```python
class NonRegularFileError(ChunkerError):
    """Raised by `chunk_file()` for a directory, FIFO, device or socket"""

class ParsingError(ChunkerError):
    """Raised when BAML source has a syntax error"""
```

### Error Handling Examples

```python
from chunker.core import chunk_file
from chunker.parser import list_languages
from chunker.exceptions import LanguageNotFoundError, ParserError

try:
    chunks = chunk_file("example.py", "python")
except LanguageNotFoundError as e:
    print(f"Language not available: {e}")
    available = list_languages()
    print(f"Available languages: {', '.join(available)}")
except ParserError as e:
    print(f"Parser could not be created: {e}")
    print("Check the locked parser stack and grammar availability")
```

## Thread Safety

`get_parser()` owns its mutable parser per thread; do not pass it to another
thread. `acquire_parser()` provides an exclusive lease. See
[parser concurrency](performance-guide/parser-concurrency.md). Treat plugin
registration as initialization; do not assume arbitrary shared plugin mutation
is synchronized. The SQLite chunk cache opens a separate connection per operation.

## Performance Optimization

See [Performance Guide](performance-guide.md) for explicit caching, process-pool
examples, streaming limits and reproducible measurement. No fixed speedup or
near-linear scaling is guaranteed.

## See Also

- [Getting Started](getting-started.md) - Quick introduction tutorial
- [User Guide](user-guide.md) - Comprehensive usage guide
- [Plugin Development](plugin-development.md) - Creating custom language plugins
- [Configuration](configuration.md) - Configuration file reference
- [Performance Guide](performance-guide.md) - Optimization strategies
- [Export Formats](export-formats.md) - Detailed export documentation
- [Architecture](architecture.md) - System design and internals
- [Cookbook](cookbook.md) - Common recipes and examples
