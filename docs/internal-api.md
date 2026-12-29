# Internal API Reference

⚠️ **Warning**: The APIs documented here are internal implementation details and are not part of the public API. They may change without notice between versions. Use at your own risk.

## Internal Modules

The following modules have been moved to `chunker._internal` as they are implementation details:

- `registry` - Language registry for discovering and loading tree-sitter languages
- `factory` - Parser factory for creating and managing parser instances (note: `ParserConfig` is public in `chunker.parser`)
- `cache` - SQLite cache of extracted chunks (note: `ASTCache` is still exported publicly)
- `gc_tuning` - Garbage collection optimization utilities
- `vfs` - Virtual file system implementations (note: the public import is `chunker.vfs`)
- `file_utils` - File metadata and hashing utilities

## Migration Guide

If you were previously using these internal modules directly:

```python
# Old way (no longer supported)
from chunker.registry import LanguageRegistry
from chunker.factory import ParserFactory, ParserConfig

# New way (not recommended - internal use only)
from chunker._internal.registry import LanguageRegistry
from chunker._internal.factory import ParserFactory, ParserConfig
```

**Recommended approach**: Use the public API instead:

```python
# Public API - stable and supported
from chunker import chunk_file, chunk_text, list_languages
from chunker.parser import ParserConfig, acquire_parser, get_language_info, get_parser
```

## Why This Change?

Moving these modules to `_internal` helps:

1. **Clarify the public API** - Users know which APIs are stable
2. **Enable internal refactoring** - We can improve internals without breaking changes
3. **Reduce API surface** - Simpler, cleaner public interface
4. **Better encapsulation** - Implementation details are hidden

## Advanced Use Cases

If you need advanced functionality that was previously available through these modules, please:

1. Check if the public API already provides what you need
2. Open an issue describing your use case
3. Consider contributing a PR to expose the functionality properly

## Internal Module Documentation

### Registry Module

The registry lists the languages of the required grammar wheels (Python, JavaScript, TypeScript and TSX), the language pack, the BAML companion if it is installed, and trusted local libraries. A local library is trusted only under an approved SHA-256 pin (`trusted_artifacts=`) or as an unchanged file of the installed wheel:

```python
# Internal use only!
from chunker._internal.registry import LanguageRegistry, default_library_path
registry = LanguageRegistry(default_library_path())  # The file may be absent
languages = registry.list_languages()
```

### Factory Module

The factory keeps one parser per thread for `get_parser()`, and an idle cache and pool for `acquire_parser()` leases. It does not reuse a parser that was given a `ParserConfig`:

```python
# Internal use only!
from chunker._internal.factory import ParserFactory
factory = ParserFactory(registry)  # registry from the example above
parser = factory.get_parser("python")  # Owned by this thread
with factory.acquire_parser("python") as leased:  # Exclusive until the block ends
    tree = leased.parse(b"x = 1")
```

### Cache Module

The cache module stores extracted chunks, not ASTs, in SQLite. It stores nothing for grammars without a reliable identity, such as language-pack grammars; see [performance](performance-guide.md):

```python
# Public API available!
from chunker import ASTCache  # This is still public
from pathlib import Path
cache = ASTCache(cache_dir=Path("./cache"))
```

Remember: These internal APIs may change or be removed in any version without notice!

## Utility Modules

The following utility modules in `chunker/utils/` provide shared functionality used throughout the codebase. While not part of the public API, they are stable and may be useful for plugin developers.

### Text Utilities (`chunker/utils/text.py`)

Provides safe text encoding/decoding functions with graceful error handling:

```python
from chunker.utils.text import safe_decode_bytes, safe_decode, safe_encode

# Decode bytes to string with replacement for invalid UTF-8
text = safe_decode_bytes(b"hello\xff\xfeworld")  # Returns "hello��world"

# Decode that handles None and str passthrough
text = safe_decode(None)  # Returns ""; a str is returned unchanged

# Encode string to bytes with replacement for unencodable chars
data = safe_encode("hello")  # Returns b"hello"
```

**Functions:**
- `safe_decode_bytes(data: bytes, errors: str = "replace") -> str`: Decode bytes with fallback
- `safe_decode(data: bytes | None, encoding: str = "utf-8", errors: str = "replace") -> str`: Universal decode
- `safe_encode(text: str | None, encoding: str = "utf-8", errors: str = "replace") -> bytes`: Safe encode

### JSON Utilities (`chunker/utils/json.py`)

Provides JSON loading with clear error reporting via `ConfigurationError`:

```python
from chunker.utils.json import load_json_file, load_json_string, safe_json_loads
from chunker.exceptions import ConfigurationError

# Load JSON file with detailed error reporting
try:
    data = load_json_file("config.json")
except ConfigurationError as e:
    print(f"Error: {e}")  # Includes file path; for invalid JSON also line, column

# Parse JSON string
data = load_json_string('{"key": "value"}', source="config")

# Parse with fallback default
data = safe_json_loads("not json", default={"fallback": True})
```

**Functions:**
- `load_json_file(path: Path | str) -> dict[str, Any]`: Load JSON with detailed errors
- `load_json_string(content: str, source: str = "<string>") -> dict[str, Any]`: Parse JSON string
- `safe_json_loads(content: str, default: dict[str, Any] | None = None) -> dict[str, Any]`: Parse with fallback (`{}` if no default) for invalid JSON and for JSON that is not an object

`load_json_file` and `load_json_string` do not check for an object: a JSON array is returned as a list.

### AST Utilities (`chunker/utils/ast.py`)

Reads the children of a tree-sitter node without raising `IndexError`. All four functions accept `None` as the node:

```python
from chunker.parser import get_parser
from chunker.utils.ast import find_child_by_type, safe_get_child

root = get_parser("python").parse(b"def f(): pass").root_node
function = safe_get_child(root, 0)
name = find_child_by_type(function, "identifier")  # The node of "f"
missing = safe_get_child(root, 5)  # Returns None
```

**Functions:**
- `safe_get_child(node: Node | None, index: int, default: Node | None = None) -> Node | None`: Child at `index`, or `default`
- `safe_children_access(node: Node | None, min_count: int = 0) -> list`: Children, or `[]` if there are fewer than `min_count`
- `has_children(node: Node | None, min_count: int = 1) -> bool`: Whether the node has at least `min_count` children
- `find_child_by_type(node: Node | None, *types: str) -> Node | None`: First child of one of the types, or `None`
