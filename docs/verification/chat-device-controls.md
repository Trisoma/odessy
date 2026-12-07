# Chat device controls — source verification

**December 7, 2026 · Windows x64 development preview**

Branch: `feat/chat-device-controls`. Verified GitHub `develop` base:
`d2ac4e07b68cc6bd53511411ccdbd0730249ae1f`. Worker-2's
`feat/device-job-inspector` at `b1c8826` was read-only reference material;
its checkout and branch were preserved. The normal workflow needs no inspector.
The existing right panel remains available for its other tools.

## Run the isolated preview

From the repository root, use a Python environment with `.[ui,test]` installed.
Choose a new state directory for each full run so both simulated devices start
connected. These commands never install, update or launch the installed app.

```powershell
$env:PYTHONPATH = "src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
python scripts/device_status_preview.py --state-dir .verification/chat-device-preview --port 8875
```

In another terminal, copy that ephemeral token into `ODESSY_API_TOKEN`, then:

```powershell
cd apps/desktop
flutter pub get
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8875 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

1. Check the read-only indicator above the composer: **3 devices connected**
   when this laptop and both simulated devices are connected. It has no dropdown
   and cannot grant access or change a target. The separate monitor prototype is described below.
2. Ask **Check the Pi**. Review `device.status`, target `sim-atlas-001` and exact
   arguments, then **Approve once**. Read the plain-language result in chat.
3. Ask **check this laptop**, then **nova image**. Each gets its own exact-target
   approval. Nova returns a blue fixture PNG, not a camera photograph. Raw IDs and
   output stay in **Details**. Results never open the right panel.
4. Ask **check device status**. Answer the short target question. Deny the next
   approval and confirm no new job was dispatched.
5. Open another chat, then select the saved chat in Recent. The same image remains
   available, owned by the original job/session. Send **thanks** after reopening;
   it must settle instead of staying queued. Reading history must not dispatch.
6. For the unknown-outcome case, approve **atlas status**. While it is running,
   use the authenticated preview-only disconnect route below. The result says the
   outcome is unknown, with no automatic retry and no job on a different device.

```powershell
$headers = @{ Authorization = "Bearer $env:ODESSY_API_TOKEN" }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8875/v1/preview/devices/sim-atlas-001/disconnect -Headers $headers
Invoke-RestMethod -Uri http://127.0.0.1:8875/v1/preview/devices -Headers $headers
```

The simulator waits two seconds after dispatch. Its disconnect route exists only
in this opt-in fixture service. Repeat with a fresh state directory after testing
disconnect. The indicator must update to **2 devices connected** without opening
anything. Check both themes; keyboard focus skips the status and reaches the
workspace picker. The automated native test covers the connection-count change.

## Reproduce the native acceptance check

Keep the isolated service running, then run from `apps/desktop`:

```powershell
flutter test integration_test/chat_device_controls_test.dart -d windows --no-pub --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8875 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN --dart-define=ODESSY_DEVICE_CAPTURE_DIR=C:/temp/odessy-chat-device-captures
```

Use an absolute capture directory. The test mounts production `OdessyApp` widgets
with isolated preferences, project and layout stores. Native screenshot readback
pumps frames while GPU futures resolve; it does not assume a build proves UI
behavior. The fixture-only HTTP probe avoids reusing idle connections. Neither
change retries device operations.

## Dedicated Go monitor prototype

Build the real monitoring service and its fixture-only telemetry worker from
`services/monitoring`:

```powershell
go build -o ../../.verification/odessy-monitor.exe ./cmd/odessy-monitor
go build -o ../../.verification/dashboard-worker.exe ./internal/testsupport/fakeworker
```

From the repository root, launch the isolated service with a fresh state directory
and a temporary token:

```powershell
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
$env:PYTHONPATH = "src"
python scripts/device_monitoring_preview.py --monitor .verification/odessy-monitor.exe --worker .verification/dashboard-worker.exe --state-dir .verification/monitor-preview --port 8895
```

Copy that token into a second terminal's `ODESSY_API_TOKEN`, then run from
`apps/desktop`:

```powershell
flutter run -d windows --target lib/device_layout_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8895 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

Disconnect Atlas and check that its CPU and memory become unavailable while Nova
keeps reporting. Connect Atlas again and wait for its fresh sample. The isolated
service switches only the targeted fixture worker, and the Go service supplies
telemetry through the existing typed monitoring API. The controls do not grant
chat permissions or change real connections. Production connection management
still requires an explicit identity binding and owner approval of this layout.

## Checks and boundaries

- Latest native chat run: 2 passed, with authenticated fixture targeting,
  exact-target approvals, ambiguity, denial, inline results, saved history,
  follow-up, and unknown outcome after dispatch.
- Latest Windows monitor integration: 1 passed, including dark and light themes,
  no scrolling at 1200 x 850 and 1000 x 720, narrow layout, disconnect scoped to
  Atlas, unchanged Nova telemetry and a fresh Atlas sample after reconnect.
- Latest monitor widget tests: 2 passed. `flutter analyze --no-pub`: clean.
- Latest Go monitoring suite: 10 packages with tests passed, including the
  target-specific fixture worker test.

- Desktop `flutter analyze --no-pub`: no issues.
- Current status-only change: **101 focused Flutter tests passed**; analysis clean.
- Earlier full desktop suite, before the status-only revision: **755 passed, 16 skipped**.
- Client `dart analyze`: no issues; `dart test`: **98 passed, 2 skipped**.
- Desktop contract validator: **112 runtime settings validated**.
- Backend before the UI-only revision: **131 passed**. No backend code changed in this revision.
- Native results are recorded with the capture receipt.

The native input is Flutter text injection; the model and two remote devices are
deterministic fixtures. Laptop status reads the current platform through the
read-only status operation. The SSH/voice regressions exercise authenticated typed
and fixture-transcribed input through the same production targeting and approval
path; they are not microphone recognition or remote hardware evidence.

No live model, microphone, physical Pi, hardware image, installer, upgrade, signing
or installed-release acceptance was performed. Packaging, hosted CI, publication
and merging remain separate owner gates. Optional device job routes remain absent
when no device-job service is registered. SSH “Connected” reflects the attached
command-access state, not a continuous network-health probe.

See [screenshots and fixture notes](../view/chat-device-controls/README.md)
and the [API ownership contract](../ui/api-contract.md#chat-inventory-and-saved-device-evidence).
