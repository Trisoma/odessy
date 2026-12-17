"""Timing defaults and bounds shared by runtime validation and operator reference."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TimingSetting:
    name: str
    attribute: str
    kind: Literal['int', 'float']
    summary: str
    default: int | float
    minimum: int
    maximum: int
    unit: str = ''
    exclusive_minimum: bool = False

    def accepts(self, value: int | float) -> bool:
        if self.exclusive_minimum:
            return self.minimum < value <= self.maximum
        return self.minimum <= value <= self.maximum


MAX_QUESTIONS = TimingSetting(
    'ODESSY_INTERACTION_MAX_QUESTIONS', 'max_questions', 'int',
    'questions allowed per turn', 3, 1, 20,
)
RESPONSE_TIMEOUT = TimingSetting(
    'ODESSY_INTERACTION_RESPONSE_TIMEOUT', 'response_timeout', 'float',
    'seconds to wait for an answer', 30, 0, 300, 'seconds', exclusive_minimum=True,
)
STRONG_RESPONSE_TIMEOUT = TimingSetting(
    'ODESSY_INTERACTION_STRONG_RESPONSE_TIMEOUT', 'strong_response_timeout', 'float',
    'seconds to wait for an approval', 120, 0, 600, 'seconds', exclusive_minimum=True,
)
PROMPT_TIMEOUT = TimingSetting(
    'ODESSY_INTERACTION_PROMPT_TIMEOUT', 'prompt_timeout', 'float',
    'seconds to present a prompt before the response window opens', 30, 0, 120, 'seconds',
    exclusive_minimum=True,
)
VOICE_SETTLING = TimingSetting(
    'ODESSY_VOICE_SETTLING_MS', 'settling_ms', 'int',
    'milliseconds of silence that end an utterance', 300, 0, 10000, 'milliseconds',
)
INTERACTION_TIMINGS = (MAX_QUESTIONS, RESPONSE_TIMEOUT, STRONG_RESPONSE_TIMEOUT, PROMPT_TIMEOUT)
