# Move RaspFan's camera mount from chat

Source desktop preview. Start the explicit simulator from the repository root with the source Python environment (`.[ui,test]`):

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString('N')
python scripts/raspfan_preview.py --simulate-servo --state-dir .verification/servo-manual --port 8877
```

In a second terminal from `apps/desktop`, use the same temporary token:

```powershell
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8877 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

Ask **Turn RaspFan left three small steps, then right two.** Check **Left × 3, then right × 2 on RaspFan**, the exact ordered arguments and target, then click **Allow once**. Expect five confirmed simulated steps: `left, left, left, right, right`. Reopen the conversation: the result must remain without another dispatch. Denying sends nothing. The preview router is deterministic; this does not validate a live model or microphone. Voice-transcript API tests use the same tool and approval path; high-risk motion still requires inline approval.

A second terminal does not inherit a token created in the first one. Set `ODESSY_API_TOKEN` to the same value privately in both terminals. Stop the preview with Ctrl+C and remove the temporary environment variable afterwards. The simulator stores its commanded position; use a fresh state directory for a fresh acceptance run.

## Before live acceptance

Keep the operator watching the mount. Confirm which pulse sign means left/up and a conservative travel range first. Existing scripts are read-only reference material and can move the mount on startup. Simulation values in `servo_simulation.py` are not hardware calibration. This change neither starts pigpiod nor automatically establishes a physical reference.

Stage only `src/odessy/devices/raspfan_controller.py` (as `controller.py`), `servo_plan.py` and `servo_controller.py` in `/home/JFan/.odessy-raspfan-servo-v1/`, using the existing strict SSH trust. Preserve `/home/JFan/.odessy-raspfan-v1/`. The adapter uses the new fixed entry point for status, camera and servo operations. Missing calibration refuses motion before a GPIO command.

On the Pi, create `servo-config.json` in the new directory with keys `revision`, `axes`, `step_seconds`, `max_duration`. Each axis (`pan`, `tilt`) needs `pin`, `minimum`, `maximum`, `step_us`, `positive_direction`. Pan is GPIO17; tilt is GPIO22. Limits are pulse widths in microseconds and must come from supervised mount checks. Choose `positive_direction` from left/right for pan, up/down for tilt. The schema permits steps of 1–50 microseconds, 0.05–0.5 seconds per step, and at most 20 seconds; these ceilings do not certify safe hardware travel.

After the operator has physically established and verified the current reference, record its known pulse values (replace both placeholders):

```sh
python3 /home/JFan/.odessy-raspfan-servo-v1/controller.py --reference PAN_US TILT_US --confirm-supervised
```

This command records an existing reference and does not position the mount. Position is commanded, never measured. Reboot, calibration changes, interrupted/unconfirmed motion or manual displacement require a new supervised reference; do not retain a reference after moving the mount by hand.

Run `scripts/raspfan_preview.py` without `--simulate-servo` using a fresh state directory and port 8876, then point the desktop at that port. Verify status first. Ask for a short sequence that fits every intermediate position inside the verified range, inspect the one approval, approve it, and have the operator confirm direction/order and PWM shutdown. Use the five-step example only if every step fits. Check camera pointing before separately approving a photo. Stop uses existing job controls; only controller-confirmed cancellation is reported as cancelled. A post-dispatch disconnect becomes `unconfirmed`, with no automatic replay.

## Change and verify

`servo_plan.py` validates every intermediate position before energizing either axis. `servo_controller.py` owns Pi calibration, durable replay state, mount locking, cancellation, PWM shutdown and the independent process watchdog. `raspfan.py` binds exact target/sequence approval to transport. No pulse widths are model arguments. The protocol remains version 1 with an optional allowlisted operation.

```powershell
python -m pytest tests/test_servo_move.py tests/test_raspfan.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py -q
python scripts/check_desktop_contracts.py --check
```

Run `flutter analyze --no-pub` and `flutter test --no-pub` from `apps/desktop`. The native integration test supports `ODESSY_SERVO_SIMULATION=true`; use a fresh simulator state and set its existing API token/base URL defines. This slice does not qualify a wheel, installer or the user's installed application. Live movement, direction calibration, microphone input and a live model require their own acceptance evidence.
