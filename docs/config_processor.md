# Configuration File Processor

The Configuration File Processor is a specialized component of the tree-sitter-chunker that splits configuration files by their sections.

## Overview

The ConfigProcessor chunks INI, TOML, YAML and JSON files by their sections, tables or top-level keys.

## Supported Formats

### INI Files (.ini, .cfg, .conf)
- One chunk per `[section]`; sections with related names can be grouped
- Keys before the first section go into their own chunk

### TOML Files (.toml)
- Needs the `toml` package, which treesitter-chunker does not install: run `pip install toml`. Without it, a `.toml` file raises `ImportError`
- One chunk per `[table]`, also for nested tables such as `[a.b]`
- Keys before the first table go into their own chunk
- Repeated `[[array.tables]]` do not get a chunk each (see [the example](#toml-file-chunking))

### YAML Files (.yaml, .yml)
- One chunk per top-level key with nested content; top-level `key: value` lines go into a `yaml_root` chunk
- One document per file: a file with several documents (`---`) or with custom tags such as `!Ref` raises a YAML error
- Anchors and aliases stay in the text as written

### JSON Files (.json)
- Objects with up to 5 top-level keys and arrays with up to 10 items stay one chunk
- Larger objects give one chunk per top-level key, larger arrays one chunk per `chunk_size` items
- These split chunks are formatted again with 2-space indentation, and their line and byte positions do not refer to the file

## Features

### Format Auto-detection
The file extension decides the format. For files without a known extension, such as `settings` or `.env`, the processor looks at the content.

### Text Preservation
INI, TOML and YAML chunks contain the original lines with their comments. Include directives and environment variable references are not resolved.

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

Only the last `[[dependencies]]` entry gets its own chunk. This example gives one chunk with `[package]` and `lib1`, and one with `lib2`.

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

This gives a `server` and a `database` chunk. Known limits:

- Each chunk runs to the end of the file, so here the `server` chunk also contains `database`.
- Top-level keys with characters other than letters, digits and `_`, such as `my-key`, do not start a chunk, and their content can be missing from the result.
- A file with a list at the top level gives no chunks.

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `chunk_size` | int | 50 | Items per chunk for JSON arrays with more than 10 items |
| `preserve_structure` | bool | True | Keep a JSON object with up to 5 top-level keys in one chunk; with `False`, every key gets a chunk |
| `group_related` | bool | True | Group INI sections with related names |

The other `ProcessorConfig` fields have no effect here.

## Best Practices

1. **Section Integrity**: Sections are never split, and there is no limit on the size of a section chunk.

2. **Related Grouping**: INI sections whose names start the same way (like server1, server2) are grouped, up to four at a time. A group also contains the sections that stand between them, so keep related sections next to each other or set `group_related=False`.

3. **Comment Association**: Put comments on their own lines inside the section they describe. A comment above a section header goes to the section before it, and comments above the first TOML table or YAML section can be missing from the result.

4. **Format Detection**: Use a file name with a matching extension. Without one, a `:` in the content, for example in a URL, can make an INI file be read as YAML, which gives an error or no chunks. With `process()` you can choose the name, such as `"settings.ini"`.

## See Also

- [Intelligent Fallback](intelligent_fallback.md) - Automatic choice of the chunking method
- [Log Processor](log_processor.md) - Log file processing
- [Token Limits](token_limits.md) - Token-aware chunking
