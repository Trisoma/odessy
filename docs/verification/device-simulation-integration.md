# Combined simulated device workflow

Branch: `feat/device-simulation-integration`. Base: `a4c2c17`.

The chat adapter now admits approved operations into the persistent job service.
Atlas and Nova share that service for status checks, cancellation, timeout,
disconnect outcomes, and fixture PNG results. The preview uses
`device-jobs.sqlite` inside its supplied state directory.

Run the preview with the commands in [the status walkthrough](device-status-workflow.md).
Ask `atlas status` or `nova image`, then approve the exact operation and device.
The preview delays results for two seconds so a running job can be inspected or
cancelled through the existing session-scoped device-job API.

Cancellation is a request until the original simulated device acknowledges it.
Disconnect or deadline expiry after dispatch produces `unconfirmed`; there is no
retry or device fallback. Chat Stop also preserves an unknown dispatched outcome.

Reopen a saved conversation through the existing conversation resume endpoint.
Custom/legacy continuation allocates a new session; the engine's durable-session
restore endpoint remains unsupported. Jobs retain their original session identity.
The new session may read historical job results and PNG bytes only when its
server-owned conversation identity matches the job's recorded conversation.
Historical jobs cannot be cancelled from that new session. Unrelated sessions
and closed sessions receive 404.

The new optional `conversation_id` in stored job JSON is backward compatible:
old rows default to no conversation binding and retain session-only access.
No submission or transport-report endpoint was added.

## Verification — December 6, 2026

The final backend run passed **232 tests, no skips**. It covers the device
workflow/lifecycle plus conversation routes, conversation service, durable-session
contracts and application Stop. The combined test now imports the same
`devices.preview.create_preview_app` factory as the CLI. It closes and rebuilds
both the app and SQLite service, resumes the saved conversation, retrieves the
identical PNG, and verifies that no device job was dispatched by reopening history.
It also exercises the authenticated preview disconnect route and rejects a wrong
bearer token, unrelated session and closed session.

From the repository root, using the disposable environment:

```powershell
.\.venv-integration\Scripts\python.exe -X utf8 -B -m pytest tests/test_device_job_dec5_contract.py tests/test_device_workflow_http.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_execution_target_resolver.py tests/test_action_approval.py tests/test_device_placeholders.py tests/test_conversation_routes.py tests/test_conversation_service.py tests/test_durable_sessions.py tests/test_application_stop.py -q --tb=short -p no:cacheprovider
.\.venv-integration\Scripts\python.exe scripts/check_desktop_contracts.py --check
```

The contract validator checked **112 settings**. The environment uses **Python
3.12.14**, with `.[ui,test]` installed. The original request named Python 3.11;
its old executable was missing. This run does not qualify Python 3.11.

From `apps/desktop`, using the existing Flutter SDK and cached dependencies:

```powershell
flutter pub get --offline
flutter test --no-pub test/device_progress_test.dart test/architecture_test.dart
flutter analyze --no-pub
flutter test --no-pub
```

Results: **4 affected tests passed**, analysis found **no issues**, and the full
desktop test suite passed **740 tests with 16 skipped**. Those opt-in tests need
explicit Python/service/provider/installed-root configuration. They are not native
application acceptance evidence. No new screen or image viewer was added.

## Earlier failures investigated

The earlier broader run had 159 passes and two collaboration-job failures.
The collaboration module now passes **20 tests** with normal Windows process
permissions and commit signing disabled only for disposable Git fixture commands:

```powershell
$env:GIT_CONFIG_COUNT = '2'
$env:GIT_CONFIG_KEY_0 = 'commit.gpgsign'
$env:GIT_CONFIG_VALUE_0 = 'false'
$env:GIT_CONFIG_KEY_1 = 'tag.gpgsign'
$env:GIT_CONFIG_VALUE_1 = 'false'
.\.venv-integration\Scripts\python.exe -X utf8 -B -m pytest tests/test_collaboration_jobs.py -q --tb=short -p no:cacheprovider
```

Use a temporary shell for those variables. No global Git setting was changed.
The Git fixture failed because this laptop normally signs commits. The subprocess
cancellation test timed out in the process sandbox, where its `taskkill` could not
terminate its own fixture. The same cancellation failure reproduced against an
archive of unchanged base `a4c2c17`, with **19 passed, 1 failed**. All 20 passed
outside the sandbox. Neither collaboration source nor its tests changed.

## Remaining requirement

**Keep this PR draft: original durable-session restore is not implemented.**
The requested `POST /v1/sessions` with `{"restore": "<original id>"}` returns
409 in this preview. Custom/legacy deliberately keeps no engine SessionStore
record, and `SessionController` refuses that restore. The integration test checks
this refusal; it does not pretend that allocating a new session restores the old
one. The existing conversation-resume path preserves the saved conversation and
PNG across a restart, but gives it a new session ID and permits read-only historical
access under that conversation. That is a different contract.

Completing the original requirement needs a custom-runtime durable-resume design
that preserves runtime history and session identity, or an owner-approved change
to the acceptance criterion. Do not mark the full goal complete on conversation
resume alone. The wider durable-session regression tests do not prove that this
custom-runtime preview supports the same capability.

Hosted CI remains with the maintainer; it was not awaited. Native desktop
acceptance, live providers, SSH hosts, the Pi, installed Odessy and the installer
remain untested and untouched by this integration.
