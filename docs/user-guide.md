# Tree-sitter Chunker User Guide

## Table of Contents

1. [Introduction](#introduction)
2. [Installation](#installation)
3. [Core Concepts](#core-concepts)
4. [Basic Usage](#basic-usage)
5. [Supported Languages](#supported-languages)
6. [Working with Chunks](#working-with-chunks)
7. [Advanced Features](#advanced-features)
8. [Integration Patterns](#integration-patterns)
9. [Plugin System](#plugin-system)
10. [Performance Features](#performance-features)
11. [Export Formats](#export-formats)
12. [Performance Best Practices](#performance-best-practices)
13. [Configuration](#configuration)
14. [Troubleshooting](#troubleshooting)

## Introduction

Tree-sitter Chunker is a powerful library for semantically chunking source code using Tree-sitter parsers. It provides intelligent code splitting that understands syntax and structure, making it ideal for code analysis, documentation generation, and AI/LLM applications.

### Key Features

- **Dynamic Language Discovery**: Lists the languages of the installed grammar packages
- **Efficient Parser Management**: LRU caching and pooling for optimal performance
- **Thread-Safe Operation**: Designed for concurrent processing
- **Rich Error Handling**: Comprehensive exception hierarchy with recovery suggestions
- **Semantic Understanding**: Extracts meaningful code units (functions, classes, methods)
- **Context Preservation**: Maintains parent-child relationships for nested structures

### When to Use Tree-sitter Chunker

Tree-sitter Chunker is ideal for:

- **Code Embedding Generation**: Create embeddings for semantic code search
- **LLM Context Windows**: Split code intelligently for language model processing
- **Documentation Generation**: Extract functions and classes with metadata
- **Code Analysis**: Analyze code structure, complexity, and patterns
- **Code Navigation**: Build code maps and understand project structure
- **Refactoring Tools**: Identify and process code units programmatically

## Installation

### Prerequisites

- Python 3.14 or higher (published 6.0.0 also supports 3.11). Python 3.12 and
  3.13 are no longer supported from 7.0.0 (treesitter-chunker#599).
- ~~uv package manager (recommended) or pip~~ **pip is sufficient for PyPI installation**
- ~~C compiler (for building tree-sitter grammars)~~ **No longer required for basic usage**, except, in versions after 8.0.0, on [platforms without a TypeScript grammar wheel](packaging.md#parser-artifact-integrity-and-offline-custody)
- ~~Git (for fetching grammar repositories)~~ **No longer required for basic usage!**

### Install from PyPI (Recommended)

The easiest way to get started is to install the pre-built package from PyPI:

```bash
# Install the latest stable version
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

The main wheel is pure Python. The Python and JavaScript grammars are installed with it;
in versions after 8.0.0, the TypeScript and TSX grammars are too. The pinned grammar
pack supplies the other parsers and may download them on first use. To fetch them
beforehand, run `treesitter-chunker setup prewarm`; see
[packaging](packaging.md#prewarm-a-slow-or-offline-installation).

### Development Installation

If you want to contribute or need the latest development version:

```bash
# Clone the repository
git clone https://github.com/Consiliency/treesitter-chunker.git
cd treesitter-chunker

# Install the locked project environment
uv sync --locked --all-extras
```

### Verify Installation

```python
from chunker.parser import list_languages, get_language_info

# Check available languages
languages = list_languages()
print(f"Available languages: {languages}")

# Get language details
info = get_language_info("python")
print(f"Grammar metadata version: {info.version}")
print(f"Node types: {info.node_types_count}")
```

## Core Concepts

### Languages and Grammars

Tree-sitter uses grammar files to understand language syntax. Each language has:
- A grammar definition that describes syntax rules
- A parser that builds Abstract Syntax Trees (AST)
- Node types that represent different code constructs

### Code Chunks

A chunk is a semantic unit of code with:
- **Content**: The actual source code
- **Metadata**: Location, type, and context information
- **Relationships**: Parent-child relationships for nested structures

### Parser Management

The library uses several optimization strategies:
- **Per-thread parsers**: `get_parser()` keeps one parser per thread and language
- **Caching and pooling**: `acquire_parser()` leases parsers from a cache and a pool for exclusive use
- **Lazy Loading**: Languages are loaded only when needed

## Basic Usage

### Command Line Interface

```bash
# Basic chunking
treesitter-chunker chunk example.py -l python

# Output as JSON
treesitter-chunker chunk src/main.rs -l rust --json

# Process JavaScript file
treesitter-chunker chunk app.js -l javascript

# Generate Boundary IR
treesitter-chunker boundary src/ --lang python --output boundary.json

# Include observability timings or stop on the first extraction failure
treesitter-chunker boundary src/ --lang python --include-timings
treesitter-chunker boundary src/ --lang python --fail-fast
```

See the [CLI Reference](cli-reference.md) for the other commands and options.

### Python API - Simple

```python
from chunker import chunk_file

# Chunk a Python file
chunks = chunk_file("example.py", "python")

# Process chunks
for chunk in chunks:
    print(f"{chunk.node_type} at lines {chunk.start_line}-{chunk.end_line}")
    if chunk.parent_context:
        print(f"  Parent: {chunk.parent_context}")
    print(f"  Preview: {chunk.content.split(chr(10))[0]}...")
```

### Boundary IR

```python
from chunker import extract_boundary_ir
from chunker.boundary import dumps_boundary_ir

ir = extract_boundary_ir("src/", language="python")
json_text = dumps_boundary_ir(ir)

observed_ir = extract_boundary_ir(
    "src/",
    language="python",
    include_timings=True,
)
```

Syntax-only Boundary IR uses `schema_version == "3.0"`; optional semantic
resolvers select `"3.1"`. Syntax call edges preserve every recognized call site
with an exact source reference, byte/line location and stable `call_site_id`;
their top-level `file` matches `metadata.file`. Repeated and self-resolved calls
therefore remain visible and may increase derived counts and clustering weights.
Python and JS/TS member references require a proven receiver in the default graph.
In Python, an import statement inside a function or class gives an unresolved
`imports` edge, and a module-level import gives none. In JS/TS, module-level
imports are `import_statement` nodes. In other languages, chains joined by `.`, `::` or `->` keep
their literal spelling as unresolved targets. Bare-name matches can still point
to an unrelated symbol. Re-extract stored graphs and recompute derived counts
and parity digests. Boundary cache version 4 uses the `boundary:v4:` key
namespace and rebuilds older records on the first run. See the [Boundary IR specification](interface-boundary-spec.md)
for schema and package identity migration requirements. The top-level `chunker.extract_boundary_ir`
export matches `chunker.boundary.extract_boundary_ir`, and
`treesitter-chunker boundary <path> --lang <language>` writes canonical JSON to
stdout unless `--output` is provided.

### Python API - Advanced

```python
from chunker.parser import acquire_parser

# Lease a parser for exclusive use; the end of the block releases it
with acquire_parser("python") as parser:
    with open("example.py", "rb") as f:
        tree = parser.parse(f.read())

    # Process the AST
    root = tree.root_node
    print(f"Root type: {root.type}")
    print(f"Children: {root.child_count}")
```

## Supported Languages

`list_languages()` names every available language. The sections below show the
main node types that `chunk_file()` extracts for five of them. See
[language coverage](language-coverage.md) for the others.

Versions after 8.0.0 chunk PostgreSQL files by statement if you name the
language: `chunk_file("schema.sql", "postgres")`. See
[PostgreSQL chunks](chunk-identity.md#postgresql).

### Python
```python
# Extracted node types:
# - function_definition (functions and methods)
# - class_definition (classes)
# - decorated_definition (a decorated function or class; the definition inside is also a chunk)
# - lambda (lambda expressions)

class Calculator:  # class_definition
    def add(self, a, b):  # function_definition
        return a + b
    
def main():  # function_definition
    calc = Calculator()
```

### JavaScript
```javascript
// Extracted node types:
// - function_declaration
// - class_declaration
// - method_definition
// - arrow_function, function_expression, generator_function_declaration
// - variable_declarator
// - import_statement, export_statement

class Component {  // class_declaration
    render() {  // method_definition
        return null;
    }
}

const handler = () => {  // variable_declarator that contains an arrow_function
    console.log("clicked");
};
```

### Rust
```rust
// Extracted node types:
// - function_item
// - impl_item
// - struct_item
// - trait_item
// - enum_item, union_item
// - mod_item, foreign_mod_item
// - const_item, static_item, type_item
// - macro_definition

struct Data {  // struct_item
    value: i32,
}

impl Data {  // impl_item
    fn new() -> Self {  // function_item
        Data { value: 0 }
    }
}
```

### C/C++
```cpp
// C extracts: function_definition, struct_specifier, union_specifier,
//   enum_specifier, type_definition
// C++ adds: class_specifier, method_declaration, field_declaration,
//   namespace_definition, template_declaration

class Widget {  // class_specifier (C++ only)
public:
    void update();  // method_declaration
};

int process_data(int* data) {  // function_definition
    return data[0];
}
```

## Working with Chunks

### Understanding CodeChunk

```python
from chunker import CodeChunk

# Example chunk structure
chunk = CodeChunk(
    language="python",
    file_path="/path/to/file.py",
    node_type="function_definition",
    start_line=10,
    end_line=15,
    byte_start=234,
    byte_end=456,
    parent_context="class_definition",
    content="def add(self, a, b):\n    return a + b"
)

# Access properties
print(f"Function spans {chunk.end_line - chunk.start_line + 1} lines")
print(f"Belongs to: {chunk.parent_context}")
print(f"Size: {chunk.byte_end - chunk.byte_start} bytes")
```

### Filtering and Grouping

```python
from collections import defaultdict
from chunker import chunk_file

chunks = chunk_file("example.py", "python")

# Group by type
by_type = defaultdict(list)
for chunk in chunks:
    by_type[chunk.node_type].append(chunk)

def enclosing_definition(chunk):
    """Return the definition around a chunk, such as "class_definition:MyClass"."""
    route = [
        part for part in chunk.qualified_route[:-1]
        if not part.startswith("decorated_definition:")
    ]
    return route[-1] if route else ""

# Python methods are function_definition chunks inside a class
methods = [
    c for c in by_type["function_definition"]
    if enclosing_definition(c).startswith("class_definition:")
]

print(f"Functions: {len(by_type['function_definition']) - len(methods)}")
print(f"Classes: {len(by_type['class_definition'])}")
print(f"Methods: {len(methods)}")

# Find large functions
large_functions = [
    c for c in chunks 
    if c.node_type == "function_definition" 
    and (c.end_line - c.start_line) > 50
]

# Get methods of a specific class
class_methods = [
    c for c in methods
    if enclosing_definition(c) == "class_definition:MyClass"
]
```

### Analyzing Code Structure

```python
from chunker import chunk_file

def analyze_file_structure(file_path, language):
    """Analyze the structure of a code file."""
    chunks = chunk_file(file_path, language)
    
    # Build hierarchy
    top_level = [c for c in chunks if not c.parent_context]
    nested = [c for c in chunks if c.parent_context]
    
    print(f"File: {file_path}")
    print(f"Total chunks: {len(chunks)}")
    print(f"Top-level: {len(top_level)}")
    print(f"Nested: {len(nested)}")
    
    # Complexity metrics
    sizes = [(c.end_line - c.start_line + 1) for c in chunks]
    if sizes:
        print(f"Average size: {sum(sizes) / len(sizes):.1f} lines")
        print(f"Largest: {max(sizes)} lines")
        print(f"Smallest: {min(sizes)} lines")
    
    return chunks
```

## Advanced Features

### Working with the Language Registry

```python
from chunker.parser import get_language_info, get_parser, list_languages

# Discover all languages; this does not load their grammars
languages = list_languages()
print(f"{len(languages)} languages")

# Load one grammar and read its details
info = get_language_info("python")
print(f"Version: {info.version}")
print(f"Node types: {info.node_types_count}")

# Check specific language
if "python" in languages:
    parser = get_parser("python")
```

### Custom Parser Configuration

```python
from tree_sitter import Range
from chunker.parser import get_parser, ParserConfig

source = b"def hello():\n    return 1\n"
config = ParserConfig(included_ranges=[Range(
    start_point=(0, 0), end_point=(2, 0),
    start_byte=0, end_byte=len(source)
)])
parser = get_parser("python", config)
print(parser.parse(source).root_node)
```

Ranges require both byte offsets and corresponding points in the original
source. This example selects a complete function. On pinned Tree-sitter 0.26.1,
explicit `timeout_ms` values (including zero) raise `ParserConfigError`;
omit the option. Non-`None` `logger` values also raise that error. Configure
Python application logging separately; this parser supplies no parse deadline.

### Concurrent Processing

```python
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from chunker import chunk_file

def process_directory(directory, language, pattern, max_workers=4):
    """Process all matching files in directory concurrently."""
    files = list(Path(directory).rglob(pattern))
    
    def process_file(file_path):
        try:
            return chunk_file(file_path, language)
        except Exception as e:
            print(f"Error in {file_path}: {e}")
            return []
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all files
        futures = {executor.submit(process_file, f): f for f in files}
        
        # Collect results
        all_chunks = []
        for future in futures:
            chunks = future.result()
            all_chunks.extend(chunks)
    
    return all_chunks

# Process entire codebase
chunks = process_directory("src", "python", "*.py", max_workers=8)
```

### Cache Management

Parser-cache statistics are internal. Use measured runs in the
[Performance Guide](performance-guide.md#benchmarking), rather than private
`_factory` globals. `clear_cache()` clears parser state, not the SQLite chunk cache.

## Integration Patterns

### Integration with Embedding Systems

```python
from chunker import chunk_file
import numpy as np

def create_code_embeddings(file_path, language, embedding_model):
    """Generate embeddings for code chunks."""
    chunks = chunk_file(file_path, language)
    
    embeddings = []
    for chunk in chunks:
        # Prepare text for embedding
        context = f"File: {chunk.file_path}\n"
        context += f"Type: {chunk.node_type}\n"
        if chunk.parent_context:
            context += f"Parent: {chunk.parent_context}\n"
        context += f"Lines: {chunk.start_line}-{chunk.end_line}\n\n"
        context += chunk.content
        
        # Generate embedding (example with sentence-transformers)
        embedding = embedding_model.encode(context)
        
        embeddings.append({
            "chunk_id": chunk.chunk_id,
            "metadata": {
                "type": chunk.node_type,
                "parent": chunk.parent_context,
                "lines": (chunk.start_line, chunk.end_line)
            },
            "embedding": embedding,
            "content": chunk.content
        })
    
    return embeddings

# Search function
def semantic_search(query, embeddings, embedding_model, top_k=5):
    """Search for relevant code chunks."""
    query_embedding = embedding_model.encode(query)
    
    # Calculate similarities
    similarities = []
    for item in embeddings:
        similarity = np.dot(query_embedding, item["embedding"])
        similarities.append((similarity, item))
    
    # Return top results
    similarities.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in similarities[:top_k]]
```

### Documentation Generation

```python
import ast
from chunker import chunk_file

def extract_docstrings(project_path, output_file):
    """Extract all docstrings from Python project."""
    from pathlib import Path
    
    documentation = []
    
    for py_file in Path(project_path).rglob("*.py"):
        chunks = chunk_file(py_file, "python")
        
        for chunk in chunks:
            if chunk.node_type in ["function_definition", "class_definition"]:
                try:
                    # Parse chunk to extract docstring
                    tree = ast.parse(chunk.content)
                    if tree.body:
                        node = tree.body[0]
                        docstring = ast.get_docstring(node)
                        
                        if docstring:
                            documentation.append({
                                "type": chunk.node_type,
                                "name": node.name,
                                "file": str(py_file),
                                "line": chunk.start_line,
                                "docstring": docstring,
                                "signature": chunk.content.split('\n')[0]
                            })
                except:
                    continue
    
    # Generate markdown documentation
    with open(output_file, "w") as f:
        f.write("# API Documentation\n\n")
        
        # Group by file
        by_file = {}
        for doc in documentation:
            by_file.setdefault(doc["file"], []).append(doc)
        
        for file, docs in sorted(by_file.items()):
            f.write(f"## {file}\n\n")
            for doc in docs:
                f.write(f"### {doc['name']}\n")
                f.write(f"*{doc['type']} at line {doc['line']}*\n\n")
                f.write(f"```python\n{doc['signature']}\n```\n\n")
                f.write(f"{doc['docstring']}\n\n")
```

### Code Quality Analysis

```python
from chunker import chunk_file
import re

def analyze_code_quality(file_path, language):
    """Analyze code quality metrics."""
    chunks = chunk_file(file_path, language)
    
    issues = []
    
    for chunk in chunks:
        # Check function length
        lines = chunk.end_line - chunk.start_line + 1
        if chunk.node_type == "function_definition" and lines > 50:
            issues.append({
                "type": "long_function",
                "severity": "warning" if lines < 100 else "error",
                "location": f"{chunk.file_path}:{chunk.start_line}",
                "message": f"Function is {lines} lines long (recommended: <50)",
                "chunk": chunk
            })
        
        # Check complexity (simple heuristic based on nesting)
        max_indent = 0
        for line in chunk.content.split('\n'):
            if line.strip():
                indent = len(line) - len(line.lstrip())
                max_indent = max(max_indent, indent)
        
        if max_indent > 20:  # 5 levels of nesting (4 spaces each)
            issues.append({
                "type": "high_complexity",
                "severity": "warning",
                "location": f"{chunk.file_path}:{chunk.start_line}",
                "message": f"High nesting level detected",
                "chunk": chunk
            })
        
        # Check naming conventions (Python example)
        if language == "python" and chunk.node_type == "function_definition":
            # Extract function name
            match = re.match(r'def\s+(\w+)', chunk.content)
            if match:
                func_name = match.group(1)
                if not re.match(r'^[a-z_][a-z0-9_]*$', func_name):
                    issues.append({
                        "type": "naming_convention",
                        "severity": "info",
                        "location": f"{chunk.file_path}:{chunk.start_line}",
                        "message": f"Function '{func_name}' doesn't follow snake_case",
                        "chunk": chunk
                    })
    
    return issues

# Generate report
def generate_quality_report(directory, language, pattern):
    """Generate code quality report for matching files in directory."""
    from pathlib import Path
    
    all_issues = []
    for file in Path(directory).rglob(pattern):
        issues = analyze_code_quality(file, language)
        all_issues.extend(issues)
    
    # Summary
    by_type = {}
    by_severity = {}
    for issue in all_issues:
        by_type[issue["type"]] = by_type.get(issue["type"], 0) + 1
        by_severity[issue["severity"]] = by_severity.get(issue["severity"], 0) + 1
    
    print("Code Quality Report")
    print("=" * 50)
    print(f"Total issues: {len(all_issues)}")
    print("\nBy type:")
    for type, count in by_type.items():
        print(f"  {type}: {count}")
    print("\nBy severity:")
    for severity, count in by_severity.items():
        print(f"  {severity}: {count}")
    
    return all_issues
```

## Plugin System

### Using Built-in Plugins

Built-in plugins include Python, JavaScript, Rust, C and C++, among others.
Inspect the manager's registered languages rather than relying on a fixed list:

```python
from pathlib import Path
from chunker.plugin_manager import get_plugin_manager

# Load built-in plugins
manager = get_plugin_manager()  # Built-ins are already loaded

# List available plugins
print(manager.registry.list_languages())
# Output depends on the registered plugins

# Chunk files using plugins
chunks = manager.chunk_file(Path("example.py"), "python")
```

### Plugin Configuration

Configure plugins through configuration files or programmatically, then pass the
configuration to the plugin manager. `chunk_file()` does not read it:

```python
from pathlib import Path
from chunker import ChunkerConfig, PluginConfig, get_plugin_manager

# Configure programmatically
config = ChunkerConfig()
config.set_plugin_config("python", PluginConfig(
    chunk_types={"function_definition", "class_definition"},
    min_chunk_size=5,  # lines
    max_chunk_size=300,
))

# Or load the configuration from a file:
# config = ChunkerConfig("chunker.config.toml")

chunks = get_plugin_manager().chunk_file(
    Path("example.py"), "python", config=config.get_plugin_config("python")
)
```

See [Plugin Configuration](configuration.md#plugin-configuration) for the file
format and all settings.

### Loading Custom Plugins

```python
from pathlib import Path
from chunker.plugin_manager import get_plugin_manager

# Load plugins from a directory
manager = get_plugin_manager()
manager.load_plugins_from_directory(Path("~/.chunker/plugins").expanduser())

# Or register a plugin class directly
from my_plugin import SwiftPlugin
manager.registry.register(SwiftPlugin)
```

## Performance Features

### AST Caching

`ASTCache` stores chunk lists in SQLite. Direct `chunk_file()` does not consult
it automatically. The parallel functions below do by default, in
`~/.cache/treesitter-chunker/ast_cache.db`; pass `use_cache=False` to turn this
off or `cache_dir=` to choose another folder. See
[Performance Guide](performance-guide.md#ast-caching) for an explicit cache
example and invalidation limits.

### Parallel File Processing

```python
from chunker.parallel import chunk_files_parallel, chunk_directory_parallel

if __name__ == "__main__":
    results = chunk_files_parallel(
        ["example.py"], "python", num_workers=2, use_cache=False
    )
    directory_results = chunk_directory_parallel(
        "src/", "python", extensions=[".py"], num_workers=2, use_cache=False
    )
    for path, chunks in directory_results.items():
        print(path, len(chunks))
```

These are process-pool APIs. Results have `Path` keys; `num_workers` controls
worker count. They do not accept `max_workers`, `pattern` or `show_progress`.

### Streaming Large Files

```python
from chunker import chunk_file_streaming

for chunk in chunk_file_streaming("example.py", "python"):
    print(chunk.node_type, chunk.start_line, chunk.end_line)
```

Streaming yields chunks lazily but still parses a complete syntax tree. It
cannot promise files larger than available memory will fit. For `postgres`
and R Markdown files, all chunks are built before the first one is yielded. See
[performance](performance-guide.md) for extraction parity and measurement.

## Export Formats

### JSON Export

Export chunks to JSON with different schema types:

```python
from chunker.core import chunk_file
from chunker.export.json_export import JSONExporter
from chunker.export.formatters import SchemaType

# Get chunks
chunks = chunk_file("example.py", "python")

# Export with flat schema (default)
exporter = JSONExporter(schema_type=SchemaType.FLAT)
exporter.export(chunks, "output.json", indent=2)

# Export with nested schema (preserves hierarchy)
exporter = JSONExporter(schema_type=SchemaType.NESTED)
exporter.export(chunks, "output_nested.json")

# Export with compression; this writes output.json.gz
exporter.export(chunks, "output.json", compress=True)
```

### JSONL Export

JSON Lines format is ideal for streaming and large datasets:

```python
from chunker.export.json_export import JSONLExporter

# Export to JSONL
exporter = JSONLExporter()
exporter.export(chunks, "output.jsonl")

# Stream export for large datasets
from chunker.streaming import chunk_file_streaming

def chunk_generator():
    for chunk in chunk_file_streaming("huge_file.py", "python"):
        yield chunk

exporter.stream_export(chunk_generator(), "large_output.jsonl")
```

### Parquet Export

Parquet format is excellent for analytics and data science workflows:

```python
from chunker.exporters import ParquetExporter

# Basic export
exporter = ParquetExporter()
exporter.export(chunks, "output.parquet")

# Export with custom columns and compression
exporter = ParquetExporter(
    columns=["language", "file_path", "node_type", "content"],
    compression="snappy"  # Options: snappy, gzip, brotli, lz4, zstd
)
exporter.export(chunks, "output.parquet")

# Export with partitioning for large datasets
ParquetExporter(partition_by=["language", "node_type"]).export(
    chunks, "output_dir/"
)

# Stream export for memory efficiency
# Leave out `columns` here: the stream always writes all columns
from chunker.parallel import chunk_directory_parallel

def process_directory(directory):
    results = chunk_directory_parallel(directory, "python", use_cache=False)
    for file_path, file_chunks in results.items():
        for chunk in file_chunks:
            yield chunk

if __name__ == "__main__":
    ParquetExporter().export_streaming(
        process_directory("large_codebase/"),
        "streaming_output.parquet",
        batch_size=1000
    )
```

### Export Format Comparison

| Format | Best For | Compression | Streaming | Schema Support |
|--------|----------|-------------|-----------|----------------|
| JSON | Human-readable, small datasets | Optional | No | Flexible |
| JSONL | Streaming, logs, APIs | Optional | Yes | Per-line |
| Parquet | Analytics, big data | Built-in | Yes | Typed |

### Custom Export Example

```python
from datetime import datetime
# Export chunks with filtering and transformation
from chunker.parallel import chunk_directory_parallel
from chunker.export.json_export import JSONLExporter

if __name__ == "__main__":
    # Process a project
    results = chunk_directory_parallel("myproject/", "python", use_cache=False)

    # Filter and transform chunks
    processed_chunks = []
    for file_path, chunks in results.items():
        for chunk in chunks:
            # Only export functions and classes
            if chunk.node_type in ["function_definition", "class_definition"]:
                # Add custom metadata
                chunk.metadata = {
                    **(chunk.metadata or {}),
                    "project": "myproject",
                    "version": "1.0.0",
                    "extracted_at": datetime.now().isoformat()
                }
                processed_chunks.append(chunk)

    # JSON and JSONL keep chunk.metadata; Parquet has fixed columns without it
    JSONLExporter().export(processed_chunks, "myproject.jsonl")
```

## Performance Best Practices

### 1. Reuse Parsers

```python
from chunker import chunk_file
from chunker.parser import get_parser

# Good - parser reused automatically
for file in files:
    chunks = chunk_file(file, "python")

# Also good - manual control; use this parser only in the current thread
parser = get_parser("python")
for file in files:
    # Use same parser for multiple files
    with open(file, 'rb') as f:
        tree = parser.parse(f.read())
```

### 2. Process in Parallel

```python
from concurrent.futures import ThreadPoolExecutor
from chunker import chunk_file

# Process multiple files concurrently
with ThreadPoolExecutor(max_workers=8) as executor:
    futures = [executor.submit(chunk_file, f, "python") for f in files]
    results = [f.result() for f in futures]
```

### 3. Cache and large-file limits

Parser reuse and SQLite chunk caching are different mechanisms. Environment
variables such as `CHUNKER_CACHE_SIZE` and `CHUNKER_POOL_SIZE` do not configure
the public parser factory. Use the documented APIs and measure your workload;
see [performance](performance-guide.md).

Use lazy chunk iteration to avoid retaining every chunk. It still builds a
whole tree, and arbitrary byte ranges are not guaranteed to preserve syntax.
`ParserConfig.included_ranges` requires Tree-sitter `Range` objects, not tuples.

## Configuration

### Environment Variables

See [Environment Variables](environment_variables.md) for actual consumers.
`CHUNKER_LOG_LEVEL`, `CHUNKER_CACHE_SIZE` and `CHUNKER_POOL_SIZE` are not global
controls for core chunking. Configure Python logging in your application.

### Programmatic Configuration

```python
import logging
from chunker.parser import ParserConfig

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Configure parser; application logging is independent of ParserConfig
config = ParserConfig()
```

## Troubleshooting

### Common Issues and Solutions

#### Language Not Found

```python
from chunker import chunk_file
from chunker.parser import list_languages
from chunker.exceptions import LanguageNotFoundError

try:
    chunks = chunk_file("file.xyz", "xyz")
except LanguageNotFoundError as e:
    print(f"Error: {e}")
    available = list_languages()
    print(f"Available languages: {', '.join(available)}")
    # Suggestion: Use one of these names
```

#### Grammar Download Failed

`LanguageNotFoundError` for a language that `list_languages()` names can mean
that its grammar could not be downloaded, for example offline or when the
download took longer than 60 seconds. Fetch the grammars while online, then retry:

```bash
treesitter-chunker setup prewarm --deadline 600
```

#### Parser Version Mismatch

```bash
# Error: Failed to initialize parser for 'python': Required
# tree-sitter-python==0.25.0 could not be loaded: Incompatible Language version ...

# Solution in a source checkout: restore the locked stack
uv sync --locked --all-extras
```

#### Empty Results

```python
# Debug why no chunks are returned
import logging
from chunker import chunk_file
from chunker.parser import get_parser
logging.basicConfig(level=logging.DEBUG)

chunks = chunk_file("file.py", "python")
if not chunks:
    # Check if file has supported node types
    parser = get_parser("python")
    with open("file.py", "rb") as f:
        tree = parser.parse(f.read())
    
    # Inspect AST
    def print_tree(node, indent=0):
        print("  " * indent + node.type)
        for child in node.children:
            print_tree(child, indent + 1)
    
    print_tree(tree.root_node)
```

### Debug Information

```python
import logging
from chunker import list_languages

print("Registered languages:", list_languages())
logging.basicConfig(level=logging.DEBUG)
```

### Getting Help

When reporting issues:

1. **Version Information**:
   ```python
   import sys
   import tree_sitter
   print(f"Python: {sys.version}")
   print(f"Tree-sitter: {tree_sitter.__version__}")
   ```

2. **Minimal Example**:
   ```python
   from chunker import chunk_file
   chunks = chunk_file("problem_file.py", "python")
   ```

3. **Error Traceback**: Include the full error message

4. **Environment**: OS, Python version, installation method

## See Also

- [API Reference](api-reference.md) - Complete API documentation
- [Plugin Development](plugin-development.md) - Creating custom language plugins
- [Configuration](configuration.md) - Configuration file reference
- [Performance Guide](performance-guide.md) - Optimization strategies
- [Export Formats](export-formats.md) - Detailed export documentation
- [Getting Started](getting-started.md) - Quick start tutorial  
- [Architecture](architecture.md) - System design details
- [Cookbook](cookbook.md) - Practical recipes and examples
