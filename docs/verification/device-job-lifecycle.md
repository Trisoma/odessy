# Device-job lifecycle verification (Dec 6 work slice)

Branch: `feat/device-job-cancellation-and-artifacts`.
Base: `origin/develop` at `a4c2c17c9ca0bd90ae0120d253625cf5f371def4`, fetched before
worktree creation. No merge, push, hardware access, installed-app change, installer
change, or Flutter change is part of this slice.

## Observed results

The final combined Python run passed **147 tests in 23.88 seconds**, without skips:

```powershell
# Only for disposable offline Git fixtures under this desktop launcher:
$env:GIT_CONFIG_COUNT = '0'
$env:ODESSY_DEC5_SOURCE = '<Dec 5 checkout>'
python -m pytest tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_device_job_dec5_contract.py tests/test_device_placeholders.py tests/test_collaboration_jobs.py tests/test_job_approval_binding.py tests/test_session_job_listing.py tests/test_application_api.py tests/test_execution_contract.py -q --tb=short
python scripts/check_desktop_contracts.py
```

The desktop contract validator checked **112 settings**. The exact Python runtime
used was the existing cached Python 3.11.9 environment with repository dependencies;
no dependencies were downloaded. The initial baseline was 38 passed, 1 failed: Git
reported `missing config value GIT_CONFIG_VALUE_0`. Isolating launcher-injected
command-line Git config for these offline fixture repositories yielded 39/39
baseline passes. No global Git setting or production/test expectation was changed
to hide that environment failure.

## Requirement-to-evidence audit

| Requirement | Current evidence |
| --- | --- |
| Existing job and owning session | `admit` preserves all six original identity fields; cross-session get/cancel/dispatch and ID rebinding tests refuse mismatches. |
| Cancel before dispatch | Durable `cancelled` result; repeated cancel/dispatch sends zero messages. |
| Cancel after dispatch | Durable request flag, one cancellation message, no stop claim until matching confirmation. |
| Completion/cancel race | Both arrival orders and concurrent reports preserve one terminal winner; later reports create no artifact or state overwrite. |
| Monotonic deadlines | Injected fake clock drives exact pre/post-dispatch deadline tests; API lifecycle starts and disposes the watcher. |
| Timeout before dispatch | `failed` with an explicit nothing-sent reason and zero transport dispatches. |
| Loss after dispatch | Deadline, disconnect, send error and cancellation-send error persist `unconfirmed`; no resend or target fallback. |
| Reconciliation identity | Wrong device, source, generation, session and job rejected; matching later result resolves the original job only. |
| Device failure is different | Explicit original-device failure settles `failed`; disconnect cannot replace it. |
| Reload | Unconfirmed identity, cancellation flag and typed artifact reference survive closing and reopening SQLite; stale running becomes unconfirmed, never retried. |
| Image result | Simulated Nova returns a real 70-byte fixture PNG through the job result, application store, typed reference and authenticated binary GET. Exact bytes verified after reload. |
| Artifact confinement | Oversized/invalid PNG, pixel expansion, bad CRC/filter/dimensions, altered references, tampered bytes, wrong-session/job and closed-session reads refused. Device filenames never choose a storage path. |
| Storage atomicity | Artifact and terminal result commit together; injected storage failure rolls both back. Dispatch persistence failure sends nothing. Independent DB connection sees dispatch intent before enqueue. |
| Approval/history ownership | No submit/approval/transport-report route or alternate recorder. Existing API and job-approval regressions pass. |

Both documented simulator cases were executed separately, as well as together.
Each receipt reports `reload_verified: true`. The image SHA-256 is
`145e3e51569673a5ae4d370f34ef57cda29f3c03471b850b702780beb58d9765`.
The simulator is synchronous and the HTTP clients/watchers are disposed in tests;
no background service is left running by this work.

## Dec 5 combined check and remaining boundary

The optional combined smoke passed against the **actual uncommitted Dec 5
checkout**. Its `devices/simulated.py` SHA-256 at the final smoke was
`5c96d217facefc4ad7397a019c68acb9645eefd3a103fea3f8b4ed4cd5fc1aa7`.
It used the real Dec 5 model fixture, target resolution, existing approval
callback, agent loop, and allocated job ID. A test-only list bridge admitted and
settled that same job in this service. Dec 5 changed its result from a dictionary
to `DeviceStatus` during the work; the bridge now projects
`dataclasses.asdict(job)['result']` without changing Dec 5 source.

This proves contract interoperability, **not production chat integration**.
Dec 5 still completes jobs directly in its tool adapter. The first remaining
integration step belongs to that owner: replace the direct append/completion seam
with `admit`/`dispatch`/`report`, pass `device_jobs=service` at app composition, and
project the settled result/reference through the existing chat recorder. No new
approval or history system should be added. Then rerun its chat smoke with actual
cancel controls and restored history. Real devices, installed app, and installer
remain unqualified and untouched by design.

See [the lifecycle contract](../devices/job-lifecycle.md) for state transitions,
route details, limits and the two short reproduction commands.
