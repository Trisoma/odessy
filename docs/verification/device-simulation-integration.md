# Combined simulated device workflow

Branch: `feat/device-simulation-integration`. Original base: `a4c2c17`.
Updated with `develop` at `05d945f` during CI correction.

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

Restore a preview session through `POST /v1/sessions` with
`{"restore": "<original-session-id>"}`. The preview checks its fixture version,
workspace, original runtime identity, profile and saved conversation before opening
that same ID. Settled conversation turns rebuild the stateless fixture's bounded
context. Pending approvals and tool execution are never restored or replayed.
The same session can retrieve its original job and PNG after the service restarts;
a different or closed session receives 404. A second live owner is refused.

This restore adapter exists only in `devices/preview.py`. It uses the existing
SessionStore for identity/event cursors and the conversation store for settled
history. Ordinary custom-runtime sessions retain their existing restore refusal.
No production runtime capability was enabled. The earlier same-conversation
cross-session job-read exception has been removed.

The optional `conversation_id` in stored job JSON remains backward compatible;
old rows default to no conversation binding. It does not authorize job access.
No submission or transport-report endpoint was added.

## Verification — December 6, 2026

The final backend run passed **233 tests, no skips**. It covers the device
workflow/lifecycle plus conversation routes, conversation service, durable-session
contracts and application Stop. The combined test now imports the same
`devices.preview.create_preview_app` factory as the CLI. It closes and rebuilds
both the app and SQLite service, restores the original session identity, retrieves the
identical PNG, and verifies that no device job was dispatched by reopening history.
It also exercises the authenticated preview disconnect route and rejects a wrong
bearer token, unrelated session and closed session.

From the repository root, using the disposable environment:

```powershell
.\.venv-py311\Scripts\python.exe -X utf8 -B -m pytest tests/test_device_job_dec5_contract.py tests/test_device_workflow_http.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_execution_target_resolver.py tests/test_action_approval.py tests/test_device_placeholders.py tests/test_conversation_routes.py tests/test_conversation_service.py tests/test_durable_sessions.py tests/test_application_stop.py -q --tb=short -p no:cacheprovider
.\.venv-py311\Scripts\python.exe scripts/check_desktop_contracts.py --check
```

The contract validator checked **112 settings**. Before the restore change, the
archived branch snapshot `4f55a53` passed its **101-test device baseline** in the
same Python 3.11 environment. The final environment uses **Python 3.11.18**, with
`.[ui,test]` installed. Its
runtime and package cache live in `.verification`; the virtual environment is
`.venv-py311`. The old broken environment was preserved. Python 3.12 was used for
the earlier runs, including the collaboration sandbox investigation.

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
.\.venv-py311\Scripts\python.exe -X utf8 -B -m pytest tests/test_collaboration_jobs.py -q --tb=short -p no:cacheprovider
```

Use a temporary shell for those variables. No global Git setting was changed.
The Git fixture failed because this laptop normally signs commits. The subprocess
cancellation test timed out in the process sandbox, where its `taskkill` could not
terminate its own fixture. The same cancellation failure reproduced against an
archive of unchanged base `a4c2c17`, with **19 passed, 1 failed**. All 20 passed
outside the sandbox. Neither collaboration source nor its tests changed.

## Original-session restore qualification

The combined test verifies `POST /v1/sessions` restores the **same session ID**,
conversation identity, settled history and PNG before and after rebuilding the
application and SQLite service. Restored sessions have no pending approvals.
A fresh operation after restart requires a new approval bound to that same
session and Nova; it dispatches exactly once. Reopening alone dispatches nothing.
Wrong fixture identity, missing history, a requested non-fixture runtime, duplicate
live ownership and unrelated artifact reads are refused. A different session for
the same saved conversation is also denied the original session's PNG.

This qualifies the deterministic simulated preview. It does not establish live
custom-model runtime restoration. The normal runtime's refusal and durable-session
regression tests are preserved. The original handoff did not await hosted CI. Its failures and corrective
checks are recorded below. Native desktop acceptance, live providers, SSH hosts, the Pi, installed
Odessy and the installer remain untested and untouched by this integration.


## CI correction, December 6

Hosted Python jobs failed because the opt-in simulator added `device.status` and
`device.image` to the default tool schemas. The evaluation recorder requires a
handler for every default tool, and ordinary model-tool contracts exclude
simulator operations. A local two-test reproduction failed for both reasons.

Device schemas now live beside the other optional schemas. Scoped simulator
sessions still render and validate them, and the device server advertises the
same argument contracts. A regression test checks their absence from ordinary
sessions, presence inside the device scope, required arguments and scope cleanup.
The existing evaluation recorder and default-tool assertions remain unchanged.
The focused regression run passed 111 tests with one opt-in skip.

The strict Sphinx HTML build passed after adding the device lifecycle guide to
the project navigation. Desktop contract validation passed for 112 settings.
The branch incorporates `develop` at `05d945f` without conflicts.

After updating from `develop`, the combined device, approval, conversation and
durable-session regression suite passed **234 tests, no skips**.

The complete Windows Python 3.11 run passed 4,417 tests and 122 subtests, with
53 environment/opt-in skips and one schema-coverage failure. That guard still
combined only the pre-existing schema registries. It now includes the optional
device registry while preserving the assertion that every built-in tool has a
contract. The complete run is not recorded as an all-green run.

After that test-only correction, the security, simulator, deployment, hard-eval
and Ollama regression modules passed **118 tests with one live-Ollama skip**.
Hosted CI must still verify its Linux/Windows Python matrix on the final head.

Windows Python 3.13 finished the Atlas turn, but the test stopped polling before
the next approval appeared. The test now waits for the session event, then checks
that the HTTP snapshot contains that exact interaction. The affected device suite
passed **16 tests** on Windows Python 3.11.
