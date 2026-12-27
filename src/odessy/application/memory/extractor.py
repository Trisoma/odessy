"""Post-turn conversation memory candidate extraction.

Extracted items are always proposed as *pending* candidates via
:meth:`MemoryService.propose` and never written directly into ``memory_facts``.
Human approval remains the trust boundary.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from ..conversations.store import Conflict
from .service import CANDIDATE_KINDS, MAX_TEXT, MemoryService

logger = logging.getLogger(__name__)

DEFAULT_MIN_CONFIDENCE = 0.65
MAX_CANDIDATES_PER_TURN = 5
MIN_TEXT_LEN = 6

_OPEN_FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,})(.*)$')
_SENTENCE_SPLIT = re.compile(r'(?:\r?\n|[。；;]|(?<!\d)\.(?:\s+|$)|(?<=？)\s*|(?<=\?)(?:\s+|$))+')
_QUESTION_END = re.compile(r'[?？]\s*$')
_MULTI_SPACE = re.compile(r'\s+')
_FENCE_START = re.compile(r'^```[a-zA-Z0-9_-]*\s*')
_FENCE_END = re.compile(r'\s*```$')

_PREFERENCE_CUES = (
    re.compile(r'^(?:please\s+)?(?:always|never)\s+.+', re.I),
    re.compile(r'^(?:remember(?:\s+that)?|keep\s+in\s+mind(?:\s+that)?)\s+.+', re.I),
    re.compile(r'^(?:from\s+now\s+on[,\s]+|going\s+forward[,\s]+).+', re.I),
    re.compile(r'^(?:i\s+prefer|we\s+prefer|my\s+preference\s+is)\s+.+', re.I),
    re.compile(r'^(?:记住|请记住|以后都|之后都|默认用|默认使用|请始终|不要再|我的偏好是|我习惯|我偏好).+'),
)

_FACT_CUES = (
    re.compile(r'^(?:our|my|the)\s+(?:stack|repo|repository|project|default\s+branch|env|environment|database|db|server|framework)\s+(?:is|uses?)\s+.+', re.I),
    re.compile(r'^(?:we\s+use|this\s+project\s+uses?|deploy(?:s|ed)?\s+to)\s+.+', re.I),
    re.compile(r'^(?:项目用|本项目使用|我们用的是|默认分支是|部署到|仓库地址是|技术栈是).+'),
)

_TASK_CUES = (
    re.compile(r'^(?:remind\s+me\s+to|todo\s*:|follow\s+up\s*:)\s*.+', re.I),
    re.compile(r'^(?:待办[：:]|记得帮我|提醒我).+'),
)


@dataclass(frozen=True)
class ExtractedCandidate:
    text: str
    kind: str = 'fact'
    confidence: float = 0.75


def _strip_code_fences(text: str) -> str:
    """Exclude backtick and tilde fenced code blocks (including unclosed fences at EOF)."""
    kept: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    for line in text.splitlines(keepends=True):
        if fence_char is None:
            match = _OPEN_FENCE.match(line.rstrip('\r\n'))
            if match is not None:
                marker, info = match.group(1), match.group(2)
                if not (marker[0] == '`' and '`' in info):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue
            kept.append(line)
        else:
            stripped = line.strip()
            if (
                len(stripped) >= fence_len
                and all(ch == fence_char for ch in stripped)
            ):
                fence_char = None
                fence_len = 0
    return ''.join(kept)


def _clean_sentence(raw: str) -> str:
    text = _MULTI_SPACE.sub(' ', raw).strip(' -*\t"\'“”')
    return text


def _match_rule(sentence: str) -> ExtractedCandidate | None:
    if len(sentence) < MIN_TEXT_LEN or len(sentence) > MAX_TEXT:
        return None
    if _QUESTION_END.search(sentence):
        return None
    for pattern in _PREFERENCE_CUES:
        if pattern.match(sentence):
            return ExtractedCandidate(text=sentence, kind='preference', confidence=0.82)
    for pattern in _TASK_CUES:
        if pattern.match(sentence):
            return ExtractedCandidate(text=sentence, kind='task', confidence=0.78)
    for pattern in _FACT_CUES:
        if pattern.match(sentence):
            return ExtractedCandidate(text=sentence, kind='fact', confidence=0.76)
    return None


def extract_rule_candidates(user_text: str, assistant_text: str = '') -> list[ExtractedCandidate]:
    """Extract explicit preferences, project facts, and follow-up tasks deterministically.

    Only user-authored text is scanned by rule cues so assistant hallucinations
    cannot self-propose memories without explicit model/LLM extraction.
    """
    _ = assistant_text
    if not isinstance(user_text, str) or not user_text.strip():
        return []
    stripped = _strip_code_fences(user_text)
    results: list[ExtractedCandidate] = []
    seen: set[str] = set()
    for part in _SENTENCE_SPLIT.split(stripped):
        sentence = _clean_sentence(part)
        if not sentence:
            continue
        candidate = _match_rule(sentence)
        if candidate is None:
            continue
        key = candidate.text.casefold()
        if key in seen:
            continue
        seen.add(key)
        results.append(candidate)
    return results


def parse_llm_candidates(raw: Any, *, min_confidence: float = DEFAULT_MIN_CONFIDENCE) -> list[ExtractedCandidate]:
    """Parse structured candidate items returned by an optional LLM extractor."""
    payload = raw
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith('```'):
            text = _FENCE_START.sub('', text)
            text = _FENCE_END.sub('', text)
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return []
    if isinstance(payload, dict) and isinstance(payload.get('candidates'), list):
        payload = payload['candidates']
    if not isinstance(payload, Sequence) or isinstance(payload, (str, bytes)):
        return []

    parsed: list[ExtractedCandidate] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        text = _clean_sentence(str(item.get('text') or ''))
        if len(text) < MIN_TEXT_LEN or len(text) > MAX_TEXT:
            continue
        kind = str(item.get('kind') or 'fact').strip().lower()
        if kind not in CANDIDATE_KINDS:
            kind = 'fact'
        raw_confidence = item.get('confidence', 0.7)
        if isinstance(raw_confidence, bool):
            continue
        try:
            confidence = float(raw_confidence)
        except (TypeError, ValueError):
            continue
        if not 0.0 <= confidence <= 1.0 or confidence < min_confidence:
            continue
        parsed.append(ExtractedCandidate(text=text, kind=kind, confidence=confidence))
    return parsed


class TurnMemoryExtractor:
    """Best-effort post-turn memory candidate extractor."""

    def __init__(
        self,
        memory: MemoryService,
        *,
        llm_extractor: Callable[[str, str], Any] | None = None,
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        max_per_turn: int = MAX_CANDIDATES_PER_TURN,
    ) -> None:
        self.memory = memory
        self.llm_extractor = llm_extractor
        self.min_confidence = float(min_confidence)
        self.max_per_turn = max(1, int(max_per_turn))

    async def extract(self, user_text: str, assistant_text: str = '') -> list[ExtractedCandidate]:
        combined: list[ExtractedCandidate] = []
        seen: set[str] = set()

        def _add(items: Sequence[ExtractedCandidate]) -> None:
            for item in items:
                if item.confidence < self.min_confidence:
                    continue
                key = item.text.casefold()
                if key in seen:
                    continue
                seen.add(key)
                combined.append(item)

        _add(extract_rule_candidates(user_text, assistant_text))

        if self.llm_extractor is not None:
            try:
                if inspect.iscoroutinefunction(self.llm_extractor):
                    raw = await self.llm_extractor(user_text, assistant_text)
                else:
                    raw = await asyncio.to_thread(self.llm_extractor, user_text, assistant_text)
                    if inspect.isawaitable(raw):
                        raw = await raw
                _add(parse_llm_candidates(raw, min_confidence=self.min_confidence))
            except Exception:
                logger.warning('LLM memory extraction failed; keeping rule-based candidates', exc_info=True)

        return combined[:self.max_per_turn]

    async def extract_and_propose(
        self,
        project_id: str,
        *,
        conversation_id: str | None,
        user_text: str,
        assistant_text: str = '',
    ) -> list[dict[str, Any]]:
        """Extract candidates from a settled turn and propose new ones.

        Returns only newly created pending candidates (existing deduplicated
        pending rows are not re-emitted).
        """
        candidates = await self.extract(user_text, assistant_text)
        if not candidates:
            return []

        def _persist() -> list[dict[str, Any]]:
            before_ids = {
                row['id'] for row in self.memory.candidates(project_id, status='pending')
            }
            created: list[dict[str, Any]] = []
            for item in candidates:
                try:
                    proposed = self.memory.propose(
                        project_id,
                        item.text,
                        kind=item.kind,
                        confidence=item.confidence,
                        conversation_id=conversation_id,
                    )
                except Conflict:
                    continue
                if proposed['id'] not in before_ids:
                    before_ids.add(proposed['id'])
                    created.append(proposed)
            return created

        return await asyncio.to_thread(_persist)


async def extract_and_emit_turn_memory(
    extractor: TurnMemoryExtractor,
    store: Any,
    controller: Any,
    user_text: str,
    assistant_text: str = '',
) -> list[dict[str, Any]]:
    """Run best-effort post-turn extraction and emit ``memory_candidate`` SSE events."""
    cid = getattr(controller, '_conversation_id', None)
    if not cid or getattr(controller, '_closed', False):
        return []
    try:
        row = await asyncio.to_thread(store.get, cid)
        project_id = row['project_id']
        created = await extractor.extract_and_propose(
            project_id,
            conversation_id=cid,
            user_text=user_text,
            assistant_text=assistant_text,
        )
        for candidate in created:
            controller.emit('memory_candidate', {
                'project_id': project_id,
                'conversation_id': cid,
                'candidate': candidate,
            })
        return created
    except Exception:
        logger.warning(
            'Post-turn memory extraction failed for conversation %s', cid, exc_info=True)
        return []
