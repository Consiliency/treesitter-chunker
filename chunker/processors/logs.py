"""Log file processor with timestamp-based chunking and session detection.

This module implements specialized processing for log files, supporting various
formats (syslog, apache, custom) with features like:
- Timestamp-based chunking
- Log level grouping
- Session boundary detection
- Error context extraction
- Multi-line log entry handling
"""

import re
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from io import StringIO
from itertools import groupby
from pathlib import Path
from typing import Any

from dateutil import parser

from .base import SpecializedProcessor, TextChunk

LOG_PATTERNS = {
    "log4j": re.compile(
        r"^(?P<timestamp>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}[,\.]\d{3})\s+(?P<level>\w+)\s+\[(?P<thread>[^\]]+)\]\s+(?P<logger>\S+)\s*-\s*(?P<message>.*?)$",
    ),
    "syslog": re.compile(
        r"^(?P<timestamp>\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+(?P<hostname>\S+)\s+(?P<process>[^\[\s]+)(?:\[(?P<pid>\d+)\])?\s*:\s*(?P<message>.*?)$",
    ),
    "apache": re.compile(
        r'^(?P<ip>\S+)\s+\S+\s+\S+\s+\[(?P<timestamp>[^\]]+)\]\s+"(?P<request>[^"]+)"\s+(?P<status>\d+)\s+(?P<size>\S+)(?:\s+"(?P<referer>[^"]+)"\s+"(?P<agent>[^"]+)")?',
    ),
    "iso_timestamp": re.compile(
        r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[,\.]\d+)?(?:Z|[+-]\d{2}:?\d{2}|[+-](?:[01]\d|2[0-3])(?![\w.:-]))?)\s*(?:\[(?P<level>\w+)\])?\s*(?P<message>.*?)$",
    ),
    "generic_timestamp": re.compile(
        r"^(?P<timestamp>(?:\d{4}[-/]\d{2}[-/]\d{2}|\w{3}\s+\d{1,2})\s+\d{2}:\d{2}:\d{2}(?:[,\.]\d+)?)\s+",
    ),
}
LOG_LEVELS = {
    "CRITICAL": re.compile(r"\b(?:CRITICAL|FATAL|EMERG(?:ENCY)?)\b", re.I),
    "ERROR": re.compile(r"\b(?:ERROR|ERR|SEVERE)\b", re.I),
    "WARNING": re.compile(r"\b(?:WARNING|WARN)\b", re.I),
    "INFO": re.compile(r"\b(?:INFO|INFORMATION|NOTICE)\b", re.I),
    "DEBUG": re.compile(r"\b(?:DEBUG|TRACE|VERBOSE)\b", re.I),
}
SESSION_PATTERNS = {
    "start": [
        re.compile(r"session\s+start|login|authentication\s+success", re.I),
        re.compile(r"connection\s+established|connected\s+from", re.I),
        re.compile(r"starting\s+service|server\s+started", re.I),
    ],
    "end": [
        re.compile(r"session\s+end|logout|disconnected", re.I),
        re.compile(r"connection\s+closed|connection\s+terminated", re.I),
        re.compile(r"stopping\s+service|server\s+stopped|shutdown", re.I),
    ],
}
STACK_TRACE_PATTERNS = [
    re.compile(r"^\s*at\s+[\w\.$]+\([\w\.]+:\d+\)"),
    re.compile(r'^\s*File\s+"[^"]+",\s+line\s+\d+'),
    re.compile(r"^\s*#\d+\s+0x[0-9a-fA-F]+\s+in\s+"),
    re.compile(r"^\s*\^\s*~+"),
    re.compile(r"^Caused by:|^Traceback|^Exception|^Stack trace:", re.I),
]


@dataclass
class LogEntry:
    """Represents a single log entry with parsed metadata."""

    content: str
    timestamp: datetime | None = None
    level: str | None = None
    line_numbers: list[int] = field(default_factory=list)
    byte_offsets: tuple[int, int] = (0, 0)
    metadata: dict[str, Any] = field(default_factory=dict)
    is_continuation: bool = False
    line_ending: str = ""


class LogProcessor(SpecializedProcessor):
    """Processor for log files with advanced chunking capabilities."""

    def __init__(self, config: dict[str, Any] | None = None):
        """Initialize log processor.

        Timestamps without an offset use UTC.

        Config options:
            chunk_by: 'time' | 'lines' | 'session' | 'level' (default: 'time')
            time_window: seconds for time-based chunking (default: 300)
            max_chunk_lines: maximum entries per chunk, or lines when streaming
                by lines (default: 1000)
            context_lines: lines around errors within a chunk (default: 5)
            detect_sessions: enable session detection (default: True)
            group_errors: split out error context and keep surrounding entries (default: True)
            patterns: additional custom patterns
        """
        super().__init__(config)
        if isinstance(self.config, dict):
            self.chunk_by = self.config.get("chunk_by", "time")
            self.time_window = timedelta(seconds=self.config.get("time_window", 300))
            self.max_chunk_lines = self.config.get("max_chunk_lines", 1000)
            self.context_lines = self.config.get("context_lines", 5)
            self.detect_sessions = self.config.get("detect_sessions", True)
            self.group_errors = self.config.get("group_errors", True)
        else:
            self.chunk_by = self.config.format_specific.get("chunk_by", "time")
            self.time_window = timedelta(
                seconds=self.config.format_specific.get("time_window", 300),
            )
            self.max_chunk_lines = self.config.format_specific.get(
                "max_chunk_lines",
                1000,
            )
            self.context_lines = self.config.format_specific.get("context_lines", 5)
            self.detect_sessions = self.config.format_specific.get(
                "detect_sessions",
                True,
            )
            self.group_errors = self.config.format_specific.get("group_errors", True)
        self._validate_config()
        self._init_patterns()
        self._buffer: deque[LogEntry] = deque()
        self._window_start: datetime | None = None
        self._current_session_id: str | None = None
        self._session_counter = 0

    def _validate_config(self) -> None:
        """Validate processor configuration."""
        valid_chunk_by = {"time", "lines", "session", "level"}
        if self.chunk_by not in valid_chunk_by:
            raise ValueError(
                f"Invalid chunk_by: {self.chunk_by}. Must be one of {valid_chunk_by}",
            )
        if self.time_window.total_seconds() <= 0:
            raise ValueError("time_window must be positive")
        if self.max_chunk_lines <= 0:
            raise ValueError("max_chunk_lines must be positive")

    def _init_patterns(self) -> None:
        """Initialize pattern matchers from config and defaults."""
        self.patterns = OrderedDict(LOG_PATTERNS)
        if isinstance(self.config, dict):
            custom_patterns = self.config.get("patterns", {})
        else:
            custom_patterns = self.config.format_specific.get("patterns", {})
        for name, pattern in custom_patterns.items():
            if isinstance(pattern, str):
                self.patterns[name] = re.compile(pattern)
            else:
                self.patterns[name] = pattern

    def can_handle(self, file_path: str, content: str | None = None) -> bool:
        """Check if this processor can handle the file."""
        return self.can_process(file_path, content)

    def can_process(self, file_path: str | Path, content: str | None = None) -> bool:
        """Check if this processor can handle the given file."""
        file_path = Path(file_path)
        log_extensions = {".log", ".txt", ".out"}
        if file_path.suffix.lower() in log_extensions:
            return True
        log_names = {"syslog", "messages", "access", "error", "debug"}
        if any(name in file_path.name.lower() for name in log_names):
            return True
        if content:
            lines = content.split("\n", 10)
            for line in lines:
                if self._detect_log_format(line):
                    return True
        return False

    def process_file(
        self,
        file_path: str | Path,
        _config: dict[str, Any] | None = None,
    ) -> list[TextChunk]:
        """Process a log file and return text chunks."""
        with Path(file_path).open(encoding="utf-8", newline="") as f:
            content = f.read()
        return self.process(content, Path(file_path))

    def process(self, content: str, _file_path: Path | None = None) -> list[TextChunk]:
        """Process log content and return chunks."""
        if not content or not content.strip():
            return []
        chunks = []
        entries = self._parse_entries(StringIO(content, newline=""))
        if self.chunk_by == "time":
            chunks = self._chunk_by_time(entries)
        elif self.chunk_by == "lines":
            chunks = self._chunk_by_lines(entries)
        elif self.chunk_by == "session":
            chunks = self._chunk_by_session(entries)
        elif self.chunk_by == "level":
            chunks = self._chunk_by_level(entries)
        return chunks

    def process_stream(
        self,
        stream: Iterator[str],
        _file_path: Path | None = None,
    ) -> Iterator[TextChunk]:
        """Process log content from a stream."""
        self._buffer.clear()
        self._window_start = None
        byte_offset = 0
        for line_number, line in enumerate(stream, 1):
            entry = self._parse_line(line.rstrip("\r\n"), line_number, byte_offset)
            entry.content = line
            end_byte = byte_offset + len(line.encode("utf-8"))
            entry.byte_offsets = (byte_offset, end_byte)
            if not line.endswith(("\n", "\r")):
                entry.line_ending = "\n"
            byte_offset = end_byte + len(entry.line_ending)
            self._buffer.append(entry)
            chunk = self._check_emit_chunk()
            if chunk:
                # Another stream can run, or this one can end, before the next line.
                buffer, window_start = self._buffer, self._window_start
                self._buffer, self._window_start = deque(), None
                yield chunk
                self._buffer, self._window_start = buffer, window_start
        if self._buffer:
            chunk = self._create_chunk_from_buffer()
            if chunk:
                yield chunk

    def _parse_entries(self, lines: Iterator[str]) -> list[LogEntry]:
        """Parse all log entries from lines."""
        entries = []
        current_entry = None
        byte_offset = 0
        for line_number, raw_line in enumerate(lines, 1):
            line = raw_line.rstrip("\r\n")
            line_ending = raw_line[len(line) :]
            end_byte = byte_offset + len(line.encode("utf-8"))
            if self._is_new_entry(line):
                if current_entry:
                    entries.append(current_entry)
                current_entry = self._parse_line(line, line_number, byte_offset)
            elif current_entry:
                current_entry.content += current_entry.line_ending + line
                current_entry.line_numbers.append(line_number)
                current_entry.byte_offsets = (
                    current_entry.byte_offsets[0],
                    end_byte,
                )
            else:
                current_entry = LogEntry(
                    content=line,
                    line_numbers=[line_number],
                    byte_offsets=(byte_offset, end_byte),
                    is_continuation=True,
                )
            current_entry.line_ending = line_ending
            byte_offset = end_byte + len(line_ending)
        if current_entry:
            current_entry.content += current_entry.line_ending
            current_entry.line_ending = ""
            current_entry.byte_offsets = (current_entry.byte_offsets[0], byte_offset)
            entries.append(current_entry)
        return entries

    def _parse_line(
        self,
        line: str,
        line_number: int,
        byte_offset: int,
    ) -> LogEntry:
        """Parse a single log line into a LogEntry."""
        line_bytes = len(line.encode("utf-8"))
        entry = LogEntry(
            content=line,
            line_numbers=[line_number],
            byte_offsets=(byte_offset, byte_offset + line_bytes),
        )
        for format_name, pattern in self.patterns.items():
            match = pattern.match(line)
            if match:
                groups = match.groupdict()
                entry.metadata["format"] = format_name
                if "timestamp" in groups:
                    entry.timestamp = self._parse_timestamp(
                        groups["timestamp"],
                        format_name,
                    )
                if groups.get("level"):
                    entry.level = groups["level"].upper()
                else:
                    entry.level = self._detect_log_level(line)
                for key, value in groups.items():
                    if key not in {"timestamp", "level", "message"}:
                        entry.metadata[key] = value
                break
        if not entry.metadata.get("format"):
            entry.level = self._detect_log_level(line)
        return entry

    def _is_new_entry(self, line: str) -> bool:
        """Check if line starts a new log entry."""
        if not line.strip():
            return False
        for pattern in self.patterns.values():
            if pattern.match(line):
                return True
        for pattern in STACK_TRACE_PATTERNS:
            if pattern.match(line):
                return False
        return not line[0].isspace()

    def _detect_log_format(self, line: str) -> str | None:
        """Detect log format from a line."""
        for format_name, pattern in self.patterns.items():
            if pattern.match(line):
                return format_name
        return None

    @staticmethod
    def _detect_log_level(line: str) -> str | None:
        """Detect log level from line content."""
        for level, pattern in LOG_LEVELS.items():
            if pattern.search(line):
                return level
        return None

    @staticmethod
    def _parse_timestamp(timestamp_str: str, format_name: str) -> datetime | None:
        """Parse a timestamp, or return ``None`` if it is not valid."""
        try:
            if format_name == "syslog":
                current_year = datetime.now().year
                dt = datetime.strptime(
                    f"{current_year} {timestamp_str}",
                    "%Y %b %d %H:%M:%S",
                )
                return dt.replace(tzinfo=UTC)
            if format_name == "apache":
                return datetime.strptime(timestamp_str, "%d/%b/%Y:%H:%M:%S %z")
            if format_name == "iso_timestamp":
                with suppress(ValueError):
                    dt = datetime.fromisoformat(timestamp_str)
                    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
            if format_name in {"iso_timestamp", "log4j"}:
                formats = [
                    "%Y-%m-%d %H:%M:%S,%f",
                    "%Y-%m-%d %H:%M:%S.%f",
                    "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%dT%H:%M:%S.%f",
                    "%Y-%m-%dT%H:%M:%S%z",
                    "%Y-%m-%dT%H:%M:%S.%f%z",
                ]
                for fmt in formats:
                    try:
                        dt = datetime.strptime(timestamp_str, fmt)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=UTC)
                        return dt
                    except ValueError:
                        continue
            else:
                try:
                    dt = parser.parse(timestamp_str)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=UTC)
                    return dt
                except (IndexError, KeyError):
                    pass
        except (ValueError, OverflowError, IndexError, KeyError):
            # The text only looks like a timestamp, such as ``JOB 42 12:00:00``.
            pass
        return None

    def _chunk_by_time(self, entries: list[LogEntry]) -> list[TextChunk]:
        """Create chunks based on time windows."""
        if not entries:
            return []
        chunks: list[TextChunk] = []
        current_chunk_entries = []
        chunk_start_time = None
        for entry in entries:
            if entry.timestamp:
                if chunk_start_time is None:
                    chunk_start_time = entry.timestamp
                if (
                    chunk_start_time
                    and entry.timestamp - chunk_start_time > self.time_window
                ):
                    self._append_chunks(chunks, current_chunk_entries)
                    current_chunk_entries = [entry]
                    chunk_start_time = entry.timestamp
                else:
                    current_chunk_entries.append(entry)
            else:
                current_chunk_entries.append(entry)
            if len(current_chunk_entries) >= self.max_chunk_lines:
                self._append_chunks(chunks, current_chunk_entries)
                current_chunk_entries = []
                chunk_start_time = None
        self._append_chunks(chunks, current_chunk_entries)
        return chunks

    def _chunk_by_lines(self, entries: list[LogEntry]) -> list[TextChunk]:
        """Create chunks based on line count."""
        chunks: list[TextChunk] = []
        for i in range(0, len(entries), self.max_chunk_lines):
            self._append_chunks(chunks, entries[i : i + self.max_chunk_lines])
        return chunks

    def _chunk_by_session(self, entries: list[LogEntry]) -> list[TextChunk]:
        """Create chunks based on session boundaries."""
        if not self.detect_sessions:
            return self._chunk_by_time(entries)
        chunks: list[TextChunk] = []
        current_session_entries = []
        for entry in entries:
            if self._is_session_start(entry):
                if current_session_entries:
                    self._append_chunks(
                        chunks,
                        current_session_entries,
                        session_id=self._get_session_id(),
                    )
                self._session_counter += 1
                current_session_entries = [entry]
            elif self._is_session_end(entry):
                current_session_entries.append(entry)
                self._append_chunks(
                    chunks,
                    current_session_entries,
                    session_id=self._get_session_id(),
                )
                current_session_entries = []
            else:
                current_session_entries.append(entry)
            if len(current_session_entries) >= self.max_chunk_lines:
                self._append_chunks(
                    chunks,
                    current_session_entries,
                    session_id=self._get_session_id(),
                )
                current_session_entries = []
        if current_session_entries:
            self._append_chunks(
                chunks,
                current_session_entries,
                session_id=self._get_session_id(),
            )
        return chunks

    def _chunk_by_level(self, entries: list[LogEntry]) -> list[TextChunk]:
        """Create chunks from consecutive entries at the same log level."""
        chunks: list[TextChunk] = []
        for level, group in groupby(
            entries, key=lambda entry: entry.level or "UNKNOWN"
        ):
            level_entries = list(group)
            for i in range(0, len(level_entries), self.max_chunk_lines):
                chunk_entries = level_entries[i : i + self.max_chunk_lines]
                self._append_chunks(chunks, chunk_entries, log_level=level)
        return chunks

    def _append_chunks(
        self,
        chunks: list[TextChunk],
        entries: list[LogEntry],
        **metadata: Any,
    ) -> None:
        """Append error context and any surrounding entries in source order."""
        if self.group_errors:
            errors = [
                i
                for i, entry in enumerate(entries)
                if entry.level in {"ERROR", "CRITICAL"}
            ]
            if errors:
                first, last = errors[0], errors[-1]
                context_start = entries[first].line_numbers[0] - self.context_lines
                context_end = entries[last].line_numbers[-1] + self.context_lines
                while (
                    first > 0 and entries[first - 1].line_numbers[-1] >= context_start
                ):
                    first -= 1
                while (
                    last + 1 < len(entries)
                    and entries[last + 1].line_numbers[0] <= context_end
                ):
                    last += 1
                if first:
                    chunks.append(self._create_chunk(entries[:first], **metadata))
                chunks.append(
                    self._create_chunk(
                        entries[first : last + 1],
                        has_errors=True,
                        error_count=sum(len(entries[i].line_numbers) for i in errors),
                        **metadata,
                    ),
                )
                entries = entries[last + 1 :]
        if entries:
            chunks.append(self._create_chunk(entries, **metadata))

    @staticmethod
    def _is_session_start(entry: LogEntry) -> bool:
        """Check if entry indicates session start."""
        for pattern in SESSION_PATTERNS["start"]:
            if pattern.search(entry.content):
                return True
        return False

    @staticmethod
    def _is_session_end(entry: LogEntry) -> bool:
        """Check if entry indicates session end."""
        return any(pattern.search(entry.content) for pattern in SESSION_PATTERNS["end"])

    def _get_session_id(self) -> str:
        """Get current session ID."""
        return f"session_{self._session_counter}"

    @classmethod
    def _create_chunk(cls, entries: list[LogEntry], **extra_metadata: Any) -> TextChunk:
        """Create a TextChunk from a list of LogEntry objects."""
        content = "".join(entry.content + entry.line_ending for entry in entries[:-1])
        content += entries[-1].content
        all_lines = [item for entry in entries for item in entry.line_numbers]
        start_line = min(all_lines)
        end_line = max(all_lines)
        start_byte = entries[0].byte_offsets[0]
        end_byte = entries[-1].byte_offsets[1]
        metadata = {
            "entry_count": len(entries),
            "formats": list(
                {e.metadata.get("format") for e in entries if e.metadata.get("format")},
            ),
            "levels": list({e.level for e in entries if e.level}),
            **extra_metadata,
        }
        timestamps = [e.timestamp for e in entries if e.timestamp]
        if timestamps:
            metadata["start_time"] = min(timestamps).isoformat()
            metadata["end_time"] = max(timestamps).isoformat()
        return TextChunk(
            content=content,
            start_line=start_line,
            end_line=end_line,
            start_byte=start_byte,
            end_byte=end_byte,
            metadata=metadata,
            chunk_type="log",
        )

    def _check_emit_chunk(self) -> TextChunk | None:
        """Check if buffer should be emitted as a chunk."""
        if not self._buffer:
            return None
        if self._window_start is None:
            self._window_start = self._buffer[-1].timestamp
        should_emit = False
        if (
            self.chunk_by == "lines"
            and len(
                self._buffer,
            )
            >= self.max_chunk_lines
        ):
            should_emit = True
        elif self.chunk_by == "time" and len(self._buffer) > 1:
            entry = self._buffer[-1]
            if (
                entry.timestamp
                and self._window_start
                and entry.timestamp - self._window_start > self.time_window
            ):
                # As in process(), this entry starts the next window.
                self._buffer.pop()
                chunk = self._create_chunk_from_buffer()
                self._buffer.append(entry)
                self._window_start = entry.timestamp
                return chunk
        elif self.chunk_by == "session":
            for entry in self._buffer:
                if self._is_session_end(entry):
                    should_emit = True
                    break
        if should_emit:
            return self._create_chunk_from_buffer()
        return None

    def _create_chunk_from_buffer(self) -> TextChunk | None:
        """Create chunk from current buffer and clear it."""
        if not self._buffer:
            return None
        entries = list(self._buffer)
        self._buffer.clear()
        self._window_start = None
        return self._create_chunk(entries)

    @staticmethod
    def get_supported_formats() -> list[str]:
        """Get list of supported file formats."""
        return [".log", ".txt", ".out"]

    def get_metadata(self) -> dict[str, Any]:
        """Get processor metadata."""
        metadata = super().get_metadata()
        metadata.update(
            {
                "chunk_by": self.chunk_by,
                "time_window": self.time_window.total_seconds(),
                "max_chunk_lines": self.max_chunk_lines,
                "context_lines": self.context_lines,
                "detect_sessions": self.detect_sessions,
                "group_errors": self.group_errors,
                "pattern_names": list(self.patterns.keys()),
            },
        )
        return metadata
