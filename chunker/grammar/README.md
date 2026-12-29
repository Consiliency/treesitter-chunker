# Universal Language Registry

The Universal Language Registry wraps the base `LanguageRegistry` with explicit install, update and metadata operations. It uses the Grammar Discovery and Download services only when you call those operations or `list_available_languages()`.

No grammar source is downloaded or built on demand. This automatic download-and-build was retired by a maintainer decision of 2026-11-01, extending M2 of treesitter-chunker#362. `get_parser()` uses package-supplied grammars and local grammars under their own pins (passed as `trusted_artifacts`), then the installed wheels for Python, JavaScript, TypeScript and TSX, or the language pack for other languages. If one of these wheels is missing or broken, it raises `ParserInitError` and does not try the language pack. (Version 8.0.0 takes TypeScript and TSX from the language pack.) The language pack downloads its precompiled parser libraries on first use; for offline use, run `treesitter-chunker setup prewarm --deadline 600` while online. If none of these has the language, `get_parser()` raises `LanguageNotFoundError` with the cause and guidance. The `auto_download` argument is still accepted but has no effect, and passing it emits a `DeprecationWarning`.

## Features

- **Explicit installs**: `install_language()` downloads and compiles on request. If the registry can already load the language, or has a record of an earlier install, it only returns `True`, even if that install is not usable. The result is used only under its pin
- **Version management**: Tracks the versions of recorded installs
- **Metadata persistence**: Stores installation information in `~/.cache/treesitter-chunker/registry_metadata.json`
- **Separate from the parser API**: `chunker.parser.get_parser()` does not use this registry or its `trusted_artifacts`; it takes pins from the user-config pin file (see [Approved pins](../../docs/grammar_management.md#approved-pins))

## Usage

```python
from chunker.grammar import (
    GrammarDiscoveryService,
    GrammarDownloadManager,
    UniversalLanguageRegistry,
)

# Initialize with services and the approved pins for local grammars
discovery = GrammarDiscoveryService()
downloader = GrammarDownloadManager()
registry = UniversalLanguageRegistry(
    # The registry also searches the directory of this path, so this makes it
    # find what the downloader compiles. The file itself need not exist.
    library_path=downloader.get_grammar_cache_dir() / "my-languages.so",
    discovery_service=discovery,
    download_service=downloader,
    trusted_artifacts={"go": {"sha256": "<reviewed sha256 of the go grammar>"}},
)

# Get a parser (never builds; the language pack may download a compiled parser)
parser = registry.get_parser("go")  # LanguageNotFoundError if unavailable

# List languages
installed = registry.list_installed_languages()
available = registry.list_available_languages()  # Asks GitHub or its cached list

# Install: returns True without compiling if the registry can already load Java.
# This check can download the compiled Java parser of the language pack.
registry.install_language("java", "v0.20.2")  # A tag or commit of the grammar

# Uninstall: removes only what install_language() recorded, otherwise False
registry.uninstall_language("java")

# Get metadata
metadata = registry.get_language_metadata("python")
# Returns: {
#     "version": "15",  # The ABI version, because this is not a recorded install
#     "abi_version": "15",
#     "has_scanner": False,
#     "file_extensions": [".py", ".pyw"],
# }
# A recorded install also has "installed_path" and "auto_downloaded", and its
# "version" is the installed version.
```

Limits of installs and updates:

- Always pass `version` to `install_language()`. The default comes from the discovery service, which reports the fixed value `0.20.0` for every grammar, not a real release.
- `update_language()` installs that same fixed version, or nothing if it is the recorded one, so it is not a way to get a newer grammar. Call it only for a language that `install_language()` recorded; for any other it can raise `KeyError`.
- `list_installed_languages()` and `is_language_installed()` include recorded installs that have no pin. `get_parser()` does not load those.

## Architecture

The `UniversalLanguageRegistry` wraps the existing `LanguageRegistry` and adds:

1. **Explicit install/update**: `install_language()` and `update_language()` use the discovery and download services when called; `get_parser()` never uses them
2. **Metadata tracking**: Maintains a JSON file tracking installed languages and versions (the `auto_downloaded` fields are kept for older files)
3. **Version management**: `get_language_version()` reports the version of a recorded install, or the ABI version of any other grammar

## Metadata Format

The registry stores metadata in `~/.cache/treesitter-chunker/registry_metadata.json`:

```json
{
  "installed": {
    "python": {
      "version": "0.20.0",
      "path": "/path/to/python.so",
      "auto_downloaded": false
    },
    "go": {
      "version": "0.20.0", 
      "path": "/path/to/go.so",
      "auto_downloaded": true
    }
  },
  "auto_downloaded": ["go"]
}
```

## Integration Points

- **Discovery Service**: Used to find available grammars, their default version and their file extensions
- **Download Service**: Used to download and compile grammars
- **Base Registry**: Delegates language loading to the existing `LanguageRegistry`

## Error Handling

- Raises `LanguageNotFoundError` when no installed, admitted source provides a language, with the cause and the build-and-pin guidance; for BAML without its optional package it raises `BamlExtraRequiredError`
- Raises `ParserInitError` when the wheel for Python, JavaScript, TypeScript or TSX is missing or broken
- `install_language()` and `update_language()` raise `RuntimeError` if the download request fails. For other failures, such as a compile error, `install_language()` logs an error and returns `False`, and `update_language()` returns `(False, message)`
- Preserves old versions if updates fail