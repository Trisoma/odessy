# Ask RaspFan for status and one photo

Use [voice control in a normal Custom chat](voice-control.md) to connect a Pi under your own device name.

**Source preview; not an installed-app qualification.** RaspFan is a real device.
Atlas and Nova remain simulated. Servo setup is documented [separately](servo-move.md). This slice has no new panel,
provider dependency, installer change, or automatic device discovery.

## Run from the repository root

Use the [source setup](../getting-started.md) and a Python environment with
`.[ui,test]` installed. The Pi needs its existing system Python and
`rpicam-still` or `libcamera-still`; do not install global packages or services.
Verify passwordless `ssh JFan@RaspFan` with the normal Windows profile and the
already trusted key. Never disable strict host checking, copy private keys, or
substitute a sandbox trust file. The service uses that registered connection,
rechecks trust, then pins the endpoint and selected public host key.

Stage `src/odessy/devices/raspfan_controller.py` as
`/home/JFan/.odessy-raspfan-servo-v1/controller.py`. Create that directory only if it
does not exist; if it exists, check who owns its contents before replacing them.
The controller is a standalone standard-library Python program, not a second repo.
Do not run or import older Pi scripts: they can move GPIO pins during initialization.

```powershell
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no JFan@RaspFan 'test ! -e /home/JFan/.odessy-raspfan-servo-v1 && mkdir -m 700 /home/JFan/.odessy-raspfan-servo-v1'
# Continue only if the new directory was created successfully.
scp -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no src/odessy/devices/raspfan_controller.py JFan@RaspFan:/home/JFan/.odessy-raspfan-servo-v1/controller.py
scp -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no src/odessy/devices/servo_plan.py src/odessy/devices/servo_controller.py JFan@RaspFan:/home/JFan/.odessy-raspfan-servo-v1/
```

Start the loopback-only source service with isolated state. It never logs the token:

```powershell
$env:PYTHONPATH = "src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
python scripts/raspfan_preview.py --state-dir .verification/raspfan-preview --port 8876
```

In a second terminal, set the **same ephemeral token**, then launch the existing
self-connecting source preview. Do not save the token in the normal app profile.
The entry point uses separate temporary preference/project/layout stores:

```powershell
cd apps/desktop
flutter pub get --offline
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

## Approve in one chat

1. The read-only indicator should show four registered devices: this laptop,
   simulated Atlas and Nova, and real RaspFan. It is not a selection dropdown.
2. Type **How's RaspFan?** Naming RaspFan selects that exact registered device;
   a generic request asks you to choose instead of guessing.
3. Inspect **Read device status on RaspFan**, `device.status`, device ID
   `raspfan`, the trusted fingerprint and exact arguments. Click **Allow once**.
   Read the actual hostname and camera availability in chat. Status never captures.
4. **Check what the camera is pointed at before the next approval.** Type
   **Take a photo with RaspFan**. Inspect **Take one photo on RaspFan** and
   `device.image`, then **Allow once**. This is the only chat capture tool;
   the controller receives `camera.capture`. Expect one actual 320 x 240 PNG
   inline, not the blue simulated Nova fixture.
5. Open another chat, then reopen this chat from **Recent**. The status text,
   device result and photo must still be there. Reopening must not dispatch.
   If an operation becomes **Outcome unknown**, do not retry automatically.

Rejecting an approval sends nothing. Changing the session, arguments, device,
connection ID, endpoint, user, port or trusted identity requires a new approval.
A failed login/controller-ready handshake is before dispatch. Once the durable
send boundary is crossed, missing confirmation is persisted as `unconfirmed`,
with no retries or fallback device. Cancellation does not claim a remote stop.

## Contract and contributor checks

Change `src/odessy/devices/raspfan.py` for the adapter and
`src/odessy/devices/raspfan_controller.py` for Pi hardware access. The adapter
implements the existing device server/job interface, independently of model
provider. This launch uses an explicitly labelled deterministic router for
repeatable acceptance; it is not live-model target-selection evidence.

Controller v1 accepts a bounded typed JSON request with `version`,
`operation_id`, fixed `operation`, wall-clock `deadline` and empty `arguments`.
It emits a ready handshake before receiving the approved operation, then a typed
result with the same version/ID/operation. There is no shell text,
remote filename or laptop path in the request. A capture uses one temporary Pi
file and deletes it after returning the bytes. The laptop validates the PNG and
stores it transactionally with its existing session/job reference. Limits remain
256 KiB, 1024 x 1024, non-interlaced 8-bit PNG; the capture dimensions are smaller
so normal RGB output fits. See [device job lifecycle](job-lifecycle.md).

From the repository root:

```powershell
python -m pytest tests/test_raspfan.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py tests/test_device_job_dec5_contract.py -q
python scripts/check_desktop_contracts.py --check
```

From `apps/desktop`, with the isolated service running, run the opt-in real native
status/reopen test. The default **does not take a photo**:

```powershell
flutter test integration_test/raspfan_test.dart -d windows --no-pub --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN --dart-define=ODESSY_DEVICE_CAPTURE_DIR=C:/temp/odessy-raspfan-status
```

Only after checking the camera direction and explicitly approving live capture,
append `--dart-define=ODESSY_RASPFAN_CAPTURE_APPROVED=true` to that test command.
It then approves exactly one still in chat and checks the saved photo after
reopening. Screenshot output can contain the camera view; keep it local.
The status-only run is not full status-plus-photo acceptance.

No installer is built in this slice. Python controller/adapter modules are normal
package source, with no new dependencies or resources. A later release still
needs [same-candidate installed verification](../release-verification.md); the
source preview does not prove that an installed app contains this change.

[简体中文](../zh-CN/devices/raspfan.md) · [Español](../es/devices/raspfan.md)


[Servo movement / 舵机运动 / Movimiento del servo](servo-move.md): explicit simulation and supervised hardware acceptance.

The dedicated controller directory also needs `servo_plan.py` and `servo_controller.py` from `src/odessy/devices/`. Preserve the previous controller directory; see [supervised setup](servo-move.md).
