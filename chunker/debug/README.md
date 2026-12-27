# Debug & Visualization Tools

This component provides comprehensive debugging and visualization capabilities for the tree-sitter chunker.

## Overview

The Debug & Visualization Tools component implements two main contracts:
- **DebugVisualizationContract**: AST visualization, chunk inspection, performance profiling, and debug mode chunking
- **ChunkComparisonContract**: Strategy comparison and analysis

## Features

### AST Visualization
Generate visual representations of Abstract Syntax Trees in multiple formats:
- **JSON**: Structured JSON representation of the AST
- **DOT**: Graphviz DOT format for graph visualization
- **SVG/PNG**: Rendered visualizations (requires the Graphviz program `dot`)
- **Text**: Text-based representation (JSON format)

### Chunk Inspection
Detailed analysis of individual chunks:
- Chunk metadata and boundaries
- Relationships (parent, children, siblings)
- Context information (surrounding code)
- Language-specific details

### Performance Profiling
Profile chunking operations to identify bottlenecks:
- Timing metrics: `parsing` (a separate parse), `chunking` (the full `chunk_file` call, with its own parsing and metadata extraction) and `metadata` (only counts the chunks that have metadata)
- Python memory usage from `tracemalloc`, without the native memory of Tree-sitter
- File and chunk statistics
- Detailed performance breakdown

### Debug Mode Chunking
Step-by-step trace of a walk over the AST with the chunk rules of the language:
- Node visitation trace
- Decision points and rule applications
- Breakpoint markers: steps for the given node types get `"breakpoint": True`; the walk does not pause
- `chunks_created` counts the nodes that match a chunk rule and can differ from the number of chunks that `chunk_file` returns

### Strategy Comparison
Compare different chunking strategies:
- Side-by-side metrics comparison
- Overlap analysis between strategies
- Difference detection (only when exactly two strategies are compared, at most 10 entries)
- Support for multiple strategy types:
  - default
  - adaptive
  - composite
  - hierarchical
  - semantic
  - token_aware (currently always fails, see [Strategy Comparison](#strategy-comparison-1))
  - fallback

## Usage

The examples run from the repository root.

### AST Visualization

```python
from chunker.debug import DebugVisualizationImpl

visualizer = DebugVisualizationImpl()

# Generate JSON representation
json_ast = visualizer.visualize_ast("examples/example.py", "python", "json")

# Generate SVG visualization (requires `dot`)
svg_ast = visualizer.visualize_ast("examples/example.py", "python", "svg")

# Generate DOT format
dot_ast = visualizer.visualize_ast("examples/example.py", "python", "dot")
```

### Chunk Inspection

```python
from chunker import chunk_file

# Use the same path in both calls: it is part of the chunk ID
chunk_id = chunk_file("examples/example.py", "python")[0].chunk_id

# Inspect a specific chunk
chunk_info = visualizer.inspect_chunk(
    "examples/example.py",
    chunk_id,
    include_context=True
)

print(f"Chunk type: {chunk_info['type']}")
print(f"Lines: {chunk_info['start_line']}-{chunk_info['end_line']}")
print(f"Parent: {chunk_info['relationships']['parent']}")
```

`inspect_chunk` takes the language from the file extension (`.py`, `.js`, `.ts`,
`.c`, `.cpp`, `.cc`, `.rs`, `.go`, `.rb`, `.java`) and treats every other file as
Python. An unknown chunk ID raises `ValueError`.

### Performance Profiling

```python
# Profile chunking performance
profile = visualizer.profile_chunking("examples/example.py", "python")

print(f"Total time: {profile['total_time']:.3f}s")
print(f"Memory peak: {profile['memory_peak'] / 1024 / 1024:.1f}MB")
print(f"Chunks created: {profile['chunk_count']}")
```

### Debug Mode

```python
# Mark the steps for these node types
trace = visualizer.debug_mode_chunking(
    "examples/example.py",
    "python",
    breakpoints=["function_definition", "class_definition"]
)

print(f"Nodes visited: {trace['node_visits']}")
print(f"Nodes that match a chunk rule: {trace['chunks_created']}")
```

### Strategy Comparison

```python
from chunker.debug import ChunkComparisonImpl

comparator = ChunkComparisonImpl()

# Compare different strategies
result = comparator.compare_strategies(
    "examples/example.py",
    "python",
    ["default", "adaptive", "semantic"]
)

for strategy, metrics in result['strategies'].items():
    if "error" in metrics:
        print(f"{strategy}: failed ({metrics['error']})")
    else:
        print(f"{strategy}: {metrics['chunk_count']} chunks")
```

A strategy that fails does not always raise an exception: its entry can hold an
`error` and a `chunk_count` of 0. This is currently always the case for
`token_aware`.

## Implementation Details

The component is structured as follows:

- **chunker/debug/visualization_impl.py**: Implementation of DebugVisualizationContract
- **chunker/debug/comparison.py**: Implementation of ChunkComparisonContract
- **chunker/debug/tools/**: Core implementation modules
  - **visualization.py**: AST visualization and profiling logic
  - **comparison.py**: Strategy comparison logic
- **chunker/debug/visualization/**: Visualization utilities
  - **ast_visualizer.py**: AST rendering and formatting
  - **chunk_visualizer.py**: Chunk boundary visualization
- **chunker/debug/interactive/**: Interactive debugging tools
  - **chunk_debugger.py**: Interactive chunk debugging
  - **node_explorer.py**: AST node exploration
  - **query_debugger.py**: Query debugging utilities
  - **repl.py**: Interactive REPL for debugging

## Dependencies

- **tree-sitter**: For AST parsing
- **graphviz** (Python package, `pip install "treesitter-chunker[viz]"`): Required to import `chunker.debug`
- **Graphviz program `dot`** (optional): For SVG/PNG visualization
- **rich**: For console output formatting
- **tracemalloc**: For memory profiling

## Testing

The component includes comprehensive tests:
- Unit tests: `tests/test_debug_contract_impl.py`
- Integration tests: `tests/test_debug_tools_integration.py`
- Interactive tools: `tests/test_debug_tools.py`, `tests/test_debug_repl_contract.py`, `tests/test_node_explorer_contract.py`
- Strategy comparison: `tests/unit/test_chunk_comparison.py`
- Contract stubs only: `tests/test_phase15_contract_compliance.py`

Run tests with (the SVG and PNG tests need `dot`):
```bash
python -m pytest tests/test_debug_contract_impl.py -xvs
python -m pytest tests/test_debug_tools_integration.py -xvs
```

## Performance Considerations

- AST visualization can be memory-intensive for large files
- Use the `max_depth` parameter of `ASTVisualizer.visualize_file` to limit the depth of `tree`, `graph` and `json` output; `DebugVisualizationImpl.visualize_ast` always returns the full tree
- Profile results include memory usage to help identify issues
- Strategy comparison runs multiple chunking passes, so it's slower on large files
