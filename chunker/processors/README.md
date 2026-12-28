# Specialized Processors Module

This module contains specialized processors for handling different file types that require custom chunking logic beyond basic tree-sitter parsing.

## Overview

The processors module provides a framework for implementing file-type-specific chunking strategies. Each processor understands the structure of its target format.

## Available Processors

| Processor | Files | Documentation |
|-----------|-------|---------------|
| `ConfigProcessor` | INI, TOML, YAML, JSON | [docs/config_processor.md](../../docs/config_processor.md) |
| `LogProcessor` | Log files | [docs/log_processor.md](../../docs/log_processor.md) |
| `MarkdownProcessor` | Markdown | [docs/markdown_processor.md](../../docs/markdown_processor.md) |

Call them directly: `IntelligentFallbackChunker` does not return their chunks today, but splits these files by lines (treesitter-chunker#1041). For a configuration file, errors of `ConfigProcessor` still reach the caller, and the result is empty if it finds no chunks.

### MarkdownProcessor

The `MarkdownProcessor` handles Markdown files with structure-aware chunking.

**Features:**
- Section detection by `#` headers
- Atomic element preservation (fenced code blocks, simple tables, YAML front matter)
- Optional overlap

**Usage:**
```python
from chunker.processors.markdown import MarkdownProcessor
from chunker.processors import ProcessorConfig

# Configure processor
config = ProcessorConfig(
    chunk_size=200,   # Target words per chunk
    overlap_size=20,  # Words repeated from the previous chunk
)

# Create processor
processor = MarkdownProcessor(config)

# Process content
chunks = processor.process(markdown_content, "document.md")
```

## Architecture

### Base Classes

#### SpecializedProcessor

Abstract base class for all specialized processors.

**Required Method:**
- `can_handle(file_path, content=None)`: Check if processor can handle the file (`can_process` is an alias)

**And one of:**
- `detect_format(file_path, content)`, `parse_structure(content, fmt)` and `chunk_content(content, structure, file_path)`, which the inherited `process(file_path, content)` calls in this order. `ConfigProcessor` implements these
- An own `process`, as in `LogProcessor` and `MarkdownProcessor`

The inherited `process_file()` and `process_stream()` call `_process_text(file_path, content)`. If your `process` takes `(content, file_path)`, override `_process_text` as `MarkdownProcessor` does. Both methods convert `CodeChunk` results to `TextChunk` objects. `process_stream()` reads the whole stream before yielding chunks.

#### ProcessorConfig

Configuration dataclass for processors. Each processor uses only some of the fields.

**Fields:**
- `chunk_size`: Target size (default: 50): words in `MarkdownProcessor`, items of large JSON arrays in `ConfigProcessor`
- `overlap_size`: Words repeated from the previous chunk, in `MarkdownProcessor` (default: None)
- `preserve_structure`: Keep small JSON objects in one chunk, in `ConfigProcessor` (default: True)
- `group_related`: Group INI sections with related names, in `ConfigProcessor` (default: True)
- `format_specific`: Dict with options of a single processor, such as those of `LogProcessor` (default: empty)
- `min_chunk_size`, `max_chunk_size` (default: None) and `include_comments` (default: True): Not used by the processors of this module

A processor also accepts a plain dict; keys that are not fields go into `format_specific`.

#### TextChunk

Chunk of a text file, returned by `LogProcessor` and by `process_file()`. It has `chunk_type`, `start_byte` and `end_byte` where `CodeChunk` has `node_type`, `byte_start` and `byte_end`.

## Implementing a New Processor

To create a new specialized processor:

1. **Extend SpecializedProcessor and implement its methods:**
```python
from chunker.processors import SpecializedProcessor
from chunker.types import CodeChunk


class MyProcessor(SpecializedProcessor):
    def can_handle(self, file_path, content=None):
        # Check file extension or content patterns
        return str(file_path).endswith(".myext")

    def detect_format(self, file_path, content):
        return "myext"

    def parse_structure(self, content, fmt):
        # Identify natural chunk boundaries: (start, end, type)
        return {"blocks": [(0, len(content), "block")]}

    def chunk_content(self, content, structure, file_path):
        return [
            CodeChunk(
                language="myext",
                file_path=file_path,
                node_type=kind,
                start_line=content.count("\n", 0, start) + 1,
                end_line=content.count("\n", 0, end) + 1,
                byte_start=len(content[:start].encode()),
                byte_end=len(content[:end].encode()),
                parent_context="",
                content=content[start:end],
            )
            for start, end, kind in structure["blocks"]
        ]


chunks = MyProcessor().process_file("example.myext")
```

2. **Handle Special Cases:**
- Atomic elements that shouldn't be split
- Nested structures requiring special handling
- Format-specific validation rules

## Best Practices

### 1. Structure Preservation
Always identify and preserve atomic elements, such as code blocks, tables and diagrams.

### 2. Boundary Detection
Use natural document boundaries:
- Headers, sections, paragraphs
- Don't split in the middle of sentences
- Respect the document hierarchy

### 3. Context Maintenance
If you add overlap from the previous chunk, mark it in the metadata and avoid duplicating atomic elements.

### 4. Validation
Validate chunk quality: minimum size, structural integrity, complete atomic elements.

## Testing

Each processor should have comprehensive tests:

- File type detection
- Structure extraction and boundary identification
- Atomic elements aren't split
- `process_file()` as well as `process()`
- Edge cases: empty files, malformed content, etc.

## Formats Without a Processor

There are no processors for reStructuredText, LaTeX, AsciiDoc, HTML or XML, and none are
scheduled.

## Performance Considerations

1. **Lazy Processing**: Extract structure on-demand
2. **Efficient Parsing**: Use compiled regex patterns
3. **Memory Management**: Stream large files
4. **Caching**: Reuse extracted structures

## Integration with Tree-Sitter

Specialized processors complement tree-sitter parsing:

````python
from chunker.processors import MarkdownProcessor

# Markdown with embedded code
content = """
# Example

```python
def hello():
    print("Hello")
```
"""

# Markdown processor handles structure
markdown_processor = MarkdownProcessor()
chunks = markdown_processor.process(content, "example.md")

# Code blocks can be further processed with tree-sitter
for chunk in chunks:
    if chunk.node_type == 'code_block':
        fence, *lines, _ = chunk.content.split('\n')
        language = fence.strip('`')
        code = '\n'.join(lines)
        # Use tree-sitter for code analysis
````

## Error Handling

The processors have no common exception class: they raise `ValueError`, `ImportError` and the errors of the YAML, TOML and JSON parsers. Callers should be able to continue without them:

```python
import logging

from chunker.fallback.base import FallbackChunker

logger = logging.getLogger(__name__)

try:
    chunks = processor.process(content, file_path)
except Exception as e:
    logger.error(f"Processing failed: {e}")
    # Fall back to simple chunking
    chunks = FallbackChunker().chunk_text(content, file_path)
```

## Contributing

When adding new processors:

1. Follow the established patterns
2. Add comprehensive tests
3. Document special handling rules
4. Consider performance implications
5. Ensure compatibility with existing interfaces
