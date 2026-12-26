"""Device lifecycle evidence uses only explicit simulated transports and clocks."""
import json
import sqlite3
import struct
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from odessy.application.artifacts import ArtifactReference, ArtifactStore, MAX_IMAGE_BYTES, validate_png
from odessy.devices.jobs import DeviceJobService, DeviceReport
from odessy.devices.job_simulator import SimulatedDeviceTransport, fixture_png


class Clock:
    now = 0.0
    def __call__(self): return self.now
    def advance(self, seconds): self.now += seconds


@pytest.fixture
def rig(tmp_path):
    store = ArtifactStore(tmp_path / 'jobs.sqlite')
    clock, transport = Clock(), SimulatedDeviceTransport()
    service = DeviceJobService(store, transport, clock)
    transport.service = service
    yield service, transport, clock, store
    store.close()


def approved(job_id='job-a', sid='session-a', device='sim-atlas-001'):
    return SimpleNamespace(id=job_id, session_id=sid, device_id=device,
                           alias='atlas' if device.endswith('001') else 'nova',
                           generation=1, operation='device.status')


def admit(rig, **kwargs): return rig[0].admit(approved(**kwargs), timeout=10)


def report(job, outcome='completed', **kwargs):
    return DeviceReport(job.id, job.session_id, job.device_id, job.generation, outcome, **kwargs)


def test_cancel_before_dispatch_is_durable_and_never_sends(rig):
    service, transport, _, _ = rig
    job = admit(rig)
    cancelled = service.cancel(job.session_id, job.id)
    assert cancelled.state == 'cancelled' and not cancelled.dispatched
    assert 'nothing was sent' in cancelled.reason
    for _ in range(3):
        assert service.cancel(job.session_id, job.id) == cancelled
        assert service.dispatch(job.session_id, job.id) == cancelled
    assert not transport.dispatched and not transport.cancel_requests


@pytest.mark.parametrize('device', ['sim-atlas-001', 'sim-nova-002'])
def test_cancel_after_dispatch_requires_same_device_confirmation(rig, device):
    service, transport, _, _ = rig
    job = admit(rig, device=device)
    service.dispatch(job.session_id, job.id)
    pending = service.cancel(job.session_id, job.id)
    assert pending.state == 'running' and pending.cancel_requested
    assert len(transport.dispatched) == len(transport.cancel_requests) == 1
    assert service.cancel(job.session_id, job.id) == pending
    assert len(transport.cancel_requests) == 1
    assert transport.confirm_cancel(job).state == 'cancelled'


@pytest.mark.parametrize('first', ['completed', 'cancelled'])
def test_first_confirmed_outcome_wins_cancel_completion_race(rig, first):
    service, transport, _, store = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    service.cancel(job.session_id, job.id)
    a = report(job, first, result={'first': True})
    b = report(job, 'cancelled' if first == 'completed' else 'completed', image=fixture_png() if first == 'cancelled' else None)
    result = service.report(job.device_id, a)
    assert service.report(job.device_id, b) == result
    assert service.get(job.session_id, job.id).state == first
    assert store.db.execute('SELECT COUNT(*) FROM device_artifacts').fetchone()[0] == 0


def test_concurrent_reports_have_one_terminal_winner(rig):
    service, transport, _, _ = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    service.cancel(job.session_id, job.id)
    barrier = threading.Barrier(2)
    def send(outcome):
        barrier.wait()
        return service.report(job.device_id, report(job, outcome))
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(send, ['completed', 'cancelled']))
    assert results[0] == results[1] == service.get(job.session_id, job.id)


def test_timeout_before_dispatch_fails_without_send(rig):
    service, transport, clock, _ = rig
    job = admit(rig)
    clock.advance(10)
    expired = service.dispatch(job.session_id, job.id)
    assert expired.state == 'failed' and not expired.dispatched
    assert 'nothing was sent' in expired.reason
    assert not transport.dispatched
    clock.advance(100)
    assert service.expire() == []


@pytest.mark.parametrize('cause', ['deadline', 'disconnect', 'send_error', 'cancel_send_error'])
def test_post_dispatch_loss_is_unconfirmed_not_failed_or_cancelled(rig, cause):
    service, transport, clock, _ = rig
    job = admit(rig)
    transport.fail_send = cause == 'send_error'
    service.dispatch(job.session_id, job.id)
    if cause == 'deadline':
        clock.advance(10)
        service.expire()
    elif cause == 'disconnect': transport.disconnect(job.device_id)
    elif cause == 'cancel_send_error':
        transport.fail_cancel = True
        service.cancel(job.session_id, job.id)
    unknown = service.get(job.session_id, job.id)
    assert unknown.state == 'unconfirmed' and unknown.dispatched
    assert (unknown.id, unknown.device_id) == (job.id, job.device_id)
    sends = len(transport.dispatched)
    assert service.dispatch(job.session_id, job.id) == unknown
    clock.advance(100)
    assert service.expire() == []
    assert len(transport.dispatched) == sends
    assert transport.complete(job).state == 'completed'


@pytest.mark.parametrize('mismatch', ['device', 'source', 'generation', 'session', 'job'])
def test_wrong_acknowledgement_cannot_resolve_unconfirmed(rig, mismatch):
    service, transport, _, _ = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    transport.disconnect(job.device_id)
    value, source = report(job), job.device_id
    if mismatch == 'device': value = replace(value, device_id='sim-nova-002')
    elif mismatch == 'source': source = 'sim-nova-002'
    elif mismatch == 'generation': value = replace(value, generation=2)
    elif mismatch == 'session': value = replace(value, session_id='session-b')
    else: value = replace(value, job_id='job-b')
    with pytest.raises((PermissionError, KeyError)):
        service.report(source, value)
    assert service.get(job.session_id, job.id).state == 'unconfirmed'


def test_no_unsolicited_cancel_or_undispatched_success(rig):
    service, _, _, _ = rig
    job = admit(rig)
    with pytest.raises(ValueError): service.report(job.device_id, report(job))
    service.dispatch(job.session_id, job.id)
    with pytest.raises(ValueError): service.report(job.device_id, report(job, 'cancelled'))
    assert service.get(job.session_id, job.id).state == 'running'


def test_device_failure_is_distinct_from_unknown(rig):
    service, _, _, _ = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    result = service.report(job.device_id, report(job, 'failed', result={'error': 'sensor fault'}))
    assert result.state == 'failed' and 'original device' in result.reason
    service.disconnect(job.device_id, generation=1)
    assert service.get(job.session_id, job.id) == result


def test_cancelling_one_device_never_affects_the_other(rig):
    service, transport, _, _ = rig
    atlas, nova = admit(rig), admit(rig, job_id='job-b', device='sim-nova-002')
    for job in (atlas, nova): service.dispatch(job.session_id, job.id)
    service.cancel(atlas.session_id, atlas.id)
    transport.disconnect(atlas.device_id)
    assert service.get(atlas.session_id, atlas.id).state == 'unconfirmed'
    assert transport.complete(nova).state == 'completed'
    assert [job.device_id for job in transport.cancel_requests] == [atlas.device_id]


def test_cross_session_reads_cancels_and_id_rebinding_rejected(rig):
    service, transport, _, _ = rig
    job = admit(rig)
    for method in (service.get, service.cancel, service.dispatch):
        with pytest.raises(KeyError): method('session-b', job.id)
    with pytest.raises(PermissionError): service.admit(approved(sid='session-b'))
    assert not transport.dispatched


def test_repeated_admission_never_resets_deadline(rig):
    service, _, clock, _ = rig
    job = admit(rig)
    clock.advance(9)
    assert service.admit(approved(), timeout=100) == job
    clock.advance(1)
    service.expire()
    assert service.get(job.session_id, job.id).state == 'failed'


@pytest.mark.parametrize('timeout', [0, -1, True, float('nan'), float('inf'), 'ten'])
def test_invalid_deadlines_rejected(rig, timeout):
    with pytest.raises(ValueError): rig[0].admit(approved(), timeout=timeout)


def test_image_bytes_reference_and_unknown_survive_database_reload(tmp_path):
    path = tmp_path / 'jobs.sqlite'
    store, clock, transport = ArtifactStore(path), Clock(), SimulatedDeviceTransport()
    service = DeviceJobService(store, transport, clock)
    transport.service = service
    unknown = service.admit(approved(), timeout=10)
    image = service.admit(approved(job_id='image-b', device='sim-nova-002'), timeout=10)
    for job in (unknown, image): service.dispatch(job.session_id, job.id)
    clock.advance(10)
    service.expire()
    completed = transport.complete(image, image=True)
    reference = completed.artifact
    assert isinstance(reference, ArtifactReference)
    assert (reference.job_id, reference.media_type, reference.byte_size) == (image.id, 'image/png', len(fixture_png()))
    assert service.read_artifact(image.session_id, image.id, reference) == fixture_png()
    assert not (tmp_path / 'device-supplied-name.png').exists()
    store.close()
    store = ArtifactStore(path)
    service = DeviceJobService(store, transport, Clock())
    transport.service = service
    assert service.get(unknown.session_id, unknown.id).state == 'unconfirmed'
    assert service.get(image.session_id, image.id).artifact == reference
    assert service.read_artifact(image.session_id, image.id, reference) == fixture_png()
    with pytest.raises(KeyError): service.read_artifact('session-b', image.id, reference)
    with pytest.raises(KeyError): store.read('session-b', reference)
    with pytest.raises(KeyError): service.read_artifact(image.session_id, unknown.id, reference)
    with pytest.raises(ValueError): store.read(image.session_id, replace(reference, byte_size=1))
    assert transport.complete(unknown).state == 'completed'
    store.close()


@pytest.mark.parametrize('dispatched,expected', [(False, 'failed'), (True, 'unconfirmed')])
def test_restart_does_not_reuse_monotonic_epoch_or_resend(tmp_path, dispatched, expected):
    path = tmp_path / 'jobs.sqlite'
    store, clock, transport = ArtifactStore(path), Clock(), SimulatedDeviceTransport()
    service = DeviceJobService(store, transport, clock)
    job = service.admit(approved(), timeout=10)
    if dispatched: service.dispatch(job.session_id, job.id)
    store.close()
    store = ArtifactStore(path)
    service = DeviceJobService(store, transport, Clock())
    restored = service.get(job.session_id, job.id)
    assert restored.state == expected
    assert service.dispatch(job.session_id, job.id) == restored
    assert len(transport.dispatched) == int(dispatched)
    store.close()


@pytest.mark.parametrize('payload,media', [(b'', 'image/png'), (b'not png', 'image/png'),
    (b'x' * (MAX_IMAGE_BYTES + 1), 'image/png'), (fixture_png(), 'text/plain'),
    (fixture_png()[:-1], 'image/png'), (fixture_png() + b'extra', 'image/png')],
    ids=['empty','not-png','oversized','wrong-media','truncated','extra-bytes'])
def test_invalid_image_rejected_without_committing_job_or_artifact(rig, payload, media):
    service, _, _, store = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    with pytest.raises(ValueError): service.report(job.device_id, report(job, image=payload, media_type=media))
    assert service.get(job.session_id, job.id).state == 'running'
    assert store.db.execute('SELECT COUNT(*) FROM device_artifacts').fetchone()[0] == 0


def test_artifact_and_terminal_job_commit_are_atomic(rig, monkeypatch):
    service, _, _, store = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    original = service._save
    def broken(job):
        if job.state == 'completed': raise RuntimeError('simulated disk failure')
        return original(job)
    monkeypatch.setattr(service, '_save', broken)
    with pytest.raises(RuntimeError): service.report(job.device_id, report(job, image=fixture_png()))
    assert service.get(job.session_id, job.id).state == 'running'
    assert store.db.execute('SELECT COUNT(*) FROM device_artifacts').fetchone()[0] == 0


def png_with(raw=b'\x00\x01\x02\x03\xff', width=1, height=1):
    def chunk(kind, payload):
        return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)&0xffffffff)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0))
            +chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b''))


@pytest.mark.parametrize('data', [png_with(raw=b'\x00'*100000), png_with(width=0),
    png_with(width=2048), png_with(raw=b'\x05\x01\x02\x03\xff'),
    fixture_png()[:20]+b'broken'+fixture_png()[26:]])
def test_png_pixel_bombs_dimensions_filters_and_crc_rejected(data):
    with pytest.raises(ValueError): validate_png(data,'image/png')


def test_tampered_artifact_bytes_refused(rig):
    service, transport, _, store = rig
    job = admit(rig)
    service.dispatch(job.session_id, job.id)
    completed = transport.complete(job, image=True)
    with store.transaction() as db:
        db.execute('UPDATE device_artifacts SET content=?', (b'broken',))
    with pytest.raises(ValueError): service.read_artifact(job.session_id, job.id, completed.artifact)

def test_dispatch_boundary_is_durable_before_transport_enqueue(rig):
    service, transport, _, store = rig
    job=admit(rig)
    original=transport.dispatch
    def dispatch(value):
        # Independent connection observes committed intent before any send.
        path=store.db.execute('PRAGMA database_list').fetchone()[2]
        with sqlite3.connect(path) as db:
            row=json.loads(db.execute('SELECT value FROM device_jobs WHERE id=?',(job.id,)).fetchone()[0])
        assert row['dispatched'] and row['state']=='running'
        original(value)
    transport.dispatch=dispatch
    service.dispatch(job.session_id,job.id)
    assert len(transport.dispatched)==1


def test_cancel_request_survives_reload_without_resend(tmp_path):
    path=tmp_path/'jobs.sqlite'
    store,transport=ArtifactStore(path),SimulatedDeviceTransport()
    service=DeviceJobService(store,transport)
    transport.service=service
    job=service.admit(approved())
    service.dispatch(job.session_id,job.id)
    service.cancel(job.session_id,job.id)
    store.close()
    store=ArtifactStore(path)
    service=DeviceJobService(store,transport)
    transport.service=service
    job=service.get(job.session_id,job.id)
    assert job.state=='unconfirmed' and job.cancel_requested
    assert service.cancel(job.session_id,job.id)==job
    assert len(transport.cancel_requests)==1
    assert transport.confirm_cancel(job).state=='cancelled'
    store.close()


def test_cancellation_without_confirmation_stays_unconfirmed(rig):
    service,transport,clock,_=rig
    job=admit(rig)
    service.dispatch(job.session_id,job.id)
    service.cancel(job.session_id,job.id)
    clock.advance(10)
    unknown=service.get(job.session_id,job.id)
    assert unknown.state=='unconfirmed' and unknown.cancel_requested
    assert service.cancel(job.session_id,job.id)==unknown
    assert len(transport.cancel_requests)==1
    assert transport.complete(job).state=='completed'


def test_late_result_for_new_job_on_same_device_cannot_resolve_old_job(rig):
    service,transport,_,_=rig
    old=admit(rig)
    new=admit(rig,job_id='new-job')
    for job in (old,new):service.dispatch(job.session_id,job.id)
    service.disconnect(old.device_id,generation=1)
    assert transport.complete(new).state=='completed'
    assert service.get(old.session_id,old.id).state=='unconfirmed'


def test_display_filename_is_only_metadata_and_not_an_output_path(rig,tmp_path):
    service,transport,_,store=rig
    job=admit(rig)
    service.dispatch(job.session_id,job.id)
    name=str(tmp_path/'must-not-write.png')
    completed=service.report(job.device_id,report(job,image=fixture_png(),display_name=name))
    assert not (tmp_path/'must-not-write.png').exists()
    assert store.db.execute('SELECT display_name FROM device_artifacts').fetchone()[0]==name
    assert service.read_artifact(job.session_id,job.id,completed.artifact)==fixture_png()


@pytest.mark.parametrize('bad', [{'payload':'x'*40000},{'not_finite':float('nan')}],ids=['oversized','non-finite'])
def test_invalid_structured_result_does_not_settle_job(rig,bad):
    service,_,_,_=rig
    job=admit(rig)
    service.dispatch(job.session_id,job.id)
    with pytest.raises(ValueError):service.report(job.device_id,report(job,result=bad))
    assert service.get(job.session_id,job.id).state=='running'


def test_dispatch_storage_failure_never_sends(rig,monkeypatch):
    service,transport,_,_=rig
    job=admit(rig)
    original=service._save
    def failing(value):
        if value.dispatched:raise sqlite3.OperationalError('simulated disk failure')
        return original(value)
    monkeypatch.setattr(service,'_save',failing)
    with pytest.raises(sqlite3.OperationalError):service.dispatch(job.session_id,job.id)
    assert not transport.dispatched
    assert service.get(job.session_id,job.id).state=='queued'


def test_artifact_store_closes_db_on_init_failure(tmp_path, monkeypatch):
    import sqlite3
    closed = {'called': False}
    class FailingConn:
        def execute(self, *args, **kwargs):
            raise sqlite3.DatabaseError('corrupt db')
        def commit(self):
            pass
        def close(self):
            closed['called'] = True
    monkeypatch.setattr(sqlite3, 'connect', lambda *args, **kwargs: FailingConn())
    with pytest.raises(sqlite3.DatabaseError, match='corrupt db'):
        ArtifactStore(tmp_path / 'corrupt.sqlite')
    assert closed['called'] is True
