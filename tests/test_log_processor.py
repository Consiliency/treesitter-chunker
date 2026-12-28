"""Tests for the LogProcessor module."""

from pathlib import Path
from textwrap import dedent

import pytest

from chunker.processors.logs import LogProcessor


class TestLogProcessor:
    """Test suite for LogProcessor."""

    @pytest.fixture
    def processor(self):
        """Create a default LogProcessor instance."""
        return LogProcessor()

    @staticmethod
    @pytest.fixture
    def syslog_content():
        """Sample syslog format content."""
        return dedent(
            """
            Jan  1 00:00:00 server01 sshd[1234]: Accepted password for user from 192.168.1.100 port 22 ssh2
            Jan  1 00:00:01 server01 sshd[1234]: pam_unix(sshd:session): session opened for user user
            Jan  1 00:05:00 server01 kernel: [123456.789] Out of memory: Kill process 5678
            Jan  1 00:05:01 server01 kernel: [123456.790] Killed process 5678 (apache2) total-vm:123456kB
            Jan  1 00:10:00 server01 sshd[1234]: pam_unix(sshd:session): session closed for user user
        """,
        ).strip()

    @staticmethod
    @pytest.fixture
    def apache_content():
        """Sample Apache log content."""
        return dedent(
            """
            192.168.1.100 - - [01/Jan/2024:00:00:00 +0000] "GET /index.html HTTP/1.1" 200 1234
            192.168.1.100 - - [01/Jan/2024:00:00:01 +0000] "GET /style.css HTTP/1.1" 200 5678
            192.168.1.101 - - [01/Jan/2024:00:00:02 +0000] "GET /api/data HTTP/1.1" 500 123
            192.168.1.101 - - [01/Jan/2024:00:00:03 +0000] "GET /favicon.ico HTTP/1.1" 404 0
            192.168.1.102 - - [01/Jan/2024:00:05:00 +0000] "POST /api/login HTTP/1.1" 200 456
        """,
        ).strip()

    @staticmethod
    @pytest.fixture
    def application_log_content():
        """Sample application log with ISO timestamps and levels."""
        return dedent(
            """
            2024-01-01 00:00:00,000 [INFO] Application starting up
            2024-01-01 00:00:01,000 [INFO] Loading configuration from config.yaml
            2024-01-01 00:00:02,000 [DEBUG] Configuration loaded: {'host': 'localhost', 'port': 8080}
            2024-01-01 00:00:03,000 [INFO] Starting web server on localhost:8080
            2024-01-01 00:00:04,000 [ERROR] Failed to bind to port 8080: Address already in use
            2024-01-01 00:00:05,000 [ERROR] Traceback (most recent call last):
              File "server.py", line 42, in start_server
                server.bind(('localhost', 8080))
            OSError: [Errno 98] Address already in use
            2024-01-01 00:00:06,000 [CRITICAL] Application failed to start
            2024-01-01 00:00:07,000 [INFO] Shutting down
        """,
        ).strip()

    @staticmethod
    @pytest.fixture
    def java_log_content():
        """Sample Java/Log4j style log content."""
        return dedent(
            """
            2024-01-01 00:00:00,000 INFO [main] com.example.Application - Starting Application v1.0.0
            2024-01-01 00:00:01,000 DEBUG [main] com.example.config.ConfigLoader - Loading properties from application.properties
            2024-01-01 00:00:02,000 INFO [main] com.example.db.DatabaseConnection - Connecting to database: jdbc:mysql://localhost:3306/mydb
            2024-01-01 00:00:03,000 ERROR [main] com.example.db.DatabaseConnection - Failed to connect to database
            java.sql.SQLException: Access denied for user 'root'@'localhost'
                at com.mysql.jdbc.SQLError.createSQLException(SQLError.java:1074)
                at com.mysql.jdbc.MysqlIO.checkErrorPacket(MysqlIO.java:4120)
                at com.mysql.jdbc.MysqlIO.checkErrorPacket(MysqlIO.java:4052)
            2024-01-01 00:00:04,000 FATAL [main] com.example.Application - Application startup failed
        """,
        ).strip()

    @classmethod
    def test_can_process_log_files(cls, processor):
        """Test file type detection."""
        assert processor.can_process(Path("/var/log/syslog"))
        assert processor.can_process(Path("application.log"))
        assert processor.can_process(Path("debug.txt"))
        assert processor.can_process(Path("error.out"))
        log_content = "2024-01-01 00:00:00 [INFO] Test message"
        assert processor.can_process(Path("test.txt"), log_content)
        assert not processor.can_process(Path("script.py"))
        assert not processor.can_process(Path("data.json"))

    @staticmethod
    def test_parse_syslog_format(processor, syslog_content):
        """Test parsing of syslog format."""
        chunks = processor.process(syslog_content)
        assert len(chunks) > 0
        chunk = chunks[0]
        assert chunk.chunk_type == "log"
        assert chunk.metadata["entry_count"] > 0
        assert "syslog" in chunk.metadata["formats"]

    @staticmethod
    def test_parse_apache_format(processor, apache_content):
        """Test parsing of Apache log format."""
        chunks = processor.process(apache_content)
        assert len(chunks) > 0
        chunk = chunks[0]
        assert "apache" in chunk.metadata["formats"]
        assert chunk.metadata["entry_count"] > 0

    @staticmethod
    def test_parse_application_logs(processor, application_log_content):
        """Test parsing of application logs with ISO timestamps."""
        chunks = processor.process(application_log_content)
        assert len(chunks) > 0
        chunk = chunks[0]
        assert "iso_timestamp" in chunk.metadata["formats"]
        assert set(chunk.metadata["levels"]) >= {"INFO", "ERROR", "CRITICAL"}

    @staticmethod
    def test_parse_java_logs(processor, java_log_content):
        """Test parsing of Java/Log4j style logs with stack traces."""
        chunks = processor.process(java_log_content)
        assert len(chunks) > 0
        chunk = chunks[0]
        assert "log4j" in chunk.metadata["formats"]
        assert "java.sql.SQLException" in chunk.content

    @classmethod
    def test_chunk_by_time(cls, processor, application_log_content):
        """Test time-based chunking."""
        processor = LogProcessor(config={"chunk_by": "time", "time_window": 5})
        chunks = processor.process(application_log_content)
        assert len(chunks) >= 2
        for chunk in chunks:
            if "start_time" in chunk.metadata:
                assert "end_time" in chunk.metadata

    @classmethod
    def test_chunk_by_lines(cls, processor, application_log_content):
        """Test line-based chunking."""
        processor = LogProcessor(config={"chunk_by": "lines", "max_chunk_lines": 3})
        chunks = processor.process(application_log_content)
        for chunk in chunks:
            assert chunk.metadata["entry_count"] <= 3

    @classmethod
    def test_chunk_by_level(cls, processor, application_log_content):
        """Test log level-based chunking."""
        processor = LogProcessor(config={"chunk_by": "level"})
        chunks = processor.process(application_log_content)
        level_chunks = {}
        for chunk in chunks:
            level = chunk.metadata.get("log_level")
            if level:
                level_chunks[level] = chunk
        assert "ERROR" in level_chunks
        assert "INFO" in level_chunks
        assert "CRITICAL" in level_chunks

    @classmethod
    def test_session_detection(cls):
        """Test session boundary detection."""
        content = dedent(
            """
            2024-01-01 00:00:00 [INFO] User login successful for user123
            2024-01-01 00:00:01 [INFO] Session started for user123
            2024-01-01 00:00:02 [INFO] User accessed /dashboard
            2024-01-01 00:00:03 [INFO] User accessed /profile
            2024-01-01 00:00:04 [INFO] User logout initiated
            2024-01-01 00:00:05 [INFO] Session ended for user123
            2024-01-01 00:01:00 [INFO] User login successful for user456
            2024-01-01 00:01:01 [INFO] Session started for user456
        """,
        ).strip()
        processor = LogProcessor(
            config={"chunk_by": "session", "detect_sessions": True},
        )
        chunks = processor.process(content)
        assert len(chunks) >= 2
        for chunk in chunks:
            assert "session_id" in chunk.metadata

    @classmethod
    def test_error_context_grouping(cls):
        """Test error context extraction."""
        content = dedent(
            """
            2024-01-01 00:00:00 [INFO] Processing request 123
            2024-01-01 00:00:01 [INFO] Validating input data
            2024-01-01 00:00:02 [ERROR] Validation failed: Invalid format
            2024-01-01 00:00:03 [ERROR] Request 123 failed
            2024-01-01 00:00:04 [INFO] Sending error response
            2024-01-01 00:00:05 [INFO] Request completed
            2024-01-01 00:00:10 [INFO] Processing request 124
            2024-01-01 00:00:11 [INFO] Request 124 successful
        """,
        ).strip()
        processor = LogProcessor(
            config={
                "chunk_by": "lines",
                "max_chunk_lines": 100,
                "group_errors": True,
                "context_lines": 2,
            },
        )
        chunks = processor.process(content)
        error_chunks = [c for c in chunks if c.metadata.get("has_errors")]
        assert len(error_chunks) > 0
        error_chunk = error_chunks[0]
        assert error_chunk.metadata["error_count"] == 2
        assert "Processing request 123" in error_chunk.content
        assert "Sending error response" in error_chunk.content

    @classmethod
    def test_multiline_entries(cls, java_log_content):
        """Test handling of multi-line log entries (stack traces)."""
        processor = LogProcessor()
        chunks = processor.process(java_log_content)
        chunk = chunks[0]
        assert "java.sql.SQLException" in chunk.content
        assert "at com.mysql.jdbc.SQLError" in chunk.content
        entries = chunk.content.split("\n")
        error_idx = next(
            i for i, line in enumerate(entries) if "Failed to connect" in line
        )
        assert "SQLException" in entries[error_idx + 1]

    @staticmethod
    def test_streaming_processing(processor, application_log_content):
        """Test streaming log processing."""
        lines = application_log_content.split("\n")

        def line_generator():
            for line in lines:
                yield line + "\n"

        chunks = list(processor.process_stream(line_generator()))
        assert len(chunks) > 0
        batch_chunks = processor.process(application_log_content)
        assert len(chunks) == len(batch_chunks)

    @classmethod
    def test_timestamp_parsing(cls):
        """Test various timestamp format parsing."""
        processor = LogProcessor()
        test_cases = [
            ("2024-01-01 12:00:00,000", "iso_timestamp"),
            ("2024-01-01T12:00:00Z", "iso_timestamp"),
            ("2024-01-01T12:00:00.123+00:00", "iso_timestamp"),
            ("Jan  1 12:00:00", "syslog"),
            ("01/Jan/2024:12:00:00 +0000", "apache"),
        ]
        for timestamp_str, expected_format in test_cases:
            if expected_format == "syslog":
                line = f"{timestamp_str} hostname process: message"
            elif expected_format == "apache":
                line = f'127.0.0.1 - - [{timestamp_str}] "GET / HTTP/1.1" 200 0'
            else:
                line = f"{timestamp_str} [INFO] Test message"
            entry = processor._parse_line(line, 1, 0)
            assert entry.metadata.get("format") == expected_format
            if expected_format != "syslog":
                assert entry.timestamp is not None

    @classmethod
    def test_log_level_detection(cls):
        """Test log level detection from various formats."""
        processor = LogProcessor()
        test_cases = [
            ("[ERROR] Something went wrong", "ERROR"),
            ("CRITICAL: System failure", "CRITICAL"),
            ("Warning: Low memory", "WARNING"),
            ("INFO - Application started", "INFO"),
            ("DEBUG: Variable x = 42", "DEBUG"),
            ("Something bad happened", None),
        ]
        for line, expected_level in test_cases:
            level = processor._detect_log_level(line)
            assert level == expected_level

    @classmethod
    def test_custom_patterns(cls):
        """Test custom log pattern configuration."""
        custom_pattern = "^(?P<timestamp>\\d{2}:\\d{2}:\\d{2})\\s+\\[(?P<component>\\w+)\\]\\s+(?P<message>.*)"
        processor = LogProcessor(config={"patterns": {"custom": custom_pattern}})
        content = dedent(
            """
            12:00:00 [AUTH] User login attempt
            12:00:01 [AUTH] Login successful
            12:00:02 [API] Request received
        """,
        ).strip()
        chunks = processor.process(content)
        assert len(chunks) > 0
        assert "custom" in chunks[0].metadata["formats"]

    @classmethod
    def test_invalid_configuration(cls):
        """Test validation of invalid configurations."""
        with pytest.raises(ValueError, match="Invalid chunk_by"):
            LogProcessor(config={"chunk_by": "invalid"})
        with pytest.raises(ValueError, match="time_window must be positive"):
            LogProcessor(config={"time_window": -1})
        with pytest.raises(
            ValueError,
            match="max_chunk_lines must be positive",
        ):
            LogProcessor(config={"max_chunk_lines": 0})

    @staticmethod
    def test_empty_content(processor):
        """Test handling of empty content."""
        chunks = processor.process("")
        assert chunks == []
        chunks = list(processor.process_stream(iter([])))
        assert chunks == []

    @staticmethod
    def test_metadata_output(processor):
        """Test processor metadata."""
        metadata = processor.get_metadata()
        assert metadata["name"] == "LogProcessor"
        assert metadata["chunk_by"] == "time"
        assert metadata["time_window"] == 300
        assert metadata["max_chunk_lines"] == 1000
        assert metadata["supported_formats"] == [".log", ".txt", ".out"]
        assert "pattern_names" in metadata
        assert "log4j" in metadata["pattern_names"]
        assert "syslog" in metadata["pattern_names"]


@pytest.mark.parametrize(
    "chunk_by",
    ["time", "lines", "session", "level"],
)
@pytest.mark.parametrize(
    ("group_errors", "context_lines"), [(False, 0), (True, 0), (True, 1)]
)
def test_chunk_strategies_preserve_entries(chunk_by, group_errors, context_lines):
    source = "INFO first\nERROR failed\n  trace\nINFO logout\nINFO end"
    chunks = LogProcessor(
        {
            "chunk_by": chunk_by,
            "max_chunk_lines": 3,
            "group_errors": group_errors,
            "context_lines": context_lines,
        },
    ).process(source)
    if chunk_by == "level":
        expected = [
            ("INFO first", 1),
            ("ERROR failed\n  trace", 1),
            ("INFO logout\nINFO end", 2),
        ]
        assert [chunk.metadata["log_level"] for chunk in chunks] == [
            "INFO",
            "ERROR",
            "INFO",
        ]
    elif group_errors and context_lines == 0:
        expected = [
            ("INFO first", 1),
            ("ERROR failed\n  trace", 1),
            ("INFO logout", 1),
            ("INFO end", 1),
        ]
    else:
        expected = [
            ("INFO first\nERROR failed\n  trace\nINFO logout", 3),
            ("INFO end", 1),
        ]
    assert [
        (chunk.content, chunk.metadata["entry_count"]) for chunk in chunks
    ] == expected
    if chunk_by == "session":
        assert {chunk.metadata["session_id"] for chunk in chunks} == {"session_0"}
    for chunk in chunks:
        has_errors = group_errors and "ERROR failed" in chunk.content
        assert chunk.metadata.get("has_errors", False) == has_errors
        assert chunk.metadata.get("error_count", 0) == (2 if has_errors else 0)
        assert (
            source.encode()[chunk.start_byte : chunk.end_byte] == chunk.content.encode()
        )


def test_error_context_stays_within_chunk():
    source = "INFO before\nERROR failed\n  trace\nINFO after"
    chunks = LogProcessor({"chunk_by": "lines", "max_chunk_lines": 1}).process(source)
    assert [(chunk.content, chunk.metadata["entry_count"]) for chunk in chunks] == [
        ("INFO before", 1),
        ("ERROR failed\n  trace", 1),
        ("INFO after", 1),
    ]
    assert chunks[1].metadata["levels"] == ["ERROR"]
    assert chunks[1].metadata["error_count"] == 2


def test_error_context_keeps_whole_entries_and_updates_metadata():
    source = (
        "2024-01-01 12:00:00,000 [DEBUG] before\n"
        "2024-01-01 12:00:01,000 [INFO] request\n"
        "  details\n"
        "2024-01-01 12:00:02,000 [ERROR] failed\n"
        "  trace\n"
        "2024-01-01 12:00:03,000 [DEBUG] after"
    )
    chunks = LogProcessor({"context_lines": 1}).process(source)
    assert [
        (chunk.content, chunk.start_line, chunk.end_line, chunk.metadata["entry_count"])
        for chunk in chunks
    ] == [
        ("2024-01-01 12:00:00,000 [DEBUG] before", 1, 1, 1),
        (
            "2024-01-01 12:00:01,000 [INFO] request\n"
            "  details\n"
            "2024-01-01 12:00:02,000 [ERROR] failed\n"
            "  trace\n"
            "2024-01-01 12:00:03,000 [DEBUG] after",
            2,
            6,
            3,
        ),
    ]
    assert chunks[1].metadata["start_time"] == "2024-01-01T12:00:01+00:00"
    assert chunks[1].metadata["end_time"] == "2024-01-01T12:00:03+00:00"
    assert chunks[1].metadata["error_count"] == 2


def test_space_separated_iso_timestamps_split_time_windows():
    source = (
        "2024-01-01 12:00:00 [INFO] first\n"
        "2024-01-01 14:00:00.100+02:00 [INFO] second\n"
        "2024-01-01 08:10:00-0400 [INFO] third"
    )
    chunks = LogProcessor().process(source)
    assert [chunk.content for chunk in chunks] == [
        "2024-01-01 12:00:00 [INFO] first\n2024-01-01 14:00:00.100+02:00 [INFO] second",
        "2024-01-01 08:10:00-0400 [INFO] third",
    ]
    assert [chunk.metadata["entry_count"] for chunk in chunks] == [2, 1]
    assert [chunk.metadata["levels"] for chunk in chunks] == [["INFO"], ["INFO"]]
    assert [
        (chunk.metadata["start_time"], chunk.metadata["end_time"]) for chunk in chunks
    ] == [
        ("2024-01-01T12:00:00+00:00", "2024-01-01T14:00:00.100000+02:00"),
        ("2024-01-01T08:10:00-04:00", "2024-01-01T08:10:00-04:00"),
    ]


def test_can_process_string_path():
    processor = LogProcessor()
    assert processor.can_process("x.log")
    assert not processor.can_process("x.py")


def test_log_file_byte_spans(tmp_path):
    source = b"INFO caf\xc3\xa9\r\nERROR failed\r\n  trace\r\n\r\nINFO fin"
    path = tmp_path / "example.log"
    path.write_bytes(source)
    processor = LogProcessor({"chunk_by": "lines", "max_chunk_lines": 1})
    chunks = processor.process_file(path)
    assert chunks == processor.process(source.decode())
    assert [
        (
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.start_byte,
            chunk.end_byte,
        )
        for chunk in chunks
    ] == [
        ("INFO café", 1, 1, 0, 10),
        ("ERROR failed\r\n  trace\r\n", 2, 4, 12, 35),
        ("INFO fin", 5, 5, 37, 45),
    ]
    for chunk in chunks:
        assert source[chunk.start_byte : chunk.end_byte] == chunk.content.encode()


def test_terminal_newline_does_not_add_a_log_line():
    [chunk] = LogProcessor().process("INFO ok\n")
    assert (
        chunk.content,
        chunk.start_line,
        chunk.end_line,
        chunk.start_byte,
        chunk.end_byte,
    ) == (
        "INFO ok\n",
        1,
        1,
        0,
        8,
    )


def test_stream_byte_spans_match_source():
    lines = ["INFO café\r\n", "\r\n", "INFO fin"]
    chunks = list(
        LogProcessor({"chunk_by": "lines", "max_chunk_lines": 2}).process_stream(
            iter(lines)
        )
    )
    assert [
        (
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.start_byte,
            chunk.end_byte,
        )
        for chunk in chunks
    ] == [
        ("INFO café\r\n\r\n", 1, 2, 0, 14),
        ("INFO fin", 3, 3, 14, 22),
    ]
    source = "".join(lines).encode()
    for chunk in chunks:
        assert source[chunk.start_byte : chunk.end_byte] == chunk.content.encode()


@pytest.mark.parametrize("fraction", ["", ".1", ",123", ".123456", ".123456789"])
def test_fractional_seconds_keep_offset_and_level(fraction):
    source = (
        "2024-01-01 12:00:00 [INFO] one\n"
        f"2024-01-01 14:00:01{fraction}+02:00 [INFO] error count 0\n"
    )
    (chunk,) = LogProcessor().process(source)
    assert chunk.metadata["levels"] == ["INFO"]
    assert "has_errors" not in chunk.metadata
    entry = LogProcessor()._parse_line(source.splitlines()[1], 2, 0)
    assert entry.timestamp.utcoffset().total_seconds() == 7200
    digits = fraction[1:7].ljust(6, "0")
    assert entry.timestamp.microsecond == int(digits)


@pytest.mark.parametrize("prefix", ["", "no time\n"])
def test_stream_uses_the_time_windows_of_process(prefix):
    lines = [
        *prefix.splitlines(keepends=True),
        "2024-01-01 12:00:00 [INFO] one\n",
        "2024-01-01 12:10:00 [INFO] two\n",
        "2024-01-01 12:10:01 [INFO] three\n",
    ]
    source = "".join(lines)
    batch = LogProcessor().process(source)
    stream = list(LogProcessor().process_stream(iter(lines)))
    first = len(lines) - 2
    assert [(c.start_line, c.end_line) for c in batch] == [
        (1, first),
        (first + 1, first + 2),
    ]
    assert [(c.start_line, c.end_line) for c in stream] == [
        (1, first),
        (first + 1, first + 2),
    ]
    for chunk in stream:
        span = source.encode()[chunk.start_byte : chunk.end_byte]
        assert span.decode() == chunk.content


def test_stream_inside_a_stream_keeps_its_entries():
    processor = LogProcessor()

    def lines():
        yield "A\n"
        (inner,) = processor.process_stream(iter(["other\n"]))
        assert inner.content == "other\n"
        yield "B\n"

    (chunk,) = processor.process_stream(lines())
    assert (chunk.content, chunk.start_line, chunk.end_line) == ("A\nB\n", 1, 2)
    assert (chunk.start_byte, chunk.end_byte) == (0, 4)


@pytest.mark.parametrize("name", ["custom", "generic_timestamp"])
def test_invalid_timestamp_of_a_custom_pattern_is_an_error(name):
    pattern = r"^(?P<timestamp>\d{2}:\d{2}:\d{2}) (?P<message>.*)"
    processor = LogProcessor({"patterns": {name: pattern}})
    with pytest.raises(ValueError, match="99:99:99"):
        processor.process("99:99:99 text")


def test_closed_or_parallel_stream_keeps_its_entries():
    first = ["2024-01-01T12:00:00Z one\n", "2024-01-01T12:10:00Z two\n"]
    second = [line.upper() for line in first]
    processor = LogProcessor()
    stream = processor.process_stream(iter(first))
    assert next(stream).content == first[0]
    stream.close()
    (chunk,) = processor.process_stream(iter(["new file\n"]))
    assert (chunk.content, chunk.start_byte, chunk.end_byte) == ("new file\n", 0, 9)
    pairs = zip(
        processor.process_stream(iter(first)),
        processor.process_stream(iter(second)),
        strict=True,
    )
    assert [(a.content, b.content) for a, b in pairs] == list(zip(first, second))


@pytest.mark.parametrize(
    "line",
    [
        "JOB 42 12:00:00.123456 finished",
        "Feb 30 12:00:00 host app: finished",
        '1.1.1.1 - - [today] "GET /" 200 1',
    ],
)
def test_invalid_timestamp_is_text(line):
    (chunk,) = LogProcessor().process(line)
    assert chunk.content == line
    assert "start_time" not in chunk.metadata


@pytest.mark.parametrize(
    ("suffix", "timestamp"),
    [
        ("Z", "2024-01-01T12:00:00+00:00"),
        ("+02", "2024-01-01T12:00:00+02:00"),
        ("-0530", "2024-01-01T12:00:00-05:30"),
        # Not an offset.
        ("-12abc", "2024-01-01T12:00:00+00:00"),
        ("-99", "2024-01-01T12:00:00+00:00"),
    ],
)
def test_iso_offsets(suffix, timestamp):
    (chunk,) = LogProcessor().process(f"2024-01-01T12:00:00{suffix} [INFO] text")
    assert chunk.metadata["start_time"] == timestamp
