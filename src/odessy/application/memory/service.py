"""Explicit, user-created project memory (Wave 2, B11).

Only what the user wrote is stored, plus what the user approved. There is no
automatic extraction and no cross-project read: every operation filters by
``project_id`` and the route's project must own the row.

A proposed fact is a *candidate*: it lives in its own table, and nothing reads it
until :meth:`MemoryService.approve` turns it into a fact. That one boundary is what
lets a model or an import propose memory without granting it authority. Disabled or
deleted facts disappear from :meth:`MemoryService.select_for_query`, so the next
prepared request cannot include them; no separate request cache is kept.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import re
import sqlite3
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
CANDIDATE_KINDS = ('fact', 'preference', 'task')
_WORD = re.compile(r'[A-Za-z0-9]+')
_CJK_RUN = re.compile(r'[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+')
APPROVE_MODES = ('create', 'replace')
BATCH_ACTIONS = ('approve', 'reject')
MAX_BATCH_SIZE = 100


def _text(value, name='text'):
    if not isinstance(value, str):
        raise Invalid(f'{name} must be a string')
    text = value.strip()
    if not 1 <= len(text) <= MAX_TEXT:
        raise Invalid(f'{name} must be 1-{MAX_TEXT} characters')
    return redact_text(text)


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


class MemoryService:
    def __init__(self, store: ConversationStore, *, clock=utc_now):
        self.store = store
        self.clock = clock

    def _project(self, db, project_id):
        _check_id(project_id, 'project_id')
        if db.execute('SELECT 1 FROM projects WHERE id = ?', (project_id,)).fetchone() is None:
            raise NotFound('Project not found')
        return project_id

    def _wire(self, row):
        keys = row.keys() if hasattr(row, 'keys') else ()
        return {'version': 1, 'id': row['id'], 'project_id': row['project_id'],
                'text': row['text'], 'enabled': bool(row['enabled']),
                'revision': row['revision'], 'created_at': row['created_at'],
                'updated_at': row['updated_at'], 'source': row['source'],
                'kind': row['kind'] if 'kind' in keys and row['kind'] else 'fact',
                'conversation_id': row['conversation_id'] if 'conversation_id' in keys else None}

    def list(self, project_id):
        def work(db):
            self._project(db, project_id)
            return [self._wire(row) for row in db.execute(
                'SELECT * FROM memory_facts WHERE project_id = ? '
                'ORDER BY created_at, id', (project_id,))]
        with self.store.connection() as db:
            return work(db)

    def create(self, project_id, text):
        text = _text(text)
        now = self.clock()
        fact = {'id': uuid.uuid4().hex, 'project_id': None, 'text': text,
                'enabled': True, 'revision': 0, 'source': 'user',
                'created_at': now, 'updated_at': now}

        def work(db):
            self._project(db, project_id)
            count = db.execute('SELECT COUNT(*) FROM memory_facts WHERE project_id = ?',
                               (project_id,)).fetchone()[0]
            if count >= PROJECT_LIMIT:
                raise Conflict('This project has too many saved memory facts')
            fact['project_id'] = project_id
            db.execute('INSERT INTO memory_facts (id, project_id, text, enabled, revision, '
                       'source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)',
                       (fact['id'], project_id, text, 1, 0, 'user', now, now))
            return self._wire(db.execute('SELECT * FROM memory_facts WHERE id = ?',
                                         (fact['id'],)).fetchone())

        return self.store._write('extension', work)

    def _fact(self, db, project_id, fact_id):
        _check_id(fact_id, 'memory_id')
        row = db.execute('SELECT * FROM memory_facts WHERE id = ?', (fact_id,)).fetchone()
        if row is None or row['project_id'] != project_id:
            raise NotFound('Memory fact not found')
        return dict(row)

    def patch(self, project_id, fact_id, *, expected_revision, text=None, enabled=None):
        expected_revision = _check_int(expected_revision, 'expected_revision')
        if text is not None:
            text = _text(text)
        if enabled is not None and not isinstance(enabled, bool):
            raise Invalid('enabled must be a boolean')
        now = self.clock()

        def work(db):
            self._project(db, project_id)
            row = self._fact(db, project_id, fact_id)
            if row['revision'] != expected_revision:
                raise Conflict('Memory fact changed; reload before saving')
            db.execute('UPDATE memory_facts SET text = ?, enabled = ?, revision = revision + 1, '
                       'updated_at = ? WHERE id = ?',
                       (text if text is not None else row['text'],
                        int(enabled) if enabled is not None else row['enabled'],
                        now, fact_id))
            return self._wire(db.execute('SELECT * FROM memory_facts WHERE id = ?',
                                         (fact_id,)).fetchone())

        return self.store._write('extension', work)

    def delete(self, project_id, fact_id, *, expected_revision):
        expected_revision = _check_int(expected_revision, 'expected_revision')

        def work(db):
            self._project(db, project_id)
            row = self._fact(db, project_id, fact_id)
            if row['revision'] != expected_revision:
                raise Conflict('Memory fact changed; reload before deleting')
            db.execute('DELETE FROM memory_facts WHERE id = ?', (fact_id,))

        self.store._write('extension', work)

    def enabled_facts(self, project_id, *, limit=MAX_ENABLED):
        limit = _check_int(limit, 'limit', 1)
        if limit > MAX_ENABLED:
            raise Invalid(f'At most {MAX_ENABLED} facts may be injected')

        def work(db):
            self._project(db, project_id)
            return [{'id': row['id'], 'text': row['text'], 'revision': row['revision']}
                    for row in db.execute(
                        'SELECT * FROM memory_facts WHERE project_id = ? AND enabled = 1 '
                        'ORDER BY updated_at DESC, id DESC LIMIT ?', (project_id, limit))]

        with self.store.connection() as db:
            return work(db)

    def select_for_query(self, project_id, query, *, limit=MAX_ENABLED):
        """Enabled facts most relevant to this question, newest first among equals.

        Injecting the newest 100 facts spends the prompt budget on whatever happened
        to be written last. Ranking is lexical — a fact scores by how many query words
        it contains — so the ones about this question come first and the rest still
        fill the budget when there is room.
        """

        limit = _check_int(limit, 'limit', 1)
        if limit > MAX_ENABLED:
            raise Invalid(f'At most {MAX_ENABLED} facts may be injected')
        words = _query_words(query)

        def work(db):
            self._project(db, project_id)
            rows = [dict(row) for row in db.execute(
                'SELECT * FROM memory_facts WHERE project_id = ? AND enabled = 1 '
                'ORDER BY updated_at DESC, id DESC', (project_id,))]
            if words:
                scored = []
                for index, row in enumerate(rows):
                    lowered = row['text'].casefold()
                    hits = sum(1 for word in words if word in lowered)
                    scored.append((-hits, index, row))
                scored.sort(key=lambda item: (item[0], item[1]))
                rows = [row for _hits, _index, row in scored]
            return [{'id': row['id'], 'text': row['text'], 'revision': row['revision']}
                    for row in rows[:limit]]

        with self.store.connection() as db:
            return work(db)

    # -- candidates ------------------------------------------------------

    def _candidate(self, db, project_id, candidate_id):
        _check_id(candidate_id, 'candidate_id')
        row = db.execute('SELECT * FROM memory_candidates WHERE id = ?',
                         (candidate_id,)).fetchone()
        if row is None or row['project_id'] != project_id:
            raise NotFound('Memory candidate not found')
        return dict(row)

    def _wire_candidate(self, row):
        return {'version': 1, 'id': row['id'], 'project_id': row['project_id'],
                'kind': row['kind'], 'text': row['text'], 'confidence': row['confidence'],
                'status': row['status'], 'conflict_with': row['conflict_with'],
                'created_at': row['created_at']}

    def propose(self, project_id, text, *, kind='fact', confidence=0.7,
                conversation_id=None):
        """Record a candidate fact. It stays inert until it is approved.

        Near-duplicates are stored with ``conflict_with`` pointing at the fact they
        look like, so the reviewer sees "this already exists" instead of approving a
        second copy.
        """

        text = _text(text)
        if kind not in CANDIDATE_KINDS:
            raise Invalid(f"kind must be one of: {', '.join(CANDIDATE_KINDS)}")
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            raise Invalid('confidence must be a number') from None
        if not 0.0 <= confidence <= 1.0:
            raise Invalid('confidence must be between 0 and 1')
        if conversation_id is not None:
            _check_id(conversation_id, 'conversation_id')
        now = self.clock()
        candidate_id = uuid.uuid4().hex

        def work(db):
            self._project(db, project_id)
            count = db.execute('SELECT COUNT(*) FROM memory_candidates '
                               'WHERE project_id = ? AND status = ?',
                               (project_id, 'pending')).fetchone()[0]
            if count >= PROJECT_LIMIT:
                raise Conflict('This project has too many pending memory candidates')
            for pending in db.execute('SELECT text FROM memory_candidates '
                                      'WHERE project_id = ? AND status = ?',
                                      (project_id, 'pending')):
                if difflib.SequenceMatcher(None, text.casefold(),
                                           pending['text'].casefold()).ratio() >= CONFLICT_RATIO:
                    raise Conflict('A similar pending memory candidate already exists')
            conflict = None
            for row in db.execute('SELECT id, text FROM memory_facts '
                                  'WHERE project_id = ? AND enabled = 1', (project_id,)):
                if difflib.SequenceMatcher(None, text.casefold(),
                                           row['text'].casefold()).ratio() >= CONFLICT_RATIO:
                    conflict = row['id']
                    break
            db.execute('INSERT INTO memory_candidates (id, project_id, conversation_id, '
                       'kind, text, confidence, status, conflict_with, created_at) '
                       'VALUES (?,?,?,?,?,?,?,?,?)',
                       (candidate_id, project_id, conversation_id, kind, text, confidence,
                        'pending', conflict, now))
            return self._wire_candidate(self._candidate(db, project_id, candidate_id))

        return self.store._write('extension', work)

    def candidates(self, project_id, *, status=None):
        if status is not None and status not in ('pending', 'approved', 'rejected'):
            raise Invalid('status must be pending, approved or rejected')

        def work(db):
            self._project(db, project_id)
            query = ('SELECT * FROM memory_candidates WHERE project_id = ?'
                     + (' AND status = ?' if status else '') + ' ORDER BY created_at, id')
            arguments = (project_id, status) if status else (project_id,)
            return [self._wire_candidate(row) for row in db.execute(query, arguments)]

        with self.store.connection() as db:
            return work(db)

    def approve(self, project_id, candidate_id, *, source='extracted', mode='create'):
        """Turn a pending candidate into a fact (or replace its conflicting fact).

        Approval is the only way a candidate becomes visible to context: nothing else
        reads ``memory_candidates``.
        """
        if mode not in APPROVE_MODES:
            raise Invalid(f"mode must be one of: {', '.join(APPROVE_MODES)}")
        now = self.clock()

        def work(db):
            self._project(db, project_id)
            candidate = self._candidate(db, project_id, candidate_id)
            if candidate['status'] != 'pending':
                raise Conflict(f"This candidate is already {candidate['status']}")
            fact_id = None
            if mode == 'replace' and candidate['conflict_with']:
                existing = db.execute('SELECT * FROM memory_facts WHERE id = ? AND project_id = ?',
                                      (candidate['conflict_with'], project_id)).fetchone()
                if existing is not None:
                    fact_id = existing['id']
                    db.execute(
                        'UPDATE memory_facts SET text = ?, kind = ?, source = ?, '
                        'conversation_id = ?, revision = revision + 1, updated_at = ? '
                        'WHERE id = ?',
                        (candidate['text'], candidate['kind'], source,
                         candidate['conversation_id'], now, fact_id))
            if fact_id is None:
                count = db.execute('SELECT COUNT(*) FROM memory_facts WHERE project_id = ?',
                                   (project_id,)).fetchone()[0]
                if count >= PROJECT_LIMIT:
                    raise Conflict('This project has too many saved memory facts')
                fact_id = uuid.uuid4().hex
                db.execute(
                    'INSERT INTO memory_facts (id, project_id, text, enabled, revision, '
                    'source, kind, conversation_id, created_at, updated_at) '
                    'VALUES (?,?,?,1,0,?,?,?,?,?)',
                    (fact_id, project_id, candidate['text'], source, candidate['kind'],
                     candidate['conversation_id'], now, now))
            db.execute('UPDATE memory_candidates SET status = ? WHERE id = ?',
                       ('approved', candidate_id))
            fact_row = db.execute('SELECT * FROM memory_facts WHERE id = ?', (fact_id,)).fetchone()
            return {
                'candidate': self._wire_candidate(self._candidate(db, project_id, candidate_id)),
                'fact': self._wire(fact_row),
            }

        return self.store._write('extension', work)

    def reject(self, project_id, candidate_id):
        def work(db):
            self._project(db, project_id)
            candidate = self._candidate(db, project_id, candidate_id)
            if candidate['status'] != 'pending':
                raise Conflict(f"This candidate is already {candidate['status']}")
            db.execute('UPDATE memory_candidates SET status = ? WHERE id = ?',
                       ('rejected', candidate_id))
            return self._wire_candidate(self._candidate(db, project_id, candidate_id))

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
        cutoff = (now_dt - timedelta(days=max_age_days)).isoformat()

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
        """Memory is project-scoped, so no rows belong to one conversation."""
        _check_id(conversation_id)
        return 0
