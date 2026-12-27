# Markdown Processor

The Markdown Processor is a specialized component of the tree-sitter-chunker that splits Markdown files by their structure.

## Overview

The MarkdownProcessor starts sections at headers and keeps code blocks, tables and front matter as separate chunks. It handles `.md`, `.markdown`, `.mdown` and `.mkd` files.

## Features

### Header-Aware Chunking
- Recognizes ATX headers (`#` through `######`)
- Merges short neighbouring sections up to `chunk_size` words
- Treats Setext headers (underlined with `===` or `---`) as plain text

### Code Block Preservation
- Keeps fenced code blocks intact, with their language
- Treats indented code blocks as plain text

### Table Integrity
- Keeps tables with a plain separator row (`|---|---|`) as single chunks

### Special Element Handling
- Keeps YAML front matter as a separate chunk
- Treats everything else, such as lists, blockquotes, link definitions, footnotes and HTML blocks, as text of its section

## Usage

### Basic Usage
```python
from pathlib import Path

from chunker.processors.markdown import MarkdownProcessor

processor = MarkdownProcessor()
text = Path("README.md").read_text(encoding="utf-8")
chunks = processor.process(text, "README.md")
```

Use `process(content, file_path)`. The inherited `process_file()` and `process_stream()` do not work with this processor: the first chunks the file name instead of the file, the second returns nothing.

### With Custom Configuration
```python
from pathlib import Path

from chunker.processors.markdown import MarkdownProcessor, ProcessorConfig

config = ProcessorConfig(
    chunk_size=100,   # Target words per chunk
    overlap_size=20,  # Words repeated from the previous chunk
)

processor = MarkdownProcessor(config)
text = Path("documentation.md").read_text(encoding="utf-8")
chunks = processor.process(text, "documentation.md")
```

### Integration with Main Chunker
`IntelligentFallbackChunker` does not use the MarkdownProcessor today: it splits Markdown files into blocks of 50 lines, although the chunk metadata names `markdown_processor` (treesitter-chunker#1041). Call the MarkdownProcessor directly, as above, to get chunks by structure.

## Chunking Strategy

### Section-Based Chunking
The processor uses headers as natural chunk boundaries:

```markdown
# Main Section
Content under main section...

## Subsection 1
Details for subsection 1...

## Subsection 2
Details for subsection 2...
```

Neighbouring sections are merged until `chunk_size` words are reached, whatever their header level. This short example gives a single chunk.

Within a section, only recognized code blocks, tables and front matter cause a split. Lists and blockquotes therefore stay whole, and a long section stays one chunk.

### Code Block Handling
A code block becomes its own chunk and is never split:

````markdown
## Implementation

Here's how to use the API:

```python
def process_data(input_data):
    # This entire code block stays together
    result = transform(input_data)
    return result
```

Additional explanation...
````

This works for fences of three backticks that are not indented and have at most a language name. Other fences (`~~~`, four backticks, indented in a list item, or with more text after the language) are not recognized correctly: the block can be split, and an indented fence can also break up the code block that follows it.

### Table Preservation
Tables are treated as atomic units if the separator row has no spaces or colons. Tables with `| --- | --- |` or `|:--|--:|` stay in the text of their section.

```markdown
| Column 1 | Column 2 | Column 3 |
|----------|----------|----------|
| Data 1   | Data 2   | Data 3   |
| Data 4   | Data 5   | Data 6   |
```

Known limits:

- Leave a blank line after a table and after front matter. A code block or table that follows without one can be missing from the result.
- End the last table row with a line break. Without it, that row gets its own chunk.

### Front Matter Support
YAML front matter is preserved as a separate chunk:

```markdown
---
title: "Document Title"
author: "Author Name"
date: 2024-01-23
---

# Main Content
...
```

TOML front matter (`+++`) is not recognized. In a file without front matter, the text between two `---` lines is taken for front matter.

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `chunk_size` | int | 50 | Target words per chunk when sections are merged; larger sections are not split |
| `overlap_size` | int | None | Words of the previous chunk to repeat at the start of the next one, followed by `[...]`; also in front of code blocks and tables. Off by default |

The other `ProcessorConfig` fields have no effect here.

## Best Practices

1. **Headers**: Use `#` headers; they are the only section boundaries.

2. **Code Blocks**: Use fences of three backticks without indentation.

3. **Table Formatting**: Write the separator row as `|---|---|`, and keep tables reasonably sized as they cannot be split.

4. **Section Size**: Avoid very long sections, as they stay one chunk.

## See Also

- [Intelligent Fallback](intelligent_fallback.md) - Automatic choice of the chunking method
- [Config Processor](config_processor.md) - Configuration file processing
- [Log Processor](log_processor.md) - Log file processing
- [Token Limits](token_limits.md) - Token-aware chunking
