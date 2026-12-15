"""Explicit, user-created and user-approved cross-session memory (Wave 2, B11).

Supports both project-scoped memory (``scope='project'``) and user-level global
memory (``scope='global'``, ``project_id=None``) so durable user preferences can
carry across projects while project facts stay isolated.

A proposed fact is a *candidate*: it lives in its own table, and nothing reads it
until :meth:`MemoryService.approve` turns it into a fact. Disabled, deleted, or
expired facts disappear from :meth:`MemoryService.select_for_query`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import math
import re
import sqlite3
import struct
import uuid
from odessy.authority.redaction import redact_text

from ..conversations.store import Conflict, ConversationStore, Invalid, NotFound, StorageError
from ..conversations.store import _check_id, _check_int, utc_now

MAX_TEXT = 2000
MAX_ENABLED = 100
PROJECT_LIMIT = 500
#: Candidates are judged against the facts already enabled: a near-duplicate is worth
#: showing as a conflict instead of storing a second copy.
CONFLICT_RATIO = 0.85
TOPIC_CONFLICT_OVERLAP = 0.45
SEMANTIC_CONFLICT_THRESHOLD = 0.82
_STOP_WORDS = frozenset({
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'into', 'are', 'was',
    'were', 'will', 'should', 'would', 'could', 'have', 'has', 'had', 'not',
    'always', 'never', 'prefer', 'prefers', 'use', 'uses', 'using', 'our', 'your',
    'my', 'we', 'you', 'they', 'it', 'is', 'be', 'to', 'of', 'in', 'on', 'at',
})
CANDIDATE_KINDS = ('fact', 'preference', 'task')
MEMORY_SCOPES = ('project', 'global')
_WORD = re.compile(r'[A-Za-z0-9]+')
_CJK_RUN = re.compile(r'[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+')
APPROVE_MODES = ('create', 'replace')
BATCH_ACTIONS = ('approve', 'reject')
MAX_BATCH_SIZE = 100
_UNSET = object()


def _text(value, name='text'):
    if not isinstance(value, str):
        raise Invalid(f'{name} must be a string')
    text = value.strip()
    if not 1 <= len(text) <= MAX_TEXT:
        raise Invalid(f'{name} must be 1-{MAX_TEXT} characters')
    return redact_text(text)


def _check_scope(scope):
    if scope not in MEMORY_SCOPES:
        raise Invalid(f"scope must be one of: {', '.join(MEMORY_SCOPES)}")
    return scope


def _check_expires_at(expires_at):
    if expires_at is None:
        return None
    if not isinstance(expires_at, str) or not expires_at.strip():
        raise Invalid('expires_at must be a non-empty ISO-8601 timestamp string or null')
    return expires_at.strip()


def _is_expired(expires_at, now):
    return bool(expires_at) and str(expires_at) <= str(now)


def _query_words(query):
    """Extract Latin/numeric tokens plus CJK bigrams so CJK queries match substrings."""
    if not isinstance(query, str):
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for word in _WORD.findall(query):
        token = word.casefold()
        if len(token) > 1 and token not in seen:
            seen.add(token)
            terms.append(token)
    for run in _CJK_RUN.findall(query):
        if len(run) == 1:
            if run not in seen:
                seen.add(run)
                terms.append(run)
        else:
            for idx in range(len(run) - 1):
                gram = run[idx:idx + 2]
                if gram not in seen:
                    seen.add(gram)
                    terms.append(gram)
    return terms[:32]


def _conflict_tokens(text):
    return {term for term in _query_words(text) if term not in _STOP_WORDS}


def _cosine_similarity(vec_a, vec_b):
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(sum(float(b) * float(b) for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _pack_vector(values):
    floats = [float(v) for v in values]
    return struct.pack(f'<{len(floats)}f', *floats), len(floats)


def _unpack_vector(blob, dims):
    if not blob or dims <= 0:
        return None
    try:
        return struct.unpack(f'<{dims}f', blob)
    except struct.error:
        return None


def _cosine(vec_a, vec_b):
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    na = math.sqrt(sum(a * a for a in vec_a))
    nb = math.sqrt(sum(b * b for b in vec_b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class MemoryService:
    def __init__(self, store: ConversationStore, *, clock=utc_now, embedding_provider=None, embedding_fn=None):
        self.store = store
        self.clock = clock
        self.embedding_provider = embedding_provider
        self.embedding_fn = embedding_fn

    def _embed_text(self, text):
        provider = self.embedding_provider
        if provider is None:
            return None, None
        try:
            if callable(provider):
                vec = provider(text)
                model_id = getattr(provider, 'model_id', 'custom')
            else:
                vectors = provider.embed([text])
                vec = vectors[0] if vectors else None
                model_id = getattr(provider, 'model_id', type(provider).__name__)
            if not vec:
                return None, None
            return [float(v) for v in vec], str(model_id)
        except Exception:
            return None, None

    def _store_fact_vector(self, db, fact_id, text, now):
        vec, model_id = self._embed_text(text)
        if vec is None:
            return
        blob, dims = _pack_vector(vec)
        db.execute(
            'INSERT INTO memory_fact_vectors (fact_id, model_id, dims, vector, created_at) '
            'VALUES (?,?,?,?,?) '
            'ON CONFLICT(fact_id) DO UPDATE SET model_id=excluded.model_id, '
            'dims=excluded.dims, vector=excluded.vector, created_at=excluded.created_at',
            (fact_id, model_id, dims, blob, now))

    def _project(self, db, project_id):
        _check_id(project_id, 'project_id')
        if db.execute('SELECT 1 FROM projects WHERE id = ?', (project_id,)).fetchone() is None:
            raise NotFound('Project not found')
        return project_id

    def _scope_filter(self, db, project_id, scope):
        scope = _check_scope(scope)
        if scope == 'global':
            if project_id is not None:
                raise Invalid('Global memory must not specify project_id')
            return 'scope = ?', ('global',), None, 'global'
        self._project(db, project_id)
        return "project_id = ? AND scope = 'project'", (project_id,), project_id, 'project'

    def _wire(self, row):
        keys = row.keys() if hasattr(row, 'keys') else ()
        return {
            'version': 1,
            'id': row['id'],
            'project_id': row['project_id'],
            'scope': row['scope'] if 'scope' in keys and row['scope'] else 'project',
            'text': row['text'],
            'enabled': bool(row['enabled']),
            'revision': row['revision'],
            'created_at': row['created_at'],
            'updated_at': row['updated_at'],
            'source': row['source'],
            'kind': row['kind'] if 'kind' in keys and row['kind'] else 'fact',
            'conversation_id': row['conversation_id'] if 'conversation_id' in keys else None,
            'expires_at': row['expires_at'] if 'expires_at' in keys else None,
            'last_used_at': row['last_used_at'] if 'last_used_at' in keys else None,
        }

    def list(self, project_id=None, *, scope='project'):
        def work(db):
            where, params, _, _ = self._scope_filter(db, project_id, scope)
            return [self._wire(row) for row in db.execute(
                f'SELECT * FROM memory_facts WHERE {where} ORDER BY created_at, id', params)]
        with self.store.connection() as db:
            return work(db)

    def create(self, project_id, text, *, kind='fact', scope='project', expires_at=None):
        text = _text(text)
        if kind not in CANDIDATE_KINDS:
            raise Invalid(f"kind must be one of: {', '.join(CANDIDATE_KINDS)}")
        expires_at = _check_expires_at(expires_at)
        now = self.clock()
        fact_id = uuid.uuid4().hex

        def work(db):
            where, params, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            count = db.execute(f'SELECT COUNT(*) FROM memory_facts WHERE {where}', params).fetchone()[0]
            if count >= PROJECT_LIMIT:
                raise Conflict('This scope has too many saved memory facts')
            db.execute(
                'INSERT INTO memory_facts (id, project_id, scope, text, enabled, revision, '
                'source, kind, expires_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (fact_id, pid, resolved_scope, text, 1, 0, 'user', kind, expires_at, now, now))
            self._store_fact_vector(db, fact_id, text, now)
            return self._wire(db.execute('SELECT * FROM memory_facts WHERE id = ?',
                                         (fact_id,)).fetchone())

        return self.store._write('extension', work)

    def _fact(self, db, project_id, fact_id, *, scope='project'):
        _check_id(fact_id, 'memory_id')
        row = db.execute('SELECT * FROM memory_facts WHERE id = ?', (fact_id,)).fetchone()
        if row is None:
            raise NotFound('Memory fact not found')
        row_scope = row['scope'] if 'scope' in row.keys() and row['scope'] else 'project'
        if row_scope != scope or (scope == 'project' and row['project_id'] != project_id):
            raise NotFound('Memory fact not found')
        return dict(row)

    def patch(self, project_id, fact_id, *, expected_revision, text=None, enabled=None,
              expires_at=_UNSET, scope='project'):
        expected_revision = _check_int(expected_revision, 'expected_revision')
        if text is not None:
            text = _text(text)
        if enabled is not None and not isinstance(enabled, bool):
            raise Invalid('enabled must be a boolean')
        if expires_at is not _UNSET:
            expires_at = _check_expires_at(expires_at)
        now = self.clock()

        def work(db):
            _, _, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            row = self._fact(db, pid, fact_id, scope=resolved_scope)
            if row['revision'] != expected_revision:
                raise Conflict('Memory fact changed; reload before saving')
            next_expires = row.get('expires_at') if expires_at is _UNSET else expires_at
            db.execute(
                'UPDATE memory_facts SET text = ?, enabled = ?, expires_at = ?, '
                'revision = revision + 1, updated_at = ? WHERE id = ?',
                (text if text is not None else row['text'],
                 int(enabled) if enabled is not None else row['enabled'],
                 next_expires, now, fact_id))
            if text is not None:
                self._store_fact_vector(db, fact_id, text, now)
            return self._wire(db.execute('SELECT * FROM memory_facts WHERE id = ?',
                                         (fact_id,)).fetchone())

        return self.store._write('extension', work)

    def delete(self, project_id, fact_id, *, expected_revision, scope='project'):
        expected_revision = _check_int(expected_revision, 'expected_revision')

        def work(db):
            _, _, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            row = self._fact(db, pid, fact_id, scope=resolved_scope)
            if row['revision'] != expected_revision:
                raise Conflict('Memory fact changed; reload before deleting')
            db.execute('DELETE FROM memory_facts WHERE id = ?', (fact_id,))

        self.store._write('extension', work)

    def enabled_facts(self, project_id, *, limit=MAX_ENABLED, include_global=True):
        limit = _check_int(limit, 'limit', 1)
        if limit > MAX_ENABLED:
            raise Invalid(f'At most {MAX_ENABLED} facts may be injected')
        now = self.clock()

        def work(db):
            self._project(db, project_id)
            if include_global:
                rows = db.execute(
                    "SELECT * FROM memory_facts WHERE enabled = 1 "
                    "AND ((project_id = ? AND scope = 'project') OR scope = 'global') "
                    "ORDER BY updated_at DESC, id DESC",
                    (project_id,)).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM memory_facts WHERE project_id = ? AND scope = 'project' "
                    "AND enabled = 1 ORDER BY updated_at DESC, id DESC",
                    (project_id,)).fetchall()
            active = [row for row in rows if not _is_expired(row['expires_at'], now)]
            return [{'id': row['id'], 'text': row['text'], 'revision': row['revision'],
                     'kind': row['kind'] or 'fact', 'scope': row['scope'] or 'project'}
                    for row in active[:limit]]

        with self.store.connection() as db:
            return work(db)

    def select_for_query(self, project_id, query, *, limit=MAX_ENABLED, include_global=True):
        """Enabled, non-expired facts ranked with preference priority and lexical+vector relevance.

        Global and project preferences are prioritized so durable user habits stay
        pinned across conversations; expired task facts are filtered out, and
        selected facts refresh ``last_used_at``.
        """
        limit = _check_int(limit, 'limit', 1)
        if limit > MAX_ENABLED:
            raise Invalid(f'At most {MAX_ENABLED} facts may be injected')
        words = _query_words(query)
        now = self.clock()

        def work(db):
            self._project(db, project_id)
            if include_global:
                raw_rows = db.execute(
                    "SELECT * FROM memory_facts WHERE enabled = 1 "
                    "AND ((project_id = ? AND scope = 'project') OR scope = 'global') "
                    "ORDER BY updated_at DESC, id DESC",
                    (project_id,)).fetchall()
            else:
                raw_rows = db.execute(
                    "SELECT * FROM memory_facts WHERE project_id = ? AND scope = 'project' "
                    "AND enabled = 1 ORDER BY updated_at DESC, id DESC",
                    (project_id,)).fetchall()
            rows = [dict(row) for row in raw_rows if not _is_expired(row['expires_at'], now)]

            query_vec, query_model = self._embed_text(query) if query else (None, None)
            vectors_by_id = {}
            if query_vec and rows:
                fact_ids = [row['id'] for row in rows]
                placeholders = ','.join('?' for _ in fact_ids)
                for vrow in db.execute(
                    f'SELECT fact_id, model_id, dims, vector FROM memory_fact_vectors '
                    f'WHERE fact_id IN ({placeholders})',
                    fact_ids,
                ):
                    if vrow['model_id'] == query_model:
                        vec = _unpack_vector(vrow['vector'], vrow['dims'])
                        if vec is not None:
                            vectors_by_id[vrow['fact_id']] = vec

            scored = []
            for index, row in enumerate(rows):
                lowered = row['text'].casefold()
                hits = sum(1 for word in words if word in lowered) if words else 0
                sim = 0.0
                if query_vec and row['id'] in vectors_by_id:
                    sim = max(0.0, _cosine(query_vec, vectors_by_id[row['id']]))
                combined = float(hits) + (2.0 * sim)
                kind = row.get('kind') or 'fact'
                scope = row.get('scope') or 'project'
                # Preferences stay pinned first; within equal tier, higher hybrid score,
                # project scope before global, and recency win.
                tier = 0 if kind == 'preference' else 1
                scope_rank = 0 if scope == 'project' else 1
                scored.append((tier, -combined, scope_rank, index, row))
            scored.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
            selected = [row for _tier, _score, _scope_rank, _idx, row in scored[:limit]]
            return selected

        with self.store.connection() as db:
            selected = work(db)

        if selected:
            ids = [row['id'] for row in selected]
            try:
                def touch(db):
                    placeholders = ','.join('?' for _ in ids)
                    db.execute(
                        f'UPDATE memory_facts SET last_used_at = ? WHERE id IN ({placeholders})',
                        (now, *ids))
                self.store._write('extension', touch)
            except Exception:
                pass  # Usage tracking is best-effort and must not fail reads.

        return [{'id': row['id'], 'text': row['text'], 'revision': row['revision'],
                 'kind': row.get('kind') or 'fact', 'scope': row.get('scope') or 'project'}
                for row in selected]

    # -- candidates ------------------------------------------------------

    def _candidate(self, db, project_id, candidate_id, *, scope='project'):
        _check_id(candidate_id, 'candidate_id')
        row = db.execute('SELECT * FROM memory_candidates WHERE id = ?',
                         (candidate_id,)).fetchone()
        if row is None:
            raise NotFound('Memory candidate not found')
        row_scope = row['scope'] if 'scope' in row.keys() and row['scope'] else 'project'
        if row_scope != scope or (scope == 'project' and row['project_id'] != project_id):
            raise NotFound('Memory candidate not found')
        return dict(row)

    def _wire_candidate(self, row):
        keys = row.keys() if hasattr(row, 'keys') else ()
        return {
            'version': 1,
            'id': row['id'],
            'project_id': row['project_id'],
            'scope': row['scope'] if 'scope' in keys and row['scope'] else 'project',
            'kind': row['kind'],
            'text': row['text'],
            'confidence': row['confidence'],
            'status': row['status'],
            'conflict_with': row['conflict_with'],
            'expires_at': row['expires_at'] if 'expires_at' in keys else None,
            'created_at': row['created_at'],
        }

    def _find_conflict(self, text, kind, enabled_rows):
        lowered = text.casefold()
        for row in enabled_rows:
            if difflib.SequenceMatcher(None, lowered, row['text'].casefold()).ratio() >= CONFLICT_RATIO:
                return row['id']

        cand_tokens = _conflict_tokens(text)
        best_id = None
        best_score = 0.0
        for row in enabled_rows:
            row_kind = row.get('kind') or 'fact'
            if row_kind != kind:
                continue
            row_tokens = _conflict_tokens(row['text'])
            if cand_tokens and row_tokens:
                shared = cand_tokens & row_tokens
                denom = min(len(cand_tokens), len(row_tokens))
                overlap = len(shared) / denom if denom else 0.0
                if len(shared) >= 2 and overlap >= TOPIC_CONFLICT_OVERLAP and overlap > best_score:
                    best_score = overlap
                    best_id = row['id']
        if best_id is not None:
            return best_id

        if self.embedding_fn is not None:
            try:
                cand_vec = self.embedding_fn(text)
            except Exception:
                cand_vec = None
            if cand_vec:
                for row in enabled_rows:
                    if (row.get('kind') or 'fact') != kind:
                        continue
                    try:
                        row_vec = self.embedding_fn(row['text'])
                    except Exception:
                        continue
                    sim = _cosine_similarity(cand_vec, row_vec)
                    if sim >= SEMANTIC_CONFLICT_THRESHOLD and sim > best_score:
                        best_score = sim
                        best_id = row['id']
        return best_id

    def propose(self, project_id, text, *, kind='fact', confidence=0.7,
                conversation_id=None, scope='project', expires_at=None):
        """Record a candidate fact. It stays inert until it is approved."""
        text = _text(text)
        if kind not in CANDIDATE_KINDS:
            raise Invalid(f"kind must be one of: {', '.join(CANDIDATE_KINDS)}")
        if isinstance(confidence, bool):
            raise Invalid('confidence must be a number')
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            raise Invalid('confidence must be a number') from None
        if not 0.0 <= confidence <= 1.0:
            raise Invalid('confidence must be between 0 and 1')
        if conversation_id is not None:
            _check_id(conversation_id, 'conversation_id')
        expires_at = _check_expires_at(expires_at)
        now = self.clock()
        candidate_id = uuid.uuid4().hex

        def work(db):
            where, params, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            count = db.execute(
                f'SELECT COUNT(*) FROM memory_candidates WHERE {where} AND status = ?',
                (*params, 'pending')).fetchone()[0]
            if count >= PROJECT_LIMIT:
                raise Conflict('This scope has too many pending memory candidates')
            for pending in db.execute(
                f'SELECT text FROM memory_candidates WHERE {where} AND status = ?',
                (*params, 'pending')):
                if difflib.SequenceMatcher(None, text.casefold(),
                                           pending['text'].casefold()).ratio() >= CONFLICT_RATIO:
                    raise Conflict('A similar pending memory candidate already exists')
            enabled_rows = [
                dict(row) for row in db.execute(
                    'SELECT id, text, kind, expires_at FROM memory_facts '
                    f'WHERE {where} AND enabled = 1 ORDER BY updated_at DESC, id DESC',
                    params)
                if not _is_expired(row['expires_at'], now)
            ]
            conflict = self._find_conflict(text, kind, enabled_rows)
            db.execute(
                'INSERT INTO memory_candidates (id, project_id, scope, conversation_id, '
                'kind, text, confidence, status, conflict_with, expires_at, created_at) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (candidate_id, pid, resolved_scope, conversation_id, kind, text, confidence,
                 'pending', conflict, expires_at, now))
            return self._wire_candidate(self._candidate(db, pid, candidate_id, scope=resolved_scope))

        return self.store._write('extension', work)

    def candidates(self, project_id=None, *, status=None, scope='project'):
        if status is not None and status not in ('pending', 'approved', 'rejected'):
            raise Invalid('status must be pending, approved or rejected')

        def work(db):
            where, params, _, _ = self._scope_filter(db, project_id, scope)
            query = (f'SELECT * FROM memory_candidates WHERE {where}'
                     + (' AND status = ?' if status else '') + ' ORDER BY created_at, id')
            arguments = (*params, status) if status else params
            return [self._wire_candidate(row) for row in db.execute(query, arguments)]

        with self.store.connection() as db:
            return work(db)

    def approve(self, project_id, candidate_id, *, source='extracted', mode='create', scope='project'):
        """Turn a pending candidate into a fact (or replace its conflicting fact)."""
        if mode not in APPROVE_MODES:
            raise Invalid(f"mode must be one of: {', '.join(APPROVE_MODES)}")
        now = self.clock()

        def work(db):
            where, params, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            candidate = self._candidate(db, pid, candidate_id, scope=resolved_scope)
            if candidate['status'] != 'pending':
                raise Conflict(f"This candidate is already {candidate['status']}")
            fact_id = None
            if mode == 'replace' and candidate['conflict_with']:
                existing = db.execute(
                    f'SELECT * FROM memory_facts WHERE id = ? AND {where}',
                    (candidate['conflict_with'], *params)).fetchone()
                if existing is not None:
                    fact_id = existing['id']
                    db.execute(
                        'UPDATE memory_facts SET text = ?, kind = ?, source = ?, '
                        'conversation_id = ?, expires_at = ?, revision = revision + 1, '
                        'updated_at = ? WHERE id = ?',
                        (candidate['text'], candidate['kind'], source,
                         candidate['conversation_id'], candidate.get('expires_at'), now, fact_id))
            if fact_id is None:
                count = db.execute(
                    f'SELECT COUNT(*) FROM memory_facts WHERE {where}', params).fetchone()[0]
                if count >= PROJECT_LIMIT:
                    raise Conflict('This scope has too many saved memory facts')
                fact_id = uuid.uuid4().hex
                db.execute(
                    'INSERT INTO memory_facts (id, project_id, scope, text, enabled, revision, '
                    'source, kind, conversation_id, expires_at, created_at, updated_at) '
                    'VALUES (?,?,?,?,1,0,?,?,?,?,?,?)',
                    (fact_id, pid, resolved_scope, candidate['text'], source, candidate['kind'],
                     candidate['conversation_id'], candidate.get('expires_at'), now, now))
            self._store_fact_vector(db, fact_id, candidate['text'], now)
            db.execute('UPDATE memory_candidates SET status = ? WHERE id = ?',
                       ('approved', candidate_id))
            fact_row = db.execute('SELECT * FROM memory_facts WHERE id = ?', (fact_id,)).fetchone()
            return {
                'candidate': self._wire_candidate(self._candidate(db, pid, candidate_id, scope=resolved_scope)),
                'fact': self._wire(fact_row),
            }

        return self.store._write('extension', work)

    def reject(self, project_id, candidate_id, *, scope='project'):
        def work(db):
            _, _, pid, resolved_scope = self._scope_filter(db, project_id, scope)
            candidate = self._candidate(db, pid, candidate_id, scope=resolved_scope)
            if candidate['status'] != 'pending':
                raise Conflict(f"This candidate is already {candidate['status']}")
            db.execute('UPDATE memory_candidates SET status = ? WHERE id = ?',
                       ('rejected', candidate_id))
            return self._wire_candidate(self._candidate(db, pid, candidate_id, scope=resolved_scope))

        return self.store._write('extension', work)

    def batch_candidates(self, project_id, *, candidate_ids, action, mode='create'):
        """Approve or reject multiple pending candidates in one call."""
        if action not in BATCH_ACTIONS:
            raise Invalid(f"action must be one of: {', '.join(BATCH_ACTIONS)}")
        if mode not in APPROVE_MODES:
            raise Invalid(f"mode must be one of: {', '.join(APPROVE_MODES)}")
        if not isinstance(candidate_ids, list) or not 1 <= len(candidate_ids) <= MAX_BATCH_SIZE:
            raise Invalid(f'candidate_ids must be a list of 1-{MAX_BATCH_SIZE} ids')
        seen = set()
        unique_ids = []
        for cid in candidate_ids:
            _check_id(cid, 'candidate_id')
            if cid not in seen:
                seen.add(cid)
                unique_ids.append(cid)

        # Verify project exists up front.
        with self.store.connection() as db:
            self._project(db, project_id)

        processed = []
        errors = []
        for cid in unique_ids:
            try:
                if action == 'approve':
                    result = self.approve(project_id, cid, mode=mode)
                else:
                    result = self.reject(project_id, cid)
                processed.append({'candidate_id': cid, 'result': result})
            except StorageError as exc:
                errors.append({'candidate_id': cid, 'code': exc.code, 'message': str(exc)})
        return {
            'version': 1,
            'action': action,
            'processed': processed,
            'errors': errors,
        }

    def prune_stale_candidates(self, project_id, *, max_age_days=30, max_pending=200):
        """Remove expired or overflow pending candidates for a project."""
        max_age_days = _check_int(max_age_days, 'max_age_days', 0)
        max_pending = _check_int(max_pending, 'max_pending', 0)
        now_str = self.clock()
        try:
            now_dt = datetime.fromisoformat(now_str.replace('Z', '+00:00'))
        except ValueError:
            now_dt = datetime.now(timezone.utc)
        cutoff = (
            (now_dt - timedelta(days=max_age_days))
            .astimezone(timezone.utc)
            .isoformat(timespec='microseconds')
            .replace('+00:00', 'Z')
        )

        def work(db):
            self._project(db, project_id)
            removed = db.execute(
                'DELETE FROM memory_candidates WHERE project_id = ? AND status = ? '
                'AND created_at < ?',
                (project_id, 'pending', cutoff),
            ).rowcount
            pending_ids = [
                row['id'] for row in db.execute(
                    'SELECT id FROM memory_candidates WHERE project_id = ? AND status = ? '
                    'ORDER BY created_at DESC, id DESC',
                    (project_id, 'pending'),
                )
            ]
            overflow = pending_ids[max_pending:]
            if overflow:
                placeholders = ','.join('?' for _ in overflow)
                removed += db.execute(
                    f'DELETE FROM memory_candidates WHERE id IN ({placeholders})',
                    overflow,
                ).rowcount
            return removed

        return self.store._write('extension', work)

    def forget_conversation(self, conversation_id):
        """Memory is project/global-scoped, so no rows belong to one conversation."""
        _check_id(conversation_id)
        return 0
