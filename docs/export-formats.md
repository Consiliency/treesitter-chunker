# Export Formats Guide

Tree-sitter Chunker supports multiple export formats to integrate with different workflows and tools. This guide covers all available formats, their use cases, and advanced configuration options.

## Table of Contents

1. [Overview](#overview)
2. [GraphML Walkthrough](#graphml-walkthrough)
3. [Neo4j Walkthrough](#neo4j-walkthrough)
4. [JSON Export](#json-export)
5. [JSONL Export](#jsonl-export)
6. [Parquet Export](#parquet-export)
7. [Format Comparison](#format-comparison)
8. [Schema Types](#schema-types)
9. [Compression Options](#compression-options)
10. [Streaming Export](#streaming-export)
11. [Custom Export Formats](#custom-export-formats)
12. [Integration Examples](#integration-examples)
13. [SemanticGraphBundle (semantic-lens)](#semanticgraphbundle-semantic-lens)
14. [Transforming structured exports](#transforming-structured-exports)

## Overview

Tree-sitter Chunker provides these export formats:

- **JSON**: Human-readable, supports nested structures, ideal for small to medium datasets
- **JSONL**: Line-delimited JSON, perfect for streaming and log processing
- **Parquet**: Columnar format, excellent for analytics and big data workflows
- **GraphML, DOT and Neo4j**: Graph formats for visualization and graph databases
- **SQLite and PostgreSQL**: Database exports with example queries
- **SemanticGraphBundle**: Input for semantic-lens
- **Boundary IR**: Written with `chunker.export.write_boundary_ir`; see the
  [Boundary IR specification](interface-boundary-spec.md)

JSON and JSONL support several schema types and gzip compression. Parquet has a
fixed schema and several compression codecs.

## GraphML Walkthrough

GraphML is ideal for visualizing code structure. See `docs/graphml_export.md` for full details.

For 6.0.0, the direct `chunker.export.graphml_exporter`,
`graphml_yed_exporter`, `dot_exporter` and `neo4j_exporter` modules use existing
chunk occurrence IDs instead of line-span graph IDs. Regenerate outputs and
rebuild ID-based joins from emitted IDs; paths, byte positions, routes and content
can rekey them. Ambiguous parent references are rejected before edge insertion.
See [graph ID migration](graphml_export.md#graph-id-migration-for-600) for legacy
alias rules and limitations. Package-level structured exporters and the database
helper are separate APIs and are not migrated by this change.

```python
from pathlib import Path
from chunker.core import chunk_file
from chunker.export.graphml_exporter import GraphMLExporter

chunks = chunk_file("example.py", "python")
exporter = GraphMLExporter()
exporter.add_chunks(chunks)
exporter.extract_relationships(chunks)
exporter.export(Path("chunks.graphml"))
```

Open `chunks.graphml` in yEd/Gephi to explore the containment graph, with
`DEFINES` and `HAS_METHOD` edges. `extract_relationships` adds `CALLS` and
`IMPORTS` edges only to chunks with a matching `metadata["name"]`, which
`chunk_file` does not set. To include inferred relationships such as calls, add
them before `export`:

```python
from chunker.export import ASTRelationshipTracker

by_id = {chunk.chunk_id: chunk for chunk in chunks}
for rel in ASTRelationshipTracker().infer_relationships(chunks):
    exporter.add_relationship(
        by_id[rel.source_chunk_id],
        by_id[rel.target_chunk_id],
        rel.relationship_type.name,
    )
```

`ASTRelationshipTracker` infers relationships for Python, JavaScript, C, C++ and
Rust. For other languages it returns none.

`chunker.export.dot_exporter.DotExporter` (Graphviz) and
`chunker.export.graphml_yed_exporter.GraphMLyEdExporter` (yEd styling) are used
the same way.

## Neo4j Walkthrough

Generate a Cypher import file. This exporter does not connect to a live database
or provide `uri`, `user`, `password` or `flush` options:

```python
from pathlib import Path
from chunker import chunk_file
from chunker.export.neo4j_exporter import Neo4jExporter

chunks = chunk_file("example.py", "python")
exporter = Neo4jExporter()
exporter.add_chunks(chunks)
exporter.extract_relationships(chunks)
exporter.export(Path("chunks.cypher"), fmt="cypher")
```

Inspect the generated file before importing it with your Neo4j tooling. Each
node statement currently ends in `}});`, with one closing brace too many. Change
it to `});` before importing, or use the CSV files.

For CSV files, use the same direct exporter:

```python
exporter.export(Path("chunks"), fmt="csv")
```

This creates `chunks_nodes.csv`, `chunks_relationships.csv` when edges exist,
and `chunks_import.sh`. The CSV generators remove only their final generated
record delimiter. Caller IDs and string properties retain leading/trailing
spaces, tabs and Unicode whitespace; retain those values when joining endpoints
(treesitter-chunker#448). CSV quoting handles commas, quotes and embedded
LF, CR and CRLF. CSV files retain the exact UTF-8 payload of the corresponding
generated strings on Linux and Windows (treesitter-chunker#454). Read CSV files
with `newline=""` to preserve embedded line breaks. This direct CSV API is
separate from the package-level structured export API and live database import.

The generated `chunks_import.sh` helper retains LF shell syntax on Linux and
Windows and is intended for Bash (treesitter-chunker#457). Complete node and
relationship filename options are quoted as single literal Bash arguments,
including spaces, apostrophes, semicolons, dollar expansion syntax, backticks
and Unicode (treesitter-chunker#460). This uses POSIX shell quoting, not CMD or
PowerShell syntax, and does not certify a live Neo4j import or server version.
Direct Cypher files retain the exact UTF-8 bytes of the generated string on
Windows and Linux, including embedded LF, CR and CRLF in caller IDs and string
properties (treesitter-chunker#458). Read with `newline=""` to preserve those
line breaks. This is file transport fidelity, not Cypher syntax or live database
compatibility certification.

## JSON Export

JSON export provides a flexible, human-readable format with support for different schema types.

### Basic Usage

```python
from chunker import chunk_file
from chunker.export import JSONExporter, SchemaType

# Get chunks
chunks = chunk_file("example.py", "python")

# Export with default settings (indented by 2 spaces)
exporter = JSONExporter()
exporter.export(chunks, "output.json")

# Export compact JSON
exporter.export(chunks, "output.json", indent=None)

# Export with compression (writes output.json.gz)
exporter.export(chunks, "output.json", compress=True)
```

### JSON Output by Schema

#### Flat Schema (Default)

Simple, denormalized structure with one object per chunk in a flat array:

```python
exporter = JSONExporter(schema_type=SchemaType.FLAT)
exporter.export(chunks, "flat.json")
```

Output structure:
```json
[
  {
    "chunk_id": "abc123",
    "language": "python",
    "file_path": "/path/to/file.py",
    "node_type": "function_definition",
    "start_line": 10,
    "end_line": 20,
    "byte_start": 180,
    "byte_end": 420,
    "parent_context": "class_definition",
    "parent_chunk_id": "def456",
    "references": [],
    "dependencies": [],
    "content": "def my_function():\n    pass",
    "metadata": {"type": "function_definition"}
  }
]
```

`parent_context` is normally the node type of the enclosing chunk, and empty when
there is none.
`metadata` is present only when the chunk has metadata. The routes and the other IDs
of a chunk, such as `symbol_id`, are not exported.

#### Nested Schema

Preserves hierarchical relationships between chunks:

```python
exporter = JSONExporter(schema_type=SchemaType.NESTED)
exporter.export(chunks, "nested.json")
```

Output structure:
```json
[
  {
    "chunk_id": "abc123",
    "language": "python",
    "file_path": "/path/to/file.py",
    "node_type": "class_definition",
    "start_line": 5,
    "end_line": 50,
    "content": "class MyClass: ...",
    "children": [
      {
        "chunk_id": "def456",
        "language": "python",
        "file_path": "/path/to/file.py",
        "node_type": "function_definition",
        "start_line": 10,
        "end_line": 20,
        "content": "def method(self):\n    pass",
        "children": []
      }
    ]
  }
]
```

#### Minimal Schema

Only the essential fields of each chunk:

```python
exporter = JSONExporter(schema_type=SchemaType.MINIMAL)
exporter.export(chunks, "minimal.json")
```

Output structure:
```json
[
  {
    "id": "abc123",
    "type": "function_definition",
    "file": "/path/to/file.py",
    "lines": "10-20",
    "content": "def my_function():\n    pass"
  }
]
```

#### Full Schema

Chunks with summary metadata and relationship lists:

```python
exporter = JSONExporter(schema_type=SchemaType.FULL)
exporter.export(chunks, "full.json")
```

Output structure (each entry in `chunks` has the same fields as in the flat schema):
```json
{
  "metadata": {
    "total_chunks": 2,
    "languages": ["python"],
    "files": ["/path/to/file.py"],
    "node_types": ["class_definition", "function_definition"]
  },
  "chunks": [
    {"chunk_id": "abc123", "node_type": "class_definition"},
    {"chunk_id": "def456", "node_type": "function_definition"}
  ],
  "relationships": {
    "parent_child": [{"parent": "abc123", "child": "def456"}],
    "references": [],
    "dependencies": [{"from": "def456", "to": "helper"}]
  }
}
```

### Advanced JSON Export

```python
from chunker.export import JSONExporter, SchemaType
import json

class CustomJSONExporter(JSONExporter):
    """Extended JSON exporter with custom features."""
    
    def __init__(self):
        super().__init__(SchemaType.FULL)  # A dict with a "metadata" key

    def export_with_metadata(self, chunks, output_path, custom_metadata=None):
        """Export with additional metadata."""
        data = self.formatter.format(chunks)
        
        # Add custom metadata
        if custom_metadata:
            data['metadata'].update(custom_metadata)
        
        # Add statistics
        data['statistics'] = {
            'total_chunks': len(chunks),
            'chunks_by_type': self._count_by_type(chunks),
            'avg_chunk_size': self._avg_chunk_size(chunks),
            'languages': list(set(c.language for c in chunks))
        }
        
        # Export with custom encoder
        with open(output_path, 'w') as f:
            json.dump(data, f, cls=self.CustomEncoder, indent=2)
    
    def _count_by_type(self, chunks):
        counts = {}
        for chunk in chunks:
            counts[chunk.node_type] = counts.get(chunk.node_type, 0) + 1
        return counts
    
    def _avg_chunk_size(self, chunks):
        if not chunks:
            return 0
        total_lines = sum(c.end_line - c.start_line + 1 for c in chunks)
        return total_lines / len(chunks)
    
    class CustomEncoder(json.JSONEncoder):
        """Handle special types."""
        def default(self, obj):
            if hasattr(obj, 'isoformat'):
                return obj.isoformat()
            return super().default(obj)
```

## JSONL Export

JSON Lines format is ideal for streaming, logging, and processing large datasets.

### Basic Usage

```python
from chunker.export import JSONLExporter

# Export chunks to JSONL
exporter = JSONLExporter()
exporter.export(chunks, "output.jsonl")

# Export with compression (writes output.jsonl.gz)
exporter.export(chunks, "output.jsonl", compress=True)
```

### Streaming JSONL

Process and export large datasets without loading everything into memory:

```python
from chunker import chunk_file_streaming
from chunker.export import JSONLExporter

def export_large_codebase(directory, language, pattern):
    """Export files matching a glob pattern using streaming."""
    exporter = JSONLExporter()
    
    # Create generator for all chunks
    def chunk_generator():
        from pathlib import Path
        for file_path in Path(directory).rglob(pattern):
            for chunk in chunk_file_streaming(file_path, language):
                yield chunk
    
    # Stream export (writes large_export.jsonl.gz)
    exporter.stream_export(
        chunk_generator(),
        "large_export.jsonl",
        compress=True
    )

# Use it
export_large_codebase("src/", "python", "*.py")
```

PostgreSQL streaming uses the same metadata extractor as `chunk_file()`. In other
languages, streamed chunks normally have empty `metadata` by default. Pass
`include_retrieval_metadata=True` to `chunk_file_streaming` for fields such as
`symbol` and `qualified_name`; for signatures, use `chunk_file()`.

### JSONL with Filtering

```python
class FilteredJSONLExporter(JSONLExporter):
    """Export only chunks matching criteria."""
    
    def export_filtered(self, chunks, output_path, filter_func):
        """Export only chunks that pass filter."""
        filtered = (chunk for chunk in chunks if filter_func(chunk))
        self.stream_export(filtered, output_path)

# Example: Export only large functions
exporter = FilteredJSONLExporter()
exporter.export_filtered(
    chunks,
    "large_functions.jsonl",
    lambda c: c.node_type == "function_definition" and 
              (c.end_line - c.start_line) > 50
)
```

### Processing JSONL Files

```python
import json

def process_jsonl_file(file_path):
    """Read and process JSONL file."""
    chunks = []
    
    with open(file_path, 'r') as f:
        for line in f:
            if line.strip():
                chunk_data = json.loads(line)
                chunks.append(chunk_data)
    
    return chunks

# Streaming processing
def stream_process_jsonl(file_path, processor_func):
    """Process JSONL file line by line."""
    with open(file_path, 'r') as f:
        for line in f:
            if line.strip():
                chunk_data = json.loads(line)
                processor_func(chunk_data)
```

## Parquet Export

Parquet is a columnar storage format that's highly efficient for analytics workloads.

### Basic Usage

```python
from chunker.exporters import ParquetExporter

# Basic export
exporter = ParquetExporter()
exporter.export(chunks, "output.parquet")

# Export with specific columns
exporter = ParquetExporter(
    columns=["language", "file_path", "node_type", "content", "metadata"]
)
exporter.export(chunks, "output.parquet")
```

The columns are `language`, `file_path`, `node_type`, `content`,
`parent_context`, `metadata`, `lines_of_code` and `byte_size`. `metadata` is a
struct with `start_line`, `end_line`, `byte_start` and `byte_end`. Unknown column
names are ignored without an error.

### Parquet Compression

Parquet supports multiple compression algorithms:

```python
# Snappy (default) - Fast compression
exporter = ParquetExporter(compression="snappy")

# Gzip - Higher compression ratio
exporter = ParquetExporter(compression="gzip")

# Brotli - Best compression ratio
exporter = ParquetExporter(compression="brotli")

# LZ4 - Fastest compression
exporter = ParquetExporter(compression="lz4")

# Zstd - Good balance
exporter = ParquetExporter(compression="zstd")

# No compression
exporter = ParquetExporter(compression=None)
```

### Partitioned Export

Partition data for efficient querying:

```python
# Partition by language and node type
exporter = ParquetExporter(partition_by=["language", "node_type"])
exporter.export(chunks, "output_dir/")

# Creates directory structure:
# output_dir/
#   _common_metadata
#   language=python/
#     node_type=function_definition/
#       <unique id>-0.parquet
#     node_type=class_definition/
#       <unique id>-0.parquet
#   language=javascript/
#     node_type=function_declaration/
#       <unique id>-0.parquet
```

Use a directory name without a dot. A path with a suffix, such as `data.v1`, is
treated as a file name, and the dataset is written to its parent directory.

### Structured Parquet exports

`StructuredParquetExporter` writes chunks and relationships separately. For
example, infer the relationships and read a partitioned chunks dataset directly
with PyArrow:

```python
from pathlib import Path

import pyarrow.dataset as ds
from chunker.export import ASTRelationshipTracker, StructuredParquetExporter

relationships = ASTRelationshipTracker().infer_relationships(chunks)
exporter = StructuredParquetExporter(partition_by=["language", "file_path"])
exporter.export(chunks, relationships, Path("run.v1.parquet"))
table = ds.dataset("run.v1_chunks", format="parquet").to_table()
```

The relationships are in `run.v1_relationships.parquet`. Supplying metadata
also writes `run.v1_metadata.parquet`. Reusing a chunks root replaces matching
leaves and retains unmatched partitions. Use a fresh destination for a clean
snapshot. Re-export older shared-parent datasets from source to create named roots.

Each directory component has the form `<column>=<value>` with UTF-8 percent
encoding, including `%21` for a literal `!`. If the entire encoded component
exceeds 255 ASCII bytes, its name becomes `<column>=!sha256-<digest>`, using
the 64 lowercase hex digits of SHA-256 over the original UTF-8 value. Read
the original typed partition fields from the leaf rows. The exporter checks
for colliding directory names within an export before writing any leaves.
On Windows hosts with the legacy full-path limit, pass an extended-length
absolute root to the PyArrow reader for long paths, for example
`ds.dataset("//?/C:/reports/run.v1_chunks", format="parquet")`. For a network
share, use `//?/UNC/server/share/reports/run.v1_chunks`.

Streaming always writes flat chunks and relationships files. Each successfully
exhausted iterator produces a readable file with its declared schema, including
when it yields zero rows.

### Advanced Parquet Features

Parquet export requires PyArrow 22.0.0 or newer. The project's lock file pins
23.0.1, which is the version the locked test suite runs with.

The rules for partitioned exports in this section apply to `ParquetExporter`, not
to `StructuredParquetExporter`.

Partitioned exports save their complete schema in `_common_metadata`. Read with
that schema explicitly, as shown below. PyArrow's default Hive discovery does not
automatically use this file and can interpret string paths such as `"001"` and
`"1"` as the same integer. Existing directories without this metadata need their
original export schema supplied explicitly or must be re-exported. Successive
nonempty exports to one directory must use the same selected-column schema;
incompatible schemas are rejected before replacing partitions. Empty exports
leave existing data and schema unchanged.

The string `__HIVE_DEFAULT_PARTITION__` cannot be used as a partition value:
Hive reserves it for null, even when the reader receives an explicit schema.
The exporter rejects an entire batch containing that value in a partition column
before creating or replacing any partitions. The string remains supported in
non-partition columns and non-partitioned exports. Choose a different partition
column when this is a required data value.

Partition columns and their order are fixed for a dataset and stored in the
schema metadata. Later writes with a different specification are rejected before
replacement. Older datasets lacking this specification, including earlier
schema-only `_common_metadata` files, must be re-exported into a fresh directory
before additional writes.

Directory names are checked consistently on every platform. Distinct keys such
as `A.py` and `a.py` cannot share a dataset: case-insensitive aliases are rejected
across all incoming rows and existing partition directories, including empty
directories and shared parent components. Encoded directory names ending in a
period or space are also rejected because Windows removes those endings. Values
such as `trailing.` can still be stored in non-partition columns or flat exports;
select different partition columns when these values are needed.

```python
import json

import pyarrow as pa
import pyarrow.parquet as pq
from chunker.exporters import ParquetExporter

class AdvancedParquetExporter(ParquetExporter):
    """Extended Parquet exporter with advanced features."""
    
    def export_with_schema(self, chunks, output_path, custom_schema=None):
        """Export with custom schema."""
        # Convert chunks to records
        records = [
            {
                'chunk_id': chunk.chunk_id,
                'language': chunk.language,
                'file_path': chunk.file_path,
                'node_type': chunk.node_type,
                'start_line': chunk.start_line,
                'end_line': chunk.end_line,
                'byte_start': chunk.byte_start,
                'byte_end': chunk.byte_end,
                'content': chunk.content,
                'parent_context': chunk.parent_context,
                'metadata': json.dumps(chunk.metadata),
            }
            for chunk in chunks
        ]
        
        # Define schema if not provided
        if custom_schema is None:
            custom_schema = pa.schema([
                ('chunk_id', pa.string()),
                ('language', pa.string()),
                ('file_path', pa.string()),
                ('node_type', pa.string()),
                ('start_line', pa.int32()),
                ('end_line', pa.int32()),
                ('byte_start', pa.int64()),
                ('byte_end', pa.int64()),
                ('content', pa.string()),
                ('parent_context', pa.string()),
                ('metadata', pa.string()),  # JSON string
            ])
        
        # Create table with schema
        table = pa.Table.from_pylist(records, schema=custom_schema)
        
        # Write with options
        pq.write_table(
            table,
            output_path,
            compression=self.compression,
            use_dictionary=['language', 'node_type'],  # Dictionary encoding
            row_group_size=5000,
            data_page_size=1024*1024,  # 1MB pages
            version='2.6'  # Latest format
        )
    
    def export_with_statistics(self, chunks, output_path):
        """Export with column statistics for query optimization."""
        records = [self._chunk_to_dict(chunk) for chunk in chunks]
        table = pa.Table.from_pylist(records, schema=self._schema)
        
        # Write with statistics
        pq.write_table(
            table,
            output_path,
            compression=self.compression,
            write_statistics=True,
            use_dictionary=['language', 'node_type'],
            column_encoding={'content': 'PLAIN'},  # No dictionary for content
        )
```

### Reading Parquet Files

These functions read files written by `ParquetExporter`. Pandas is not installed
with the chunker; install it separately for `read_parquet_pandas` and `to_pandas`.

```python
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pathlib import Path

# Read with PyArrow
def read_parquet_pyarrow(file_path):
    """Read Parquet file using PyArrow."""
    table = pq.read_table(file_path)
    
    # Filter example
    lines = pc.field('metadata', 'end_line') - pc.field('metadata', 'start_line')
    filtered = table.filter(
        (pc.field('node_type') == 'function_definition') & (lines > 50)
    )
    
    return filtered.to_pylist()

# Read with Pandas
def read_parquet_pandas(file_path):
    """Read Parquet file using Pandas."""
    import pandas as pd

    df = pd.read_parquet(
        file_path,
        columns=['file_path', 'node_type', 'metadata.start_line', 'metadata.end_line']
    )
    
    # Analysis example
    print(df['node_type'].value_counts())
    return df

# Read partitioned dataset
def read_partitioned_dataset(directory):
    """Read partitioned Parquet dataset."""
    schema = pq.read_schema(Path(directory) / "_common_metadata")
    dataset = pq.ParquetDataset(
        directory,
        schema=schema,
        filters=[
            ('language', '=', 'python'),
            ('node_type', 'in', ['function_definition', 'class_definition'])
        ]
    )
    table = dataset.read()
    
    return table.to_pandas()
```

The explicit schema is part of the partitioned readback contract; see
[PyArrow's schema argument](https://arrow.apache.org/docs/21.0/python/generated/pyarrow.parquet.ParquetDataset.html).

## Format Comparison

### Performance Comparison

| Format | Write Speed | Read Speed | Compression | File Size |
|--------|-------------|------------|-------------|-----------|
| JSON | Medium | Medium | Optional | Large |
| JSONL | Fast | Fast | Optional | Large |
| Parquet | Slow | Very Fast | Built-in | Small |

### Feature Comparison

| Feature | JSON | JSONL | Parquet |
|---------|------|-------|---------|
| Human Readable | ✅ | ✅ | ❌ |
| Streaming | ❌ | ✅ | ✅ |
| Schema Evolution | ✅ | ✅ | Limited |
| Query Performance | Poor | Medium | Excellent |
| Compression | gzip (`compress=True`) | gzip (`compress=True`) | Built-in codecs |
| Partial Reads | ❌ | ✅ | ✅ |
| Column Selection | ❌ | ❌ | ✅ |

### Use Case Recommendations

**Use JSON when:**
- Human readability is important
- Working with small to medium datasets
- Integrating with web APIs
- Need flexible, nested structures

**Use JSONL when:**
- Processing streaming data
- Working with log files
- Need line-by-line processing
- Building data pipelines

**Use Parquet when:**
- Working with large datasets
- Performing analytics queries
- Need efficient storage
- Using data science tools

## Schema Types

`JSONExporter` and `JSONLExporter` take a `schema_type`. See
[JSON Output by Schema](#json-output-by-schema) for examples.

| `SchemaType` | JSON output | Best for |
|--------------|-------------|----------|
| `FLAT` (default) | Array of chunks with the fields of the [flat schema](#flat-schema-default) | Simple use cases and direct database imports |
| `NESTED` | Array of root chunks, each with `children` | Preserving hierarchy |
| `MINIMAL` | Array of `id`, `type`, `file`, `lines` and `content` | Compact output |
| `FULL` | Object with `metadata`, `chunks` and `relationships` | Chunks with their relationships |

`JSONLExporter.export` writes one array item per line. With `FULL` it writes one
`{"type": ..., "data": ...}` record per line: the metadata, each chunk, then the
relationships. `stream_export` formats each chunk on its own, so `NESTED` leaves
`children` empty and `FULL` writes the same records as `FLAT`.

## Compression Options

### Compression Comparison

Compression ratio and speed depend on input, codec settings and hardware.
JSON/JSONL exporters offer gzip via `compress=True`; Parquet compression is
selected with the `compression` constructor option. Measure candidate codecs
on representative data instead of assuming a fixed ratio. JSON exporters
append `.gz` themselves, so pass a filename without that suffix.

### Compression Examples

```python
# JSON with gzip
from chunker.export import JSONExporter
exporter = JSONExporter()
exporter.export(chunks, "output.json", compress=True)

# JSONL with custom compression
import gzip
import json

def export_jsonl_compressed(chunks, output_path):
    with gzip.open(output_path, 'wt', encoding='utf-8') as f:
        for chunk in chunks:
            json.dump(chunk.__dict__, f)
            f.write('\n')

# Parquet with zstd
from chunker.exporters import ParquetExporter
exporter = ParquetExporter(compression="zstd")
exporter.export(chunks, "output.parquet")
```

## Streaming Export

### Memory-Efficient Export

```python
from chunker import chunk_file_streaming
from chunker.export import JSONLExporter
from chunker.exporters import ParquetExporter

class StreamingExporter:
    """Memory-efficient export for large codebases."""
    
    def export_directory_streaming(self, directory, language, pattern, output_format="jsonl"):
        """Export files matching a glob pattern with minimal memory usage."""
        from pathlib import Path
        
        def chunk_generator():
            for file_path in Path(directory).rglob(pattern):
                print(f"Processing {file_path}")
                for chunk in chunk_file_streaming(file_path, language):
                    yield chunk
        
        if output_format == "jsonl":
            exporter = JSONLExporter()
            exporter.stream_export(
                chunk_generator(),
                f"export.{output_format}",
                compress=True
            )
        elif output_format == "parquet":
            exporter = ParquetExporter()
            exporter.export_streaming(
                chunk_generator(),
                f"export.{output_format}",
                batch_size=10000  # Write in batches
            )

# Use it (writes export.jsonl.gz)
StreamingExporter().export_directory_streaming("src/", "python", "*.py")
```

`ParquetExporter.export_streaming` always writes one file and ignores
`partition_by`. With `columns`, unselected columns stay in the file as nulls. An
empty iterator writes no file.

### Parallel Streaming Export

```python
from concurrent.futures import ThreadPoolExecutor
import queue
import threading

from chunker import chunk_file_streaming

class ParallelStreamingExporter:
    """Export with parallel processing and streaming."""
    
    def __init__(self, num_workers=4):
        self.num_workers = num_workers
        self.chunk_queue = queue.Queue(maxsize=1000)
        self.done = threading.Event()
    
    def export_parallel(self, files, language, output_path):
        """Process files in parallel, export in streaming fashion."""
        # Start export thread
        export_thread = threading.Thread(
            target=self._export_worker,
            args=(output_path,)
        )
        export_thread.start()
        
        try:
            # Process files in parallel
            with ThreadPoolExecutor(max_workers=self.num_workers) as executor:
                futures = []
                for file_path in files:
                    future = executor.submit(self._process_file, file_path, language)
                    futures.append(future)

                # Wait for all processing to complete
                for future in futures:
                    future.result()
        finally:
            # Signal completion and wait for export to finish
            self.done.set()
            export_thread.join()
    
    def _process_file(self, file_path, language):
        """Process a single file and queue chunks."""
        for chunk in chunk_file_streaming(file_path, language):
            self.chunk_queue.put(chunk)
    
    def _export_worker(self, output_path):
        """Export chunks from queue."""
        from chunker.export import JSONLExporter
        exporter = JSONLExporter()
        
        with open(output_path, 'w') as f:
            while not self.done.is_set() or not self.chunk_queue.empty():
                try:
                    chunk = self.chunk_queue.get(timeout=0.1)
                    exporter.stream_export(iter([chunk]), f)
                except queue.Empty:
                    continue
```

## Custom Export Formats

### CSV Export

```python
import csv
from typing import List
from chunker import CodeChunk

class CSVExporter:
    """Export chunks to CSV format."""
    
    def export(self, chunks: List[CodeChunk], output_path: str):
        """Export chunks to CSV."""
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            fieldnames = [
                'chunk_id', 'language', 'file_path', 'node_type',
                'start_line', 'end_line', 'parent_context'
            ]
            
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for chunk in chunks:
                writer.writerow({
                    'chunk_id': chunk.chunk_id,
                    'language': chunk.language,
                    'file_path': chunk.file_path,
                    'node_type': chunk.node_type,
                    'start_line': chunk.start_line,
                    'end_line': chunk.end_line,
                    'parent_context': chunk.parent_context or ''
                })
```

### XML Export

```python
import xml.etree.ElementTree as ET
from xml.dom import minidom

class XMLExporter:
    """Export chunks to XML format."""
    
    def export(self, chunks: List[CodeChunk], output_path: str):
        """Export chunks to XML."""
        root = ET.Element('chunks')
        
        for chunk in chunks:
            chunk_elem = ET.SubElement(root, 'chunk')
            chunk_elem.set('id', chunk.chunk_id)
            
            # Add child elements
            ET.SubElement(chunk_elem, 'language').text = chunk.language
            ET.SubElement(chunk_elem, 'file_path').text = chunk.file_path
            ET.SubElement(chunk_elem, 'node_type').text = chunk.node_type
            ET.SubElement(chunk_elem, 'start_line').text = str(chunk.start_line)
            ET.SubElement(chunk_elem, 'end_line').text = str(chunk.end_line)
            
            # Add content (escaped automatically)
            content_elem = ET.SubElement(chunk_elem, 'content')
            content_elem.text = chunk.content
        
        # Pretty print
        xml_str = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(xml_str)
```

### SQLite and PostgreSQL database queries

The normalized SQLite schema and query examples below belong to
`chunker.export.sqlite_exporter.SQLiteExporter`. The package-level
`chunker.export.SQLiteExporter` has a separate API and schema.

```python
from contextlib import closing
from pathlib import Path
import sqlite3

from chunker.export.sqlite_exporter import SQLiteExporter

path = Path("chunks.db")
exporter = SQLiteExporter()
exporter.add_chunks(chunks)
exporter.export(path)
with closing(sqlite3.connect(path)) as db:
    sql = SQLiteExporter.get_example_queries()["search_content"]
    hits = db.execute(sql, ("parser",)).fetchall()
```

An export builds a complete snapshot in the destination directory. A successful
replacement makes all rows and search entries visible together to new transactions.
A WAL reader can finish its current transaction on the old snapshot. An empty
export publishes an empty snapshot. Build and publication errors preserve the
previous committed snapshot, and a failed first export leaves the path absent.

Use a writable parent directory and a writable regular SQLite file with a single
link, or a new path. Symlinks and orphan SQLite sidecars are rejected. Use a
filesystem supporting SQLite locks and same-filesystem no-overwrite publication
(hard links on POSIX). Other clients should use SQLite locking and leave the
destination and sidecar names in place. Allow disk space for a complete staged
database and for the destination WAL or rollback journal. A competing writer,
a rollback-journal reader, or incompatible WAL page sizes can prevent replacement.
Retry lock errors after the conflicting transaction ends.

For PostgreSQL, execute the examples against the PostgreSQL export schema using
a psycopg connection. The read helpers use positional `%s` parameters.

```python
from chunker.export.postgres_exporter import PostgresExporter

sql = PostgresExporter.get_advanced_queries()["full_text_search"]
with connection.cursor() as cursor:
    cursor.execute(sql, ("parser",))
    hits = cursor.fetchall()
```

## Integration Examples

These examples need `elasticsearch`, `chromadb` or `apache-beam`, which are not
installed with the chunker. Check the client calls against the version you install.

### Elasticsearch Integration

```python
from elasticsearch import Elasticsearch, helpers
from chunker.parallel import chunk_directory_parallel

def index_to_elasticsearch(directory, language, es_host="localhost:9200"):
    """Index chunks to Elasticsearch."""
    es = Elasticsearch([es_host])
    
    # Create index with mapping
    es.indices.create(
        index="code_chunks",
        body={
            "mappings": {
                "properties": {
                    "chunk_id": {"type": "keyword"},
                    "language": {"type": "keyword"},
                    "file_path": {"type": "keyword"},
                    "node_type": {"type": "keyword"},
                    "content": {"type": "text"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"}
                }
            }
        },
        ignore=400  # Ignore if exists
    )
    
    # Process chunks
    results = chunk_directory_parallel(directory, language)
    
    # Prepare bulk actions
    actions = []
    for file_path, chunks in results.items():
        for chunk in chunks:
            actions.append({
                "_index": "code_chunks",
                "_id": chunk.chunk_id,
                "_source": {
                    "chunk_id": chunk.chunk_id,
                    "language": chunk.language,
                    "file_path": chunk.file_path,
                    "node_type": chunk.node_type,
                    "content": chunk.content,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line
                }
            })
    
    # Bulk index
    helpers.bulk(es, actions)
    print(f"Indexed {len(actions)} chunks")
```

### Vector Database Integration

```python
import chromadb
from chunker import chunk_file

def export_to_chroma(chunks, collection_name="code_chunks"):
    """Export chunks to ChromaDB for semantic search."""
    # Initialize ChromaDB
    client = chromadb.Client()
    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"}
    )
    
    # Prepare data
    documents = []
    metadatas = []
    ids = []
    
    for chunk in chunks:
        # Create searchable document
        doc = f"{chunk.node_type} in {chunk.file_path}\n{chunk.content}"
        documents.append(doc)
        
        # Metadata for filtering
        metadatas.append({
            "language": chunk.language,
            "file_path": chunk.file_path,
            "node_type": chunk.node_type,
            "start_line": chunk.start_line,
            "end_line": chunk.end_line
        })
        
        ids.append(chunk.chunk_id)
    
    # Add to collection
    collection.add(
        documents=documents,
        metadatas=metadatas,
        ids=ids
    )
    
    return collection
```

### Data Pipeline Integration

```python
from chunker import chunk_file_streaming
from chunker.export import JSONLExporter
import apache_beam as beam

class ChunkToDict(beam.DoFn):
    """Convert chunk to dictionary for Beam."""
    def process(self, chunk):
        yield {
            'chunk_id': chunk.chunk_id,
            'language': chunk.language,
            'file_path': chunk.file_path,
            'node_type': chunk.node_type,
            'content': chunk.content,
            'metrics': {
                'lines': chunk.end_line - chunk.start_line + 1,
                'bytes': chunk.byte_end - chunk.byte_start
            }
        }

def create_beam_pipeline(input_files, language):
    """Create Apache Beam pipeline for chunk processing."""
    with beam.Pipeline() as p:
        chunks = (
            p
            | 'Read Files' >> beam.Create(input_files)
            | 'Extract Chunks' >> beam.FlatMap(
                lambda f: chunk_file_streaming(f, language)
            )
            | 'Convert to Dict' >> beam.ParDo(ChunkToDict())
            | 'Write to Parquet' >> beam.io.WriteToParquet(
                'output/chunks',
                schema=beam.io.parquetio.FastAvroSchema({
                    'chunk_id': 'string',
                    'language': 'string',
                    'file_path': 'string',
                    'node_type': 'string',
                    'content': 'string',
                    'metrics': {
                        'lines': 'int',
                        'bytes': 'long'
                    }
                })
            )
        )
```

## SemanticGraphBundle (semantic-lens)

Export to SemanticGraphBundle format for visualization in [semantic-lens](https://github.com/Consiliency/semantic-lens), a code analysis and visualization platform.

### File Extensions

- `.slb` - SemanticLens Bundle (primary extension)

### Usage

```python
from chunker.export import ASTRelationshipTracker, SemanticLensExporter

relationships = ASTRelationshipTracker().infer_relationships(chunks)
exporter = SemanticLensExporter(
    indent=2,                                    # JSON indentation (None for compact)
    include_content=False,                       # True adds the line count as content_lines
    repo_url="https://github.com/org/repo",     # Optional repo metadata
    repo_commit="abc1234",                       # Optional commit hash
    repo_branch="main",                          # Optional branch
)

exporter.export(chunks, relationships, "output.slb")
```

The bundle has `repo` metadata only when both `repo_url` and `repo_commit` are set;
otherwise `repo` is `null`. If `relationships` is empty or `None`, the exporter
infers them from the chunks.

### Output Structure

```json
{
  "version": "v1.0",
  "generated_at": "2024-01-01T00:00:00Z",
  "repo": {
    "url": "https://github.com/org/repo",
    "commit": "abc1234",
    "branch": "main"
  },
  "nodes": [
    {
      "node_id": "abc12345678",
      "kind": "class",
      "name": "UserService",
      "language": "typescript",
      "file": "src/user.ts",
      "span": [0, 1000],
      "visibility": "unknown",
      "route": "class_declaration:UserService"
    }
  ],
  "edges": [
    {
      "edge_id": "e_abc12345678",
      "kind": "calls",
      "src": "method_abc",
      "dst": "function_def",
      "confidence": 0.95,
      "evidence": ["chunker"]
    }
  ],
  "annotations": [
    {
      "target_id": "abc12345678",
      "tags": ["type:class_declaration"]
    }
  ],
  "patterns": []
}
```

### Node Kind Mapping

The following treesitter-chunker node types are mapped to semantic-lens node kinds:

| treesitter-chunker | semantic-lens |
|-------------------|---------------|
| class_definition, class_declaration | class |
| function_definition, function_declaration, arrow_function | function |
| method_definition, method_declaration | method |
| interface_declaration, interface_definition | interface |
| trait_definition, trait_declaration | trait |
| field_definition, field_declaration | field |
| property_definition, property_declaration, property_signature | property |
| module | module |
| lexical_declaration, variable_declaration | property |
| type_alias_declaration | interface |
| enum_declaration | class |

Chunks with any other node type, and edges to or from them, are left out without
an error. For example, Rust `function_item`, `struct_item` and `impl_item` are not
mapped, so a Rust-only export can have no nodes.

### Edge Kind Mapping

| RelationshipType | semantic-lens |
|-----------------|---------------|
| CALLS | calls |
| IMPORTS | imports |
| INHERITS | inherits |
| IMPLEMENTS | implements |
| DEFINES, HAS_METHOD, PARENT_CHILD | defines |
| USES, REFERENCES, DEPENDS_ON | uses |

### Integration with semantic-lens

After exporting, use the bundle with semantic-lens:

```bash
# Start semantic-lens visualization server
cd /path/to/semantic-lens
node dist/cli/index.js serve --port 3000 --bundle path/to/output.slb

# Open http://localhost:3000 in browser
```

## Transforming structured exports

Register an export transformer on `StructuredExportOrchestrator` to project
retained chunks and relationships before they reach a structured writer.
For example, given `chunks` and `relationships` from `ASTRelationshipTracker`:

```python
import json
from pathlib import Path

from chunker.export import StructuredExportOrchestrator, StructuredJSONExporter
from chunker.interfaces.export import ExportFormat, ExportTransformer


class Annotate(ExportTransformer):
    @staticmethod
    def transform_chunk(chunk):
        return {"content": "[omitted]"}

    @staticmethod
    def transform_relationship(relationship):
        return {"metadata": {**(relationship.metadata or {}), "reviewed": True}}


exporter = StructuredExportOrchestrator()
exporter.register_exporter(ExportFormat.JSON, StructuredJSONExporter())
exporter.add_transformer(Annotate())
output = Path("review.json")
exporter.export(chunks, relationships, output)
records = json.loads(output.read_text(encoding="utf-8"))
assert all(chunk["content"] == "[omitted]" for chunk in records["chunks"])
assert all(edge["metadata"]["reviewed"] for edge in records["relationships"])
```

Each export snapshots its registrations, including duplicates. Filters see
original records and select chunks and relationships independently. Each hook
receives a detached typed copy of the preceding stage's result, in registration
order. Return a dictionary of field replacements. Omitted fields retain their
values, including fields modified only on the hook input. An empty patch
preserves the record. A metadata patch replaces the whole dictionary. Use
string top-level keys, deepcopy-compatible values and types the writer can
serialize. Relationship metadata also accepts `None`.

Chunk content accepts any string. Relationship type accepts a `RelationshipType`
member or its exact string value (for example, `"calls"`). Later stages and
writers receive the enum member. All remaining model fields are protected and
can only be echoed with the same types and values. Source IDs, routes, spans
and edge endpoints therefore still identify the original occurrence even if
projected content changes length. Unknown fields, including writer-derived
columns such as `byte_size`, cause an error. Each writer controls the fields
it emits. For example, JSONL omits chunk metadata. Replacing content alone
leaves other fields, including metadata, available in the export.

A copying, hook or patch failure raises `ChunkerError` with the registration
position and record identity. Batch export transforms all retained chunks,
then relationships, before the writer opens the destination. Streaming applies
hooks as the writer pulls each iterator and stops on failure. A JSONL file
may already contain its header and earlier records. The writer determines
buffering and the order in which the two iterators are consumed.

## See Also

- [API Reference](api-reference.md) - Export API documentation
- [User Guide](user-guide.md) - Basic export examples
- [Performance Guide](performance-guide.md) - Performance measurements and caching
- [Configuration](configuration.md) - Configuration files
