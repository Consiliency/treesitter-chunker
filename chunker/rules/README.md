# Custom Chunking Rules

The custom rules module extends Tree-sitter's AST-based chunking with pattern-based and semantic chunking capabilities. This allows you to define custom boundaries for code chunks based on comments, markers, patterns, and other heuristics.

`chunk_file`, `chunk_text` and the `tsc` command don't apply these rules. Run them yourself with `DefaultRuleEngine`, as shown below.

## Overview

Custom rules complement Tree-sitter chunking by:
- Extracting semantically meaningful sections (e.g., TODO blocks, copyright headers)
- Finding pattern-based boundaries (e.g., #region/#endregion markers)
- Grouping related content (e.g., inline comment groups)
- Adding file-level metadata chunks

## Architecture

### Core Components

1. **Rule Engine** (`engine.py`)
   - Manages rule registration and execution
   - Handles priority-based rule application
   - Merges custom chunks with Tree-sitter chunks
   - Drops a chunk if an earlier rule already produced the same byte range

2. **Base Rules** (`custom.py`)
   - `BaseCustomRule`: Base for rules that work on any AST node
   - `BaseRegexRule`: Base for pattern-matching rules
   - `BaseCommentBlockRule`: Base for comment extraction rules
   - `MetadataRule`: Extracts file-level metadata

3. **Regex Rules** (`regex.py`)
   - `RegionMarkerRule`: Extract #region/#endregion blocks
   - `PatternBoundaryRule`: Custom regex boundaries
   - `AnnotationRule`: Extract @chunk annotated code
   - `FoldingMarkerRule`: Editor folding markers
   - `SeparatorLineRule`: Line-based separators

4. **Comment Rules** (`comment.py`)
   - `TodoBlockRule`: TODO/FIXME blocks with context
   - `DocumentationBlockRule`: Documentation comments. Use `DocstringRule` instead: this rule finds no Python docstrings and can raise `TypeError` on JSDoc
   - `HeaderCommentRule`: File headers. Use `CopyrightHeaderRule` instead: this rule does not match ordinary headers
   - `InlineCommentGroupRule`: Group related comments
   - `StructuredCommentRule`: Comments with tables/lists. It currently matches every comment

5. **Built-in Rules** (`builtin.py`)
   - Pre-configured rules for common patterns
   - Language-aware comment handling
   - Debug statement extraction
   - Test annotation detection

## Usage

### Basic Example

```python
from chunker.core import chunk_text
from chunker.parser import get_parser
from chunker.rules import DefaultRuleEngine, TodoCommentRule, RegionMarkerRule

# Create rule engine
engine = DefaultRuleEngine()

# Add rules with priorities
engine.add_rule(TodoCommentRule(priority=60))
engine.add_rule(RegionMarkerRule(priority=80))

# Parse code (as bytes)
source_code = b"""# TODO: add tests
#region Helpers
def helper():
    return 1
#endregion
"""
parser = get_parser("python")
tree = parser.parse(source_code)

# Apply rules
custom_chunks = engine.apply_rules(tree, source_code, "example.py")

# Merge with Tree-sitter chunks
ts_chunks = chunk_text(source_code.decode(), "python", file_path="example.py")
all_chunks = engine.merge_with_tree_sitter_chunks(custom_chunks, ts_chunks)
```

### Creating Custom Rules

#### Simple Regex Rule

```python
from chunker.rules.regex import create_custom_regex_rule

# Extract marker comments such as "# SECTION: Setup"
section_rule = create_custom_regex_rule(
    name="sections",
    pattern=r"#\s*SECTION:\s*(.+)",
    description="Extract section markers",
    priority=70
)

engine.add_rule(section_rule)
```

#### Custom Comment Rule

```python
from chunker.rules.comment import BaseCommentBlockRule

class ReviewCommentRule(BaseCommentBlockRule):
    """Extract code review comments."""
    
    def __init__(self):
        super().__init__(
            name="review_comments",
            description="Extract review comments",
            priority=65
        )
    
    def get_comment_markers(self):
        return {
            'single_line': ['#', '//'],
            'block_start': ['/*'],
            'block_end': ['*/']
        }
    
    def matches(self, node, source):
        if not super().matches(node, source):
            return False
        
        content = source[node.start_byte:node.end_byte].decode('utf-8')
        return '@review' in content.lower()
```

#### Complex Pattern Rule

```python
from chunker.rules import BaseRegexRule

class TestCaseRule(BaseRegexRule):
    """Extract test case definitions."""
    
    def __init__(self):
        super().__init__(
            name="test_cases",
            description="Extract test case blocks",
            pattern=r"^def\s+test_\w+[\s\S]*?(?=\n(?:def|class)\b|\Z)",
            priority=75,
            cross_boundaries=True,
            multiline=True
        )
```

### Rule Priorities

Rules run in three groups:
1. Rules that work on AST nodes (comment rules and `MetadataRule`)
2. Regex rules with `cross_boundaries=False`
3. Regex rules with `cross_boundaries=True` (the default)

Within a group, higher priority rules are executed first. Recommended ranges:
- 90-100: File metadata and headers
- 70-89: Structural markers (regions, sections)
- 50-69: Semantic comments (TODO, documentation)
- 30-49: General patterns
- 10-29: Low-priority fallbacks

### Rule Composition

Rules can be composed and chained:

```python
from chunker.rules.comment import (
    create_comment_rule_chain,
    TodoBlockRule,
    InlineCommentGroupRule
)

# Create a chain of comment rules sorted by priority
comment_rules = create_comment_rule_chain(
    InlineCommentGroupRule(priority=25),
    TodoBlockRule(priority=50)
)

for rule in comment_rules:
    engine.add_rule(rule)
```

## Advanced Features

### Context-Aware Extraction

```python
# Extract TODO comments with surrounding context
todo_rule = TodoBlockRule(
    keywords=['TODO', 'FIXME', 'HACK'],
    include_context_lines=3  # Include 3 lines before/after
)
```

### Pattern Boundaries

```python
from chunker.rules import PatternBoundaryRule

# Extract content between two consecutive matches. Text before the first
# and after the last match is not extracted.
boundary_rule = PatternBoundaryRule(
    name="test_sections",
    pattern=r"^###\s*TEST\s*###$",
    extract_match_only=False,  # Extract between matches
    priority=60
)
```

### Language-Specific Rules

```python
from chunker.rules import BaseRegexRule

class PythonDecoratorRule(BaseRegexRule):
    """Extract decorators with the first line of their function/class."""
    
    def __init__(self):
        super().__init__(
            name="python_decorators",
            description="Extract decorators and the decorated name",
            pattern=r"(@\w+(?:\(.*?\))?\s*\n)+(?:def|class)\s+\w+",
            priority=65
        )
```

## Integration with Tree-sitter

Custom rules work alongside Tree-sitter chunking:

1. Tree-sitter provides structural chunks (functions, classes)
2. Custom rules add semantic chunks (TODOs, regions)
3. The engine merges both and sorts them by position. Nested and partly overlapping chunks are all kept
4. If a custom chunk has exactly the same byte range as a Tree-sitter chunk, only the Tree-sitter chunk is kept. This applies to custom chunks whose `node_type` starts with `regex_`, `comment_` or `file_`; others, such as `todo_block_*` and `inline_comment_group`, are kept too

## Performance Considerations

- `cross_boundaries=True` searches the source once; `cross_boundaries=False` searches the text of every AST node
- Regex compilation happens once during rule creation
- The engine tracks processed ranges to avoid duplicates

## Testing

See `tests/test_custom_rules.py` for comprehensive examples:
- Basic rule functionality
- Priority ordering
- Overlap handling
- Rule composition
- Language-specific features

## Built-in Rules Reference

| Rule | Description | Default Priority |
|------|-------------|------------------|
| MetadataRule | File metadata | 100 |
| CopyrightHeaderRule | Copyright/license headers | 90 |
| HeaderCommentRule | File header comments | 85 |
| CustomMarkerRule | CHUNK_START/CHUNK_END blocks | 80 |
| RegionMarkerRule | #region/#endregion blocks | 75 |
| ImportBlockRule | Import statements | 70 |
| DocstringRule | Documentation strings | 60 |
| TodoCommentRule | TODO/FIXME comments | 50 |
| SectionHeaderRule | Section dividers | 40 |
| TestAnnotationRule | Test markers | 35 |
| ConfigurationBlockRule | Configuration blocks in comments | 30 |
| LanguageSpecificCommentRule | All comments, labeled by language | 20 |
| DebugStatementRule | Debug prints/logs | 10 |

`get_builtin_rules()` returns these rules with their default priorities, except `HeaderCommentRule` and `RegionMarkerRule`.

## Examples

See `examples/custom_rules_demo.py` for a complete working example.