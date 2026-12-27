# Token Limit Handling

The treesitter-chunker includes built-in support for respecting token limits when chunking code. This is essential when preparing code for LLMs that have specific context window limitations.

## Quick Start

```python
from chunker.chunker import chunk_file_with_token_limit

# Chunk a file with a budget of 1000 tokens
chunks = chunk_file_with_token_limit(
    "example.py", 
    language="python", 
    max_tokens=1000,
    model="gpt-4"
)

for chunk in chunks:
    print(f"{chunk.node_type}: {chunk.metadata['token_count']} tokens")
```

## Features

### 1. Token-Aware Chunking

Token-aware helpers add token metadata. For ordinary core chunks, count tokens
explicitly:

```python
from chunker import chunk_file, count_chunk_tokens

chunks = chunk_file("example.py", "python")
for chunk in chunks:
    # Core chunk_file does not add token counts automatically
    print(count_chunk_tokens(chunk, model="gpt-4"))
```

### 2. Automatic Chunk Splitting

Supply a positive token budget. Joining each split parent's content in order
reproduces its text exactly, including whitespace. For parents backed by
contiguous source bytes, each part's UTF-8 byte span slices back to its
content. Semantic parents may overlap or leave gaps in the file.

Each part fits the requested encoding's budget, with two exceptions: one Unicode
scalar that alone costs more, and a PostgreSQL statement that contains U+FFFD.
Both are returned whole with their actual token count and
`token_limit_exceeded=True`. Other chunks omit the flag. The string-only counter
returns the scalar as a string. Nonpositive budgets and invalid partitions
returned by a custom counter raise `ValueError`.

```python
# Large functions and classes are split
chunks = chunk_file_with_token_limit("large_file.py", "python", max_tokens=500)
```

### 3. Multiple Tokenizer Models

This implementation uses tiktoken. The `claude`, `claude-3`, `claude-3.5` and
`llama` aliases, as well as unknown names such as `gpt-4o`, use `cl100k_base`, the
encoding of `gpt-4`; these are estimates, not those providers' native tokenizers
or current context-window guarantees.
Use an explicit budget and the target provider's tokenizer for final acceptance:

```python
# GPT-4 (default)
chunks = chunk_file_with_token_limit("file.py", "python", max_tokens=1000, model="gpt-4")

# Claude
chunks = chunk_file_with_token_limit("file.py", "python", max_tokens=1000, model="claude")

# GPT-3.5
chunks = chunk_file_with_token_limit("file.py", "python", max_tokens=1000, model="gpt-3.5-turbo")
```

A chunk that contains a tiktoken special token, such as `<|endoftext|>`, raises
`ValueError`. tiktoken downloads an encoding on first use and keeps it in
its cache. To work offline, set `TIKTOKEN_CACHE_DIR` to a folder that you filled
while online.

## API Reference

### Functions

#### `chunk_text_with_token_limit()`

```python
def chunk_text_with_token_limit(
    text: str, 
    language: str, 
    max_tokens: int, 
    file_path: str = "", 
    model: str = "gpt-4",
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False
) -> list[CodeChunk]
```

Chunks text under the positive token budget, with the exceptions above.

#### `chunk_file_with_token_limit()`

```python
def chunk_file_with_token_limit(
    path: str | Path, 
    language: str, 
    max_tokens: int,
    model: str = "gpt-4", 
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False
) -> list[CodeChunk]
```

Chunks a file under the positive token budget, with the exceptions above.

#### `count_chunk_tokens()`

```python
def count_chunk_tokens(chunk: CodeChunk, model: str = "gpt-4") -> int
```

Counts tokens in an existing chunk.

### Classes

#### `TreeSitterTokenAwareChunker`

For advanced use cases, you can use the token-aware chunker directly:

```python
from chunker.token.chunker import TreeSitterTokenAwareChunker

chunker = TreeSitterTokenAwareChunker()

# Add token info to existing chunks
chunks_with_tokens = chunker.add_token_info(chunks, model="gpt-4")

# Chunk with token limits
limited_chunks = chunker.chunk_with_token_limit(
    "example.py", "python", max_tokens=1000, model="gpt-4"
)
```

## Chunk Metadata

A chunk within the limit keeps its metadata and gets these fields:

```python
{
    "token_count": 156,           # Number of tokens in the chunk
    "tokenizer_model": "gpt-4",   # Model used for tokenization
    "chars_per_token": 3.25,      # Absent if the chunk is empty
    "pack_hint": 0.41,            # Priority hint for packing
}
```

A part of a split chunk has only these fields:

```python
{
    "token_count": 480,
    "tokenizer_model": "gpt-4",
    "is_split": True,             # Absent on chunks that were not split
    "split_index": 1,             # 1, 2, 3...
    "original_chunk_id": "abc123", # ID of original chunk before splitting
    "original_token_count": 1813, # Tokens of the original chunk
}
```

A chunk over the budget also has `"token_limit_exceeded": True`.

## Splitting Strategies

### Class Splitting

Chunks of type `class_definition` or `class_declaration` are split before their
methods when they exceed token limits:

```python
class LargeClass:
    def __init__(self):
        # ...
    
    def method1(self):
        # ...
    
    def method2(self):
        # ...
```

Depending on the budget, the returned content might be grouped as follows.

- Chunk 1: Class header + `__init__` + `method1`
- Chunk 2: `method2`

The physical header occurs once in the ordered content. Class parts also
carry the preamble before the first detected method in `parent_context` when
it fits. For a larger preamble, only its first line is added when that line
fits. Otherwise the parts keep the original parent context. Budget separately
for context if you include it in a prompt. Oversized methods and preambles
are subdivided in the content.

Methods are found by text: an indented line, by a tab or fewer than 8 spaces, that
contains `def`, `function`, `func`, `fn`, `public`, `private` or `protected`
followed by a space. Classes without such lines, for example most JavaScript
classes, and other containers, such as C++ classes and Rust `impl` blocks, are
split by lines like functions.

### Function Splitting

Large functions are split at line ends. Each part takes as many whole lines as fit
the budget, without regard to blank lines, comments or statements. A line that is
too long on its own is cut, also in the function header. The header is not repeated
in later parts; all parts keep the `parent_context` of the original chunk.

## Best Practices

1. **Choose Appropriate Limits**: Consider the LLM's context window and leave room for prompts:
   ```python
   # Leave room for prompts within the target model's documented context limit
   chunks = chunk_file_with_token_limit("file.py", "python", max_tokens=6000)
   ```

2. **Model-Specific Tokenization**: Verify the target model with its native tokenizer; the aliases here are estimates:
   ```python
   # If using Claude for processing
   chunks = chunk_file_with_token_limit("file.py", "python", 
                                       max_tokens=5000, model="claude")
   ```

3. **Metadata of Split Chunks**: Only chunks that were not split keep the extracted metadata:
   ```python
   chunks = chunk_file_with_token_limit("file.py", "python", 
                                       max_tokens=1000, extract_metadata=True)
   # Unsplit chunks include signatures, docstrings, complexity metrics, etc.
   # For a split part, find the chunk from chunk_file("file.py", "python") whose
   # chunk_id equals part.metadata["original_chunk_id"]
   ```

## Integration with Fallback Strategies

Sliding-window fallback is a separate interface; callers must invoke it
explicitly for an application-defined fallback policy. Core does have a narrow
automatic fallback on `RecursionError`; constructing the object below does not
change token-aware extraction's policy:

```python
from chunker.fallback import SlidingWindowFallback

fallback = SlidingWindowFallback()
# This constructs a fallback; it does not automatically wire it into core
# or token-aware chunking. Call its chunking method explicitly.
```

## Performance Considerations

- Each counter loads an encoding once; token counts are not cached
- Splitting only occurs when necessary
- Metadata is extracted before splitting and is not copied to the split parts
