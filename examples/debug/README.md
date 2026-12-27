# Tree-sitter Debug Tools Examples

This directory contains examples demonstrating the Tree-sitter debug and visualization tools.

## Quick Start

All debug commands and `chunker.debug` need the Python package `graphviz`:
`pip install "treesitter-chunker[viz]"`. Run the commands from the repository root.

### 1. Interactive REPL

Start the debug REPL for interactive exploration:

```bash
python -m cli.main debug repl --lang python
```

In the REPL, you can:
- Load files: `load examples/example.py`
- Debug queries: `query (function_definition) @func`
- Analyze chunks: `chunk`
- Explore AST: `explore`

### 2. AST Visualization

Visualize the AST of a source file:

```bash
# Show as tree in terminal
python -m cli.main debug ast examples/example.py --lang python

# Draw a graph as ast.pdf (requires the Graphviz program `dot`)
python -m cli.main debug ast examples/example.py --fmt graph --output ast

# Show with chunk boundaries
python -m cli.main debug ast examples/example.py --chunks

# Highlight specific node types
python -m cli.main debug ast examples/example.py --highlight function_definition,class_definition
```

`--fmt graph --output` currently always writes a PDF and adds `.pdf` to the name.
For SVG, PNG or DOT, use `DebugVisualizationImpl().visualize_ast(path, language, "svg")`
from `chunker.debug`.

### 3. Query Debugging

Debug Tree-sitter queries:

```bash
# Debug a simple query
python -m cli.main debug query "(function_definition) @func" --file_path examples/example.py --lang python

# Test on inline code and show its AST first
python -m cli.main debug query "(function_definition) @func" --code "def f(): pass" --lang python --ast
```

The query debugger checks the syntax and node types of every query, but it
currently finds matches only for queries that contain `function_definition`, and
then reports every function definition. Other valid queries report
`Found 0 matches`. To run any query, use `tree_sitter.QueryCursor`:

```python
from tree_sitter import Query, QueryCursor

from chunker.parser import get_parser

parser = get_parser("python")
tree = parser.parse(b"print('hello')")
query = Query(parser.language, "(call) @call")
print(QueryCursor(query).captures(tree.root_node))
```

### 4. Chunk Analysis

Analyze and debug chunking decisions:

```bash
# Analyze chunking
python -m cli.main debug chunks examples/example.py --lang python

# Visualize chunk boundaries
python -m cli.main debug chunks examples/example.py --visualize

# Check for size violations (sizes in bytes, ignored with --visualize)
python -m cli.main debug chunks examples/example.py --min-size 5 --max-size 50
```

`--visualize --side-by-side` currently fails with an `AttributeError`.

### 5. Interactive Node Explorer

Explore AST nodes interactively:

```bash
python -m cli.main debug explore --file_path examples/example.py --lang python
```

Commands in explorer:
- `child 0` - Navigate to first child
- `parent` - Go back to the previously visited node (the parent, if you came from it with `child`)
- `info` - Show detailed node information
- `tree` - Show subtree structure
- `find function_definition` - Find nodes of type
- `bookmark main` - Bookmark current node
- `help` - Show all commands

### 6. Parse Validation

Validate parsing and find errors:

```bash
python -m cli.main debug validate examples/example.py --lang python
```

## Common Query Patterns

Use these patterns with `tree_sitter.QueryCursor`. The query debugger finds matches
only for the Python function pattern (see [Query Debugging](#3-query-debugging)).

### Python

```scheme
; Functions
(function_definition name: (identifier) @func)

; Classes
(class_definition name: (identifier) @class)

; Attribute access (including method calls)
(attribute 
  object: (identifier) @obj
  attribute: (identifier) @method)

; Imports
[
  (import_statement)
  (import_from_statement)
] @import

; Decorators
(decorator (identifier) @decorator)
```

### JavaScript

```scheme
; Functions
[
  (function_declaration)
  (function_expression)
  (arrow_function)
] @function

; Variables
(variable_declarator
  name: (identifier) @var)

; JSX elements
(jsx_element
  open_tag: (jsx_opening_element
    name: (identifier) @component))
```

### Rust

```scheme
; Functions
(function_item name: (identifier) @func)

; Structs
(struct_item name: (type_identifier) @struct)

; Impl blocks
(impl_item type: (type_identifier) @type)

; Macros
(macro_invocation
  macro: (identifier) @macro)
```

## Python API Examples

See `debug_workflow_example.py` for examples using the Python API:

```python
from chunker.debug import (
    ASTVisualizer,
    QueryDebugger,
    ChunkDebugger,
    explore_ast
)

with open("examples/example.py", encoding="utf-8") as f:
    source_code = f.read()

# Visualize AST
visualizer = ASTVisualizer("python")
visualizer.visualize_file("examples/example.py", output_format="tree")

# Debug queries
debugger = QueryDebugger("python")
matches = debugger.debug_query(
    "(function_definition) @func",
    source_code
)

# Analyze chunks
chunk_debugger = ChunkDebugger("python")
analysis = chunk_debugger.analyze_file("examples/example.py")

# Interactive exploration
explore_ast(source_code, "python")
```

## Tips

1. **Writing Queries**: Use the AST visualizer first to understand node structure
2. **Debugging Chunks**: Use `--visualize` to see boundaries overlaid on code
3. **Performance**: For large files, use `--depth` to limit the AST in the `tree` and `json` formats
4. **Graphviz**: Install the program `dot` with `apt-get install graphviz` or `brew install graphviz`

## Troubleshooting

- **No matches found**: The query debugger only matches `function_definition` queries (see [Query Debugging](#3-query-debugging)); for other tools, check node types with AST visualizer
- **Query syntax error**: Ensure proper parentheses and capture syntax
- **Debug commands require graphviz**: Install the `viz` extra
- **Graph generation fails**: Install graphviz system package