# RaspFan status and camera handoff

**December 8, 2026 · Windows x64 source preview · draft, live photo pending**

## Scope and base

Branch `feat/raspfan-status-camera`, created in a separate managed worktree from
verified `origin/develop` `2f8f3d0fd3faf72c5d37ed1d9027d1a1287aa2a7`.
The original `develop` checkout and its unrelated changes were preserved.
No merge, installed-app modification, installer build, servo movement, Pi service
change or global package installation is part of this work.

[Run the source preview and contributor checks](../devices/raspfan.md).
The same typed job, exact-target approval, artifact store and history path serve
both simulated devices and real RaspFan. `device.image` is the one public capture
operation; only the fixed Pi controller receives `camera.capture`.
The standalone controller ships as Python package source with the adapter; there
are no new dependency wheels or binary resources to bundle. Installed acceptance
still needs a coherent future release candidate, not this preview binary.

## Observed verification

- **128 Python tests passed**: RaspFan fake-SSH cases, both simulators, job
  lifecycle/HTTP, chat controls, combined job contract, workflow HTTP, execution
  target resolver, action approval and device placeholder regression tests.
  The local disposable CPython 3.12 environment reused existing ABI-compatible
  cached packages; the original checkout's 3.11 virtual environments had missing
  base interpreters. No dependency download was needed.
- Fake SSH verifies approval mismatch sends nothing, changed connection ID,
  fingerprint, endpoint or generation refuses dispatch, login disconnect is
  before dispatch, post-send disconnect persists `unconfirmed` across service
  restart, no retry/fallback, invalid/oversized PNG rejection, owner-only image
  retrieval after SQLite reload, and the fixed command/pinned SSH argv boundary.
- **7 existing Flutter approval/image/architecture checks passed.**
  `flutter analyze --no-pub` found no issues, including the new integration test.
  The desktop contracts validator checked **112 settings**.
- A fresh Windows debug preview built from this worktree. The opt-in native
  RaspFan test passed **1 status/reopen test**: composer submission, inline
  `device.status` approval through **Allow once**, actual hostname/camera result,
  inline evidence, and reopening the same conversation without another job.
  Screenshots were read back from the native renderer and visually inspected.
  This is automated native acceptance, not a claim that the user manually approved.
- Direct real-adapter status also completed using the registered, pinned normal
  Windows OpenSSH identity. RaspFan reported hostname `RaspFan`, camera available,
  and sensor `ov5647`; the host reports Linux `aarch64`.
- Documentation relative links and translated runnable command blocks were checked.
  The Sphinx HTML build passed with warnings treated as errors.

The local run records are under `.verification/raspfan-tests.xml`,
`.verification/live-status-receipt.json`, and
`.verification/native-raspfan-status/receipt.json`. Native screenshots
`approval-device.status.png`, `real-status.png` and `reopened-chat.png` remain local.
They are not release artifacts and no ephemeral token is committed.

Reproduce the Python set from the repository root:

```powershell
python -m pytest tests/test_raspfan.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py tests/test_device_job_dec5_contract.py tests/test_device_workflow_http.py tests/test_execution_target_resolver.py tests/test_action_approval.py tests/test_device_placeholders.py -q
```

## Pi staging and pending acceptance

Only the new `/home/JFan/.odessy-raspfan-v1/controller.py` was staged in a newly
created mode-700 directory. Its SHA-256 is recorded in the final chat handoff.
No older Pi program was run/imported and no GPIO library is used. Per-request
controller processes terminate; no Pi daemon or service was installed.

**No photo has been captured.** The user was asked to check the camera view
before the first photo; that review and live capture approval remain pending.
The native test defaults to status only. A photo run needs the explicit
`ODESSY_RASPFAN_CAPTURE_APPROVED=true` define described in the guide.

Exact next step:

1. Check the camera direction. Launch the isolated source service and
   `lib/device_preview.dart` using the guide and the same ephemeral token.
2. In one chat, send **How's RaspFan?** and click **Allow once** after reviewing
   the RaspFan target. Then send **Take a photo with RaspFan** and approve once.
3. Verify an actual camera photo appears inline. Open another chat, reopen the
   saved chat from **Recent**, and confirm **both** the status and photo remain.
4. Record that live result before marking the draft ready. If capture fails,
   keep the recorded failure/unknown result and investigate; never retry it
   silently. Keep pan, tilt and stop for the next PR.

Full status-plus-photo desktop acceptance, real-model routing, installed-app
qualification, and hosted CI results must not be inferred from the checks above.
