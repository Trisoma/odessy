"""Opt-in local document retrieval (Wave 2, B12).

Only user-selected relative paths inside the live authorized workspace are indexed.
Ingest reads through the trusted ``read_context_file`` callback (existing inspector
hooks, sensitive-path, symlink and authority checks), stores bounded line-aligned
chunks, and searches them in tiers: every query term, then any term, then a
full-project substring search served by a trigram index. FTS5 serves every tier when
available. Retrieved text is untrusted data: it carries citations and scores, never
grants, and nothing here executes or exports a file.
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
import uuid
from odessy.authority.redaction import redact_text
from pathlib import PurePosixPath

from ..conversations.store import (Conflict, ConversationStore, Invalid, NotFound,
                                   PayloadTooLarge, StorageError, _check_id, _check_int,
                                   utc_now)
from .chunker import chunk_document
from .embeddings import EmbeddingUnavailable, dot, pack, rrf, unpack

MAX_FILE_BYTES = 256 * 1024
MAX_FILES = 100
MAX_PROJECT_BYTES = 10 * 1024 * 1024
MAX_QUERY = 512
MAX_LIMIT = 10
MAX_QUERY_TERMS = 16
MAX_SUBSTRING_TERMS = 32
#: Ceiling on the vectors one query compares. 4000 chunks at 768 dimensions is ~12 MB
#: of float32 and well under the latency budget; beyond it, keyword ranking alone.
MAX_VECTORS = 4000

ALLOWED_SUFFIXES = frozenset({
    '.md', '.markdown', '.txt', '.py', '.dart', '.ts', '.tsx', '.js', '.jsx',
    '.go', '.rs', '.java', '.kt', '.c', '.h', '.cpp', '.hpp', '.cs', '.rb',
    '.php', '.sh', '.ps1', '.json', '.yaml', '.yml', '.toml', '.ini', '.sql',
    '.html', '.css', '.scss', '.xml', '.rst', '.cfg',
})
SENSITIVE_NAMES = frozenset({
    '.env', '.npmrc', '.pypirc', '.netrc', '.gitconfig', '.git-credentials',
    'credentials', 'secrets', 'id_rsa', 'id_ed25519', 'known_hosts', 'odessy.env',
    'package-lock.json', 'pubspec.lock', 'poetry.lock',
})
SENSITIVE_SUFFIXES = ('.pem', '.key', '.pfx', '.p12', '.jks', '.sqlite3', '.db', '.env')
_SENSITIVE_DIRS = frozenset({'.git', '.ssh', '.aws', '.gnupg', '.dsh-meow', 'node_modules',
                             '__pycache__', '.venv', 'venv'})


def _validate_path(path, name='path'):
    if not isinstance(path, str) or not path or len(path) > 2048:
        raise Invalid('A relative workspace path is required')
    if any(ord(ch) < 32 for ch in path) or ':' in path:
        raise Invalid('A relative workspace path is required')
    normal = path.replace('\\', '/')
    if normal.startswith(('/', '~')):
        raise Invalid('A relative workspace path is required')
    parts = normal.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise Invalid('A relative workspace path is required')
    lowered = [part.casefold() for part in parts]
    if any(part in _SENSITIVE_DIRS for part in lowered):
        raise Invalid('Sensitive or generated paths are not indexed')
    file_name = lowered[-1]
    if (file_name in SENSITIVE_NAMES or file_name.endswith(SENSITIVE_SUFFIXES)
            or file_name.startswith('.env')):
        raise Invalid('Sensitive paths are not indexed')
    if PurePosixPath(normal).suffix.casefold() not in ALLOWED_SUFFIXES:
        raise Invalid('Only supported text, Markdown and code files are indexed')
    return normal


def _text_of(value):
    if isinstance(value, dict):
        return value.get('text')
    return getattr(value, 'text', None)


def _hash_of(value):
    if isinstance(value, dict):
        return value.get('sha256')
    return getattr(value, 'sha256', None)


#: Words that carry no retrieval signal in a natural-language question. Requiring
#: them with ``AND`` is what made a question like "where is the token validated"
#: return nothing: the document has to contain "where" and "the" too.
QUERY_STOPWORDS = frozenset({
    'a', 'an', 'and', 'any', 'are', 'as', 'at', 'be', 'by', 'can', 'did', 'do',
    'does', 'for', 'from', 'has', 'have', 'how', 'i', 'if', 'in', 'into', 'is', 'it',
    'its', 'me', 'my', 'of', 'on', 'or', 'should', 'so', 'than', 'that', 'the',
    'their', 'them', 'then', 'there', 'these', 'this', 'to', 'was', 'we', 'were',
    'what', 'when', 'where', 'which', 'who', 'why', 'will', 'with', 'would', 'you',
    'your',
})

_WORD = re.compile(r'[A-Za-z0-9_]+')
#: Letters and digits in any script that is not already covered above. Cyrillic,
#: Arabic, Greek and the rest tokenize as ordinary words, but the ASCII pattern
#: drops them, so a query in those scripts used to search for nothing at all.
_SCRIPT_WORD = re.compile(r'[^\W_]+')
#: Contiguous CJK text is one FTS5 token, so a whole sentence quoted as one phrase
#: can never match, and a bigram only matches tokens it begins. Overlapping
#: bigrams still carry meaning for the unambiguous character pairs; the trigram
#: index covers the mid-line case that quoting cannot reach.
_CJK_RUN = re.compile(r'[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+')


def _split_identifier(word):
    """``authorizeBatch`` yields itself plus ``authorize`` and ``batch``.

    The tokenizer keeps ``AgentLoop`` as one token, so a query for ``agent`` only
    finds it through the prefix marker in :func:`_fts_literal`.
    """
    parts = [part for part in re.split(r'_|(?<=[a-z0-9])(?=[A-Z])', word) if part]
    return [word, *parts] if len(parts) > 1 else [word]


def query_terms(query):
    """Searchable terms from a natural-language question, in priority order.

    Stopwords are dropped, identifiers are split, CJK runs become overlapping
    bigrams, and words in other scripts are kept as written. A term shorter than
    two characters is noise unless it is a single ideograph.
    """
    terms, seen = [], set()

    def add(candidate):
        term = candidate.casefold()
        if term in seen or len(terms) >= MAX_QUERY_TERMS:
            return
        if len(term) < 2 and not _CJK_RUN.fullmatch(term):
            return
        seen.add(term)
        terms.append(term)

    for word in _WORD.findall(query):
        if word.casefold() in QUERY_STOPWORDS:
            continue
        for part in _split_identifier(word):
            if part.casefold() not in QUERY_STOPWORDS:
                add(part)
    for word in _SCRIPT_WORD.findall(query):
        if _CJK_RUN.search(word) or word.casefold() in QUERY_STOPWORDS:
            continue
        add(word)
    for run in _CJK_RUN.findall(query):
        if len(run) == 1:
            add(run)
            continue
        for index in range(len(run) - 1):
            add(run[index:index + 2])
    return terms


def _cjk_windows(query):
    """Three-character windows for the indexed substring tier.

    A question usually continues past the text it asks about ("令牌校验在哪里"
    versus "令牌校验发生"), so the whole run is not a substring of the document.
    Overlapping trigrams are the smallest window the trigram index can serve.
    """
    windows, seen = [], set()
    for run in _CJK_RUN.findall(query):
        if len(run) >= 3:
            candidates = (run[index:index + 3] for index in range(len(run) - 2))
        elif len(run) == 2:
            candidates = (run,)
        else:
            continue
        for window in candidates:
            if window not in seen:
                seen.add(window)
                windows.append(window)
    return windows


def _substring_terms(query, terms):
    """Literal patterns for the substring tier: CJK windows plus named terms.

    Longer CJK runs become trigram windows. Two-character queries are kept
    for the fallback scan because the trigram index cannot match them.
    """
    patterns = [term for term in terms if not _CJK_RUN.fullmatch(term)]
    for window in _cjk_windows(query):
        if window not in patterns:
            patterns.append(window)
    return patterns[:MAX_SUBSTRING_TERMS]


def _fts_literal(term):
    """One safe FTS5 token, or ``''``.

    Quoting plus a fixed character set is what makes a hostile query harmless: a
    term cannot introduce an operator, a quote or a parenthesis. Every term also
    gets the prefix marker, so ``agent`` matches the single ``agentloop`` token,
    a Cyrillic word matches its inflected forms, and a CJK bigram matches the
    tokens it begins.
    """
    safe = ''.join(char for char in term.casefold() if char.isalnum() or char == '_')
    if not safe:
        return ''
    return f'"{safe}"*'


def _fts_match(terms, *, require_all):
    literals = [literal for literal in map(_fts_literal, terms) if literal]
    return (' AND ' if require_all else ' OR ').join(literals)


def _merged(tiers, limit):
    """Chunks from the first tier that has them, then any the later tiers add.

    Scores come from different rankers, so they are only comparable inside one
    tier; ordering stays tier-first until a single fusion ranker replaces this.
    """
    seen, merged = set(), []
    for tier in tiers:
        for row, score in tier:
            if row['id'] in seen:
                continue
            seen.add(row['id'])
            merged.append((row, score))
            if len(merged) >= limit:
                return merged
    return merged


class RetrievalService:
    """Async ingest/verify (file reads) plus synchronous bounded retrieval."""

    def __init__(self, store: ConversationStore, *, project_workspace, read_file,
                 session_conversation=None, clock=utc_now, embeddings=None):
        self.store = store
        self.project_workspace = project_workspace
        self.read_file = read_file
        self.session_conversation = session_conversation
        self.clock = clock
        self.embeddings = embeddings
        self._fts = None
        self._trigram = None

    # -- helpers ---------------------------------------------------------

    def _conversation(self, session_id):
        if self.session_conversation is None:
            raise Conflict('Retrieval requires the shared session owner')
        conversation_id = self.session_conversation(session_id)
        _check_id(conversation_id)
        return conversation_id

    def _authorize(self, project_id, session_id, service_instance_id=None):
        _check_id(project_id, 'project_id')
        if not isinstance(session_id, str) or not session_id:
            raise Invalid('session_id is required')
        binding = self.project_workspace(project_id, session_id, service_instance_id)
        conversation_id = self._conversation(session_id)
        return binding, conversation_id

    def _project_exists(self, db, project_id):
        _check_id(project_id, 'project_id')
        if db.execute('SELECT 1 FROM projects WHERE id = ?', (project_id,)).fetchone() is None:
            raise NotFound('Project not found')

    def _wire(self, row):
        return {'version': 1, 'id': row['id'], 'project_id': row['project_id'],
                'path': row['path'], 'revision': row['revision'],
                'source_hash': row['source_hash'], 'status': row['status'],
                'chunks': row['chunks'], 'error': row['error']}

    def _document(self, db, project_id, document_id):
        _check_id(document_id, 'document_id')
        row = db.execute('SELECT * FROM retrieval_documents WHERE id = ?',
                         (document_id,)).fetchone()
        if row is None or row['project_id'] != project_id:
            raise NotFound('Document not found')
        return dict(row)

    def _fts_available(self, db):
        if self._fts is None:
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS retrieval_chunks_fts "
                           "USING fts5(chunk_id UNINDEXED, project_id UNINDEXED, "
                           "document_id UNINDEXED, text, tokenize='unicode61')")
                self._fts = True
            except sqlite3.DatabaseError:
                self._fts = False
        return self._fts

    def _trigram_available(self, db):
        """Create and populate the index together, including on database upgrades."""
        if self._trigram is False:
            return False
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                      "AND name = 'retrieval_chunks_trigram'").fetchone():
            return True
        try:
            db.execute("CREATE VIRTUAL TABLE retrieval_chunks_trigram "
                       "USING fts5(chunk_id UNINDEXED, project_id UNINDEXED, "
                       "document_id UNINDEXED, text, tokenize='trigram')")
        except sqlite3.OperationalError as exc:
            if 'no such module' not in str(exc) and 'no such tokenizer' not in str(exc):
                raise
            self._trigram = False
            return False
        db.execute('INSERT INTO retrieval_chunks_trigram '
                   '(chunk_id, project_id, document_id, text) '
                   'SELECT c.id, d.project_id, c.document_id, c.text '
                   'FROM retrieval_chunks c JOIN retrieval_documents d ON d.id = c.document_id')
        return True

    def _drop_index(self, db, document_id):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='retrieval_chunks_fts'").fetchone():
            db.execute('DELETE FROM retrieval_chunks_fts WHERE document_id = ?',
                       (document_id,))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='retrieval_chunks_trigram'").fetchone():
            db.execute('DELETE FROM retrieval_chunks_trigram WHERE document_id = ?',
                       (document_id,))

    # -- documents -------------------------------------------------------

    def documents(self, project_id):
        with self.store.connection() as db:
            self._project_exists(db, project_id)
            return [self._wire(row) for row in db.execute(
                'SELECT * FROM retrieval_documents WHERE project_id = ? '
                'ORDER BY path, id', (project_id,))]

    async def ingest(self, project_id, *, session_id, service_instance_id, path):
        path = _validate_path(path)
        binding, conversation_id = self._authorize(project_id, session_id, service_instance_id)
        value = await self.read_file(conversation_id, path)
        current, current_cid = self._authorize(project_id, session_id, service_instance_id)
        identity = lambda value: value.identity() if hasattr(value, 'identity') else value
        if current_cid != conversation_id or identity(current) != identity(binding):
            raise Conflict('Indexing authority changed during the read')
        text = _text_of(value)
        source_hash = _hash_of(value)
        if not isinstance(text, str) or not isinstance(source_hash, str):
            raise StorageError('The workspace returned an unreadable document')
        size = len(text.encode('utf-8'))
        if size > MAX_FILE_BYTES:
            raise PayloadTooLarge('Document exceeds 256 KiB')
        if '\x00' in text:
            raise Invalid('Binary files are not indexed')
        now = self.clock()
        chunks = chunk_document(redact_text(text), suffix=PurePosixPath(path).suffix.casefold())
        # CPU inference must leave both the event loop and the store writer free.
        packed_vectors = []
        if self.embeddings is not None and chunks:
            try:
                raw_vectors = await asyncio.to_thread(
                    self.embeddings, [chunk['text'] for chunk in chunks])
                if (isinstance(raw_vectors, (list, tuple))
                        and len(raw_vectors) == len(chunks)):
                    packed_vectors = [pack(vector) for vector in raw_vectors]
            except Exception:
                # Commit the current keyword index even if the encoder is unavailable.
                packed_vectors = []
            current, current_cid = self._authorize(project_id, session_id, service_instance_id)
            if current_cid != conversation_id or identity(current) != identity(binding):
                raise Conflict('Indexing authority changed during embedding')
            latest = await self.read_file(conversation_id, path)
            current, current_cid = self._authorize(project_id, session_id, service_instance_id)
            if (current_cid != conversation_id or identity(current) != identity(binding)
                    or _hash_of(latest) != source_hash):
                raise Conflict('Indexing source or authority changed during embedding')

        def work(db):
            self._project_exists(db, project_id)
            existing = db.execute(
                'SELECT * FROM retrieval_documents WHERE project_id = ? AND path = ?',
                (project_id, path)).fetchone()
            count = db.execute('SELECT COUNT(*) FROM retrieval_documents WHERE project_id = ?',
                               (project_id,)).fetchone()[0]
            if existing is None and count >= MAX_FILES:
                raise Conflict('This project already has the maximum of 100 indexed documents')
            total = db.execute('SELECT COALESCE(SUM(size),0) FROM retrieval_documents '
                               'WHERE project_id = ? AND id != ?',
                               (project_id, existing['id'] if existing else '')).fetchone()[0]
            if total + size > MAX_PROJECT_BYTES:
                raise PayloadTooLarge('Indexing this file would exceed the 10 MiB project limit')
            document_id = existing['id'] if existing else uuid.uuid4().hex
            revision = (existing['revision'] + 1) if existing else 0
            if existing:
                self._drop_index(db, document_id)
                db.execute('DELETE FROM retrieval_chunks WHERE document_id = ?', (document_id,))
            db.execute('''INSERT INTO retrieval_documents
                (id, project_id, path, revision, source_hash, status, chunks, error, size,
                 verified_at, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(project_id, path) DO UPDATE SET revision=excluded.revision,
                    source_hash=excluded.source_hash, status='ready', chunks=excluded.chunks,
                    error=NULL, size=excluded.size, verified_at=excluded.verified_at,
                    updated_at=excluded.updated_at''',
                       (document_id, project_id, path, revision, source_hash, 'ready',
                        len(chunks), None, size, now,
                        existing['created_at'] if existing else now, now))
            self._fts_available(db)
            has_trigram = self._trigram_available(db)
            for index, chunk in enumerate(chunks):
                cursor = db.execute(
                    'INSERT INTO retrieval_chunks '
                    '(document_id, seq, start_line, end_line, chars, source_hash, text, '
                    'symbol_name) VALUES (?,?,?,?,?,?,?,?)',
                    (document_id, chunk['seq'], chunk['start_line'], chunk['end_line'],
                     chunk['chars'], source_hash, chunk['text'], chunk['symbol_name']))
                if self._fts:
                    db.execute('INSERT INTO retrieval_chunks_fts '
                               '(chunk_id, project_id, document_id, text) VALUES (?,?,?,?)',
                               (cursor.lastrowid, project_id, document_id, chunk['text']))
                if has_trigram:
                    db.execute('INSERT INTO retrieval_chunks_trigram '
                               '(chunk_id, project_id, document_id, text) VALUES (?,?,?,?)',
                               (cursor.lastrowid, project_id, document_id, chunk['text']))
                if packed_vectors:
                    # The vector row is the only marker that this chunk was embedded,
                    # so a model change leaves them out instead of mismatching them.
                    db.execute('INSERT INTO retrieval_chunk_vectors '
                               '(chunk_id, model_id, dims, vector, created_at) '
                               'VALUES (?,?,?,?,?)',
                               (cursor.lastrowid, self.embeddings.model_id,
                                self.embeddings.dims, packed_vectors[index], now))
            return self._wire(db.execute('SELECT * FROM retrieval_documents WHERE id = ?',
                                         (document_id,)).fetchone())

        return self.store._write('extension', work)

    async def refresh(self, project_id, *, session_id, service_instance_id, path):
        return await self.ingest(project_id, session_id=session_id,
                                 service_instance_id=service_instance_id, path=path)

    async def search(self, project_id, query, *, session_id, service_instance_id=None, limit=5):
        binding, conversation_id = self._authorize(project_id, session_id, service_instance_id)
        await self.verify_project(project_id, session_id=session_id,
                                  service_instance_id=service_instance_id)
        result = await asyncio.to_thread(self.retrieve, project_id, query, limit=limit)
        if self.embeddings is not None and result['citations']:
            # Inference can finish after an edit or a concurrent index replacement.
            ids = {citation['document_id'] for citation in result['citations']}
            latest = await self.verify_project(project_id, session_id=session_id,
                                               service_instance_id=service_instance_id,
                                               document_ids=ids)
            documents = latest['documents']
            ready = {doc['id']: doc['source_hash'] for doc in documents if doc['status'] == 'ready'}
            result['citations'] = [citation for citation in result['citations']
                                   if ready.get(citation['document_id']) == citation['source_hash']]
            result['stale_document_ids'] = [doc['id'] for doc in documents
                                            if doc['status'] != 'ready']
        current, current_cid = self._authorize(project_id, session_id, service_instance_id)
        identity = lambda value: value.identity() if hasattr(value, 'identity') else value
        if current_cid != conversation_id or identity(current) != identity(binding):
            raise Conflict('Search authority changed during retrieval')
        return result

    async def verify_project(self, project_id, *, session_id, service_instance_id,
                             document_ids=None):
        """Recheck every indexed file hash; drifted documents become stale.

        Chunks of a stale document are never returned until a refresh re-reads and
        re-indexes it. Denied/missing files become ``error`` with a public reason.
        """
        _, conversation_id = self._authorize(project_id, session_id, service_instance_id)
        listed = self.documents(project_id)
        verified = 0
        for document in listed:
            if document_ids is not None and document['id'] not in document_ids:
                continue
            try:
                value = await self.read_file(conversation_id, document['path'])
                text = _text_of(value)
                if not isinstance(text, str) or _hash_of(value) != document['source_hash']:
                    self._mark(project_id, document, 'stale', 'Source changed; refresh required')
                else:
                    self._mark(project_id, document, 'ready', None, verified=True)
            except Exception as exc:  # denied, missing or unreadable after revocation
                self._mark(project_id, document, 'error', type(exc).__name__)
            verified += 1
        return {'verified': verified, 'documents': self.documents(project_id)}

    def _mark(self, project_id, document, status, error, *, verified=False):
        document_id = document['id']
        now = self.clock()

        def work(db):
            db.execute('UPDATE retrieval_documents SET status = ?, error = ?, verified_at = ?, '
                       'updated_at = ? WHERE project_id = ? AND id = ? AND revision = ? '
                       'AND source_hash = ?',
                       (status, error, now if verified else None, now, project_id, document_id,
                        document['revision'], document['source_hash']))

        self.store._write('extension', work)

    def delete(self, project_id, document_id, *, expected_revision):
        expected_revision = _check_int(expected_revision, 'expected_revision')

        def work(db):
            self._project_exists(db, project_id)
            row = self._document(db, project_id, document_id)
            if row['revision'] != expected_revision:
                raise Conflict('Document changed; reload before removing it')
            self._drop_index(db, document_id)
            db.execute('DELETE FROM retrieval_documents WHERE id = ?', (document_id,))

        self.store._write('extension', work)

    # -- retrieval -------------------------------------------------------

    def _fts_rows(self, db, project_id, terms, *, require_all, limit):
        """Chunks matching every term, or any of them, best BM25 first."""

        match = _fts_match(terms, require_all=require_all)
        if not match:
            return []
        rows = db.execute(
            'SELECT c.*, d.path AS path, d.source_hash AS document_hash, '
            'bm25(retrieval_chunks_fts) AS rank '
            'FROM retrieval_chunks_fts '
            'JOIN retrieval_chunks c ON c.id = retrieval_chunks_fts.chunk_id '
            'JOIN retrieval_documents d ON d.id = c.document_id '
            "WHERE retrieval_chunks_fts MATCH ? AND d.status = 'ready' "
            'AND d.project_id = ? ORDER BY rank, d.path, c.start_line LIMIT ?',
            (match, project_id, limit * 4)).fetchall()
        return [(row, -float(row['rank'])) for row in rows]

    def _substring_rows(self, db, project_id, patterns, *, limit):
        """Full-project substring hits, served by the trigram index when present.

        A capped row scan is what hid a Chinese match in a large project. The
        trigram MATCH query covers every ready chunk; the fallback scan reads the
        whole project, which ``MAX_PROJECT_BYTES`` bounds, instead of a prefix.
        """
        if not patterns:
            return []
        if self._trigram and all(len(pattern) >= 3 for pattern in patterns):
            # MATCH uses the trigram index; quoting keeps each pattern literal.
            match = ' OR '.join('"' + pattern.replace('"', '""') + '"' for pattern in patterns)
            rows = db.execute(
                'SELECT c.*, d.path AS path, d.source_hash AS document_hash '
                'FROM retrieval_chunks_trigram t '
                'JOIN retrieval_chunks c ON c.id = t.chunk_id '
                'JOIN retrieval_documents d ON d.id = c.document_id '
                "WHERE d.project_id = ? AND d.status = 'ready' AND t.text MATCH ?",
                (project_id, match)).fetchall()
        else:
            rows = db.execute(
                'SELECT c.*, d.path AS path, d.source_hash AS document_hash '
                'FROM retrieval_chunks c JOIN retrieval_documents d ON d.id = c.document_id '
                "WHERE d.project_id = ? AND d.status = 'ready'",
                (project_id,)).fetchall()
        needles = [pattern.casefold() for pattern in patterns]
        found = []
        for row in rows:
            lowered = row['text'].casefold()
            hits = sum(lowered.count(needle) for needle in needles)
            if hits:
                found.append((row, float(hits)))
        found.sort(key=lambda item: (-item[1], item[0]['path'], item[0]['start_line']))
        return found[:limit * 4]
    def _vector_rows(self, db, project_id, query, *, limit):
        """Ready chunks of this project, most similar first; empty without a backend.

        Only vectors from the configured model are read: a project indexed by another
        model has unrelated coordinates, and comparing them would rank noise. Rows
        with a similarity at or below zero are dropped rather than padded in, so an
        unrelated query adds nothing to the fusion.
        """

        rows = db.execute(
            'SELECT c.*, d.path AS path, d.source_hash AS document_hash, '
            'v.vector AS vector, v.dims AS dims '
            'FROM retrieval_chunk_vectors v '
            'JOIN retrieval_chunks c ON c.id = v.chunk_id '
            'JOIN retrieval_documents d ON d.id = c.document_id '
            "WHERE d.project_id = ? AND d.status = 'ready' AND v.model_id = ? "
            'AND v.dims = ? LIMIT ?',
            (project_id, self.embeddings.model_id, self.embeddings.dims,
             MAX_VECTORS + 1)).fetchall()
        if len(rows) > MAX_VECTORS:
            raise EmbeddingUnavailable('vector_limit')
        if not rows:
            if self.embeddings.check_ready is not None:
                self.embeddings.check_ready()
            raise EmbeddingUnavailable('refresh_required')
        stored = [unpack(row['vector'], row['dims']) for row in rows]
        similarities = dot(self.embeddings([query], query=True)[0], stored)
        ranked = sorted(zip(rows, similarities), key=lambda item: (-item[1], item[0]['id']))
        return [(row, float(score)) for row, score in ranked[:limit] if score > 0]

    @staticmethod
    def _fuse(keyword_rows, vector_rows, limit):
        """Reciprocal-rank fusion of the two orders.

        The returned score is the fusion score, not a BM25 value: it is only meaningful
        relative to the other citations in the same result.
        """

        fused = rrf([[row['id'] for row, _score in keyword_rows],
                     [row['id'] for row, _score in vector_rows]])
        by_id = {row['id']: row for row, _score in keyword_rows}
        by_id.update({row['id']: row for row, _score in vector_rows})
        return [(by_id[chunk_id], float(score))
                for chunk_id, score in fused[:limit] if chunk_id in by_id]

    def retrieve(self, project_id, query, *, limit=5):
        if not isinstance(query, str):
            raise Invalid('query must be a string')
        query = query.strip()
        if not 1 <= len(query) <= MAX_QUERY:
            raise Invalid(f'query must be 1-{MAX_QUERY} characters')
        limit = _check_int(limit, 'limit', 1)
        if limit > MAX_LIMIT:
            raise Invalid(f'limit must be 1-{MAX_LIMIT}')

        def work(db):
            self._project_exists(db, project_id)
            stale = [row['id'] for row in db.execute(
                "SELECT id FROM retrieval_documents WHERE project_id = ? AND status != 'ready'",
                (project_id,))]
            terms = query_terms(query)
            # Hybrid fusion needs a wider keyword pool; keyword-only retrieval only
            # needs the requested citations, so it can stop building tiers earlier.
            candidate_limit = limit * 4 if self.embeddings is not None else limit

            def keyword_tiers():
                if self._fts_available(db) and terms:
                    # Every term first, so an exact multi-word hit outranks a loose one;
                    # then any term, which is what a question in ordinary prose needs.
                    yield self._fts_rows(db, project_id, terms, require_all=True,
                                         limit=limit)
                    yield self._fts_rows(db, project_id, terms, require_all=False,
                                         limit=limit)
                # Then the raw text: the only tier that sees a CJK substring in the
                # middle of a run, and the whole project rather than a row prefix.
                yield self._substring_rows(
                    db, project_id, _substring_terms(query, terms), limit=limit
                )

            found = _merged(keyword_tiers(), candidate_limit)
            search_status = 'keyword'
            if self.embeddings is not None:
                try:
                    if self.embeddings.check_assets is not None:
                        self.embeddings.check_assets()
                    similar = self._vector_rows(db, project_id, query, limit=limit * 4)
                except EmbeddingUnavailable as exc:
                    search_status = str(exc)
                except Exception:
                    search_status = 'model_failed'
                else:
                    search_status = 'hybrid'
                    if similar:
                        found = self._fuse(found, similar, limit)
            citations = []
            for row, score in found[:limit]:
                citations.append({'document_id': row['document_id'], 'path': row['path'],
                                  'start_line': row['start_line'], 'end_line': row['end_line'],
                                  'source_hash': row['source_hash'], 'text': row['text'],
                                  'symbol_name': row['symbol_name'],
                                  'score': round(score, 4)})
            return {'citations': citations, 'stale_document_ids': stale, 'search_status': search_status}

        with self.store.connection() as db:
            if self._trigram is None:
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                    "AND name = 'retrieval_chunks_trigram'"
                ).fetchone():
                    self._trigram = True
                else:
                    with db:
                        db.execute('BEGIN IMMEDIATE')
                        has_trigram = self._trigram_available(db)
                    # Publish availability only once index creation and backfill commit.
                    self._trigram = has_trigram
            return work(db)

    def forget_conversation(self, conversation_id):
        """Indexed documents are project-scoped; a chat deletion removes no file."""
        _check_id(conversation_id)
        return 0
