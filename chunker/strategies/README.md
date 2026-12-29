# Enhanced Chunking Strategies

This directory contains advanced chunking strategies that go beyond basic function/class extraction. Each strategy uses Tree-sitter's full AST capabilities to create intelligent, semantically-aware chunks.

`chunk_file`, `chunk_text` and the `tsc` command don't use these strategies. Call them directly, as shown below.

## Available Strategies

| Strategy | Languages |
|----------|-----------|
| SemanticChunker | python, javascript, typescript, java, c, cpp, rust, go, ruby, php |
| HierarchicalChunker | python, javascript, java, c, rust |
| AdaptiveChunker | Any language with a grammar |
| CompositeChunker | Any language with a grammar; uses the strategies that support it |

`chunk()` does not check the language. Call `can_handle(file_path, language)` first.

### 1. SemanticChunker
Uses AST semantics for intelligent chunk boundaries based on code meaning and relationships.

**Features:**
- Analyzes semantic roles (initialization, validation, computation, I/O, etc.)
- Groups semantically related code
- Considers coupling and dependencies
- Splits complex functions intelligently
- Preserves semantic cohesion

**Best for:**
- Creating meaningful code segments for documentation
- Grouping related functionality
- Understanding code organization

### 2. HierarchicalChunker
Preserves nested structure relationships and creates a hierarchy of chunks.

**Features:**
- Maintains parent-child relationships
- Supports tree-based navigation
- Configurable granularity (fine, balanced, coarse)
- Preserves structural context
- Optimizes chunk hierarchy

**Best for:**
- Code navigation systems
- Maintaining structural context
- Understanding code organization
- IDE-like features

### 3. AdaptiveChunker
Dynamically adjusts chunk size based on code complexity and other metrics.

**Features:**
- Smaller chunks for complex code
- Larger chunks for simple, cohesive code
- Considers complexity, coupling, and density
- Merges very small neighboring chunks
- Respects natural boundaries

**Best for:**
- LLM context windows
- Optimizing for processing constraints
- Handling varied codebases

### 4. CompositeChunker
Combines multiple strategies using configurable fusion methods.

**Features:**
- Runs multiple strategies one after another and combines their results
- Fusion methods: union, intersection, consensus, weighted
- Handles overlapping chunks
- Quality-based filtering
- Strategy weighting

The default fusion method, `consensus`, looks for at least two chunks with the same node type that start in the same block of five lines and end in the same block of five lines, and keeps one of them. Usually they come from different strategies, but two short neighboring functions from one strategy count too, and then one of the functions is missing. The result can also be empty, in any language (treesitter-chunker#1043). Set `fusion_method` to `union` to combine the chunks of all strategies.

**Best for:**
- Production systems needing robustness
- Combining strengths of different approaches
- Customizable chunking pipelines

## Usage Examples

### Basic Usage

```python
from chunker.strategies import SemanticChunker
from chunker.parser import get_parser

# Parse your code
parser = get_parser("python")
tree = parser.parse(source_code.encode())

# Create and configure chunker
chunker = SemanticChunker()
chunker.configure({
    'merge_related': True,
    'complexity_threshold': 15.0
})

# Get chunks
chunks = chunker.chunk(tree.root_node, source_code.encode(), "file.py", "python")
```

### Using Profiles

```python
from chunker.strategies import CompositeChunker
from chunker.config import get_profile

# Load a predefined profile (list_profiles() returns all names)
profile = get_profile('code_review')

# Create chunker with profile
chunker = CompositeChunker()
chunker.configure({
    **profile.config.composite,
    # Settings for the individual strategies
    'strategy_configs': {
        name: profile.config.get_strategy_config(name)
        for name in ('semantic', 'hierarchical', 'adaptive')
    }
})

# Chunk your code
chunks = chunker.chunk(tree.root_node, source_code.encode(), "file.py", "python")
```

### Custom Configuration

```python
from chunker.config import StrategyConfig
from chunker.strategies import AdaptiveChunker

# Create custom configuration
config = StrategyConfig(
    min_chunk_size=20,
    max_chunk_size=150,
    semantic={
        'complexity_threshold': 12.0,
        'merge_related': True
    },
    adaptive={
        'base_chunk_size': 40,
        'adaptive_aggressiveness': 0.75
    }
)

# Apply to a strategy
chunker = AdaptiveChunker()
chunker.configure(config.get_strategy_config('adaptive'))
```

`save_strategy_config(config, path)` and `load_strategy_config(path)` in `chunker.config` write and read a configuration as JSON or YAML.

## Configuration Options

### Common Options
- `min_chunk_size`: Target minimum chunk size in lines (default 10; HierarchicalChunker 5)
- `max_chunk_size`: Target maximum chunk size in lines (default 200; HierarchicalChunker 100)

These guide merging and splitting but are not hard limits: smaller and larger chunks can occur. CompositeChunker has neither option; set them for each strategy in `strategy_configs`.

### Strategy-Specific Options

See `StrategyConfig` in `chunker/config/strategy_config.py` for the options of each strategy and their defaults.

## Analysis Tools

The strategies use advanced AST analysis tools:

- **ComplexityAnalyzer**: Calculates cyclomatic and cognitive complexity
- **CouplingAnalyzer**: Analyzes dependencies and relationships
- **SemanticAnalyzer**: Understands code semantics and patterns

## Performance Considerations

- HierarchicalChunker: No code analysis, only the structure of the AST
- SemanticChunker: Analyzes the semantics and complexity of every AST node
- AdaptiveChunker: Analyzes the complexity, coupling and semantics of every AST node it visits
- CompositeChunker: Runs every strategy that supports the language, so their costs add up

## Extending Strategies

All strategies implement the `ChunkingStrategy` interface:

```python
from typing import Any

from tree_sitter import Node

from chunker.interfaces.base import ChunkingStrategy
from chunker.types import CodeChunk

class CustomChunker(ChunkingStrategy):
    def can_handle(self, file_path: str, language: str) -> bool:
        # Return True if this strategy can handle the file
        pass
    
    def chunk(self, ast: Node, source: bytes, file_path: str, language: str) -> list[CodeChunk]:
        # Implement chunking logic
        pass
    
    def configure(self, config: dict[str, Any]) -> None:
        # Handle configuration updates
        pass
```