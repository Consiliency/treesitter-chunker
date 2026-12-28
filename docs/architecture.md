# Tree-sitter Chunker Architecture

## System Overview

The installed CLI and Python core APIs parse source into `CodeChunk` objects.
Boundary IR is a separate canonical interface for supported languages. The
source REST server wraps core extraction and is not included in the wheel.

```mermaid
flowchart TD
    CLI[Installed CLI] --> Core[Core extraction]
    API[Python API] --> Core
    REST[Source REST server] --> Core
    Core --> Parser[Parser factory and language registry]
    Core --> Config[LanguageConfig predicates]
    Core --> Chunks[CodeChunk objects and metadata]
    Plugins[PluginManager] --> Hooks[LanguagePlugin hooks]
    Hooks --> Parser
    Hooks --> Chunks
    Chunks --> Export[JSON, JSONL, Parquet and graph exporters]
    Boundary[Boundary IR API and CLI] --> Core
    Boundary --> Parser
    Boundary --> IR[Canonical Boundary IR]
```

## Core Components

| Component | Responsibility |
| --- | --- |
| `chunker/core.py` | File/text parsing, language-specific extraction, metadata and identities |
| `chunker/parser.py` | Lazy shared registry/factory initialization and parser access |
| `chunker/_internal/registry.py` | Language discovery/loading, including pack and native-library paths |
| `chunker/_internal/factory.py` | Thread-owned parsers and explicit exclusive parser leases |
| `chunker/languages/` | Core `LanguageConfig` registrations and explicit plugin classes |
| `chunker/plugin_manager.py` | Plugin discovery, registration and plugin-driven file extraction |
| `chunker/_internal/cache.py` | Explicit SQLite cache of extracted chunks |
| `chunker/parallel.py` | Process-based file/directory helpers with optional chunk caching |
| `chunker/streaming.py` | Memory-mapped file parsing and lazy chunk iteration |
| `chunker/export/`, `chunker/exporters/` | Serialization and export formats |
| `chunker/boundary/` | Boundary IR extraction, serialization and incremental cache |
| `chunker/call_resolution/` | Scope and import facts for Boundary IR call resolution |

The default installed parser path uses pinned grammar wheels for Python,
JavaScript, TypeScript and TSX, and the pinned language pack for other
languages. The pack downloads a grammar on first use. No combined grammar
library has to be built. The optional BAML companion has separate provenance
and version checks. Parser availability does not guarantee verified extraction
quality; see [language coverage](language-coverage.md).

## Data Flow

### Core Extraction

Core `chunk_file()` reads source, obtains the calling thread's parser, builds
an AST, and walks it using `language_config_registry` predicates. A language
without a registered `LanguageConfig` uses built-in default node types. It
attaches metadata and identities and returns chunks. Core extraction does not
automatically consult the SQLite chunk cache or invoke registered plugins.

PostgreSQL (`postgres`) does not use that walk: `chunker/_internal/postgres/`
leases its parsers and chunks the file by statement. See
[PostgreSQL chunks](chunk-identity.md#postgresql).

`PluginManager.chunk_file()` follows its registered `LanguagePlugin` hooks.
`ChunkerConfig` produces plugin settings which the application must explicitly
pass to that manager. The CLI's TOML `.chunkerrc` loader is separate. See
[configuration](configuration.md) and [plugin development](plugin-development.md).

### Parser Lifecycle

`get_parser()` retains a parser for the calling thread. Do not share that
mutable parser between threads. `return_parser()` is a compatibility no-op.
Use `acquire_parser()` for an explicit exclusive lease:

```python
from chunker.parser import acquire_parser

with acquire_parser("python") as parser:
    tree = parser.parse(b"def hello():\n    return 1\n")
    print(tree.root_node)
```

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Leased: acquire_parser enters
    Leased --> Idle: context exits
    Idle --> [*]: cache eviction or clear_cache
```

The factory may create a parser when none is idle. It discards a leased parser
that was configured or whose state changed. `clear_cache()` invalidates future
thread-local lookups; it does not revoke a parser already held by a caller. See
[parser concurrency](performance-guide/parser-concurrency.md).

### Parallel Processing and Caches

Python parallel helpers use `ProcessPoolExecutor`; CLI batch uses threads.
Use a main guard for process helpers with spawn or forkserver process startup.

Parallel helpers enable chunk caching by default at
`~/.cache/treesitter-chunker/ast_cache.db`. Pass `cache_dir=` for a private
cache, or disable it with `use_cache=False`.

```mermaid
flowchart TD
    Files[File list] --> Pool[ProcessPoolExecutor]
    Pool --> Worker[Worker per file]
    Worker --> Cache{Optional SQLite cache hit?}
    Cache -->|Yes| Results[Chunk list]
    Cache -->|No| Parse[Core or streaming extraction]
    Parse --> Store[Optional cache write]
    Store --> Results
    Results --> Output[Path to chunk-list mapping]
```

The parser cache and SQLite chunk cache store different objects. `ASTCache`
stores extracted chunks, not native ASTs. Entries are keyed by extraction mode
(core or streaming), the runtime/grammar pairing and the effective language
configuration. Languages without a reliable grammar or configuration identity
bypass the cache. Python, JavaScript, TypeScript and TSX always have a grammar
identity; pack grammars and the BAML companion have none. A pinned local
grammar can qualify; see [performance](performance-guide.md). Boundary
incremental caching has its own contract; see
[Boundary IR](interface-boundary-spec.md).

Streaming still builds a full AST and retains source access while yielding
chunks. For PostgreSQL and R Markdown it builds all chunks before it yields the
first one.
Measure elapsed time and peak memory on representative fixtures; there is no
guaranteed fixed speedup or bounded-RAM parsing contract.

## Extension Points

For core language support, inspect existing `LanguageConfig` registrations and
real-fixture tests. For plugin hooks, follow [plugin development](plugin-development.md).
Registering a plugin alone does not install a grammar. Never change parser
pins or build untrusted grammars to bypass compatibility checks.

Custom parser ranges require `tree_sitter.Range` objects with source byte
offsets and matching points; see [user guide](user-guide.md#custom-parser-configuration).
The pinned runtime rejects explicit `timeout_ms` values and non-`None` parser
logger settings with `ParserConfigError`. Omit those options and configure Python
application logging separately. This parser does not provide a parse deadline.

## Security Considerations

Core file APIs read caller-supplied paths. They do not enforce the source REST
server's confinement policy or a global source-size cap. The REST server
separately authenticates filesystem endpoints, confines relative paths to its
configured root, and caps request bodies at 1 MiB.

Local compiled grammars are native code. The parser ignores them unless the
user-config pin file approves their SHA-256 digest or they are unchanged files
of the installed wheel. See
[pins on the parse path](grammar_management.md#pins-on-the-parse-path).

Tree-sitter uses native C code. Python lifetime management does not make all
native code memory-safe. Do not replace a loaded native library in place.
Library code follows parser ownership and lease conventions. Callers must not
share raw parsers between threads; caller-owned chunks remain mutable. The
legacy timeout field provides no parser deadline here.

## Troubleshooting Guide

Use [troubleshooting](troubleshooting.md) for parser availability, ABI checks,
empty extraction, configuration and cache diagnostics. Use the locked
environment and real fixtures before proposing a parser or grammar change.
