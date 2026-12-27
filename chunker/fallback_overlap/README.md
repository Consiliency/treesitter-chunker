# Overlapping Fallback Chunker

This module provides overlapping chunks for text files, logs, configuration files, and other non-code content. It splits plain text and never uses a Tree-sitter grammar, even if one exists for the format, as for Markdown or JSON.

## CRITICAL: Do Not Use It for Code Files

The overlapping fallback chunker raises `TreeSitterOverlapError` only for:

- Go (.go)
- Java (.java)
- Ruby (.rb)
- C# (.cs)
- Kotlin (.kt)

`chunk_with_overlap()` also raises it if `language` is `go`, `java`, `ruby`, `c_sharp` or `kotlin`.

Other code files, such as Python, JavaScript, TypeScript, C, C++ and Rust, are **not** rejected, but split without regard to their structure.

For code files, use the standard Tree-sitter-based chunking which provides AST-aware chunking.

## Usage

```python
from chunker.fallback_overlap import OverlappingFallbackChunker, OverlapStrategy

# Create chunker instance
chunker = OverlappingFallbackChunker()

# Example: Chunk a text file with fixed overlap
chunks = chunker.chunk_with_overlap(
    content=text_content,
    file_path="document.txt",
    chunk_size=1000,  # 1000 characters per chunk
    overlap_size=200,  # 200 character overlap
    strategy=OverlapStrategy.FIXED,
    unit="characters"
)

# Example: Chunk by lines with percentage overlap
chunks = chunker.chunk_with_overlap(
    content=log_content,
    file_path="app.log",
    chunk_size=50,  # 50 lines per chunk
    overlap_size=20,  # 20% overlap (10 lines)
    strategy=OverlapStrategy.PERCENTAGE,
    unit="lines"
)

# Example: Asymmetric overlap (different before/after)
chunks = chunker.chunk_with_asymmetric_overlap(
    content=content,
    file_path="data.txt",
    chunk_size=1000,
    overlap_before=100,  # Also take 100 characters before the chunk
    overlap_after=300,   # and 300 after it: up to 1400 in total
    unit="characters"
)

# Example: Dynamic overlap based on natural boundaries
chunks = chunker.chunk_with_dynamic_overlap(
    content=content,
    file_path="document.txt",
    chunk_size=1000,
    min_overlap=50,
    max_overlap=300,
    unit="characters"
)
```

## Overlap Strategies

`chunk_with_overlap()` supports `OverlapStrategy.FIXED` and `OverlapStrategy.PERCENTAGE`; the overlap is part of `chunk_size`. Dynamic and asymmetric overlap have their own methods, which add the overlap to `chunk_size`. In `chunk_with_overlap()`, `DYNAMIC` and `ASYMMETRIC` act like `FIXED`.

### Fixed Overlap
Uses a fixed number of lines or characters for overlap between chunks.

### Percentage Overlap
Calculates overlap as a percentage of the chunk size.

### Dynamic Overlap
Adjusts overlap size to align with natural content boundaries like:
- Paragraph breaks
- Sentence endings
- Line breaks
- Punctuation boundaries

### Asymmetric Overlap
Allows different overlap sizes before and after each chunk, useful when:
- Context before is less important than context after
- Processing sequential data where future context matters more

## Warnings and Logging

The chunker will:
1. Emit a warning when used (to ensure users know fallback is being used)
2. Log the overlap strategy and parameters
3. Raise `TreeSitterOverlapError` for the five languages listed above

## File Type Support

Supported file types include:
- Text files (.txt)
- Log files (.log)
- Markdown (.md)
- CSV files (.csv)
- JSON (.json) - for non-code JSON data
- XML (.xml)
- YAML (.yaml, .yml)
- Configuration files (.ini, .cfg, .conf)
- Any other text file that is not code

## Implementation Details

The chunker:
- Looks for natural boundaries in `chunk_with_dynamic_overlap()`
- Preserves Unicode content correctly
- Handles empty and small files gracefully
- Supports both line-based and character-based chunking
- Sets line numbers (`start_line`, `end_line`) and byte offsets (`byte_start`, `byte_end`) on each chunk; `metadata` stays empty