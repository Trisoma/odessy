"""Tests for breakpoint undo boundary propagation and transient error recovery."""
from __future__ import annotations

from odessy.application.breakpoints.service import BreakpointHook, BreakpointService
from odessy.application.conversations.store import ConversationStore, StorageError


def _make_store_and_service(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    project = store.create_project('TestProject')
    conv = store.create(
        conversation_id='b' * 32,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Breakpoint anchor test',
    )
    return store, conv['id'], BreakpointService(store)


def test_after_tool_and_step_carry_task_start_undo_boundary(tmp_path):
    store, cid, service = _make_store_and_service(tmp_path)
    snapshots = iter([
        {'id': 'ckpt_' + '1' * 32, 'ref': 'refs/odessy/checkpoints/ckpt_' + '1' * 32, 'files_sha256': {'a.txt': 'h1'}},
        {'id': 'ckpt_' + '1' * 32, 'ref': 'refs/odessy/checkpoints/ckpt_' + '1' * 32, 'files_sha256': {'a.txt': 'h1'}},
        {'id': 'ckpt_' + '2' * 32, 'ref': 'refs/odessy/checkpoints/ckpt_' + '2' * 32, 'files_sha256': {'a.txt': 'h2'}},
        {'id': 'ckpt_' + '3' * 32, 'ref': 'refs/odessy/checkpoints/ckpt_' + '3' * 32, 'files_sha256': {'a.txt': 'h3'}},
    ])
    hook = BreakpointHook(
        service,
        conversation_id=cid,
        session_id='sess1',
        snapshot_fn=lambda reason: next(snapshots),
    )

    store.append(cid, event_id='t1:user', kind='user', payload={'text': 'Edit file'})
    start_bp = hook.begin_turn('t1', 'Edit file')
    hook.before_tool(name='filesystem.write', arguments={'path': 'a.txt'}, call_id='c1')
    after_bp = hook.after_tool(name='filesystem.write', arguments={'path': 'a.txt'}, call_id='c1')
    step_bp = hook.step()

    assert after_bp['resume']['undo_boundaries'] == [start_bp['id']]
    assert step_bp['resume']['undo_boundaries'] == [start_bp['id']]

    # Undoing from the critical-after breakpoint must resolve baseline to task-start (ckpt_1...)
    rev = store.get(cid)['revision']
    undo_payload, checkpoint_id = service._undo_plan(cid, after_bp['id'], rev, None)
    assert undo_payload['undo_of'] == start_bp['id']
    assert checkpoint_id == 'ckpt_' + '1' * 32


def test_transient_storage_error_does_not_permanently_disable_hook(tmp_path):
    store, cid, service = _make_store_and_service(tmp_path)
    hook = BreakpointHook(service, conversation_id=cid, session_id='sess1')

    real_record = service.record
    fail_once = {'remaining': 1}

    def flaky_record(*args, **kwargs):
        if fail_once['remaining'] > 0:
            fail_once['remaining'] -= 1
            raise StorageError('temporary busy')
        return real_record(*args, **kwargs)

    service.record = flaky_record  # type: ignore[method-assign]

    # First write fails transiently, second write in same turn still succeeds
    assert hook.step() is None
    assert hook._error == ''
    recovered = hook.step()
    assert recovered is not None

    # Three consecutive failures trip the circuit breaker for the current turn,
    # and begin_turn resets it on the next turn.
    fail_once['remaining'] = 3
    assert hook.step() is None
    assert hook.step() is None
    assert hook.step() is None
    assert hook._error != ''
    assert hook.step() is None  # tripped

    next_turn_bp = hook.begin_turn('t2', 'Next turn')
    assert next_turn_bp is not None
    assert hook._error == ''
