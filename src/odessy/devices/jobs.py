"""Persisted, exact-target device jobs behind the existing approval boundary.

Transport methods only enqueue messages; they must not block or select targets.
The session owner supplies the already approved Dec 5 DeviceJob identity to admit.
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import asdict, dataclass, replace
from functools import wraps
from typing import Callable, Literal, Protocol

from odessy.application.artifacts import ArtifactReference, ArtifactStore

JobState = Literal['queued', 'running', 'completed', 'failed', 'cancelled', 'unconfirmed']
TERMINAL = frozenset(('completed', 'failed', 'cancelled'))
MAX_RESULT_BYTES = 32 * 1024


def _serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self.artifacts.lock:
            return method(self, *args, **kwargs)
    return call


@dataclass(frozen=True)
class DeviceJob:
    id: str
    session_id: str
    device_id: str
    alias: str
    generation: int
    operation: str
    state: JobState = 'queued'
    result: dict | None = None
    cancel_requested: bool = False
    dispatched: bool = False
    reason: str | None = None
    artifact: ArtifactReference | None = None
    conversation_id: str | None = None


@dataclass(frozen=True)
class DeviceReport:
    job_id: str
    session_id: str
    device_id: str
    generation: int
    outcome: Literal['completed', 'failed', 'cancelled']
    result: dict | None = None
    image: bytes | None = None
    media_type: str = 'image/png'
    display_name: str = ''


class DeviceTransport(Protocol):
    def dispatch(self, job: DeviceJob) -> None: ...
    def cancel(self, job: DeviceJob) -> None: ...


class DeviceJobService:
    def __init__(self, artifacts: ArtifactStore, transport: DeviceTransport,
                 clock: Callable[[], float] = time.monotonic):
        self.artifacts, self.transport, self.clock = artifacts, transport, clock
        self._deadlines: dict[str, float] = {}
        with artifacts.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS device_jobs (
                id TEXT PRIMARY KEY, session_id TEXT NOT NULL, value TEXT NOT NULL)''')
            # A process restart cannot establish the remote outcome or reuse a
            # monotonic epoch. Never resend or silently grant a fresh deadline.
            for (value,) in db.execute('SELECT value FROM device_jobs').fetchall():
                job = self._decode(value)
                if job.state == 'queued':
                    self._save(replace(job, state='failed', reason='Service restarted before dispatch; nothing was sent'))
                elif job.state == 'running':
                    self._save(replace(job, state='unconfirmed', reason='Service restarted after dispatch; device outcome unknown'))

    @staticmethod
    def _decode(value):
        data = json.loads(value)
        if data.get('artifact') is not None:
            data['artifact'] = ArtifactReference.from_dict(data['artifact'])
        return DeviceJob(**data)

    def _save(self, job):
        self.artifacts.db.execute('INSERT INTO device_jobs VALUES (?,?,?) '
            'ON CONFLICT(id) DO UPDATE SET value=excluded.value',
            (job.id, job.session_id, json.dumps(asdict(job), allow_nan=False, separators=(',', ':'))))
        return job

    def _get(self, session_id, job_id):
        row = self.artifacts.db.execute('SELECT value FROM device_jobs WHERE id=? AND session_id=?',
                                        (job_id, session_id)).fetchone()
        if row is None:
            raise KeyError('Job not found in this session')
        return self._decode(row[0])

    def get(self, session_id: str, job_id: str) -> DeviceJob:
        with self.artifacts.transaction():
            return self._expire(self._get(session_id, job_id))

    def list_jobs(self) -> list[DeviceJob]:
        with self.artifacts.lock:
            rows = self.artifacts.db.execute('SELECT value FROM device_jobs ORDER BY rowid').fetchall()
            return [self._decode(value) for (value,) in rows]

    def historical_job(self, job_id: str, conversation_id: str) -> DeviceJob:
        with self.artifacts.lock:
            row = self.artifacts.db.execute('SELECT value FROM device_jobs WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise KeyError('Job not found')
            job = self._decode(row[0])
            if not conversation_id or job.conversation_id != conversation_id:
                raise KeyError('Job not found in this conversation')
            return job

    async def watch_deadlines(self):
        while True:
            await asyncio.sleep(.1)
            self.expire()

    def admit(self, approved_job, *, timeout: float = 30) -> DeviceJob:
        """Use the existing allocated ID after authority has approved this target.

        This internal integration point is not exposed as an HTTP submit route.
        Duplicate IDs cannot reset deadlines or mutate the admitted identity.
        """
        fields = ('id', 'session_id', 'device_id', 'alias', 'generation', 'operation')
        identity = {key: getattr(approved_job, key) for key in fields}
        conversation_id = getattr(approved_job, 'conversation_id', None)
        if conversation_id is not None and (not isinstance(conversation_id, str) or not 0 < len(conversation_id) <= 256):
            raise ValueError('Invalid conversation identity')
        identity['conversation_id'] = conversation_id
        fields = (*fields, 'conversation_id')
        if (any(not isinstance(identity[key], str) or not 0 < len(identity[key]) <= 256
                or any(ord(c) < 32 for c in identity[key]) for key in fields if key not in {'generation', 'conversation_id'})
                or type(identity['generation']) is not int or identity['generation'] < 1):
            raise ValueError('Invalid approved job identity')
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('A positive finite timeout is required')
        with self.artifacts.transaction():
            row = self.artifacts.db.execute('SELECT value FROM device_jobs WHERE id=?', (identity['id'],)).fetchone()
            if row is not None:
                existing = self._decode(row[0])
                if any(getattr(existing, key) != identity[key] for key in fields):
                    raise PermissionError('Job ID is already bound to a different identity')
                return existing
            job = DeviceJob(**identity)
            self._save(job)
            self._deadlines[job.id] = self.clock() + timeout
            return job

    def _expire(self, job):
        deadline = self._deadlines.get(job.id)
        if deadline is None or self.clock() < deadline or job.state in TERMINAL or job.state == 'unconfirmed':
            return job
        if not job.dispatched:
            return self._save(replace(job, state='failed', reason='Deadline expired before dispatch; nothing was sent'))
        return self._save(replace(job, state='unconfirmed', reason='Deadline expired after dispatch; device outcome unknown'))

    def expire(self) -> list[DeviceJob]:
        changed = []
        with self.artifacts.transaction():
            for (value,) in self.artifacts.db.execute('SELECT value FROM device_jobs').fetchall():
                job = self._decode(value)
                fresh = self._expire(job)
                if fresh != job:
                    changed.append(fresh)
        return changed

    @_serialized
    def dispatch(self, session_id: str, job_id: str) -> DeviceJob:
        # Persist the send boundary *before* calling the transport. A crash or
        # exception while sending can never later be described as nothing sent.
        with self.artifacts.transaction():
            job = self._expire(self._get(session_id, job_id))
            if job.state != 'queued':
                return job
            job = self._save(replace(job, state='running', dispatched=True))
        with self.artifacts.lock:
            # The outer lock keeps cancellation ordered with dispatch admission.
            try:
                self.transport.dispatch(job)
            except Exception:
                self.disconnect(job.device_id, generation=job.generation,
                                reason='Transport send failed after dispatch; device outcome unknown', job_id=job.id)
                return self.get(session_id, job_id)
            return self.get(session_id, job_id)

    @_serialized
    def cancel(self, session_id: str, job_id: str) -> DeviceJob:
        with self.artifacts.transaction():
            job = self._expire(self._get(session_id, job_id))
            if job.state in TERMINAL or job.cancel_requested:
                return job
            if not job.dispatched:
                return self._save(replace(job, state='cancelled', cancel_requested=True,
                                          reason='Cancelled before dispatch; nothing was sent'))
            job = self._save(replace(job, cancel_requested=True, reason='Cancellation requested; waiting for device confirmation'))
        with self.artifacts.lock:
            # Transport cancellation requests are sent at most once. Even if an
            # enqueue fails, the durable request flag does not claim remote stop.
            if self._get(session_id, job_id).state in TERMINAL:
                return self.get(session_id, job_id)
            try:
                self.transport.cancel(job)
            except Exception:
                self.disconnect(job.device_id, generation=job.generation,
                                reason='Cancellation send failed; device outcome unknown', job_id=job.id)
            return self.get(session_id, job_id)

    def disconnect(self, device_id: str, *, generation: int, reason='Device disconnected after dispatch; outcome unknown', job_id=None):
        changed = []
        with self.artifacts.transaction():
            for (value,) in self.artifacts.db.execute('SELECT value FROM device_jobs').fetchall():
                job = self._decode(value)
                if (job.device_id == device_id and job.generation == generation and job.dispatched
                        and job.state == 'running' and (job_id is None or job.id == job_id)):
                    changed.append(self._save(replace(job, state='unconfirmed', reason=reason)))
        return changed

    def report(self, source_device_id: str, report: DeviceReport) -> DeviceJob:
        """Only the bound transport may supply the source identity; not chat input."""
        with self.artifacts.transaction():
            job = self._get(report.session_id, report.job_id)
            if (source_device_id != job.device_id or report.device_id != job.device_id
                    or type(report.generation) is not int or report.generation != job.generation):
                raise PermissionError('Report does not match the original job and device')
            if report.outcome not in TERMINAL:
                raise ValueError('A confirmed terminal device outcome is required')
            if job.state in TERMINAL:
                return job
            if not job.dispatched:
                raise ValueError('Cannot confirm a job that was never dispatched')
            if report.outcome == 'cancelled' and not job.cancel_requested:
                raise ValueError('No cancellation was requested for this job')
            if report.result is not None:
                if not isinstance(report.result, dict):
                    raise ValueError('Device result must be an object')
                encoded = json.dumps(report.result, allow_nan=False).encode('utf-8')
                if len(encoded) > MAX_RESULT_BYTES:
                    raise ValueError('Device result exceeds byte limit')
            artifact = None
            if report.image is not None:
                if report.outcome != 'completed':
                    raise ValueError('Only a completed job can contain an image')
                artifact = self.artifacts.put_in_transaction(job.session_id, job.id, report.image,
                                                            report.media_type, report.display_name)
            return self._save(replace(job, state=report.outcome, result=report.result,
                                      artifact=artifact, reason='Confirmed by original device'))

    def read_artifact(self, session_id: str, job_id: str, reference: ArtifactReference) -> bytes:
        with self.artifacts.lock:
            job = self._get(session_id, job_id)
            if reference != job.artifact:
                raise KeyError('Artifact does not belong to this job')
            return self.artifacts.read(session_id, reference)
