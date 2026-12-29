# Tree-sitter Chunker Documentation

Welcome to the Tree-sitter Chunker documentation! Tree-sitter Chunker is a powerful Python library for semantically chunking source code using Tree-sitter parsers. It intelligently splits code into meaningful units like functions, classes, and methods, making it perfect for code analysis, embeddings, and documentation generation.

## Quick Links

- **[Getting Started](getting-started.md)** - Installation and your first chunking project
- **[CLI Reference](cli-reference.md)** - Commands and options of `treesitter-chunker`
- **[API Reference](api-reference.md)** - Python API documentation
- **[REST API Security](environment_variables.md#rest-api-security)** - Required API token, root confinement, and CORS settings
- **[User Guide](user-guide.md)** - Comprehensive usage guide with plugins and performance
- **[Plugin Development](plugin-development.md)** - Create custom language plugins
- **[Configuration](configuration.md)** - Configuration files and options
- **[Performance Guide](performance-guide.md)** - Optimization strategies and benchmarking
- **[Export Formats](export-formats.md)** - JSON, JSONL, and Parquet export options
- **[Cookbook](cookbook.md)** - Practical recipes and examples
- **[Architecture](architecture.md)** - System design and internals
- **[Chunk Identity](chunk-identity.md)** - What each chunk ID means, and PostgreSQL chunks
- **[Metadata Extraction](metadata-extraction.md)** - Metadata fields added to chunks
- **[Boundary IR Spec](interface-boundary-spec.md)** - Deterministic interface boundary schema
- **[Call Resolution](call-resolution.md)** - What each mode can prove and where it has limits
- **[Boundary IR Roadmap](interface-boundary-roadmap.md)** - Sequenced implementation plan for boundary extraction
- **[Agent Interface Readiness](agent-interface-readiness.md)** - Assessment of repository readiness for external orchestrators
- **[Cross-Language Usage](cross-language-usage.md)** - Use from other programming languages
- **[Packaging & Releases](packaging.md)** - Build, tag, and publish workflow
- **[Troubleshooting](troubleshooting.md)** - Environment, import, grammar and CLI problems

### Text Processing
- **[Intelligent Fallback](intelligent_fallback.md)** - Automatic chunking method selection
- **[Token Limits](token_limits.md)** - LLM-aware token limit handling
- **[Markdown Processor](markdown_processor.md)** - Markdown document chunking
- **[Config Processor](config_processor.md)** - Configuration file chunking
- **[Log Processor](log_processor.md)** - Log file analysis and chunking

### Graph & Database Export
- **[GraphML Export](graphml_export.md)** - Detailed GraphML export walkthrough
- **Export Formats** - See [Export Formats](export-formats.md) for JSON/JSONL/Parquet and Neo4j integration

### Language Support
- **[Language Coverage](language-coverage.md)** - Load and extraction results per language
- **[Grammar Discovery](grammar_discovery.md)** - Automatic grammar discovery from GitHub
- **[Grammar Management](grammar_management.md)** - Maintainer and CLI workflows for grammar health
- **[Zero-Config API](zero_config_api.md)** - Registry-backed detection and fallback API

## What is Tree-sitter Chunker?

Tree-sitter Chunker leverages the power of Tree-sitter parsers to understand code structure and extract semantic chunks. Unlike simple line-based splitting, it:

- ✨ **Understands Code Structure** - Extracts functions, classes, methods based on AST
- 🚀 **High Performance** - Efficient parser caching and pooling
- 🔧 **Language Agnostic** - Supports Python, JavaScript, TypeScript, Go, Java, Rust, C, C++ and [many more](language-coverage.md)
- 🧩 **Extensible** - Easy to add new languages and chunk types
- 🔒 **Thread Safe** - Designed for concurrent processing
- 📦 **Zero Config** - Works out of the box with sensible defaults

## Quick Example

```python
from chunker import chunk_file

# Chunk a Python file
chunks = chunk_file("example.py", "python")

# Process results
for chunk in chunks:
    print(f"{chunk.node_type} at lines {chunk.start_line}-{chunk.end_line}")
    print(f"  {chunk.content.split(chr(10))[0]}...")
```

## Features

### 🎯 Semantic Chunking
Extract meaningful code units:
- Functions and methods
- Classes and structures
- Nested contexts preserved
- Accurate line and byte positions
- Per-language extraction results in the [language coverage report](language-coverage.md)

### 🏎️ Performance Optimized
Built for speed and efficiency:
- **AST Caching**: Reuse chunk lists through a SQLite cache
- **Parallel Processing**: Process directories with multiple workers
- **Streaming Support**: Yield chunks lazily while retaining the syntax tree
- **Parser Reuse**: Thread-owned defaults and explicit exclusive leases
- **Concurrent Processing**: Separate parsers for concurrent workers

### 🛠️ Developer Friendly
Simple API with powerful capabilities:
- **Plugin System**: Easy language extensibility
- **Multiple Export Formats**: JSON, JSONL, Parquet
- **Rich Configuration**: TOML/YAML/JSON config files
- **Comprehensive CLI**: Batch processing, filtering, progress tracking
- **Detailed Documentation**: API reference, guides, and examples

### 🌐 Multi-Language Support
The pinned language pack has 371 grammars, and 370 of them load. Chunk extraction is verified for 30 languages (28 in 8.0.0), including Python, JavaScript, TypeScript, Go, Java, Rust, C and C++. A grammar that loads does not guarantee useful chunks: see the [language coverage report](language-coverage.md).

Versions after 8.0.0 chunk PostgreSQL files by statement if you name the language `postgres`. BAML needs the optional `baml` extra.

## Installation

Requires Python 3.14 or newer. On Linux, the supported wheels need glibc 2.34 or newer.

```bash
# Install from PyPI (recommended)
pip install treesitter-chunker

# With visualization tools (requires graphviz)
pip install "treesitter-chunker[viz]"

# With the BAML grammar
pip install "treesitter-chunker[baml]"

# With the PL/pgSQL grammar for PostgreSQL files (versions after 8.0.0)
pip install "treesitter-chunker[postgres]"

# With all other optional dependencies, including the development tools
pip install "treesitter-chunker[all]"
```

The main wheel is universal Python. Python and JavaScript grammars are installed
with it; in versions after 8.0.0, TypeScript and TSX grammars are too. For other
languages the pinned language pack downloads parser libraries on first use and
caches them by version and platform.
For offline use, run `treesitter-chunker setup prewarm --deadline 600` while online;
see [packaging](packaging.md) for platform limits and parser integrity.

### Development Installation

If you want to contribute or need the latest development version:

```bash
# Clone the repository
git clone https://github.com/Consiliency/treesitter-chunker.git
cd treesitter-chunker

# Install the reviewed parser/runtime pairing and development dependencies
uv sync --locked --all-extras

# Prefetch the grammars needed by your work while online
uv run --locked python -c "import tree_sitter_language_pack as p; p.prefetch(['rust', 'go'])"

# Verify installation
uv run --locked python -c "from chunker.parser import list_languages; print(list_languages())"
```

## Use Cases

### 📊 Code Embeddings
Generate embeddings for semantic code search:
```python
chunks = chunk_file("module.py", "python")
embeddings = [generate_embedding(chunk.content) for chunk in chunks]
```

### 📝 Documentation Generation
Extract functions with docstrings:
```python
for chunk in chunks:
    if chunk.node_type == "function_definition":
        # Extract and process docstring
        generate_docs(chunk)
```

### 🔍 Code Analysis
Analyze code structure and complexity:
```python
functions = [c for c in chunks if "function" in c.node_type]
large_functions = [f for f in functions if f.end_line - f.start_line > 50]
```

### 🤖 AI/ML Applications
Prepare code for language models:
```python
# Create training data
for chunk in chunks:
    context = f"{chunk.node_type} in {chunk.parent_context or 'module'}"
    training_data.append({"code": chunk.content, "context": context})
```

## Documentation Overview

### For New Users

1. Start with **[Getting Started](getting-started.md)** to install and run your first example
2. Follow the tutorial to build practical tools
3. Check the **[Quick Reference Card](getting-started.md#quick-reference-card)**

### For Developers

1. Read the **[User Guide](user-guide.md)** for comprehensive coverage
2. Explore the **[API Reference](api-reference.md)** for detailed function documentation
3. Check the **[Cookbook](cookbook.md)** for ready-to-use solutions

### For Contributors

1. Study the **[Architecture](architecture.md)** document
2. Review the **[Boundary IR spec](interface-boundary-spec.md)** and **[roadmap](interface-boundary-roadmap.md)** for interface extraction contracts
3. Understand the plugin system and extension points
4. Review the **[troubleshooting guide](troubleshooting.md)**
5. Use **[Packaging & Releases](packaging.md)** plus `docs/development/RELEASE_CHECKLIST.md` for maintainership and release tasks

## Common Tasks

### List Available Languages
```python
from chunker.parser import list_languages
print(list_languages())
# Returns the available safe language names from the pinned parser stack.
```

### Get Language Information
```python
from chunker.parser import get_language_info
info = get_language_info("python")
print(f"ABI Version: {info.version}")
print(f"Node types: {info.node_types_count}")
```

### Handle Errors Gracefully
```python
from chunker import chunk_file
from chunker.exceptions import LanguageNotFoundError

try:
    chunks = chunk_file("file.xyz", "xyz")
except FileNotFoundError as e:
    print(f"File not found: {e}")
except LanguageNotFoundError as e:
    print(f"Language not supported: {e}")
```

### Process Multiple Files
```python
from concurrent.futures import ThreadPoolExecutor

from chunker import chunk_file

def process_files(file_list, language):
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = executor.map(lambda f: chunk_file(f, language), file_list)
        return list(results)
```

## Capabilities Overview

### 🔌 Plugin Architecture
- Dynamic plugin discovery and loading
- Abstract base class for custom languages
- Configuration management per plugin
- Plugins run through `PluginManager.chunk_file()`; top-level `chunk_file()` and the CLI do not use them

### ⚡ Performance Enhancements
- **AST Caching** (repeated files)
- **Parallel Processing**: `chunk_files_parallel()` / `chunk_directory_parallel()` in `chunker.parallel`
- **Streaming API**: `chunk_file_streaming()` yields chunks one by one, but still parses the whole file

### 📤 Export Formats
- **JSON / JSONL** with optional gzip compression
- **Parquet** with compression and partitioning (see [Export Formats](export-formats.md))

### 🎛️ Configuration
- TOML `.chunkerrc` for CLI filters; separate TOML/YAML/JSON plugin settings

### 🖥️ CLI
- `treesitter-chunker`, or `tsc` for short (see [CLI Reference](cli-reference.md))
- Batch processing, filters, progress, JSON/JSONL output and language detection

## Performance Tips

1. **Enable Caching**: Use an explicit `ASTCache` with `chunk_file()`; the parallel helpers [cache by default](performance-guide.md#ast-caching)
2. **Parallel Processing**: Use `chunk_files_parallel()` for multiple files
3. **Stream Large Files**: Use `chunk_file_streaming()` to avoid holding all chunks in memory; its chunks [can differ](performance-guide.md#streaming-large-files) from those of `chunk_file()`
4. **Optimize Workers**: Set `num_workers` for Python process helpers; measure the workload
5. **Choose Right Export**: Parquet for analytics, JSONL for streaming

## Community

### Getting Help

- Check the **[Troubleshooting Guide](troubleshooting.md)**
- Review **[Common Issues](user-guide.md#troubleshooting)**
- Enable debug logging for detailed information

### Contributing

We welcome contributions! See [CONTRIBUTING.md](https://github.com/Consiliency/treesitter-chunker/blob/main/CONTRIBUTING.md) for setup and checks. Areas of interest:

- Adding new language support
- Performance optimizations
- Documentation improvements
- Bug fixes and tests

### Roadmap

Current and planned work is tracked in the [issues](https://github.com/Consiliency/treesitter-chunker/issues).

## License

Tree-sitter Chunker is open source software. See the LICENSE file for details.

## Acknowledgments

Built on top of the excellent [Tree-sitter](https://tree-sitter.github.io/) parsing library.

---

*Happy chunking!* 🚀
