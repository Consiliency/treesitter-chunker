# Configuration File Processor

The Configuration File Processor is a specialized component of the tree-sitter-chunker that splits configuration files by their sections.

## Overview

The ConfigProcessor chunks INI, TOML, YAML and JSON files by their sections, tables or top-level keys.

## Supported Formats

### INI Files (.ini, .cfg, .conf)
- One chunk per `[section]` occurrence, including repeated names. Sections with related names can be grouped
- Text before the first section goes into its own chunk
- Section headers can end with an inline `#` or `;` comment

### TOML Files (.toml)
- One chunk per `[table]` or `[[array.table]]` occurrence, including nested tables and headers with inline comments
- Text before the first table goes into its own chunk

### YAML Files (.yaml, .yml)
- Block mappings split at top-level sections, including quoted and dashed keys. Consecutive root values go into a `yaml_root` chunk. An entry with a `?` starts at the `?`; if its key is a list or mapping, it counts as a root value without a name
- Top-level lists, flow mappings and scalar documents go into `yaml_root` chunks. Documents that share a line share a chunk
- Multiple documents, custom tags, anchors and aliases stay in the text as written. An alias without an anchor before it in the same document is an error, and so are more than 1,000 nested collections

### JSON Files (.json)
- Scalars, objects with up to 5 top-level keys and arrays with up to 10 items stay one chunk by default
- Larger objects give one chunk per top-level property occurrence. Larger arrays give one chunk per `chunk_size` items
- Each split chunk is valid JSON. It keeps the original property or item text, adds a missing outer brace or bracket at the split, and drops the separating comma. Its line and byte positions identify the original slice, including original separators and surrounding whitespace assigned to that slice

As in Python's `json` module, the numbers `NaN`, `Infinity` and `-Infinity` are accepted.

## Features

### Format Auto-detection
The file extension decides the format. For files without a known extension, such as `settings` or `.env`, the processor looks at the content. A bare assignment such as `URL=http://x` is INI. Unrecognized nonblank text is returned as one chunk. A nonblank file with a recognized JSON, TOML or YAML extension raises a parse error if its syntax is invalid. The INI reader keeps unrecognized lines as text.

### Text Preservation
INI, TOML and YAML chunks contain contiguous original lines with their comments. LF, CRLF and a lone CR end a line. The line ending between two chunks belongs to neither of them. Line positions are one-based, `end_line` is the last line of the chunk, and byte spans are half-open UTF-8 offsets. Include directives and environment variable references are not resolved.

## Usage

### Basic Usage
```python
from chunker.processors.config import ConfigProcessor

processor = ConfigProcessor()

# From a file: returns TextChunk objects
chunks = processor.process_file("app.ini")

# From text: returns CodeChunk objects
chunks = processor.process("[database]\nhost = localhost\n", "app.ini")
```

`process()` also accepts the file name first. It takes the argument with configuration syntax, such as a line break, `=` or `:`, for the content. If that does not decide, a known extension or name, such as `.json` or `settings`, marks the file name. For a one-line text such as `42.5`, use a known file name without configuration syntax, such as `app.json`, or end the text with a line break. A bracket, a colon or an equals sign in the file name can make the order ambiguous.

### With Custom Configuration
```python
from chunker.processors.config import ConfigProcessor, ProcessorConfig

config = ProcessorConfig(
    group_related=False,  # INI: one chunk per section, no groups
)

processor = ConfigProcessor(config)
chunks = processor.process_file("app.ini")
```

### Integration with Main Chunker
`IntelligentFallbackChunker` runs the ConfigProcessor, but does not return its chunks today (treesitter-chunker#1041): it splits the file into blocks of 50 lines by default. If the ConfigProcessor finds no chunks or raises an error, so does the `IntelligentFallbackChunker`. Call the ConfigProcessor directly, as above, to get chunks by section.

## Examples

### INI File Chunking
```ini
[database]
host = localhost
port = 5432
user = admin

[cache]
enabled = true
ttl = 3600
```

This gives two chunks, one per section.

### TOML File Chunking
```toml
[package]
name = "my-app"
version = "1.0.0"

[[dependencies]]
name = "lib1"
version = "2.0"

[[dependencies]]
name = "lib2"
version = "3.0"
```

This gives three chunks, one for `[package]` and one for each `[[dependencies]]` entry.

### YAML File Chunking
```yaml
server:
  host: localhost
  port: 8080
  
database:
  primary:
    host: db1.example.com
  replica:
    host: db2.example.com
```

This gives a `server` and a `database` chunk.

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `chunk_size` | int | 50 | Items per chunk for JSON arrays with more than 10 items |
| `preserve_structure` | bool | True | Keep a JSON object with up to 5 top-level keys in one chunk. With `False`, each property occurrence gets a chunk |
| `group_related` | bool | True | Group INI sections with related names |

The other `ProcessorConfig` fields have no effect here.

## Best Practices

1. **Section Integrity**: Sections are never split, and there is no limit on the size of a section chunk.

2. **Related Grouping**: INI sections whose names start the same way (like server1, server2) are grouped, up to four at a time. A group also contains the sections that stand between them, so keep related sections next to each other or set `group_related=False`.

3. **Comment Association**: Put comments on their own lines inside the section they describe. A comment above a section header goes to the preceding section or to the text before the first section.

4. **Format Detection**: Use a file name with a matching extension to resolve ambiguous syntax. With `process()` you can choose the name, such as `"settings.ini"`.

## See Also

- [Intelligent Fallback](intelligent_fallback.md) - Automatic choice of the chunking method
- [Log Processor](log_processor.md) - Log file processing
- [Token Limits](token_limits.md) - Token-aware chunking
