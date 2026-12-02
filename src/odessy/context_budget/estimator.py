"""Estimate input tokens without changing the provider payload.

One ratio cannot serve both ends of the range. English prose and code tokenize at
roughly three characters per token; Chinese, Japanese and Korean text tokenizes at
roughly one and a half. Dividing everything by three therefore undercounts CJK by
about half, which matters when the number is compared against a model's window.

``count_tokens`` keeps both honest by classifying characters. Its ASCII result is
identical to the plain ratio, so a caller switching to it only ever sees a larger
estimate, never a smaller one.
"""

from __future__ import annotations

import json
from math import ceil
from typing import Any, Iterable, Mapping

#: Characters per token for everything that is not CJK. Kept at three: English prose
#: is nearer four and code nearer 3.3, so this sits on the conservative side of both.
DEFAULT_CHARS_PER_TOKEN = 3
#: Characters per token for CJK text, measured at 1 to 1.7 with the cl100k and o200k
#: vocabularies. The middle keeps the estimate honest without over-counting.
CJK_CHARS_PER_TOKEN = 1.5
MESSAGE_OVERHEAD_TOKENS = 4

#: Counting modes. ``ratio`` divides every character by ``chars_per_token``; ``auto``
#: weights CJK characters separately. See ``count_tokens``.
COUNT_RATIO = 'ratio'
COUNT_AUTO = 'auto'

#: Ranges that tokenize at CJK density. U+2E80–U+9FFF covers the CJK radicals,
#: punctuation (including U+3000–U+303F), kana, bopomofo and Han ideographs;
#: U+AC00–U+D7AF is Hangul; U+FF00–U+FFEF is the fullwidth forms block.
CJK_RANGES = ((0x2E80, 0x9FFF), (0xAC00, 0xD7AF), (0xFF00, 0xFFEF))


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in CJK_RANGES)


def estimate_tokens(text: str, *, chars_per_token: int = DEFAULT_CHARS_PER_TOKEN) -> int:
    """Convert a character count to a rough token estimate, rounding up."""
    if not isinstance(text, str) or not text:
        return 0
    return ceil(len(text) / max(1, int(chars_per_token)))


def count_tokens(text: str, *, chars_per_token: int = DEFAULT_CHARS_PER_TOKEN,
                 counting: str = COUNT_AUTO) -> int:
    """Estimate tokens for one text in the requested counting mode.

    In ``auto`` mode CJK characters are counted at ``CJK_CHARS_PER_TOKEN`` and every
    other character at ``chars_per_token``, so a caller that calibrated its own ratio
    keeps it for its own language while CJK text stops being undercounted. In
    ``ratio`` mode this is ``estimate_tokens`` exactly, which is what an older caller
    or a stored expectation still gets.
    """
    if not isinstance(text, str) or not text:
        return 0
    if counting != COUNT_AUTO:
        return estimate_tokens(text, chars_per_token=chars_per_token)
    wide = sum(1 for char in text if _is_cjk(char))
    return ceil(wide / CJK_CHARS_PER_TOKEN + (len(text) - wide) / max(1, int(chars_per_token)))


def _sdk_value(value: Any) -> Any:
    # Claude returns SDK objects for assistant blocks, including tool inputs.
    dump = getattr(value, 'model_dump', None)
    if dump is not None:
        return dump(mode='json', exclude_none=True)
    raise TypeError(f'unsupported context value: {type(value).__name__}')


def _estimate_value(value: Any, chars_per_token: int, counting: str) -> int:
    if isinstance(value, str):
        return count_tokens(value, chars_per_token=chars_per_token, counting=counting)
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), default=_sdk_value)
    return count_tokens(text, chars_per_token=chars_per_token, counting=counting)


def estimate_messages(
    messages: Iterable[Any], *, chars_per_token: int = DEFAULT_CHARS_PER_TOKEN,
    counting: str = COUNT_RATIO,
) -> int:
    """Estimate messages including structured calls, results, and reasoning blocks.

    Counting defaults to the plain ratio here, unlike ``count_tokens``, so a caller
    that already recorded numbers keeps them; the ledger passes the registry's mode.
    """
    return sum(_estimate_value(message, chars_per_token, counting) + MESSAGE_OVERHEAD_TOKENS
               for message in messages)


def estimate_cloud_input(
    payload: Mapping[str, Any], *, chars_per_token: int, counting: str = COUNT_RATIO,
) -> int:
    """Count the input fields in an OpenAI-compatible or Claude request."""
    total = estimate_messages(payload.get('messages', ()), chars_per_token=chars_per_token,
                              counting=counting)
    for key in ('system', 'tools'):
        if payload.get(key):
            total += _estimate_value(payload[key], chars_per_token, counting)
    return total
