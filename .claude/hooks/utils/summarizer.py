"""Build one-line hook event summaries locally from fixed templates.

Summaries contain only text defined in this file plus counts. Payload values
such as commands, paths, prompts, tool output, IDs and unrecognized tool or
field names are untrusted and are never copied into a summary.
"""

from __future__ import annotations

from typing import Any

MAX_SUMMARY_LENGTH = 100
_MAX_COUNT = 999_999

_BUILTIN_TOOLS = frozenset(
    {
        "Agent",
        "AskUserQuestion",
        "Bash",
        "BashOutput",
        "Edit",
        "EnterPlanMode",
        "ExitPlanMode",
        "Glob",
        "Grep",
        "KillShell",
        "LS",
        "MultiEdit",
        "NotebookEdit",
        "NotebookRead",
        "Read",
        "Skill",
        "Task",
        "TodoRead",
        "TodoWrite",
        "ToolSearch",
        "WebFetch",
        "WebSearch",
        "Write",
    }
)

# Tool -> (input field, singular noun) pairs worth measuring. Text is measured
# in lines and lists in items.
_MEASURED_INPUTS = {
    "Agent": (("prompt", "prompt line"),),
    "AskUserQuestion": (("questions", "question"),),
    "Bash": (("command", "command line"),),
    "Edit": (("old_string", "old line"), ("new_string", "new line")),
    "MultiEdit": (("edits", "edit"),),
    "NotebookEdit": (("new_source", "source line"),),
    "Task": (("prompt", "prompt line"),),
    "TodoWrite": (("todos", "todo"),),
    "Write": (("content", "content line"),),
}

_NOTIFICATION_TYPES = {
    "auth_success": "authentication succeeded",
    "elicitation_dialog": "input requested",
    "idle_prompt": "waiting for input",
    "permission_prompt": "permission requested",
}

_COMPACT_TRIGGERS = {"auto": "automatic", "manual": "manual"}


def _count(number: int, noun: str) -> str:
    if number > _MAX_COUNT:
        return f"{_MAX_COUNT}+ {noun}s"
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _line_count(text: str) -> int:
    if not text:
        return 0
    return text.count("\n") + (not text.endswith("\n"))


def _lookup(table: dict[str, str], value: Any) -> str | None:
    return table.get(value) if isinstance(value, str) else None


def _tool_label(name: Any) -> str:
    if not isinstance(name, str) or not name:
        return "unnamed tool"
    if name in _BUILTIN_TOOLS:
        return name
    return "MCP tool" if name.startswith("mcp__") else "custom tool"


def _describe_input(payload: dict[str, Any], tool: str) -> list[str]:
    tool_input = payload.get("tool_input")
    if tool_input is None:
        return ["no input"]
    if not isinstance(tool_input, dict):
        return ["unstructured input"]

    details = [_count(len(tool_input), "input field")]
    for field, noun in _MEASURED_INPUTS.get(tool, ()):
        value = tool_input.get(field)
        if isinstance(value, str):
            details.append(_count(_line_count(value), noun))
        elif isinstance(value, list):
            details.append(_count(len(value), noun))
    if tool_input.get("run_in_background") is True:
        details.append("in background")
    return details


def _describe_response(payload: dict[str, Any]) -> list[str]:
    response = payload.get("tool_response")
    if response is None:
        return ["no response"]
    if isinstance(response, str):
        return [_count(_line_count(response), "response line")]
    if isinstance(response, list):
        return [_count(len(response), "response item")]
    if not isinstance(response, dict):
        return ["scalar response"]

    details = [_count(len(response), "response field")]
    if response.get("interrupted") is True:
        details.append("interrupted")
    if response.get("is_error") is True or response.get("success") is False:
        details.append("reported failure")
    return details


def _summarize_pre_tool_use(payload: dict[str, Any]) -> str:
    tool = _tool_label(payload.get("tool_name"))
    return f"Starting {tool}: " + ", ".join(_describe_input(payload, tool))


def _summarize_post_tool_use(payload: dict[str, Any]) -> str:
    tool = _tool_label(payload.get("tool_name"))
    # Outcome first, so the length limit can only cut input details.
    details = _describe_response(payload) + _describe_input(payload, tool)
    return f"Finished {tool}: " + ", ".join(details)


def _summarize_text(label: str, text: Any) -> str:
    if not isinstance(text, str) or not text:
        return f"{label}: no text"
    lines = _count(_line_count(text), "line")
    return f"{label}: {lines}, {_count(len(text), 'character')}"


def _summarize_notification(payload: dict[str, Any]) -> str:
    kind = _lookup(_NOTIFICATION_TYPES, payload.get("notification_type"))
    if kind:
        return f"Notification: {kind}"
    return _summarize_text("Notification received", payload.get("message"))


def _summarize_user_prompt(payload: dict[str, Any]) -> str:
    return _summarize_text("User prompt submitted", payload.get("prompt"))


def _summarize_stop(payload: dict[str, Any]) -> str:
    suffix = " after a stop hook" if payload.get("stop_hook_active") is True else ""
    return f"Agent finished responding{suffix}"


def _summarize_subagent_stop(payload: dict[str, Any]) -> str:
    suffix = " after a stop hook" if payload.get("stop_hook_active") is True else ""
    return f"Subagent finished{suffix}"


def _summarize_pre_compact(payload: dict[str, Any]) -> str:
    trigger = _lookup(_COMPACT_TRIGGERS, payload.get("trigger"))
    summary = f"Starting {trigger} compaction" if trigger else "Starting compaction"
    if payload.get("custom_instructions"):
        summary += " with custom instructions"
    return summary


_TEMPLATES = {
    "Notification": _summarize_notification,
    "PostToolUse": _summarize_post_tool_use,
    "PreCompact": _summarize_pre_compact,
    "PreToolUse": _summarize_pre_tool_use,
    "Stop": _summarize_stop,
    "SubagentStop": _summarize_subagent_stop,
    "UserPromptSubmit": _summarize_user_prompt,
}


def generate_event_summary(event_data: dict[str, Any]) -> str:
    """Return a deterministic one-line summary of a hook event.

    Args:
        event_data: Event envelope with ``hook_event_type`` and ``payload``.

    Returns:
        A single line of at most ``MAX_SUMMARY_LENGTH`` characters.
    """
    if not isinstance(event_data, dict):
        event_data = {}
    event_type = event_data.get("hook_event_type")
    payload = event_data.get("payload")
    template = _TEMPLATES.get(event_type) if isinstance(event_type, str) else None
    if template is None:
        return "Hook event received"

    summary = template(payload if isinstance(payload, dict) else {})
    if len(summary) > MAX_SUMMARY_LENGTH:
        summary = summary[: MAX_SUMMARY_LENGTH - 3] + "..."
    return summary
