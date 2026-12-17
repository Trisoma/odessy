from __future__ import annotations

from odessy.collaboration.progress import ProgressFold, summarize_job_event


def test_progress_fold_redacts_participant_in_milestone_summary():
    now = [10.0]
    folder = ProgressFold(min_interval_seconds=1.0, clock=lambda: now[0])
    secret = "sk-1234567890abcdef123456"

    started = folder.fold({"job_id": "job-1", "status": "running", "participant": f"bot {secret}"})
    assert started is not None
    assert secret not in started["participant"]
    assert secret not in started["spoken_summary"]

    now[0] = 15.0
    milestone = folder.fold(
        {
            "job_id": "job-1",
            "status": "running",
            "participant": f"bot {secret}",
            "milestone": "running tests",
        }
    )
    assert milestone is not None
    assert milestone["kind"] == "milestone"
    assert secret not in milestone["participant"]
    assert secret not in milestone["spoken_summary"]


def test_changed_files_handles_string_and_non_iterable():
    summary = summarize_job_event(
        {"participant": "codex", "mode": "patch", "status": "completed", "changed_files": "src/app.py"}
    )
    assert "(1 file changed)" in summary

    folder = ProgressFold(min_interval_seconds=0.0)
    folded = folder.fold(
        {"job_id": "job-2", "participant": "codex", "mode": "patch", "status": "completed", "changed_files": 42}
    )
    assert folded is not None
    assert folded["changed_files"] == []
