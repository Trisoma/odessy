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
    _default_call_timeout,
    _default_num_ctx,
    _default_num_predict,
    _default_progress_timeout,
    _extract_model_action_from_chat,
    _extract_native_action_from_chat,
    _finalize_observations,
    _history_messages,
    _last_turn_diagnostics,
    _propose_with_repair,
    _request_action,
    _request_ollama_chat,
    _respond_to_observation,
    _respond_to_observations,
    _system_prompt,
    _text_system_prompt,
    normalize_ollama_chat_response,  # noqa: F401 - re-exported for existing callers
)
from odessy.runtime.types import ModelAction, ModelTurnDiagnostics, ToolObservation

from . import DEFAULT_CHAT_MODEL, DEFAULT_LOCAL_ENDPOINT

DEFAULT_CHAT_ENDPOINT = os.environ.get("ODESSY_MODEL_ENDPOINT", DEFAULT_LOCAL_ENDPOINT)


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
            self,
            user_text,
            diagnostics,
            attempt=lambda d: self._chat_native_action(user_text, d),
            repair=lambda repair_prompt, d: self._chat_text_action(
                user_text,
                repair_prompt,
                d,
                generation_field="repair_generation_ms",
            ),
            first_failure="invalid structured output",
            repaired="repaired structured output",
        )

    def _chat_text_action(
        self,
        user_text: str,
        prompt: str,
        diagnostics: ModelTurnDiagnostics,
        *,
        generation_field: str = "proposal_generation_ms",
    ) -> ModelAction:
        return _request_action(
            self,
            diagnostics=diagnostics,
            generation_field=generation_field,
            messages=[{"role": "user", "content": prompt}],
            tools=None,
            parse=lambda response: _extract_model_action_from_chat(response, user_text),
        )

    def _chat_native_action(
        self,
        user_text: str,
        diagnostics: ModelTurnDiagnostics,
    ) -> ModelAction:
        messages = [
            {"role": "system", "content": _system_prompt()},
            *_history_messages(self),
            {"role": "user", "content": user_text},
        ]
        return _request_action(
            self,
            diagnostics=diagnostics,
            generation_field="proposal_generation_ms",
            messages=messages,
            tools=build_openai_tools(),
            parse=lambda response: _extract_native_action_from_chat(response, user_text),
            fallback_messages=[
                {"role": "user", "content": _text_system_prompt(user_text)}
            ],
            fallback_parse=lambda response: _extract_model_action_from_chat(
                response, user_text
            ),
        )

    def _chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return _request_ollama_chat(self, messages, tools)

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
