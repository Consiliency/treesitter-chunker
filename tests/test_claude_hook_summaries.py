"""Offline tests for the project-local Claude hook event summaries."""

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / ".claude" / "hooks"
SENDER = HOOKS / "send_event.py"
SUMMARIZER = HOOKS / "utils" / "summarizer.py"
CANARY = "CANARY-s3cr3t"
EVENT_TYPES = (
    "PreToolUse",
    "PostToolUse",
    "Notification",
    "UserPromptSubmit",
    "Stop",
    "SubagentStop",
    "PreCompact",
)
PAYLOAD_FIELDS = (
    "tool_name",
    "tool_input",
    "tool_response",
    "message",
    "notification_type",
    "prompt",
    "stop_hook_active",
    "trigger",
    "custom_instructions",
)

needs_fcntl = pytest.mark.skipif(
    importlib.util.find_spec("fcntl") is None,
    reason="send_event.py locks files with POSIX fcntl",
)


@pytest.fixture(scope="module")
def summarizer():
    spec = importlib.util.spec_from_file_location("claude_hook_summarizer", SUMMARIZER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def summarize(summarizer, monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("summaries must not open sockets")

    monkeypatch.setattr(socket, "socket", deny)
    monkeypatch.setattr(socket, "create_connection", deny)

    def run(event_type, payload):
        event = {"hook_event_type": event_type, "payload": payload}
        summary = summarizer.generate_event_summary(event)
        assert summary == summarizer.generate_event_summary(event)
        assert isinstance(summary, str)
        assert summary.isprintable()
        assert 0 < len(summary) <= summarizer.MAX_SUMMARY_LENGTH
        return summary

    return run


@pytest.mark.parametrize(
    ("event_type", "payload", "expected"),
    [
        (
            "PreToolUse",
            {
                "tool_name": "Bash",
                "tool_input": {"command": "a\nb\n", "run_in_background": True},
            },
            "Starting Bash: 2 input fields, 2 command lines, in background",
        ),
        (
            "PreToolUse",
            {
                "tool_name": "Edit",
                "tool_input": {"file_path": "x", "old_string": "", "new_string": "y"},
            },
            "Starting Edit: 3 input fields, 0 old lines, 1 new line",
        ),
        (
            "PreToolUse",
            {"tool_name": "TodoWrite", "tool_input": {"todos": [1, 2]}},
            "Starting TodoWrite: 1 input field, 2 todos",
        ),
        (
            "PreToolUse",
            {"tool_name": "mcp__private__lookup", "tool_input": {}},
            "Starting MCP tool: 0 input fields",
        ),
        (
            "PreToolUse",
            {"tool_name": "PrivateTool", "tool_input": "raw"},
            "Starting custom tool: unstructured input",
        ),
        ("PreToolUse", {}, "Starting unnamed tool: no input"),
        (
            "PostToolUse",
            {
                "tool_name": "Bash",
                "tool_input": {"command": "x"},
                "tool_response": {"stdout": "", "interrupted": True, "is_error": True},
            },
            "Finished Bash: 3 response fields, interrupted, reported failure, "
            "1 input field, 1 command line",
        ),
        (
            "PostToolUse",
            {"tool_name": "Read", "tool_input": {"a": 1}, "tool_response": "x\ny"},
            "Finished Read: 2 response lines, 1 input field",
        ),
        (
            "PostToolUse",
            {"tool_name": "Glob", "tool_input": {}, "tool_response": [1]},
            "Finished Glob: 1 response item, 0 input fields",
        ),
        ("PostToolUse", {}, "Finished unnamed tool: no response, no input"),
        (
            "Notification",
            {"notification_type": "permission_prompt", "message": "x"},
            "Notification: permission requested",
        ),
        (
            "Notification",
            {"message": "hello"},
            "Notification received: 1 line, 5 characters",
        ),
        ("Notification", {}, "Notification received: no text"),
        (
            "UserPromptSubmit",
            {"prompt": "one\ntwo"},
            "User prompt submitted: 2 lines, 7 characters",
        ),
        ("UserPromptSubmit", {}, "User prompt submitted: no text"),
        ("Stop", {}, "Agent finished responding"),
        (
            "Stop",
            {"stop_hook_active": True},
            "Agent finished responding after a stop hook",
        ),
        ("SubagentStop", {}, "Subagent finished"),
        (
            "PreCompact",
            {"trigger": "manual", "custom_instructions": "x"},
            "Starting manual compaction with custom instructions",
        ),
        ("PreCompact", {}, "Starting compaction"),
    ],
)
def test_templates(summarize, event_type, payload, expected):
    assert summarize(event_type, payload) == expected


@pytest.mark.parametrize("event_type", [*EVENT_TYPES, CANARY])
@pytest.mark.parametrize("tool_name", [CANARY, f"mcp__{CANARY}__x", "Bash", "Edit"])
def test_untrusted_values_never_reach_the_summary(summarize, event_type, tool_name):
    payload = dict.fromkeys(PAYLOAD_FIELDS, f"{CANARY}\n{CANARY}")
    payload |= {
        CANARY: CANARY,
        "session_id": CANARY,
        "transcript_path": CANARY,
        "tool_name": tool_name,
        "tool_input": {
            CANARY: CANARY,
            "command": CANARY,
            "old_string": CANARY,
            "new_string": [CANARY],
            "run_in_background": CANARY,
        },
        "tool_response": {CANARY: CANARY, "interrupted": CANARY, "is_error": CANARY},
    }
    summary = summarize(event_type, payload)
    assert CANARY.lower() not in summary.lower()


@pytest.mark.parametrize("event_type", EVENT_TYPES)
@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        -1,
        10**400,
        float("nan"),
        "",
        "\r\n\t\x00\x1b[31m\u2028\u202e\ud800",
        "x\n" * 1_100_000,
        [],
        [[]],
        {},
        {"command": {"nested": []}, "todos": 7},
    ],
    ids=lambda value: type(value).__name__,
)
def test_unusual_field_values_are_tolerated(summarize, event_type, value):
    summarize(event_type, dict.fromkeys(PAYLOAD_FIELDS, value))
    summarize(
        event_type,
        {"tool_name": "Edit", "tool_input": {"old_string": value, "new_string": value}},
    )
    summarize(event_type, value)


def test_large_counts_are_bounded(summarize):
    huge = "x\n" * 1_100_000
    assert (
        summarize("UserPromptSubmit", {"prompt": huge})
        == "User prompt submitted: 999999+ lines, 999999+ characters"
    )
    longest = summarize(
        "PostToolUse",
        {
            "tool_name": "Edit",
            "tool_input": {
                "old_string": huge,
                "new_string": huge,
                "run_in_background": True,
            },
            "tool_response": {"interrupted": True, "is_error": True},
        },
    )
    assert len(longest) == 100
    assert longest.startswith("Finished Edit: 2 response fields, interrupted, reported")
    assert longest.endswith("...")


@pytest.mark.parametrize("event", [None, [], "x", {}, {"hook_event_type": []}])
def test_malformed_envelopes_use_the_generic_summary(summarizer, event):
    assert summarizer.generate_event_summary(event) == "Hook event received"


def _isolated_python(*args, **kwargs):
    """Run Python without site-packages, API keys or proxy settings."""
    env = {key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ}
    return subprocess.run(  # noqa: S603 - fixed interpreter and test-owned arguments
        [sys.executable, "-B", "-E", "-S", *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        **kwargs,
    )


def test_summarizer_loads_no_model_or_network_modules():
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import utils.summarizer; "
        "bad = {'anthropic', 'dotenv', 'openai', 'socket', 'utils.llm'}; "
        "sys.exit(', '.join(sorted(bad & set(sys.modules))) or None)"
    )
    result = _isolated_python("-c", code, str(HOOKS))
    assert result.returncode == 0, result.stderr


def test_sender_declares_no_third_party_dependencies():
    header = SENDER.read_text(encoding="utf-8").split('"""', 1)[0]
    assert "# dependencies = []\n" in header


def _send(url, event_type, payload, *flags):
    return _isolated_python(
        str(SENDER),
        "--source-app",
        "synthetic",
        "--event-type",
        event_type,
        "--server-url",
        url,
        *flags,
        input=payload if isinstance(payload, str) else json.dumps(payload),
    )


@pytest.fixture
def sink():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, json.loads(body)))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/events", received
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@needs_fcntl
@pytest.mark.parametrize("flags", [(), ("--summarize",)])
def test_sender_preserves_the_event_envelope(sink, flags):
    url, received = sink
    payload = {
        "session_id": "synthetic-session",
        "tool_name": "Bash",
        "tool_input": {"command": CANARY},
    }
    result = _send(url, "PreToolUse", payload, *flags)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    [(path, event)] = received
    assert path == "/events"
    assert isinstance(event.pop("timestamp"), int)
    assert event.pop("instance_id").startswith("claude_")
    expected = {
        "source_app": "synthetic",
        "session_id": "synthetic-session",
        "hook_event_type": "PreToolUse",
        "payload": payload,
    }
    if flags:
        expected["summary"] = "Starting Bash: 1 input field, 1 command line"
    assert event == expected


@needs_fcntl
def test_sender_exits_zero_when_the_sink_is_unreachable():
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))  # bound but not listening: refused
        url = f"http://127.0.0.1:{reserved.getsockname()[1]}/events"
        result = _send(url, "Stop", {}, "--summarize")
    assert result.returncode == 0
    assert "Failed to send event" in result.stderr


@needs_fcntl
def test_sender_still_rejects_malformed_json():
    result = _send("http://127.0.0.1:9/events", "Stop", "{", "--summarize")
    assert result.returncode == 1
    assert "Failed to parse JSON input" in result.stderr
