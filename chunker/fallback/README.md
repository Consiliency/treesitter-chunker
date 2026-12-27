# Fallback Chunking System

## Overview

The fallback chunking system provides last-resort chunking strategies for files that cannot be parsed by Tree-sitter. This system should only be used when no Tree-sitter grammar is available for the file type.

The system does not check this itself: grammars exist for Markdown, CSV, JSON, YAML, XML, TOML and INI too, and `FallbackManager` also splits code files such as `.py` as plain text.

**Important**: `FallbackManager.chunk_file()` and `FallbackChunker.chunk_text()` emit a `FallbackWarning` to encourage users to request or contribute Tree-sitter grammar support instead.

## Architecture

```
chunker/fallback/
├── __init__.py              # Public API exports
├── base.py                  # Base fallback chunker implementation
├── fallback_manager.py      # Coordinates detection and chunking
├── intelligent_fallback.py  # Chooses between Tree-sitter and text chunking
├── offsets.py               # Byte offsets and line numbers of text positions
├── overlapping.py           # Overlapping chunks
├── sliding_window_fallback.py  # Processor registry, see SLIDING_WINDOW_INTEGRATION.md
├── detection/
│   ├── __init__.py
│   └── file_type.py         # File type and encoding detection
└── strategies/
    ├── __init__.py
    ├── line_based.py        # Basic line-based chunking
    ├── log_chunker.py       # Specialized log file chunking
    └── markdown.py          # Markdown-specific chunking
```

## Features

### File Type Detection
- Extension-based detection
- Content-based detection using patterns
- MIME type detection
- Binary file detection
- Encoding detection with automatic handling

### Supported File Types

What `FallbackManager` does with each type:

- **Text files** (.txt) - Adaptive line-based chunking
- **Log files** (.log, .logs, .out, .err) - Time windows of 300 seconds, or 100 lines per chunk without timestamps
- **Markdown** (.md, .markdown) - Header-based chunking up to level 3; a section includes its subsections, which are also chunks of their own
- **CSV files** (.csv, .tsv) - Row-based, with the header in the metadata
- **Config files** (.ini, .cfg, .conf, .toml, .yaml, .json) and **XML** (.xml) - Adaptive line-based chunking
- **Generic text** - Adaptive line-based chunking

### Chunking Strategies

#### Line-Based Chunking
- Fixed number of lines per chunk
- Optional overlap between chunks
- Adaptive chunking based on content density

#### Delimiter-Based Chunking
- Split on custom delimiters
- Option to include/exclude delimiters

#### Pattern-Based Chunking
- Use regex patterns to identify chunk boundaries
- Useful for structured text formats
- For config files: `LineBasedChunker.chunk_config()` with a `section_pattern`

#### Specialized Strategies

**Log Files:**
- Chunk by time windows
- Chunk by severity levels (ERROR, WARN, INFO, etc.)
- Chunk by session/request IDs
- Automatic timestamp format detection

**Markdown Files:**
- Chunk by header hierarchy
- Chunk by logical sections
- Extract code blocks separately
- Preserve document structure

**CSV Files:**
- Header row in `metadata["csv_header"]` of each chunk, not in `content`
- Configurable rows per chunk
- Handle large datasets efficiently

## Usage

### Basic Usage

```python
from chunker.fallback.fallback_manager import FallbackManager

manager = FallbackManager()

# Check if file can be chunked
if manager.can_chunk("data.log"):
    chunks = manager.chunk_file("data.log")
    for chunk in chunks:
        print(f"Chunk: {chunk.start_line}-{chunk.end_line}")
```

### Direct Strategy Usage

```python
from chunker.fallback import LogChunker, MarkdownChunker

# Log chunking
log_chunker = LogChunker()
chunks = log_chunker.chunk_by_timestamp(log_content, time_window_seconds=300)

# Markdown chunking
md_chunker = MarkdownChunker()
chunks = md_chunker.chunk_by_headers(md_content, max_level=3)
```

### File Type Detection

```python
from chunker.fallback import FileTypeDetector

detector = FileTypeDetector()
file_type = detector.detect_file_type("config.yaml")
should_fallback, reason = detector.should_use_fallback("config.yaml")
```

`should_use_fallback()` looks at the file, its type and the optional `language` argument, not at the available grammars: it always returns `True` for Python files and for a missing file, and for YAML files unless you pass `language`. `chunker.list_languages()` lists the available grammars.

## Warning System

`FallbackManager.chunk_file()` emits a short warning for each file:

```
Using fallback chunking for data.log (type: log, reason: FallbackReason.NO_GRAMMAR)
```

`FallbackChunker.chunk_text()` emits a longer one, once per chunker instance:

```
WARNING: Using fallback chunking for data.log
Reason: no_grammar_available

Tree-sitter provides deterministic, AST-based chunking that preserves code structure.
Fallback methods may split code at inappropriate boundaries.

To improve chunking for this file type:
1. Check if a Tree-sitter grammar exists: https://github.com/tree-sitter
2. Request grammar support: https://github.com/tree-sitter
3. Use the 'more-grammars' feature to add support

Current fallback method: line_based
```

The reason is `unknown` unless it was set with `set_fallback_reason()`. There is no feature named 'more-grammars'; see `treesitter-chunker setup --help` for the grammar commands.

Methods that you call directly, such as `chunk_by_timestamp()` or `chunk_by_headers()`, emit no warning.

## Limitations

1. **No AST awareness** - Fallback chunking is text-based and may split at inappropriate boundaries
2. **Less accurate** - Cannot understand code structure or semantics
3. **Limited context** - No understanding of language-specific constructs
4. **Performance** - May be slower for complex pattern matching
5. **Positions** - Chunks of `LogChunker` by time, severity or session have no usable byte offsets. If `adaptive_chunk()` returns several chunks, line numbers and byte offsets are reliable only for the first

## Best Practices

1. **Always prefer Tree-sitter** when a grammar is available
2. **Use appropriate chunk sizes** - Too small loses context, too large defeats the purpose
3. **Test thoroughly** - Fallback chunking behavior varies by content
4. **Monitor warnings** - Track which file types need Tree-sitter support
5. **Contribute grammars** - Help add Tree-sitter support for missing languages

## Adding New Strategies

To add a new fallback strategy:

1. Create a new file in `strategies/`
2. Inherit from `FallbackChunker` base class and add your chunking method
3. Add the class to `chunker_map` in `FallbackManager.__init__()`
4. Call your method for the file type in `FallbackManager.chunk_file()`. Other types get `adaptive_chunk()`, which only `LineBasedChunker` has
5. Update file type detection if needed

Example:

```python
from chunker.fallback.base import FallbackChunker
from chunker.types import CodeChunk


class XMLChunker(FallbackChunker):
    """Specialized chunker for XML files."""
    
    def chunk_by_elements(self, content: str, element_name: str) -> list[CodeChunk]:
        # Implementation here
        return []
```

## Testing

Run fallback-specific tests:

```bash
uv run --locked --all-extras pytest tests/test_fallback_chunking.py -v
```

Run the demo:

```bash
uv run --locked --all-extras python examples/fallback_demo.py
```

## Possible Improvements

These are ideas; none is scheduled.

1. Add specialized strategies for more file types (XML, SQL, etc.)
2. Implement smarter content-based detection
3. Add configurable chunking strategies
4. Support for multi-language files
5. Better handling of mixed content (e.g., markdown with multiple code languages)