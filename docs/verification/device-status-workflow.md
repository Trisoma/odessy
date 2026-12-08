# Simulated device status workflow

Branch: `feat/device-status-workflow`. Source base: `a4c2c17c9ca0bd90ae0120d253625cf5f371def4`.

This opt-in source preview uses fixture target selection and two simulated devices:
`atlas` (`sim-atlas-001`) and `nova` (`sim-nova-002`). No live model or hardware provider is involved.

The read-only `device.status` operation requires approval. Its existing action approval
snapshot binds the device ID, alias, connection generation, operation, exact arguments,
and chat session. The service checks that snapshot immediately before admitting a job.
Disconnect/reconnect increments the generation. No target fallback is allowed.
Successful jobs return structured health, connected and simulated fields with their
original job, device and session identity. The existing conversation recorder retains
the assistant result; device progress is also visible inline while the chat is open.

## Run from the repository root

Use a Python environment with the repository's UI and test dependencies installed.
Install the source dependencies with `python -m pip install -e ".[ui,test]"`.
Set an ephemeral `ODESSY_API_TOKEN` and `PYTHONPATH=src`, then run:

```powershell
$env:PYTHONPATH = "src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
python scripts/device_status_preview.py --state-dir .verification/device-status-preview --port 8875
```

The service uses an isolated configuration, workspace and history under the supplied
state directory. It listens only on loopback. The desktop entry point injects separate preference,
project and shell-layout stores under the system temporary directory at
`odessy-device-status-preview`; it does not use the normal per-user desktop stores.
It does not launch or update the installed app.
In another terminal, from `apps/desktop`, set the same ephemeral token in the build:

```powershell
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8875 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=<same-ephemeral-token>
```

Ask `status on atlas`. Review `device.status`, its target identity and arguments,
then choose **Approve once**. Repeat with `nova`. Ask `device status` to get a
choice between the two aliases. Selecting an alias supplies information; approval
is a separate interaction. **Deny** must leave the job count unchanged.

For disconnect, send an authenticated POST to
`/v1/preview/devices/sim-atlas-001/disconnect`. Ask `atlas status` in the same
chat. It must identify Atlas as disconnected and must not run Nova. An authenticated
GET to `/v1/preview/devices` reports the simulator's job list for verification.
In a terminal with the same token, use:

```powershell
$headers = @{ Authorization = "Bearer $env:ODESSY_API_TOKEN" }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8875/v1/preview/devices/sim-atlas-001/disconnect -Headers $headers
Invoke-RestMethod -Uri http://127.0.0.1:8875/v1/preview/devices -Headers $headers
```
Restart the preview service to reset its simulated connections.

Open another chat, then select the original chat again. Its result must retain the
original target. Saved messages are also available from the existing conversation
history after the live session closes. Browsing history must never dispatch a job.

## Verification receipt — December 6, 2026

- Backend command from the repository root:
  `pytest tests/test_device_workflow_http.py tests/test_simulated_devices.py tests/test_execution_target_resolver.py tests/test_action_approval.py tests/test_interaction_broker.py tests/test_device_placeholders.py -q`:
  **55 passed in 25.49 seconds**. Includes both aliases, clarification, rejection,
  target/session/generation changes, disconnect before dispatch, replay rejection,
  and saved-message retrieval after session close.
- From `apps/desktop`,
  `flutter test --no-pub test/device_progress_test.dart test/architecture_test.dart`:
  **4 passed**.
- `flutter analyze --no-pub`: **no issues found**, including the native integration test.
- With the isolated service running and a fresh simulated fleet, from `apps/desktop`:
  `flutter test integration_test/device_status_workflow_test.dart -d windows --no-pub --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=<same-ephemeral-token>`:
  **1 passed** in the native Windows app. It submitted both aliases, approved their
  exact targets, observed inline completion, answered ambiguity then denied approval,
  disconnected Atlas without another job, and reopened the chat with both original results.
- `python scripts/check_desktop_contracts.py --check`: **112 runtime settings validated**.
- The normal `lib/device_preview.dart` Windows debug build succeeded and launched
  against the isolated service after the integration test. This replaces the
  integration-test executable in the debug build directory.
- `git diff --check`: passed.

The native test drives the real conversation view and session controller. Its
reopen step switches to another session and resumes the original session; the
HTTP test separately reads durable messages after deleting the live session.
This does not qualify an application restart or an installed upgrade.

The initial local test environment mixed Python 3.11 native dependencies with Python
3.12. Matching pywin32 and rpds wheels were added only to a disposable local folder.
That environment failure required no runtime behavior change.

This is source preview evidence. Installed app, installer, live-model routing,
hardware, cancellation and timeout qualification are outside this change.
