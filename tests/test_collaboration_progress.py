"""Tests for rate-limited delegation milestone folding and voice-friendly summaries."""
from __future__ import annotations

from odessy.collaboration.progress import ProgressFold, summarize_job_event


def test_progress_fold_throttles_milestones_and_emits_lifecycle_once():
    now = {'t': 100.0}
    fold = ProgressFold(min_interval_seconds=5.0, clock=lambda: now['t'])

    first = fold.fold({'job_id': 'j1', 'participant': 'codex', 'mode': 'patch', 'status': 'running'})
    assert first is not None and first['kind'] == 'started'
    assert first['spoken_summary'] == 'codex started patch task.'

    # Duplicate running event with no milestone produces nothing
    assert fold.fold({'job_id': 'j1', 'participant': 'codex', 'mode': 'patch', 'status': 'running'}) is None

    # Rapid milestone within min_interval is throttled
    now['t'] = 102.0
    assert fold.fold({
        'job_id': 'j1', 'participant': 'codex', 'mode': 'patch',
        'status': 'running', 'milestone': 'Scanning files',
    }) is None

    # After min_interval, milestone is emitted and redacted
    now['t'] = 106.0
    mile = fold.fold({
        'job_id': 'j1', 'participant': 'codex', 'mode': 'patch',
        'status': 'running', 'milestone': 'Running pytest suite',
    })
    assert mile is not None and mile['kind'] == 'milestone'
    assert 'Running pytest suite' in mile['spoken_summary']

    # Terminal completion emits once with file count summary
    done = fold.fold({
        'job_id': 'j1', 'participant': 'codex', 'mode': 'patch',
        'status': 'completed', 'changed_files': ['a.py', 'b.py'],
    })
    assert done is not None and done['kind'] == 'completed'
    assert '2 files changed' in done['spoken_summary']
    assert fold.fold({
        'job_id': 'j1', 'participant': 'codex', 'mode': 'patch',
        'status': 'completed', 'changed_files': ['a.py', 'b.py'],
    }) is None


def test_needs_attention_and_failure_summaries():
    assert 'needs attention' in summarize_job_event(
        {'participant': 'claude', 'mode': 'patch', 'status': 'needs_attention'}
    )
    assert 'failed' in summarize_job_event(
        {'participant': 'codex', 'mode': 'advice', 'status': 'failed'}
    )


def test_terminal_milestone_suppresses_late_running_updates():
    fold = ProgressFold(min_interval_seconds=0)
    assert fold.fold({'job_id': 'done-first', 'status': 'completed'}) is not None
    assert fold.fold({'job_id': 'done-first', 'status': 'running'}) is None

    assert fold.fold({'job_id': 'started-first', 'status': 'running'}) is not None
    assert fold.fold({'job_id': 'started-first', 'status': 'failed'}) is not None
    assert fold.fold({
        'job_id': 'started-first', 'status': 'running', 'milestone': 'stale progress',
    }) is None
