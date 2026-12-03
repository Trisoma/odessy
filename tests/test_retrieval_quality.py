"""Natural-language retrieval quality: Recall@5 on a fixed corpus.

These are the queries a person actually types. The old matcher required every
whitespace-separated word with ``AND``, so one function word ("where", "the") was
enough to return nothing; a Chinese sentence was a single unquoted term and never
matched at all. Each case names the document it must surface in the top five, and
the suite reports Recall@5 rather than asserting a hard-coded score.
"""
import asyncio
import uuid

from odessy.application.context.schema import migrate_extensions
from odessy.application.conversations.store import ConversationStore
from odessy.application.retrieval.service import RetrievalService, query_terms

from test_retrieval_service import FakeWorkspace

AGENT_LOOP = '''"""One turn of the agent loop."""
import time


class AgentLoop:
    """Propose an action, screen it, run it, answer."""

    def run(self, turn):
        while True:
            action = self._propose(turn)
            if action is None:
                return self._answer(turn)

    def authorize_batch(self, calls):
        for call in calls:
            self._authorize_one(call)

    def _propose(self, turn):
        return turn.pending_action

    def _authorize_one(self, call):
        return call.approved

    def _answer(self, turn):
        return turn.final_text
'''

SECURITY = '''# Tool security

Every token is validated before a tool runs. The validator rejects an expired token
and records the refusal. A tool result never grants authority by itself.
'''

CACHE = '''# Prompt cache

A stable prefix is cached across turns. The summary is frozen between checkpoints so
the cache can be read instead of re-ingested on every request.
'''

CHINESE = '''# 上下文说明

上下文摘要只在检查点更新，避免每轮改写前缀。令牌校验发生在工具执行之前。
'''

QUERIES = [
    # (question, document it must surface)
    ('where is the token validated', 'security.md'),
    ('how do I authorize a batch of calls', 'agent_loop.py'),
    ('what happens when the agent loop stops', 'agent_loop.py'),
    ('when is the summary frozen', 'cache.md'),
    ('why is the prefix cached across turns', 'cache.md'),
    ('which validator rejects an expired token', 'security.md'),
    ('does a tool result grant authority', 'security.md'),
    ('authorize_batch', 'agent_loop.py'),
    ('AgentLoop', 'agent_loop.py'),
    ('propose an action then answer', 'agent_loop.py'),
    ('令牌校验在哪里', 'chinese.md'),
    ('上下文摘要什么时候更新', 'chinese.md'),
    ('工具执行之前发生什么', 'chinese.md'),
    ('checkpoint 和 summary 的关系', 'cache.md'),
    ('re-ingested on every request', 'cache.md'),
]


def setup(tmp_path):
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    with store.connection() as db:
        migrate_extensions(db)
    project = store.create_project('Work')
    conversation = store.create(conversation_id=uuid.uuid4().hex, project_id=project['id'],
                                engine='legacy', profile='default', title='Chat')
    files = {'agent_loop.py': AGENT_LOOP, 'security.md': SECURITY, 'cache.md': CACHE,
             'chinese.md': CHINESE}
    workspace = FakeWorkspace(files)
    service = RetrievalService(store, project_workspace=workspace.project_workspace,
                               read_file=workspace.read_file,
                               session_conversation=lambda sid: conversation['id'])
    for path in files:
        asyncio.run(service.ingest(project['id'], session_id='s1',
                                   service_instance_id='svc', path=path))
    return store, project, service


def test_natural_language_queries_reach_their_document(tmp_path):
    store, project, service = setup(tmp_path)
    misses = []
    for question, expected in QUERIES:
        paths = [citation['path'] for citation in
                 service.retrieve(project['id'], question, limit=5)['citations']]
        if expected not in paths:
            misses.append((question, expected, paths))
    assert not misses, f'Recall@5 misses: {misses}'
    store.close()


def test_stopwords_are_dropped_so_one_function_word_cannot_zero_the_query():
    assert query_terms('where is the token validated') == ['token', 'validated']
    assert query_terms('how do I authorize a batch of calls')[:3] == ['authorize', 'batch',
                                                                     'calls']
    # A question made only of function words has nothing to search for.
    assert query_terms('where is the') == []


def test_identifiers_are_split_without_losing_the_original():
    assert query_terms('AgentLoop') == ['agentloop', 'agent', 'loop']
    assert query_terms('authorize_batch') == ['authorize_batch', 'authorize', 'batch']


def test_cjk_runs_become_overlapping_bigrams():
    assert query_terms('令牌校验') == ['令牌', '牌校', '校验']


def test_precise_multi_word_query_still_ranks_exact_hit_first(tmp_path):
    store, project, service = setup(tmp_path)
    known = 'expired token'  # both words in one chunk, so the AND tier answers it
    citations = service.retrieve(project['id'], known, limit=5)['citations']
    assert citations[0]['path'] == 'security.md'
    store.close()


def test_keyword_only_query_returns_nothing_instead_of_failing(tmp_path):
    store, project, service = setup(tmp_path)
    result = service.retrieve(project['id'], 'where is the', limit=5)
    assert result['citations'] == [] and result['stale_document_ids'] == []
    store.close()


def test_hostile_query_stays_a_query(tmp_path):
    store, project, service = setup(tmp_path)
    for query in ('" OR * NEAR(', 'token" AND "', '***'):
        assert isinstance(service.retrieve(project['id'], query)['citations'], list)
    store.close()
