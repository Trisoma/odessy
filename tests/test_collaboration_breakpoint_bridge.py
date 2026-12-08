"""Tests bridging delegated coding jobs into breakpoints and conversation activity logs."""
from __future__ import annotations

from types import SimpleNamespace

from odessy.application.breakpoints.policy import is_critical
from odessy.application.breakpoints.service import BreakpointHook, BreakpointService
from odessy.application.conversations.lifecycle import ConversationRecorder
from odessy.application.conversations.service import ConversationService
from odessy.application.conversations.store import ConversationStore
from odessy.collaboration.audit_bridge import attach_delegation_bridge


def test_agent_delegate_is_critical_side_effect_tool():
    assert is_critical('agent.delegate', {'participant': 'codex', 'mode': 'patch'}) is True


def test_delegation_bridge_records_breakpoints_and_preserves_ui_sink(tmp_path):
    store = ConversationStore(tmp_path / 'conv.sqlite3')
    project = store.create_project('BridgeProject')
    conv = store.create(
        conversation_id='e' * 32,
        project_id=project['id'],
        engine='legacy',
        profile='default',
        title='Delegation bridge test',
    )
    conv_service = ConversationService(store)
    recorder = ConversationRecorder(conv_service, conv['id'], session_id='sess1')
    bp_service = BreakpointService(store)
    bp_hook = BreakpointHook(bp_service, conversation_id=conv['id'], session_id='sess1')

    controller = SimpleNamespace(
        _breakpoint_hook=bp_hook,
        _conversation_recorder=recorder,
    )
    ui_events = []
    jobs = SimpleNamespace(event_sink=lambda event: ui_events.append(event))
    attach_delegation_bridge(jobs, controller)

    # Start turn + emit duplicate running events + terminal completed event
    bp_hook.begin_turn('t1', 'Delegate refactor')
    jobs.event_sink({'job_id': 'job_1', 'participant': 'codex', 'mode': 'patch', 'status': 'running'})
    jobs.event_sink({'job_id': 'job_1', 'participant': 'codex', 'mode': 'patch', 'status': 'running'})
    jobs.event_sink({
        'job_id': 'job_1',
        'participant': 'codex',
        'mode': 'patch',
        'status': 'completed',
        'changed_files': ['src/app.py'],
    })

    # UI sink still saw all 3 raw events
    assert len(ui_events) == 3

    # Breakpoints recorded: task-start, one critical-before, one critical-after
    bps = bp_service.list(conv['id'])['breakpoints']
    kinds = [entry['breakpoint']['kind'] for entry in bps]
    assert kinds == ['task-start', 'critical-before', 'critical-after']
    assert bps[1]['breakpoint']['call_id'] == 'job_1'
    assert bps[2]['breakpoint']['tool']['status'] == 'ok'

    # ConversationRecorder recorded start and finish activities
    activities = [e for e in store.raw_events(conv['id']) if e['kind'] == 'activity']
    names = [e['payload'].get('name') for e in activities]
    assert names == ['delegation_started', 'delegation_finished']
