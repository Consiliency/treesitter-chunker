# Grammar Discovery Service

The Grammar Discovery Service is an optional Python API that lists the grammar repositories of the tree-sitter organization on GitHub and caches metadata about them. Parsing and the command line do not use it, and its list is not the list of languages that the chunker supports: see [Language Coverage](language-coverage.md).

## Overview

The service implements the `GrammarDiscoveryContract` and provides:

- **GitHub API Integration**: Automatically discovers grammars from the tree-sitter organization
- **Caching**: Results are cached locally to avoid rate limiting and improve performance
- **Search**: Find grammars by name or description
- **Version Tracking**: Placeholder only; `check_grammar_updates()` compares with the fixed version `0.20.0`, not with real releases
- **Compatibility Info**: Placeholder only; `get_grammar_compatibility()` returns the same fixed values for every language and version, and they do not describe this package's requirements

## Architecture

```
GrammarDiscoveryService
├── GitHub API Client (requests)
├── Cache Manager (JSON file-based)
├── Version Comparator
└── Metadata Extractor
```

## Usage

```python
from chunker.grammar.discovery import GrammarDiscoveryService

# Create service instance
discovery = GrammarDiscoveryService()

# List all official grammars
grammars = discovery.list_available_grammars()

# include_community has no effect yet: only the tree-sitter organization is queried
all_grammars = discovery.list_available_grammars(include_community=True)

# Get info for a specific language
python_info = discovery.get_grammar_info("python")
if python_info:
    print(f"Python grammar: {python_info.url}")
    print(f"Version: {python_info.version}")
    print(f"Stars: {python_info.stars}")

# Search for grammars
rust_grammars = discovery.search_grammars("rust")

# Compare with the fixed version 0.20.0
installed = {"python": "0.19.0", "rust": "0.20.0"}
updates = discovery.check_grammar_updates(installed)
for lang, (current, latest) in updates.items():
    print(f"{lang}: {current} -> {latest}")

# Get compatibility info (fixed placeholder values)
compat = discovery.get_grammar_compatibility("python", "0.20.0")
print(f"ABI Version: {compat.abi_version}")
print(f"Tested Python versions: {compat.tested_python_versions}")

# Refresh cache manually; a failed request also returns True, and the cache then
# holds only what was fetched before it, often nothing
success = discovery.refresh_cache()
```

## Caching

The service caches results to minimize API calls:

- **Location**: `~/.cache/treesitter-chunker/discovery_cache.json`
- **Duration**: 24 hours
- **Format**: JSON with timestamp and grammar metadata
- **Automatic refresh**: When cache expires or on manual refresh

## Rate Limiting

The service respects GitHub API rate limits:

- **Unauthenticated**: 60 requests/hour
- **Graceful handling**: Stops fetching when limit reached
- **No fallback to an expired cache**: Cached data is used only for 24 hours. If a fetch fails after that, the incomplete or empty result replaces it for the next 24 hours; call `refresh_cache()` when the API is reachable again

## Grammar Metadata

Each grammar includes:

- **name**: Language identifier (e.g., "python", "rust")
- **url**: GitHub repository URL
- **version**: Always `0.20.0`; real release versions are not fetched yet
- **last_updated**: Time of the last repository update on GitHub
- **stars**: GitHub star count
- **description**: Grammar description
- **supported_extensions**: File extensions (e.g., [".py", ".pyw"])
- **official**: Whether from tree-sitter organization

## Implementation Details

### Language Name Resolution

Use the language name without the `tree-sitter-` prefix:
- `get_grammar_info("rust")` finds the repository `tree-sitter-rust`
- `get_grammar_info("tree-sitter-rust")` returns `None`

### Version Comparison

Simple semantic versioning comparison:
- Major.Minor.Patch format
- Handles missing patch versions
- Reports no update if a version is not numeric, such as `v0.20.0`

### File Extension Mapping

Common languages have predefined extension mappings:
- Python: [".py", ".pyw"]
- JavaScript: [".js", ".mjs", ".cjs"]
- TypeScript: [".ts", ".tsx"]
- For a language without a mapping: its name as the extension, such as [".haskell"]

## Error Handling

- **Network errors**: Logged; returns and caches what was fetched so far, which can be nothing
- **Rate limiting**: Stops fetching, returns and caches partial results
- **Invalid responses**: Logs and skips a repository without a URL, date, star count or description field; an invalid date raises an exception
- **Cache corruption**: A cache file that is not valid JSON is ignored and written again

## Possible Improvements

These are ideas; none is scheduled:

1. **Authentication**: Support GitHub tokens for higher rate limits
2. **Community grammars**: Discover grammars outside tree-sitter org
3. **Release tracking**: Fetch actual release versions instead of defaults
4. **Parallel fetching**: Speed up discovery with concurrent requests
5. **Grammar quality metrics**: Include test coverage, commit activity

## Testing

`tests/test_grammar_discovery.py` tests the service with mocked GitHub API responses, including caching and the rate limit. The Phase 14 integration tests use `GrammarDiscoveryStub`, not this service.

Run tests:
```bash
python -m pytest tests/test_grammar_discovery.py -xvs
```

## Platform Notes

### Platform-Native Library Extensions

The scanner of the parser registry, which is separate from this service, looks for the shared
library extension of the current platform: `.so` on Linux, `.dylib` on macOS, and `.dll` on
Windows (as of v2.2.22). A locally built grammar is used only if it is in a scanned directory
and has an approved SHA-256 pin: see
[Pins on the parse path](grammar_management.md#pins-on-the-parse-path).

### Empty Submodule Placeholders

If a grammar source directory exists but contains no files (e.g., from an uninitialized git
submodule), `TreeSitterGrammarManager.fetch_grammar()` detects the empty state and re-clones the
grammar repository, unless it is called with `allow_existing=False`. This handles the common case
of cloning a repo that previously tracked grammars as submodules.
