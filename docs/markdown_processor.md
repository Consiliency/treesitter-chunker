# Markdown Processor

The Markdown Processor is a specialized component of the tree-sitter-chunker that splits Markdown files by their structure.

## Overview

The MarkdownProcessor starts sections at headers, splits long sections between paragraphs, and keeps code blocks, tables and front matter as separate chunks. It handles `.md`, `.markdown`, `.mdown` and `.mkd` files.

## Features

### Header-Aware Chunking
- Recognizes ATX headers (`#` through `######`)
- Merges short neighbouring sections up to `chunk_size` words
- Splits longer sections between paragraphs into parts of up to `chunk_size` words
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

`process(content, file_path)` returns `CodeChunk` objects. `process_file(path)` reads a UTF-8 file and returns `TextChunk` objects. `process_stream(stream, file_path)` joins the input strings and yields `TextChunk` objects.

With overlap off, each nonblank line appears once in source order. The processor skips chunks that contain only whitespace. Byte offsets are UTF-8 offsets with an exclusive end, and line numbers are one-based and inclusive. When overlap adds text, the offsets and line numbers still describe the original span. Lines end with LF or CRLF; a CR alone does not end a line.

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

Within a section, only recognized code blocks, tables and front matter cause a split, and paragraphs if the text is longer than `chunk_size` words. Lists and blockquotes do not start a chunk. A fenced code block in a list becomes its own chunk. If the opening fence follows a list marker on the same line, that chunk includes the marker.

A long text is split at blank lines. Each part has as many paragraphs as fit into `chunk_size` words, and the metadata `header` and `header_level` name the section of each part. Not split are:

- a paragraph or list, also if the list has blank lines in it. Such a part can be longer than `chunk_size`. Each line that looks like a list item counts as one, also the line `1986. A good year.` in a paragraph.
- a header, a line that ends with a colon, or a line in bold from the text after it. The same goes for an underlined header, which does not start a section. If a line with a colon, a line in bold or an underlined header is the last text of its section, or the last text before a code block or table, it stays with the text before it.
- a horizontal rule or closing HTML tags from the text before them, if there are blank lines on both sides.
- indented code from the text before it. That is each paragraph with an indent of four or more columns.

The processor does not know other HTML blocks, so it can split a long one at a blank line.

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

Fences use three or more backticks or tildes. They may be indented, follow a list marker on the same line (such as `- ~~~sh`) and have an info string; after backticks, the info string cannot contain a backtick. The closing fence is a line with only the same character, at least as often as in the opening fence, and at most three columns further to the right. Spaces and tabs may follow it. An unclosed fence runs to the end of the file. Fences in blockquotes are not recognized.

### Table Preservation
Tables are treated as atomic units when each row starts with `|` and ends with `|` followed by optional spaces or tabs, and each cell of the separator row contains only one or more hyphens. Tables with `| --- | --- |` or `|:--|--:|` stay in the text of their section.

```markdown
| Column 1 | Column 2 | Column 3 |
|----------|----------|----------|
| Data 1   | Data 2   | Data 3   |
| Data 4   | Data 5   | Data 6   |
```

### Front Matter Support
YAML front matter at the start of the file is preserved as a separate chunk:

```markdown
---
title: "Document Title"
author: "Author Name"
date: 2024-01-23
---

# Main Content
...
```

The first line must be `---` (a byte order mark may come before it), and the front matter ends at the next `---` line. A file that starts with `---` as a horizontal rule and has another such line later is therefore read as front matter up to there. TOML front matter (`+++`) is not recognized.

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `chunk_size` | int | 50 | Target words per chunk when short sections are merged and long ones are split between paragraphs |
| `overlap_size` | int | None | Words of the previous chunk to repeat at the start of the next one, followed by `[...]`; also in front of code blocks and tables. Off by default |

`overlap_size` can also be given in `format_specific`, for example `format_specific={"overlap_size": 20}`; it is used if the `overlap_size` field is `None` or 0. The other `ProcessorConfig` fields have no effect here.

## Best Practices

1. **Headers**: Use `#` headers; they are the only section boundaries.

2. **Code Blocks**: Use a longer outer fence for examples that contain fences.

3. **Table Formatting**: Write the separator row as `|---|---|`, and keep tables reasonably sized as they cannot be split.

4. **Paragraph Size**: Put blank lines into long texts, as a paragraph or list is not split.

## See Also

- [Intelligent Fallback](intelligent_fallback.md) - Automatic choice of the chunking method
- [Config Processor](config_processor.md) - Configuration file processing
- [Log Processor](log_processor.md) - Log file processing
- [Token Limits](token_limits.md) - Token-aware chunking
