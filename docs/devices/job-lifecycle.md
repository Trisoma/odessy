# Device job lifecycle: service contract

## Reproduce without hardware

From the repository root, use a Python environment with `.[test,ui]` available.
No model, network connection, SSH host, or installed application is used:

```powershell
python scripts/device_job_simulation.py --case unconfirmed --output-dir .verification/unknown-example
python scripts/device_job_simulation.py --case image --output-dir .verification/image-example
```

Choose fresh output directories. The first command dispatches once to simulated
Atlas, disconnects, persists `unconfirmed`, reopens SQLite, and checks the original
job/device identity. The second runs simulated Nova's `device.image`, retrieves its
70-byte PNG through the typed reference, checks exact bytes after reload, and writes
`verified-result.png` under the operator-selected output directory. Each directory
contains `jobs.sqlite` and `receipt.json`. Device-supplied names never choose that
output path. `--case both` performs both cases in one fresh database.

Run the focused tests:

```powershell
python -m pytest tests/test_device_job_lifecycle.py tests/test_device_job_http.py -q
```

## State and identity contract

Base: current `develop` (`a4c2c17`). Simulation only; no real devices are registered.
The combined adapter uses `devices/jobs.py` as its job record. `admit` retains
the approved job ID, session, device, alias, generation and operation; it does not
select targets, approve operations, or write chat history.
The existing coding-CLI `collaboration.jobs.JobManager` is a separate job kind.

| Current state | Verified event | Next state |
| --- | --- | --- |
| queued | owning session cancels | cancelled; no dispatch |
| queued | deadline reached | failed; nothing sent |
| queued | explicit dispatch | running; persist dispatch before transport |
| running | owning session cancels | running + cancel_requested |
| running | original device confirms stopped | cancelled |
| running | original device confirms success/failure | completed/failed |
| running | deadline/disconnect/send outcome unknown | unconfirmed |
| unconfirmed | matching original device's result | completed/failed/cancelled |
| completed/failed/cancelled | any later acknowledgement | unchanged |

All commands bind the owning session and original job ID. Reports additionally
bind the original device and generation. Terminal states use first verified
outcome under one lock/SQLite transaction. Repeated cancellation does not resend.
A cancelled report requires a prior cancellation request. There are no retries
or fallback targets. A transport error after dispatch is uncertainty, not failure.

Deadlines use an injected monotonic clock; `expire()` is the service scheduler
hook, called by the opted-in API lifespan watcher every 100 ms. Reads and dispatch
also check deadlines. A restored dispatched job becomes unconfirmed; a restored queued job fails
with an explicit nothing-sent reason. Monotonic epochs are never persisted or
restarted as fresh time budgets. Unconfirmed jobs remain available for reconciliation.

Image results cross the application ArtifactStore. Its generated artifact ID,
not any supplied filename, locates bytes in SQLite. The inspected base has no
reusable binary job-artifact store; this application-owned boundary is new. Validation, artifact insertion,
and terminal job update share a transaction. References bind artifact/job/session,
media type and size. Only the original owning session may retrieve bytes. The opt-in fixture can
restore that exact session identity after a service restart; another session
cannot access its jobs, even when it shares a saved conversation. The initial
format is bounded non-interlaced, 8-bit PNG with validated chunks, CRC and pixels.

Integration point: after the existing approval callback admits an exact target,
pass the existing DeviceJob to `DeviceJobService.admit`, then `dispatch`. The
transport reports through `report(source_device_id, report)`; session-scoped
cancel/get/artifact routes are opt-in and have no submit or approval endpoints.
The combined preview uses the existing conversation recorder. See the
[current verification receipt](../verification/device-simulation-integration.md)
for the combined chat test and preview-only original-session restore.


## Dec 5 integration seam

`DeviceFleetServer.call_tool` now follows this sequence.
`devices/preview.py` owns the app composition shared by the preview CLI and test:

1. Keep the existing `before_dispatch()` exact-target approval check and
   `SimulatedFleet.resolve` generation/session checks.
2. Pass the existing allocated `DeviceJob` to `service.admit(job, timeout=...)`.
   Its ID and all original identity fields are retained. Admission does not send.
3. Call `service.dispatch(job.session_id, job.id)`; transport methods enqueue once
   and must not block. Send callbacks must identify the original device and job.
4. On authenticated transport confirmation, use
   `service.report(source_device_id, DeviceReport(...))`. A cancellation response
   must mean that exact device confirmed the job stopped, not merely that it
   received the cancellation request. A report is an internal transport method,
   not an HTTP endpoint accepting arbitrary device identity from a client.
   Project a typed Dec 5 result with `dataclasses.asdict(job)["result"]` before
   passing its plain structured object into `DeviceReport.result`.
5. Pass `device_jobs=service` to the existing `create_app`. It registers only
   session-scoped GET, POST cancel, and artifact GET routes under
   `/v1/sessions/{sid}/device-jobs/{job_id}`. There is no submit endpoint and no
   new approval/chat-history implementation. The caller owns `ArtifactStore`
   disposal after the app lifespan exits; use one service owner per database.
6. The combined preview projects settled results and artifact IDs through the existing
   recorder. The fixture restore adapter recovers the original session identity,
   bounded settled history and event cursor. Approvals remain fresh; no job is replayed.

The combined smoke now drives the real chat adapter, approval, lifecycle and
conversation continuation directly. It requires no second worktree:

```powershell
python -m pytest tests/test_device_job_dec5_contract.py -q
```

## Limits

This is a simulated transport qualification only. The service does not register a
hardware provider, load keys, retry, switch targets, or modify installed Odessy.
Artifacts accept only PNG, up to 256 KiB and 1024 x 1024 pixels, non-interlaced
8-bit grayscale/RGB with optional alpha. Unsupported encodings are refused rather
than claimed compatible. Decompression and structured result sizes are bounded.
There is no image upload endpoint: trusted transport delivers bytes to `report`.
The artifact API returns binary PNG only after checking the live owning session,
job, typed reference, and stored SHA-256; it does not read arbitrary paths.

## Combined chat preview

The chat wiring and current verification are described in
[combined simulator verification](../verification/device-simulation-integration.md).
The combined test no longer needs `ODESSY_DEC5_SOURCE` or a fixture bridge.
