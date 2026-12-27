# Intelligent Fallback System

The IntelligentFallbackChunker provides smart, automatic selection between tree-sitter parsing and sliding window chunking based on file characteristics, language support, and token limits.

## Overview

The intelligent fallback system automatically chooses the best chunking method by analyzing:
- Tree-sitter language support availability
- Whether Tree-sitter finds chunks
- Token limits and chunk sizes
- File type and content characteristics
- Specialized processor availability

## Quick Start

```python
from chunker import IntelligentFallbackChunker

# Create with token limit
fallback = IntelligentFallbackChunker(
    token_limit=1000,  # Max tokens per chunk
    model="gpt-4"      # Tokenizer model
)

# Chunk any file - it will automatically choose the best method
chunks = fallback.chunk_text(content, "example.py")

# Each chunk includes decision metadata
for chunk in chunks:
    print(f"Method: {chunk.metadata['chunking_decision']}")
    print(f"Reason: {chunk.metadata['chunking_reason']}")
```

## Decision Logic

For files without a known code extension, the specialized processor (3) is checked
first. Markdown, log, JSON, YAML, TOML and INI files therefore never give
Tree-sitter chunks here, not even if you pass `language`. Use
`chunk_file(path, language)` for that.

### 1. Tree-sitter (Primary)

Used when:
- Language is supported by tree-sitter
- Tree-sitter finds chunks
- All chunks fit within token limits

```python
# Automatically uses tree-sitter for supported languages
chunks = fallback.chunk_text(python_code, "script.py")
# Decision: tree_sitter
```

### 2. Tree-sitter with Splitting

Used when:
- Language is supported by tree-sitter
- Tree-sitter finds chunks
- Some chunks exceed token limits

```python
# Large functions/classes are automatically split
fallback = IntelligentFallbackChunker(token_limit=500)
chunks = fallback.chunk_text(large_class, "module.py")
# Decision: tree_sitter_with_split
```

### 3. Specialized Processor

Used when:
- File type has a specialized processor (markdown, logs, config)
- File is not a code file

```python
# Markdown is recognized by its extension
chunks = fallback.chunk_text(markdown_content, "README.md")
# Decision: specialized_processor
```

### 4. Sliding Window (Fallback)

Used when:
- No tree-sitter support for language
- Tree-sitter finds no chunks
- Unknown file type

```python
# Falls back to sliding window for unknown types
chunks = fallback.chunk_text(text, "data.xyz")
# Decision: sliding_window
```

This makes blocks of 50 lines without overlap.

A grammar that cannot be loaded (`LanguageNotFoundError`) and a syntax error in
BAML (`ParsingError`) are raised to the caller and do not start the fallback.

## Features

### Automatic Language Detection

```python
# Extension-based detection
fallback.chunk_text(content, "script.py")    # Detects Python
fallback.chunk_text(content, "app.js")       # Detects JavaScript

# Shebang detection
content = "#!/usr/bin/env python3\n..."
fallback.chunk_text(content, "script")       # Detects Python from shebang
```

If a file exists at the path and has no extension or a less common one, such as
`.ex` or `.clj`, its text is checked first. A line that starts with `# ` or a word
such as `INFO` or `ERROR` then makes it markdown or a log, also with a shebang. For
such files use `chunk_text(content, "python")` from `chunker`.

### Token Limit Enforcement

```python
# Set token limit for LLM compatibility
fallback = IntelligentFallbackChunker(
    token_limit=4000,
    model="gpt-4"
)

# Large Tree-sitter chunks are automatically split
chunks = fallback.chunk_text(large_file, "big.py")
```

The limit applies only to files chunked with Tree-sitter, with the exceptions in
[Token Limits](token_limits.md#2-automatic-chunk-splitting). Chunks from the sliding
window and the specialized processors are not split and can be larger; check
`chunk.metadata["token_count"]`.

### Decision Transparency

```python
# Get detailed decision information
info = fallback.get_decision_info("file.py", content)

print(info['decision'])           # e.g., "tree_sitter_with_split"
print(info['reason'])             # e.g., "Tree-sitter with splitting (largest chunk: 1234 tokens)"
print(info['metrics'])            # Detailed analysis metrics
```

## Configuration

### Basic Configuration

```python
# Default configuration
fallback = IntelligentFallbackChunker()

# With token limits
fallback = IntelligentFallbackChunker(
    token_limit=1000,
    model="claude"
)

# With a configuration for the line-based fallback
from chunker.interfaces.fallback import ChunkingMethod, FallbackConfig

fallback = IntelligentFallbackChunker(
    sliding_window_config=FallbackConfig(
        method=ChunkingMethod.LINE_BASED,
        chunk_size=40,  # Lines per chunk (default 50)
        overlap=5       # Lines repeated from the previous chunk (default 0)
    )
)
```

This configuration does not apply to markdown and log files.

### Supported Languages

The system detects these languages from the file extension:

```python
# Common languages
.py    → python
.js    → javascript
.ts    → typescript
.java  → java
.cpp   → cpp
.rs    → rust
.go    → go
.rb    → ruby
.php   → php
.cs    → csharp
# also C, TSX, Swift, Kotlin, Scala, R, Objective-C, Lua, Julia, OCaml, Elixir,
# Clojure, Haskell, Perl, Bash, Vim script and Emacs Lisp
```

For other languages, such as SQL or Dart, pass the language yourself:

```python
chunks = fallback.chunk_text(content, "schema.sql", language="postgres")
```

## Decision Metrics

`get_decision_info()` returns these metrics. The token values describe the
Tree-sitter chunks before splitting:

```python
metrics = {
    'has_tree_sitter_support': True,    # Language supported?
    'parse_success': True,              # Did Tree-sitter find chunks?
    'largest_chunk_tokens': 1234,       # Biggest chunk size, 0 without such chunks
    'average_chunk_tokens': 567,        # Average size, 0 without such chunks
    'total_tokens': 5678,               # Sum over the chunks, nested ones count again;
                                        # without such chunks: tokens of the file
    'file_type': 'text',                # Detected file type
    'is_code_file': True,               # Known code extension?
    'has_specialized_processor': False,
    'specialized_processor_name': None,
    'token_limit_exceeded': False,      # Any oversized Tree-sitter chunks?
    'parse_error': None,                # For example 'No chunks produced'
}
```

## Examples

### Multi-Language Project

```python
fallback = IntelligentFallbackChunker(token_limit=1000)

# Automatically handles different file types
for file_path in project_files:
    with open(file_path) as f:
        content = f.read()
    
    chunks = fallback.chunk_text(content, file_path)
    
    # An empty file gives no chunks
    if chunks:
        print(f"{file_path}: {chunks[0].metadata['chunking_decision']}")
```

### LLM Processing Pipeline

```python
# Configure for specific LLM
fallback = IntelligentFallbackChunker(
    token_limit=3500,      # Leave room for prompts
    model="gpt-3.5-turbo"
)

# Process repository
for file_path in repo.get_files():
    chunks = fallback.chunk_text(
        repo.read_file(file_path), 
        file_path
    )
    
    for chunk in chunks:
        # Text, markdown, log and config chunks can be over the limit
        if chunk.metadata["token_count"] > fallback.token_limit:
            continue  # Or split it yourself
        response = llm.process(chunk.content)
```

### Fallback Handling

```python
fallback = IntelligentFallbackChunker()

# Empty file - returns an empty list
chunks = fallback.chunk_text("", "empty.py")

# Broken code - Tree-sitter keeps the chunks that it recognizes.
# The sliding window is used only if it finds none
chunks = fallback.chunk_text(corrupted, "broken.py")
```

## Text Files

Markdown, log and config files get the decision `specialized_processor`, but today
they are chunked in blocks of 50 lines, like other text (treesitter-chunker#1041):

```python
chunks = fallback.chunk_text(markdown, "README.md")
chunks = fallback.chunk_text(logs, "app.log")
chunks = fallback.chunk_text(config, "config.yaml")
```

Config files still go through the `ConfigProcessor` first. A format error, such as
invalid JSON, or a TOML file without the `toml` package can therefore raise an error,
and a YAML file with a list at the top level normally gives no chunks. A single line
that looks like a file name, such as `- package.json`, can be mistaken for the path.

For chunks that follow the structure of the file, call `MarkdownProcessor`,
`LogProcessor` or `ConfigProcessor` from `chunker.processors` directly.

## Best Practices

1. **Set Appropriate Token Limits**
   ```python
   # Account for prompt overhead
   fallback = IntelligentFallbackChunker(
       token_limit=6000  # For 8k context window
   )
   ```

2. **Treat Token Counts as Estimates**
   ```python
   # "claude", "llama" and unknown names use the encoding of gpt-4.
   # Leave a margin and check with the tokenizer of your provider
   fallback = IntelligentFallbackChunker(
       token_limit=4000,
       model="claude"
   )
   ```

3. **Handle Decision Metadata**
   ```python
   chunks = fallback.chunk_text(content, file_path)
   
   # Log decisions for debugging
   for chunk in chunks:
       logger.info(f"Chunked with {chunk.metadata['chunking_decision']}")
   ```

4. **Monitor Performance**
   ```python
   # Check decision distribution
   decisions = {}
   for chunk in all_chunks:
       decision = chunk.metadata['chunking_decision']
       decisions[decision] = decisions.get(decision, 0) + 1
   
   print("Chunking methods used:", decisions)
   ```

## Limitations

- Language detection is heuristic-based
- Tokens are always counted, also without a limit: tiktoken downloads its encoding on
  first use, and a special token such as `<|endoftext|>` in the text that is counted
  raises `ValueError`
- Binary files are not skipped: filter them out first. Content must be `str`, not
  `bytes`