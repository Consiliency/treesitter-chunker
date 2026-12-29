# Zero-Configuration API

`chunker.auto.ZeroConfigAPI` provides language detection and fallback around
an application-supplied `UniversalRegistryContract`. It is not a no-argument
top-level API. The registry supplies installation checks/orchestration; actual
parsing then delegates to core or token-aware extraction, which loads its own
grammars, rather than the registry's parser. Python and JavaScript, and in
versions after 8.0.0 also TypeScript and TSX, come from required packages. Most
other languages come from the pinned
grammar pack, which may download on first use. Prefetch them as described in
[getting started](getting-started.md).

`chunker.contracts.registry_stub.UniversalRegistryStub` is a test double which
simulates installation. It reports only Python, Rust, JavaScript, C and C++ as
installed, so every other language uses text fallback. For these five, core
still parses real source. Stub installation status is not evidence of offline
readiness.

A real `chunker.grammar.registry.UniversalLanguageRegistry` requires an
explicit library path, discovery service and download service. Registry
version selection does not replace the core parser pins. Detection, batch
operation and text fallback are orchestration features; validate them with
the concrete registry and parser environment used by your application.

Neither the zero-config API nor `UniversalLanguageRegistry` downloads grammar
sources or builds a grammar on demand. This automatic download-and-build was
retired by a maintainer decision of 2026-11-01, extending M2 of
treesitter-chunker#362:
- `ensure_language()` and `preload_languages()` report availability and never
  build or update a grammar. With `UniversalLanguageRegistry`, checking a pack
  language that is not cached makes the grammar pack download its prebuilt
  parser. If that download fails, the language is reported as unavailable.
- `UniversalLanguageRegistry.get_parser()` raises `LanguageNotFoundError` for a
  language that no installed, admitted source provides. The error states the
  cause, if known.
- The `auto_download` argument of `get_parser()` and
  `get_chunker_for_language()` is still accepted but has no effect. Passing it
  emits a `DeprecationWarning`.

To use a grammar that is not package-supplied, build it with the grammar
commands, review it, and pin its SHA-256 in two places:
- the user-config pin file (`trusted-artifacts.json`), which core parsing reads;
- the `trusted_artifacts=` argument of `UniversalLanguageRegistry`, for example
  `{"mylang": {"sha256": "<64 hex digits>"}}`. The registry never reads a pin
  file.

Set both. With only one of them, chunking normally uses text fallback, and
`ensure_language()` can differ from it because it checks only the registry. The
`--trusted-artifacts` option applies only to the grammar commands. See
[Approved pins](grammar_management.md#approved-pins).

## Basic Usage

```python
from pathlib import Path

from chunker.auto import ZeroConfigAPI
from chunker.grammar.discovery import GrammarDiscoveryService
from chunker.grammar.download import GrammarDownloadManager
from chunker.grammar.registry import UniversalLanguageRegistry

# Create API instance with a registry
registry = UniversalLanguageRegistry(
    Path("grammars"), GrammarDiscoveryService(), GrammarDownloadManager()
)
api = ZeroConfigAPI(registry)

# Chunk a file - language is auto-detected
result = api.auto_chunk_file("example.py")

# Access chunks
for chunk in result.chunks:
    print(f"Type: {chunk['type']}, Lines: {chunk['start_line']}-{chunk['end_line']}")
    print(chunk['content'])
```

When `auto_chunk_file` or `chunk_text` returns a Tree-sitter result
(`fallback_used` is `False`), `result.metadata["tree_sitter_version"]` gives the
installed `tree-sitter` distribution version.

## Key Features

### 1. Automatic Language Detection

```python
# Detects Python from .py extension
language = api.detect_language("script.py")  # Returns "python"

# Detects from the shebang of an existing file, such as #!/usr/bin/env python
language = api.detect_language("script")  # Returns "python"

# Special file names
language = api.detect_language("Makefile")  # Returns "makefile"
language = api.detect_language("Dockerfile")  # Returns "dockerfile"
```

The extension map uses `rst` for reStructuredText (`.rst`) and `asm` for
assembly (`.asm` and `.s`). Raku (`.raku`) has no automatic extension
mapping because the language pack has no Raku grammar.

### 2. Zero-Configuration File Chunking

```python
# Automatically detects language and chunks appropriately
result = api.auto_chunk_file("main.go")

# Check if fallback was used
if result.fallback_used:
    print("Used text-based chunking", result.metadata.get("fallback_reason"))
```

### 3. Direct Text Chunking

```python
# Chunk text content directly
code = """
def hello(name):
    return f"Hello, {name}!"
"""

result = api.chunk_text(code, "python")
```

Some grammars, such as Markdown, have no applicable chunk rules. Their text
yields line chunks. Lua chunks function declarations and function expressions.
A Lua file containing only `local x = 1` yields an empty result.

```python
result = api.chunk_text("One paragraph.\n", "markdown")
assert result.fallback_used
assert result.metadata.get("fallback_reason") == "no_chunk_rules"
assert result.chunks[0]["metadata"]["fallback_reason"] == "no_chunk_rules"
assert result.chunks[0]["content"] == "One paragraph.\n"

ruled = api.chunk_text("local x = 1\n", "lua")
assert ruled.chunks == [] and not ruled.fallback_used
```

### 4. Token-Limited Chunking

```python
# Limit chunks to specific token count
result = api.auto_chunk_file("large_file.py", token_limit=1000)
```

The `no_chunk_rules` fallback uses consecutive windows of up to 50 physical lines.
A single line can exceed `token_limit`. Token limits and retrieval metadata
apply to structural chunks. To request retrieval metadata, pass
`include_retrieval_metadata=True` to `chunk_text()`; `auto_chunk_file()` does not
have this parameter.

### 5. Language Preloading

```python
# Check which languages are ready before batch work (nothing is built)
languages = ["python", "javascript", "go", "rust"]
results = api.preload_languages(languages)

for lang, success in results.items():
    print(f"{lang}: {'✓' if success else '✗'}")
```

### 6. Ensure Language Availability

```python
# Check that a language is ready (it is never built on demand)
if api.ensure_language("java"):
    print("Java is ready to use")

# Check for a specific version (a mismatch is not updated). For package-supplied
# grammars, UniversalLanguageRegistry reports the Tree-sitter ABI version, not
# the grammar's release version. A version recorded by install_language() comes
# first. For BAML, the version is ignored.
if api.ensure_language("python", "15"):
    print("Python with ABI 15 is ready")
```

### 7. Get Language-Specific Chunker

```python
# Get a configured chunker for a specific language
chunker = api.get_chunker_for_language("rust")

# Use it directly: returns CodeChunk objects and has no text fallback
chunks = chunker.chunk_file("main.rs")
```

### 8. List Supported Extensions

```python
# Get the file extensions that detection recognizes. A listed language can
# still be unavailable; check it with ensure_language().
extensions = api.list_supported_extensions()

# Example output:
# {
#     "python": [".py"],
#     "javascript": [".js", ".jsx"],
#     "typescript": [".ts"],
#     "tsx": [".tsx"],
#     ...
# }
```

## Result Structure

The `AutoChunkResult` object contains:

```python
@dataclass
class AutoChunkResult:
    chunks: list[dict[str, Any]]  # List of chunk dictionaries
    language: str                  # Detected or specified language
    grammar_downloaded: bool       # Always False; pack downloads are not reported
    fallback_used: bool           # Whether fallback chunking was used
    metadata: dict[str, Any]      # Additional metadata
```

Each chunk dictionary contains:
- `content`: The actual code/text content
- `type`: Node type (e.g., "function_definition", "class_definition"), or a fallback
  type such as "fallback_lines"
- `start_line`: Starting line number
- `end_line`: Ending line number
- `metadata`: Optional additional metadata

For fallback results, use `result.metadata.get("fallback_reason")`:

| Value | Meaning |
|---|---|
| `"no_chunk_rules"` | Extraction succeeded with zero chunks and the grammar has no applicable chunk rules. Each recovered `fallback_lines` chunk carries this reason. |
| `"tree_sitter_failed"` | The specified or detected grammar was unavailable or extraction raised a handled error. |
| `None` | Language detection found no language for the file. |

For an unruled grammar, blank or NUL-containing source keeps its empty
structural result. Nonblank text is preserved with its original line endings,
including the final newline when present.

## Error Handling

```python
try:
    result = api.auto_chunk_file("nonexistent.py")
except ValueError as e:
    print(f"Error: {e}")  # File not found

# Invalid language handling
success = api.ensure_language("not-a-real-language")
assert success is False
```

`auto_chunk_file()` raises `NonRegularFileError`, which is not a `ValueError`, for
a directory, FIFO, socket or device. `chunk_text()` raises `ValueError` for empty
text or an empty language. `get_chunker_for_language()` raises
`LanguageNotFoundError` for an unavailable language with
`UniversalLanguageRegistry`.

## Integration with Registry

The Zero-Config API works with any implementation of `UniversalRegistryContract`:

```python
from chunker.contracts.registry_contract import UniversalRegistryContract

class MyCustomRegistry(UniversalRegistryContract):
    # Implement all abstract methods; without them, creating the registry
    # raises TypeError: get_parser, list_installed_languages,
    # list_available_languages, is_language_installed, install_language,
    # uninstall_language, get_language_version, update_language and
    # get_language_metadata
    ...

api = ZeroConfigAPI(MyCustomRegistry())
```

## Advanced Usage

### Custom Language Override

```python
# Force specific language detection
result = api.auto_chunk_file("script.txt", language="python")
```

### Fallback Behavior

When tree-sitter is unavailable or grammar/parser loading fails, the API
automatically falls back to intelligent text chunking. File decoding uses UTF-8
replacement mode on invalid input so fallback remains available for imperfect
source files:

```python
# If no admitted grammar is available or the language is unsupported
result = api.auto_chunk_file("data.csv")
assert result.fallback_used is True
assert result.language == "unknown"  # Or detected type
```

BAML is an exception. It needs the optional grammar
(`pip install "treesitter-chunker[baml]"`):
- Without it, `.baml` files are not detected and are chunked as text with the
  language `"unknown"`. An explicit `"baml"` raises `BamlExtraRequiredError`.
- With it and `UniversalLanguageRegistry`, BAML that does not parse raises
  `ParsingError` and a file that is not valid UTF-8 raises `UnicodeDecodeError`.

### Batch Processing

```python
import os

# Process all Python files in a directory
for root, dirs, files in os.walk("src"):
    for file in files:
        if file.endswith(".py"):
            path = os.path.join(root, file)
            result = api.auto_chunk_file(path)
            print(f"Processed {path}: {len(result.chunks)} chunks")
```

## Best Practices

1. **Check Before Production Runs**: Use `preload_languages()` to confirm grammars are available before processing; it builds nothing
2. **Check Results**: Use `fallback_used` to identify text fallback and look up its optional reason
3. **Handle Unknown Languages**: Implement fallback logic for files with unknown languages
4. **Pin Local Grammars**: Build a grammar the pack does not supply with the grammar commands and pin it in both places; unpinned local grammars are ignored

## Example: Complete Workflow

```python
from pathlib import Path

from chunker.auto import ZeroConfigAPI
from chunker.grammar.discovery import GrammarDiscoveryService
from chunker.grammar.download import GrammarDownloadManager
from chunker.grammar.registry import UniversalLanguageRegistry

# Initialize
registry = UniversalLanguageRegistry(
    Path("grammars"), GrammarDiscoveryService(), GrammarDownloadManager()
)
api = ZeroConfigAPI(registry)

# Preload common languages
languages = ["python", "javascript", "typescript", "go"]
preload_results = api.preload_languages(languages)
print(f"Preloaded: {sum(preload_results.values())} of {len(languages)} languages")

# Process a mixed codebase
def process_file(file_path):
    try:
        result = api.auto_chunk_file(file_path)
        
        print(f"\nFile: {file_path}")
        print(f"Language: {result.language}")
        print(f"Chunks: {len(result.chunks)}")
        print(f"Fallback used: {result.fallback_used}")
        
        # Process chunks
        for i, chunk in enumerate(result.chunks):
            print(f"  Chunk {i+1}: {chunk['type']} (lines {chunk['start_line']}-{chunk['end_line']})")
            
    except Exception as e:
        print(f"Error processing {file_path}: {e}")

# Process various file types
process_file("main.py")
process_file("app.js")
process_file("server.go")
process_file("README.md")
process_file("Makefile")
```

## Performance Considerations

1. **Grammar Pack**: First use of a pack language may fetch it; prefetch as described in [getting started](getting-started.md)
2. **Caching**: Core extraction reuses its own parsers; the API uses the registry only for availability and version checks
3. **Parallel Processing**: Consider using parallel processing for large codebases
4. **Memory Usage**: Large files may consume significant memory during parsing

## Troubleshooting

### Language Not Found
- Verify the language name is correct
- Read the cause in the `LanguageNotFoundError` message (for example, a local
  grammar with no pin)
- Build the grammar with the grammar commands and pin its SHA-256 in
  `trusted-artifacts.json` and in the registry's `trusted_artifacts=`; no
  grammar is built automatically

### Fallback Warnings
The legacy unknown-language and parser-failure routes may emit a fallback
warning. Successful extraction with `no_chunk_rules` emits line chunks without
a missing-grammar warning. Use the result metadata to diagnose the route.

### Performance Issues
- Preload languages before batch processing
- Use token limits for very large files
