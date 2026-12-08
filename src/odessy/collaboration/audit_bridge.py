"""Bridge delegation job lifecycle events into breakpoints, durable logs, and milestones."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from odessy.collaboration.progress import ProgressFold

_START_STATUSES = frozenset({'queued', 'running'})
_TERMINAL_STATUSES = frozenset({'completed', 'failed', 'cancelled', 'needs_attention'})


def _status_for_breakpoint(job_status: str) -> str:
    if job_status == 'completed':
        return 'ok'
    if job_status == 'cancelled':
        return 'interrupted'
    return 'error'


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
        if not isinstance(event, Mapping):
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
            try:
                self._on_milestone(milestone)
            except Exception:
                pass

        if status in _START_STATUSES and job_id not in self._started:
            self._started.add(job_id)
            if bp_hook is not None:
                try:
                    bp_hook.before_tool(name='agent.delegate', arguments=arguments, call_id=job_id)
                except Exception:
                    pass
            if recorder is not None:
                try:
                    recorder.activity(
                        f'Delegated {mode} job {job_id} to {participant}',
                        name='delegation_started',
                    )
                except Exception:
                    pass
            return

        if status in _TERMINAL_STATUSES and job_id not in self._finished:
            self._finished.add(job_id)
            changed = [str(p) for p in (event.get('changed_files') or [])]
            if bp_hook is not None:
                try:
                    bp_hook.after_tool(
                        name='agent.delegate',
                        arguments=arguments,
                        call_id=job_id,
                        status=_status_for_breakpoint(status),
                    )
                except Exception:
                    pass
            if recorder is not None:
                try:
                    detail = f' ({len(changed)} files changed)' if changed else ''
                    recorder.activity(
                        f'Delegated job {job_id} ({participant}) {status}{detail}',
                        name='delegation_finished',
                    )
                except Exception:
                    pass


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
        try:
            bridge.handle(event)
        except Exception:
            pass

    jobs.event_sink = sink
    return bridge
