# Sliding Window Fallback Integration

## Overview

The Sliding Window Fallback system provides a unified framework for processing text files that cannot be parsed by Tree-sitter. It selects a registered text processor by file type, extension and content, and splits the file by lines if none fits.

**The built-in processors add no structure today** (treesitter-chunker#1041). Without a custom processor and with the default configuration, files are split into blocks of 50 lines:

- `markdown_processor` and `log_processor` are registered, but split by lines
- `config_processor` is registered, but its result can't be converted, so the line-based fallback takes over. If it finds no chunks, as in a YAML file with a list at the top level, the result is empty. Its errors reach the caller, such as `JSONDecodeError` for invalid JSON, or `ImportError` for a TOML file if the `toml` package is not installed
- No sliding window processor is registered

For structured chunks, call a processor from `chunker.processors` or a chunker from [README.md](README.md) directly. For overlapping windows, use [`OverlappingFallbackChunker`](../fallback_overlap/README.md).

## Architecture

### Core Components

1. **SlidingWindowFallback**: Main class extending the base FallbackChunker
2. **ProcessorRegistry**: Manages processor registration and lookup
3. **TextProcessor**: Base class for all text processors
4. **ProcessorChain**: Runs several processors over the same content
5. **ProcessorInfo**: Metadata about registered processors

### Processor Types

- `SLIDING_WINDOW`: Generic sliding window processing
- `MARKDOWN`: Markdown-specific processing
- `LOG`: Log file processing
- `CONFIG`: Configuration file processing
- `GENERIC`: Generic text processing
- `CUSTOM`: User-defined processors

## Processor Selection Algorithm

The processor selection follows a priority-based algorithm:

1. **File Type Detection**
   - Detect file type using FileTypeDetector
   - Map file type to potential processors

2. **Extension Matching**
   - Check file extension against processor capabilities
   - Add matching processors to candidate list

3. **Priority Sorting**
   - Sort candidates by priority (higher = preferred)
   - Filter out disabled processors

4. **Capability Check**
   - For each candidate, call `can_process()`
   - Use first processor that returns True

5. **Fallback**
   - If no processor matches, use generic line-based chunking
   - Emit warning about fallback usage

### Selection Flow

```
File Input
    ↓
File Type Detection ←→ Extension Check
    ↓                      ↓
Processor Candidates (union)
    ↓
Filter by Enabled Status
    ↓
Sort by Priority
    ↓
For each processor:
    can_process() ?
        Yes → Use processor
        No → Try next
    ↓
No matches → Generic fallback
```

## Configuration

### ChunkerConfig Integration

Pass a `ChunkerConfig` to set `enabled`, `priority` and `config` of processors and to load plugin directories. The configuration file must exist:

```python
from pathlib import Path

from chunker.chunker_config import ChunkerConfig
from chunker.fallback import SlidingWindowFallback

fallback = SlidingWindowFallback(
    chunker_config=ChunkerConfig(Path("chunker.config.yaml"))
)
```

```yaml
processors:
  markdown_processor:
    enabled: true
    priority: 100

  log_processor:
    enabled: false

  my_processor:  # from a plugin directory
    config:
      window_size: 1000

chunker:
  plugin_dirs:
    - ./custom_processors
    - ~/.chunker/processors
```

The built-in fallbacks of `chunk_text()` and the zero-config API are created without a `ChunkerConfig`, so these settings don't reach them.

### Processor Configuration

A processor gets its `config` mapping in the constructor, as `self.config`. The built-in `markdown_processor` and `log_processor` ignore it. They also ignore the `FallbackConfig` that you pass to `SlidingWindowFallback`, and always use 50 lines.

## Custom Processor Development

### Creating a Custom Processor

```python
from chunker.fallback import TextProcessor
from chunker.types import CodeChunk

class MyCustomProcessor(TextProcessor):
    """Custom processor for specific file format."""
    
    def can_process(self, content: str, file_path: str) -> bool:
        """Check if this processor can handle the content."""
        return file_path.endswith('.myformat') or 'MAGIC_STRING' in content
    
    def process(self, content: str, file_path: str) -> list[CodeChunk]:
        """Process content into chunks."""
        chunks = []
        # Custom processing logic
        return chunks
```

### Registering Custom Processors

1. **Runtime Registration**:
```python
from chunker.fallback import SlidingWindowFallback
from chunker.fallback.detection.file_type import FileType

fallback = SlidingWindowFallback()
fallback.register_custom_processor(
    name="my_processor",
    processor_class=MyCustomProcessor,
    file_types={FileType.TEXT},
    extensions={'.myformat'},
    priority=150
)
```

2. **Plugin Directory**:
   - Place processor in plugin directory
   - Name file as `*_processor.py`
   - Include `processor_info()` static method that returns a `ProcessorInfo`
   - The file is executed when `SlidingWindowFallback` is created

3. **Configuration**:
   - The `processors` section sets enabled status, priority and `config` of built-in and plugin processors
   - It does not register a processor, and has no effect on processors registered at runtime

## Processor Chaining

To run several registered processors over one file:

```python
# None if a name is not registered
chain = fallback.create_processor_chain([
    'markdown_processor',
    'my_processor'
])

if chain:
    chunks = chain.process(content, file_path)
```

Each processor whose `can_process()` returns True gets the whole content, so the chunks can overlap or repeat.

## Performance Optimization

### Processor Caching

- Processors are instantiated once and cached
- Reduces overhead for repeated processing
- Cache cleared when processor is unregistered
- To turn off `markdown_processor` or `log_processor`, use `disable_processor()`: after `unregister()`, `chunk_text()` raises `KeyError` for their files

### Priority-Based Selection

- Higher priority processors checked first
- Avoids unnecessary capability checks
- Custom processors can override built-ins

### Lazy Loading

- Processor objects are created on first use
- Built-in processors are registered and plugin directories are scanned when `SlidingWindowFallback` is created

## API Reference

### SlidingWindowFallback

```python
class SlidingWindowFallback(FallbackChunker):
    def __init__(self, config: FallbackConfig | None = None, chunker_config: ChunkerConfig | None = None)
    def chunk_text(self, content: str, file_path: str, language: str | None = None) -> list[CodeChunk]
    def chunk_file(self, file_path: str) -> list[CodeChunk]  # reads the file as UTF-8
    def chunk_in_memory(self, content: str) -> list[CodeChunk]  # without processors
    def register_custom_processor(self, name: str, processor_class: type[TextProcessor],
                                  file_types: set[FileType], extensions: set[str], priority: int = 50) -> None
    def enable_processor(self, name: str) -> None
    def disable_processor(self, name: str) -> None
    def get_processor_info(self, file_path: str) -> dict[str, Any]
    def create_processor_chain(self, processor_names: list[str]) -> ProcessorChain | None
```

### TextProcessor

```python
class TextProcessor(ABC):
    def __init__(self, config: dict[str, Any] | None = None)

    @abstractmethod
    def can_process(self, content: str, file_path: str) -> bool
    
    @abstractmethod
    def process(self, content: str, file_path: str) -> list[CodeChunk]
    
    def get_metadata(self) -> dict[str, Any]
```

### ProcessorRegistry

```python
class ProcessorRegistry:
    def register(self, processor_info: ProcessorInfo) -> None
    def unregister(self, name: str) -> None
    def get_processor(self, name: str) -> TextProcessor | None
    def find_processors(self, file_path: str, file_type: FileType | None = None) -> list[str]
    def list_processors(self) -> list[ProcessorInfo]
```

## Best Practices

1. **Processor Priority**
   - Built-in: 40-60
   - Enhanced built-in: 80-100
   - Custom/specialized: 120-200

2. **File Type Support**
   - Be specific with file types
   - Include common extensions
   - `can_process()` is only called for registered file types and extensions, so register all that it should see

3. **Error Handling**
   - An empty list counts as success: the file then has no chunks
   - To pass a file on to the next processor, or to line-based chunking, raise `AttributeError`, `FileNotFoundError` or `IndexError` in `process()`. Other exceptions reach the caller
   - `ErrorSafeSlidingWindowFallback` from `chunker.sliding_window` passes the file on after any exception in `process()`. Its `register_custom_processor()` calls the two sets `supported_file_types` and `supported_extensions`

4. **Performance**
   - Avoid expensive operations in `can_process()`
   - Cache compiled regexes
   - Process incrementally for large files

5. **Chunk Quality**
   - Preserve semantic boundaries
   - Include appropriate context
   - Set accurate line/byte positions

## Integration with Main Chunker

The SlidingWindowFallback is used by:

1. The zero-config API, if it detects no language, the grammar is not available or parsing raises `ParserError`. If the language is BAML, it raises the error instead. For text without a file it splits by lines, without processors
2. `IntelligentFallbackChunker`, if it decides for text chunking
3. `chunk_text()` and `chunk_file()`, only if the syntax tree is too deep to walk (`RecursionError`). For an unknown language they raise `LanguageNotFoundError`

Chunks of a processor have `processor` and `processor_type` in `metadata`; chunks of the line-based fallback don't. The line-based fallback emits a `FallbackWarning` once per instance; a custom processor emits none.