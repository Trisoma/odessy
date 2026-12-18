"""Ollama chat adapter with native tools, thinking and generation diagnostics.

Accepts any Ollama model name and falls back to structured text when the server
reports that tools are unsupported. Shared parsing and authority contracts live
in ollama_model and the runtime.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from odessy.tools.tool_contracts import build_openai_tools
from odessy.models.ollama_model import (
    _begin_proposal,
    _chat_action,
    _default_call_timeout,
    _default_num_ctx,
    _default_num_predict,
    _default_progress_timeout,
    _extract_model_action_from_chat,
    _finalize_observations,
    _last_turn_diagnostics,
    _propose_with_repair,
    _request_action,
    _request_ollama_chat,
    _respond_to_observation,
    _respond_to_observations,
    _system_prompt,
    _text_system_prompt,
)
from odessy.runtime.types import ModelAction, ModelTurnDiagnostics, ToolObservation

from . import DEFAULT_CHAT_MODEL, DEFAULT_LOCAL_ENDPOINT

DEFAULT_CHAT_ENDPOINT = os.environ.get("ODESSY_MODEL_ENDPOINT", DEFAULT_LOCAL_ENDPOINT)


def normalize_ollama_chat_response(data: dict[str, Any]) -> dict[str, Any]:
    """Return the Ollama ``/api/chat`` response shape used by shared parsers."""
    message = data.get("message") or {}
    normalized = {
        "message": {
            "role": message.get("role", "assistant"),
            "content": message.get("content") or "",
            "tool_calls": message.get("tool_calls") or [],
        }
    }
    if "thinking" in message:
        normalized["message"]["thinking"] = message.get("thinking")
    for key in (
        "total_duration",
        "load_duration",
        "prompt_eval_duration",
        "prompt_eval_count",
        "eval_duration",
        "eval_count",
        "thinking",
        "thinking_token_count",
        "thinking_tokens",
    ):
        if key in data:
            normalized[key] = data[key]
    return normalized


@dataclass(frozen=True)
class OllamaChatModel:
    """Configurable Ollama chat model using the shared ModelAdapter protocol."""

    model: str = DEFAULT_CHAT_MODEL
    endpoint: str = DEFAULT_CHAT_ENDPOINT
    #: Seconds of allowed silence between streamed chunks. Not a total budget.
    timeout: int = field(default_factory=_default_progress_timeout)
    temperature: float = 0.0
    think: bool | str | None = None
    #: Tokens one call may generate, including thinking tokens.
    num_predict: int = field(default_factory=_default_num_predict)
    #: Context window; prompt plus ``num_predict`` has to fit inside it.
    num_ctx: int = field(default_factory=_default_num_ctx)
    #: Stream wall-time budget checked between lines; includes silence, excludes
    #: connection/header waits, and can overrun during a blocking read.
    call_timeout: float = field(default_factory=_default_call_timeout)
    keep_alive: int | None = None
    conversation_context: tuple = ()

    @property
    def last_turn_diagnostics(self) -> ModelTurnDiagnostics:
        return _last_turn_diagnostics(self)

    def propose(self, user_text: str, *, context: Any = None) -> ModelAction:
        diagnostics = _begin_proposal(self, context)
        return _propose_with_repair(
            user_text,
            diagnostics,
            attempt=lambda d: _chat_action(
                self,
                user_text,
                _system_prompt(),
                build_openai_tools(),
                _text_system_prompt(user_text),
                d,
                accept_plain_text=True,
            ),
            repair=lambda repair_prompt, d: _request_action(
                self,
                diagnostics=d,
                generation_field="repair_generation_ms",
                messages=[{"role": "user", "content": repair_prompt}],
                tools=None,
                parse=lambda response: _extract_model_action_from_chat(
                    response, user_text
                ),
            ),
            first_failure="invalid structured output",
            repaired="repaired structured output",
        )

    def _chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return normalize_ollama_chat_response(_request_ollama_chat(self, messages, tools))

    def finalize_observations(self, observations) -> None:
        _finalize_observations(self, observations)

    def respond_to_observations(self, user_text, observations) -> ModelAction:
        return _respond_to_observations(self, user_text, observations)

    def respond_to_observation(
        self,
        user_text: str,
        observation: ToolObservation,
    ) -> ModelAction:
        return _respond_to_observation(self, user_text, observation)
