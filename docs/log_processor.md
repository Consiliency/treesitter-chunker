# Log Processor Documentation

The `LogProcessor` handles various log file formats. It supports timestamp-based chunking, session detection, log level grouping, and error context grouping.

## Features

- **Multi-format Support**: Automatically detects and parses various log formats (syslog, Apache, ISO timestamps, Log4j, etc.)
- **Flexible Chunking Strategies**: Time-based, line-based, session-based, or log level-based chunking
- **Session Detection**: Finds session boundaries by phrases such as `login`, `session start`, `logout` and `disconnected`
- **Error Context Grouping**: Groups errors with nearby entries and keeps every entry in source order (on by default)
- **Streaming Support**: `process_stream()` reads a log line by line and yields chunks as they are complete
- **Multi-line Entry Handling**: Keeps stack traces and other continuation lines with the entry before them (not in `process_stream()`)
- **Custom Pattern Support**: Add your own log format patterns

## Installation

The LogProcessor is part of the treesitter-chunker package:

```bash
pip install treesitter-chunker
```

## Basic Usage

```python
from chunker.processors.logs import LogProcessor

# Create a processor with default settings
processor = LogProcessor()

# Process a log file
chunks = processor.process_file('application.log')

# Or process text that is already in memory
with open('application.log', encoding='utf-8', newline='') as f:
    chunks = processor.process(f.read())

# Each chunk contains:
for chunk in chunks:
    print(f"Lines {chunk.start_line}-{chunk.end_line}")
    print(f"Formats detected: {chunk.metadata['formats']}")
    print(f"Log levels: {chunk.metadata['levels']}")
```

Line numbers start at 1. The zero-based UTF-8 byte span
`[chunk.start_byte, chunk.end_byte)` selects exactly `chunk.content`.

## Configuration Options

### Chunking Strategies

```python
# Time-based chunking (default)
processor = LogProcessor(config={
    'chunk_by': 'time',
    'time_window': 300  # 5 minutes
})

# Line-based chunking
processor = LogProcessor(config={
    'chunk_by': 'lines',
    'max_chunk_lines': 1000  # Log entries; an entry with several lines counts once
})

# Session-based chunking
processor = LogProcessor(config={
    'chunk_by': 'session',
    'detect_sessions': True
})

# Log level-based chunking
processor = LogProcessor(config={
    'chunk_by': 'level'
})
```

The values shown for `time_window`, `max_chunk_lines` and `detect_sessions` are the defaults. `max_chunk_lines` also limits the chunks of the other strategies. Level-based chunking groups consecutive entries with the same level.

### Error Context Grouping

```python
processor = LogProcessor(config={
    'group_errors': True,  # Default
    'context_lines': 5  # Include 5 lines before/after errors (default)
})
```

Within each chunk, the processor groups the entries from `context_lines`
before the first `ERROR` or `CRITICAL` entry through `context_lines` after the
last. Entries touched by that range stay whole. Earlier and later entries
form their own chunks in source order. Each chunk's metadata describes its
own entries. Set `'group_errors': False` to use the chunk boundaries from
`chunk_by` alone.

### Custom Patterns

```python
# Add custom log format patterns
processor = LogProcessor(config={
    'patterns': {
        'custom_app': r'^(?P<timestamp>\d{2}:\d{2}:\d{2})\s+\[(?P<level>\w+)\]\s+(?P<message>.*)'
    }
})
```

Custom patterns are tried after the built-in ones, and the first match wins. To replace a built-in pattern, use its name (see below). In a pattern with a new name, the `timestamp` group must be a time that `dateutil` can parse, otherwise processing raises an error; a time without a date gets today's date.

## Supported Log Formats

### Built-in Formats

The name in parentheses is the one in `chunk.metadata['formats']`.

1. **Syslog Format** (`syslog`)
   ```
   Jan  1 00:00:00 hostname process[1234]: message
   ```

2. **Apache Common/Combined Log Format** (`apache`)
   ```
   192.168.1.1 - - [01/Jan/2024:00:00:00 +0000] "GET / HTTP/1.1" 200 1234
   ```

3. **ISO Timestamp Format** (`iso_timestamp`)
   ```
   2024-01-01 12:00:00,000 [INFO] message
   2024-01-01T12:00:00.000Z [DEBUG] message
   ```

4. **Java/Log4j Format** (`log4j`)
   ```
   2024-01-01 12:00:00,000 INFO [Thread-1] com.example.Class - message
   ```

5. **Generic Timestamp Format** (`generic_timestamp`)
   ```
   2024/01/01 12:00:00 message
   ```

### Timestamps

UTC offsets are read in Apache logs and in ISO timestamps. An ISO timestamp has a
space or a `T` between the date and time, and can include fractional seconds. Its
offset is `Z`, `+HH:MM`, `+HHMM` or `+HH`, also with `-`, and follows the time directly.
Timestamps without an offset are taken as UTC, and syslog lines get the current year.
When the parser rejects a timestamp that a built-in pattern matched, the line stays
an entry without a timestamp.

### Log Level Detection

The processor recognizes standard log levels:
- CRITICAL/FATAL/EMERGENCY
- ERROR/ERR/SEVERE
- WARNING/WARN
- INFO/INFORMATION/NOTICE
- DEBUG/TRACE/VERBOSE

A level found in the text of a line is reported as the first name in its row. A level in its own field, such as `[fatal]` after an ISO timestamp, is only converted to uppercase, and `FATAL` then does not count as an error for error grouping.

## Advanced Usage

### Streaming Large Files

```python
def process_large_log(file_path):
    processor = LogProcessor(config={
        'chunk_by': 'time',
        'time_window': 60
    })
    
    def line_generator():
        with open(file_path, encoding='utf-8', newline='') as f:
            yield from f
    
    for chunk in processor.process_stream(line_generator()):
        # Process each chunk as it's generated
        process_chunk(chunk)
```

Streaming differs from `process()`:

- Every line is its own entry, so a stack trace can be split.
- `group_errors` has no effect, and `session_id`, `log_level`, `has_errors` and `error_count` are not set.
- `max_chunk_lines` works only with `'chunk_by': 'lines'`.
- With `'chunk_by': 'level'`, or when the timestamps can't be read in time mode, the whole log ends up in one chunk.
- Each chunk keeps its last line ending. `process()` leaves out the line ending between two chunks.

Pass the original line endings to keep byte offsets aligned with the file.
When a streamed item has no line ending and another item follows, offsets
and the text inside a chunk use one LF between them.

### Session Tracking

```python
processor = LogProcessor(config={
    'chunk_by': 'session',
    'detect_sessions': True
})

chunks = processor.process(log_content)

# Group chunks by session
sessions = {}
for chunk in chunks:
    session_id = chunk.metadata.get('session_id')
    if session_id:
        sessions.setdefault(session_id, []).append(chunk)
```

### Error Analysis

```python
processor = LogProcessor(config={
    'group_errors': True,
    'context_lines': 10
})

chunks = processor.process(log_content)

# Find chunks with errors
error_chunks = [c for c in chunks if c.metadata.get('has_errors')]

for chunk in error_chunks:
    print(f"Found {chunk.metadata['error_count']} lines in error entries")
    # Analyze error patterns, extract stack traces, etc.
```

## Chunk Metadata

Each chunk includes metadata about its contents:

```python
{
    'entry_count': 42,              # Number of log entries
    'formats': ['syslog', 'iso_timestamp'],  # Detected log formats
    'levels': ['INFO', 'ERROR'],    # Log levels present
    'start_time': '2024-01-01T00:00:00+00:00',  # Earliest timestamp, if one was read
    'end_time': '2024-01-01T00:05:00+00:00',    # Latest timestamp, if one was read
    'session_id': 'session_1',      # Only with chunk_by 'session'
    'has_errors': True,             # Only with group_errors, for chunks with errors
    'error_count': 3,               # Same; lines that belong to error entries
    'log_level': 'ERROR'            # Only with chunk_by 'level'
}
```

## Performance Considerations

1. **Memory Usage**: `process()` and `process_file()` hold the whole log in memory. For very large files, use streaming mode.

2. **Pattern Matching**: Each line is matched against the built-in patterns and then against your own, until one matches. Add only the patterns that you need.

3. **Chunk Size**: In streaming mode, shorter time windows or fewer lines per chunk use less memory.

## Best Practices

1. **Choose Appropriate Chunking Strategy**:
   - Use time-based for time-series analysis
   - Use session-based for user activity tracking
   - Use level-based for error analysis
   - Use line-based for simple splitting

2. **Configure Time Windows**: Match your time windows to your log rotation schedule or analysis needs.

3. **Handle Multi-line Entries**: A line in a known log format starts a new entry. Otherwise, blank and indented lines and typical lines of a stack trace, such as `Traceback`, `Caused by: ...`, `File "app.py", line 12` or `at com.example.Main.run(Main.java:12)`, belong to the entry before them. A line that is not recognized, such as `ValueError: ...` at the end of a traceback, starts a new entry.

4. **Test Format Detection**: Verify that your log formats are correctly detected. Add custom patterns if needed.

5. **Monitor Memory Usage**: For production use with large files, implement monitoring and use streaming mode when appropriate.

## Examples

See the `examples/logs/` directory for sample log files and `examples/demo_log_processor.py` for comprehensive usage examples.
