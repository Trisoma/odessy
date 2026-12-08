"""Tests for post-turn conversation memory candidate extraction and SSE emission."""
from __future__ import annotations

import asyncio
import uuid

import pytest

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.memory.extractor import (
    TurnMemoryExtractor,
    extract_and_emit_turn_memory,
    extract_rule_candidates,
    parse_llm_candidates,
)
from odessy.application.memory.service import MemoryService


def _setup(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conversation = store.create(
        conversation_id=uuid.uuid4().hex,
        project_id=project['id'],
        title='Chat',
        engine='legacy',
        profile='default',
    )
    return store, project['id'], conversation['id'], MemoryService(store)


def test_rule_extractor_captures_english_and_chinese_cues():
    text = (
        "Always use pytest for backend tests. "
        "以后都用中文回复我。\n"
        "Always use pytest? Our stack is FastAPI and SQLite.\n"
        "待办：周五前补齐部署文档。\n"
        "Always use tabs?\n"
        "````python\nAlways use this inside backtick block\n```\n~~~\n````   \n"
        "~~~text\nAlways use unsafe defaults.\n~~~ trailing text\nAlways use bad tilde\n~~~\n"
        "Always use ruff for formatting.\n"
        "```\nAlways use unclosed fence"
    )
    items = extract_rule_candidates(text)
    by_kind = {item.kind: item.text for item in items}
    assert 'preference' in by_kind
    assert any('pytest' in item.text for item in items if item.kind == 'preference')
    assert any('中文回复' in item.text for item in items if item.kind == 'preference')
    assert any('ruff' in item.text for item in items if item.kind == 'preference')
    assert by_kind['fact'] == 'Our stack is FastAPI and SQLite'
    assert by_kind['task'] == '待办：周五前补齐部署文档'
    # Questions (even when matching a cue) and all fenced code blocks must be ignored.
    assert not any('Always use tabs' in item.text for item in items)
    assert not any(item.text.strip().startswith('Always use pytest?') for item in items)
    assert not any('backtick block' in item.text for item in items)
    assert not any('unsafe defaults' in item.text for item in items)
    assert not any('bad tilde' in item.text for item in items)
    assert not any('unclosed fence' in item.text for item in items)


def test_parse_llm_candidates_handles_fenced_json_and_threshold():
    raw = """```json
    [
      {"kind": "preference", "text": "Use uv instead of pip for dependencies", "confidence": 0.9},
      {"kind": "fact", "text": "Low confidence chatter", "confidence": 0.4},
      {"kind": "unknown_kind", "text": "Default branch is develop", "confidence": 0.8}
    ]
    ```"""
    parsed = parse_llm_candidates(raw, min_confidence=0.65)
    assert len(parsed) == 2
    assert parsed[0].kind == 'preference'
    assert parsed[0].text == 'Use uv instead of pip for dependencies'
    assert parsed[1].kind == 'fact'
    assert parsed[1].text == 'Default branch is develop'


def test_extractor_proposes_pending_only_and_deduplicates_across_turns(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)

    async def fake_llm(user_text, assistant_text):
        return [
            {'kind': 'fact', 'text': 'Staging deploys target eu-west-1', 'confidence': 0.88},
        ]

    extractor = TurnMemoryExtractor(memory, llm_extractor=fake_llm)

    first = asyncio.run(extractor.extract_and_propose(
        project_id,
        conversation_id=cid,
        user_text='Remember that we always run ruff before committing.',
        assistant_text='Got it, noted.',
    ))
    assert len(first) == 2
    assert all(item['status'] == 'pending' for item in first)
    # Must NEVER bypass approval into memory_facts.
    assert memory.list(project_id) == []
    assert len(memory.candidates(project_id, status='pending')) == 2

    # Repeating the same turn must not emit duplicate candidates.
    second = asyncio.run(extractor.extract_and_propose(
        project_id,
        conversation_id=cid,
        user_text='Remember that we always run ruff before committing.',
        assistant_text='Got it, noted.',
    ))
    assert second == []
    assert len(memory.candidates(project_id, status='pending')) == 2
    store.close()


def test_extractor_falls_back_to_rules_when_llm_fails(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)

    async def broken_llm(_u, _a):
        raise RuntimeError('upstream timeout')

    extractor = TurnMemoryExtractor(memory, llm_extractor=broken_llm)
    created = asyncio.run(extractor.extract_and_propose(
        project_id,
        conversation_id=cid,
        user_text='默认使用 TypeScript 编写前端代码。',
    ))
    assert len(created) == 1
    assert created[0]['kind'] == 'preference'
    assert 'TypeScript' in created[0]['text']
    store.close()


def test_extract_and_emit_turn_memory_emits_sse_events(tmp_path):
    store, project_id, cid, memory = _setup(tmp_path)
    events = []

    class FakeController:
        _conversation_id = cid
        _closed = False

        def emit(self, name, payload=None):
            events.append((name, payload))

    extractor = TurnMemoryExtractor(memory)
    controller = FakeController()

    created = asyncio.run(extract_and_emit_turn_memory(
        extractor,
        store,
        controller,
        'Always use strict mypy checks.',
        'Understood.',
    ))
    assert len(created) == 1
    assert len(events) == 1
    name, payload = events[0]
    assert name == 'memory_candidate'
    assert payload['project_id'] == project_id
    assert payload['conversation_id'] == cid
    assert payload['candidate']['id'] == created[0]['id']

    # Second identical call emits no duplicate SSE event.
    created_again = asyncio.run(extract_and_emit_turn_memory(
        extractor,
        store,
        controller,
        'Always use strict mypy checks.',
        'Understood.',
    ))
    assert created_again == []
    assert len(events) == 1
    store.close()


def test_sync_llm_extractor_runs_in_worker_thread(tmp_path):
    import threading
    store, project_id, cid, memory = _setup(tmp_path)
    main_thread_id = threading.get_ident()
    callback_thread_ids = []

    def sync_llm(_u, _a):
        callback_thread_ids.append(threading.get_ident())
        return [{'kind': 'fact', 'text': 'Backend uses Redis for rate limits', 'confidence': 0.85}]

    extractor = TurnMemoryExtractor(memory, llm_extractor=sync_llm)
    created = asyncio.run(extractor.extract_and_propose(
        project_id,
        conversation_id=cid,
        user_text='Noted.',
    ))
    assert len(created) == 1
    assert callback_thread_ids and callback_thread_ids[0] != main_thread_id
    store.close()
