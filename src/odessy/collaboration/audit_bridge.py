"""Bridge delegation job lifecycle events into breakpoints, durable logs, and milestones."""
from __future__ import annotations

from collections.abc import Callable, Mapping
import logging
from typing import Any

from odessy.collaboration.progress import ProgressFold

_logger = logging.getLogger(__name__)
_START_STATUSES = frozenset({'queued', 'running'})
_TERMINAL_STATUSES = frozenset({'completed', 'failed', 'cancelled', 'needs_attention'})


def _status_for_breakpoint(job_status: str) -> str:
    if job_status == 'completed':
        return 'ok'
    if job_status == 'cancelled':
        return 'interrupted'
    return 'error'


def _safe_invoke(label: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Invoke a best-effort observer callback without letting failures disrupt callers."""
    try:
        fn(*args, **kwargs)
    except Exception:
        _logger.debug('DelegationAuditBridge ignored error during %s', label, exc_info=True)


class DelegationAuditBridge:
    """Forwards ``JobManager`` events into ``BreakpointHook``, ``ConversationRecorder``,
    and an optional voice/UI milestone sink.

    Best-effort observation: failures never block or interrupt the delegated job
    or the UI event stream. Each ``job_id`` emits at most one start and one
    terminal breakpoint even if status polling fires multiple times.
    """

    def __init__(
        self,
        controller: Any,
        *,
        progress_fold: ProgressFold | None = None,
        on_milestone: Callable[[Mapping[str, Any]], Any] | None = None,
    ) -> None:
        self._controller = controller
        self._progress = progress_fold or ProgressFold()
        self._on_milestone = on_milestone
        self._started: set[str] = set()
        self._finished: set[str] = set()

    def handle(self, event: Mapping[str, Any]) -> None:
        # A detached job may finish during a different turn. Its origin is carried
        # by the job event, not by the controller's current recorder or hook.
        if not isinstance(event, Mapping) or event.get('background'):
            return
        job_id = str(event.get('job_id') or event.get('id') or '').strip()
        status = str(event.get('status') or '').strip()
        if not job_id or not status:
            return
        participant = str(event.get('participant') or 'agent')
        mode = str(event.get('mode') or 'advice')
        workspace = str(event.get('workspace') or '')
        arguments = {'participant': participant, 'mode': mode, 'workspace': workspace}
        bp_hook = getattr(self._controller, '_breakpoint_hook', None)
        recorder = getattr(self._controller, '_conversation_recorder', None)

        milestone = self._progress.fold(event)
        if milestone is not None and callable(self._on_milestone):
            _safe_invoke('on_milestone', self._on_milestone, milestone)

        if status in _START_STATUSES and job_id not in self._started:
            self._started.add(job_id)
            if bp_hook is not None:
                _safe_invoke(
                    'breakpoint.before_tool',
                    bp_hook.before_tool,
                    name='agent.delegate',
                    arguments=arguments,
                    call_id=job_id,
                )
            if recorder is not None:
                _safe_invoke(
                    'recorder.delegation_started',
                    recorder.activity,
                    f'Delegated {mode} job {job_id} to {participant}',
                    name='delegation_started',
                )
            return

        if status in _TERMINAL_STATUSES and job_id not in self._finished:
            self._finished.add(job_id)
            changed = [str(p) for p in (event.get('changed_files') or [])]
            if bp_hook is not None:
                _safe_invoke(
                    'breakpoint.after_tool',
                    bp_hook.after_tool,
                    name='agent.delegate',
                    arguments=arguments,
                    call_id=job_id,
                    status=_status_for_breakpoint(status),
                )
            if recorder is not None:
                detail = f' ({len(changed)} files changed)' if changed else ''
                _safe_invoke(
                    'recorder.delegation_finished',
                    recorder.activity,
                    f'Delegated job {job_id} ({participant}) {status}{detail}',
                    name='delegation_finished',
                )


def attach_delegation_bridge(
    jobs: Any,
    controller: Any,
    *,
    progress_fold: ProgressFold | None = None,
    on_milestone: Callable[[Mapping[str, Any]], Any] | None = None,
) -> DelegationAuditBridge:
    """Wrap ``jobs.event_sink`` so UI emission, milestone folding, and auditing all run."""
    bridge = DelegationAuditBridge(
        controller, progress_fold=progress_fold, on_milestone=on_milestone
    )
    previous: Callable[[Mapping[str, Any]], Any] | None = getattr(jobs, 'event_sink', None)

    def sink(event: Mapping[str, Any]) -> None:
        if callable(previous):
            previous(event)
        _safe_invoke('bridge.handle', bridge.handle, event)

    jobs.event_sink = sink
    return bridge
