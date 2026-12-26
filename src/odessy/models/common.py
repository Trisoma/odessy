"""Provider-independent model response and accounting helpers."""
from __future__ import annotations

import time
from typing import Any

from odessy.authority.redaction import redact_text
from odessy.runtime.types import ModelTurnDiagnostics, ToolObservation, conversation_messages


def elapsed_ms(started: float) -> float:
    """Wall-clock milliseconds since a ``time.perf_counter()`` start."""
    return (time.perf_counter() - started) * 1000.0


def add_diagnostic_ms(
    diagnostics: ModelTurnDiagnostics,
    field_name: str,
    value: float,
) -> None:
    current = getattr(diagnostics, field_name)
    setattr(diagnostics, field_name, value if current is None else current + value)


def add_tokens(
    diagnostics: ModelTurnDiagnostics,
    field_name: str,
    value: Any,
) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        return
    current = getattr(diagnostics, field_name)
    setattr(diagnostics, field_name, value if current is None else current + value)


def context_messages(context: Any) -> list[dict[str, str]]:
    """History for a chat request, from either form a caller supplies.

    ``context`` is a ``ConversationContext`` (a session's turns) or the tuple of
    role/content dicts a router stores. Both are reduced to user/assistant turns and
    redacted here, so a secret spoken once is not re-sent on a later turn.
    """

    if context is None:
        return []
    if hasattr(context, "turns"):
        items: list[Any] = list(conversation_messages(context))
    else:
        items = list(context)
    return [
        {"role": item["role"], "content": redact_text(item["content"])}
        for item in items
        if isinstance(item, dict)
        and item.get("role") in {"user", "assistant"}
        and isinstance(item.get("content"), str)
    ]


def fallback_observation_response(observation: ToolObservation) -> str:
    name = observation.request.name
    result = observation.result
    if result.get("status") == "error":
        return f"{name} failed: {result.get('error', 'unknown error')}"
    if name == "time.now" and isinstance(result.get("iso_time"), str):
        return f"The current time is {result['iso_time']}."
    if name == "terminal.run":
        command = result.get("command", observation.request.arguments.get("command", "the command"))
        status = result.get("status", "ok")
        # No default worth inventing: a timed-out command has no exit status, and
        # assuming 0 would read to the model as success.
        exit_code = result.get("exit_code")
        if exit_code is None:
            return f"Command `{command}` finished with status {status} (no exit code)."
        return f"Command `{command}` finished with status {status} and exit code {exit_code}."
    if name == "calculator.eval":
        expression = result.get("expression", observation.request.arguments.get("expression", "the expression"))
        return f"{expression} = {result.get('result', 'unknown')}"
    if name == "filesystem.read":
        path = result.get("path", observation.request.arguments.get("path", "the file"))
        content = result.get("content", "")
        return f"Read {path}:\n{content}"
    if name == "filesystem.list":
        entries = result.get("entries", [])
        names = ", ".join(
            entry.get("name", "")
            for entry in entries
            if isinstance(entry, dict) and entry.get("name")
        )
        return f"Directory entries: {names}" if names else "Directory entries: (none)"
    if name in {"project.find", "project.grep"}:
        return f"{name} found {result.get('count', 0)} result(s)."
    if name.startswith("git."):
        return f"{name} returned a structured result."
    return "I received a tool result, but I cannot summarize it yet."


#: Bare acknowledgements that carry no answer. The observation prompt tells the
#: model not to reply with these ("Do not answer with filler like 'Please wait'
#: or 'Yes'"), so they are matched explicitly rather than by shape.
_GENERIC_FINAL_RESPONSES = frozenset(
    {"yes", "no", "yeah", "yep", "ok", "okay", "sure", "done", "hello", "hi", "please wait"}
)


def looks_like_generic_final_response(response: str) -> bool:
    """Whether a final answer is filler that should be replaced by a fallback.

    Filler is matched by an explicit vocabulary, **not** by length. A previous
    ``len(normalized) < 12`` heuristic classified any answer shorter than 12
    characters as generic, which silently discarded legitimate terse replies
    ("It is noon.", "12 files", "No matches."). For a voice agent, terse is the
    normal case, so length is not a usable signal here.
    """

    normalized = response.strip().lower().strip(" .!`")
    if not normalized:
        return True
    return normalized in _GENERIC_FINAL_RESPONSES
