# Desktop API contract

All paths require `Authorization: Bearer <memory-only token>`. The client accepts
loopback origins only and refuses redirects. A selected device is never used as
an implicit request target. There are no direct provider/native calls in widgets.

| Operation | Existing backend route |
|---|---|
| List profiles | GET `/v1/profiles` |
| Create/refresh/close | POST `/v1/sessions` (optional `{"restore": id, "runtime": engine}`), GET/DELETE `/v1/sessions/{sid}` |
| Discover current live sessions | GET `/v1/sessions?limit=50&offset=0` |
| Next-turn selection | PUT `/v1/sessions/{sid}/model`, `{profile}` |
| Submit once | POST `/v1/sessions/{sid}/turns`, `{text}` |
| Stop | POST `/v1/sessions/{sid}/stop` |
| Emergency stop (all sessions) | POST `/v1/lifecycle/stop-all`, `{service_instance_id, reason, confirm: true}` |
| Events | GET `/v1/sessions/{sid}/events?after_id=N` |
| Local usage history | GET `/v1/usage/history?days=30&provider=...&model=...&limit=20&offset=0` |
| Approval | POST `/v1/sessions/{sid}/approvals/{id}`, `{approved: bool}` |
| Clarification | POST `/v1/sessions/{sid}/questions/{id}`, `{answer: string}` |
| Collaboration settings | GET/PUT `/v1/settings` |
| Guarded collaboration limit | GET/PUT `/v1/settings/consultation-limit` |
| Guarded collaboration context limit | GET/PUT `/v1/settings/context-limit` |
| Guarded collaboration round limit | GET/PUT `/v1/settings/round-limit` |
| Guarded collaboration availability | GET/PUT `/v1/settings/collaboration-enabled` |
| Existing model profile editor | GET `/v1/settings/model-profiles`, PUT `/v1/settings/model-profiles/{name}` |
| Model profile management | GET `/v1/settings/model-profile-providers`, POST `/v1/settings/model-profiles`, DELETE `/v1/settings/model-profiles/{name}` |
| Cloud provider change | PUT `/v1/settings/model-profiles/{name}/provider` |
| Cloud profile pricing | GET/PUT `/v1/settings/model-profiles/{name}/pricing` |
| Cloud credential reference | GET/PUT `/v1/settings/model-profiles/{name}/credential-reference` |
| Model request limits | GET/PUT `/v1/settings/model-profiles/{name}/limits` |
| Runtime setting inventory, read-only | GET `/v1/runtime-settings` |
| Session job summaries | GET `/v1/sessions/{sid}/jobs?limit=50&after=<cursor>` |
| Job detail, submission and cancellation | GET/POST `/v1/sessions/{sid}/jobs[/{job_id}[/cancel]]` |
| Handoff run | POST `/v1/sessions/{sid}/runs`, GET `/v1/sessions/{sid}/runs/{id}` |
| Handoff output | GET `/v1/sessions/{sid}/runs/{id}/artifact` |
| Continue a handoff | POST `/v1/sessions/{sid}/runs/{id}/continue`, `{artifact_sha256}` |
| Cancel a handoff | POST `/v1/sessions/{sid}/runs/{id}/cancel` |
| Monitoring health/storage | GET `/v1/monitoring` |
| Monitoring inventory/detail | GET `/v1/monitoring/hosts`, GET `/v1/monitoring/hosts/{id}` |
| Monitoring metrics/history | GET `/v1/monitoring/hosts/{id}/metrics`, GET `/v1/monitoring/hosts/{id}/history` |
| Monitoring events | GET `/v1/monitoring/events`, `Last-Event-ID: epoch:sequence` |
| SSH connection actions | POST `/v1/ssh/connect`, GET `/v1/ssh/aliases`, GET `/v1/ssh/target`, POST `/v1/ssh/inspect`, POST `/v1/ssh/test`, POST/DELETE `/v1/ssh/target`, DELETE `/v1/ssh/target/{host_id}` for an exact monitored SSH device |
| SSH typed readiness | GET `/v1/ssh/computer` |
| Explicit temporary Custom SSH execution selection | GET/POST/DELETE `/v1/ssh/execution`; POST requires `{"confirmed":true}`; DELETE accepts `?connection_id=...` to revoke one device |
| Typed hardware access from Devices | GET/POST `/v1/ssh/hardware` and PATCH/DELETE `/v1/ssh/hardware/{device_id}` |

Stop returns HTTP 200 with a body that says what was actually established, not merely that the
request was accepted:

| Field | Meaning |
|---|---|
| `requested` | a cancellation was sent to the engine |
| `execution` | `idle` (nothing was running), `stopped` (the engine confirmed the turn ended) or `unconfirmed` (the bound elapsed: the turn may still be running) |
| `cleanup` | `complete` or `pending` — what this side could join |
| `stop_reason` | the engine's own reason (`cancelled`) when it reported one |
| `confirmed` | true only when `execution` is `stopped` |
| `detail` | a short, non-secret explanation |

`unconfirmed` is not a softer word for `stopped`, and no Stop claims a rollback: work that
already happened stays done. The session stays open either way; ending it is
`DELETE /v1/sessions/{sid}`. The process-wide stop is a separate, explicit call that requires
`confirm: true` and a reason, and returns `affected[]` naming every session with its own
outcome plus `unconfirmed[]`.

Session snapshots include `available_profiles`, the model names accepted by that
session's model selector. The desktop falls back to the global profiles endpoint
for older services that omit this field. Existing sessions keep their configuration
snapshot; profile edits apply to newly created sessions.

The additive `SessionDirectoryApi` lists only sessions already owned by the current
service. Its response is `{service_instance_id, sessions: [{id, engine,
selected_profile, running}], next_offset}`. Limits are 1–100 and offset 0–100000;
invalid ranges return 400. Pagination is live insertion order, not a frozen
snapshot. Clients deduplicate IDs and reject a changed service instance across
pages. Listing never starts an engine or returns history, credentials or roots.
Session IDs expire with that service process; this is not durable conversation
resume. Existing create/close semantics remain unchanged until grouped navigation
is integrated explicitly. `SessionDirectoryApi` is optional for older/custom clients.

Desktop appearance persistence is separate from HTTP/runtime configuration.
`lib/app/preferences/` stores only theme, bounded text scale and reduced
transparency under the user's Odessy desktop configuration directory. Revision
conflicts and malformed/future files fail visibly and preserve the stored file;
there is no credential, endpoint, engine or permission storage in that document.
The production settings and shell use these preferences.
A new session may name its backend: `POST /v1/sessions` with `{"runtime": "harness"}`.
The field is optional and applies only to the session being created — omitting it keeps the
service's resolution (legacy, unless the installation chooses otherwise), and an open
session never changes backend. An unknown name is `400`, a runtime this build cannot inject
is `501`, and an engine whose own dependencies are missing is `503` carrying that engine's
reason. Restoring continues the engine the history was written with; naming a different one
is refused (`409`), never a silent reinterpretation. `GET /v1/capabilities` reports
`runtime: {default, engines, known}` — what this build can create, and what a session gets
without asking. Registration is not availability: a missing runtime is refused at creation,
where the error can be acted on.

Session snapshots also carry an `engine` block: `name`, `source` (`default` or `explicit`),
the engine's own `identity` (empty until it starts) and the `capabilities` reported **for
this session** (live deltas or questions can depend on the engine's plugin being attached).
It is diagnostics, not conversation content; the desktop shows it in settings, and a service
that omits it renders normally.

Usage history is a read-only, bearer-authenticated view of provider-reported cloud
API calls recorded by this service. Allowed ranges are 7, 30, 90 and 0 (all time)
days; limit is 1–100. The response contains request metadata, daily aggregates,
model groups and filter options, never prompts, responses or credentials. Counts
and prices can be null. Mixed currencies and incomplete cost data have no total;
configured prices are estimates, not provider bills. The `recording_error` flag
means history may be incomplete. Older services can report this endpoint unavailable.
The database is local to the service configuration; it contains no earlier records
before recording began, and local models or calls without usage data may be absent.

Model request limits use the shared settings instance and revision. Timeout is
1–3600 seconds and maximum output tokens is 1–1000000; updates apply to new sessions.
The context limit is 1–100000 characters, uses the same revision and applies to
new sessions; editing it does not enable collaboration.
The round limit is 0–32, shares the revision, and constrains each turn alongside
the separate consultation count; the lower limit takes effect.
Collaboration availability applies to new sessions. Existing automatic consultation
settings and approval policies remain in force when collaboration is enabled.

Monitoring uses `LocalApi.createMonitoringClient()` with the same immutable origin
and private in-memory bearer. Complete pinned inventory pagination before event
subscription; `resync_required` discards the replay position and reloads inventory.
Trust/access events also invalidate older in-flight snapshots. Permission denial
hides cached readings and invalidates pending reads. Controller results bind to
connection, host and requested history range; device inspection changes no session
execution target. Monitoring response/frame limits are 2 MiB. History uses repeated
`series` query parameters, not a comma-separated query value. See the
[monitoring-v1 handoff](../monitoring/api.md) for bucket and retention semantics.
The Python public route preserves all repeated `series` values when forwarding
to the Go service; other query fields retain their existing handling.
These routes add no pairing, trust or configuration mutations. HTTP 503 stays
unavailable while conversation APIs remain usable; it never activates demo data.
`TemporarySshConnectionApi.connectSsh(target, {port, password})` sends authenticated
POST `/v1/ssh/connect` with `{target: string, port?: integer|null, password?: string}`.
Target accepts an existing alias or IPv4/DNS `user@hostname`; port is 1–65535 and
overrides OpenSSH config. Unknown fields, invalid target/port/password and bodies
above 8192 bytes are refused. The service validates existing host trust before
login. An unsuccessful probe returns `connected=false` with structured `test` and
`identity`, preserving the prior monitor. A successful monitor transition returns
`connected=true`, `target`, `test`, `identity`; target includes `temporary=true`,
`port`, authentication method and password-required status, never credentials.
The bounded hostname returned after a successful login supplies `display_name`
for unlabelled direct addresses. It cannot change endpoint identity or authority.
Monitoring host DTOs preserve explicit `connection.method` and optional
`connection.alias` independently of certificate-pairing trust.

Connect never writes configuration. DELETE `/v1/ssh/target` disconnects a temporary
target without configuration writes. Legacy inspect/test/save/remove routes remain
compatible and preserve their existing persistence semantics. Restart forgets the
temporary connection, but may reload an older independently persisted target.
Passwords travel only in authenticated request bodies, never URLs. Blank on Connect
means key/agent and never reuses an old password. The service owns a bounded
in-memory lease (eight hours maximum); the packaged monitor provides askpass.
Host-key files are never written. No remote execution route is added. Redirects
and automatic mutation retries are refused; bounded errors remain visible.
`SSH_NO_SHELL` with `authenticated=true` is transport authentication to a Git-only
endpoint, not a monitorable computer. See [SSH setup](../setup/ssh-computers.md).

A `run` session event carries the same snapshot as GET: `steps` are the agents and
`transfers` the data moving between them. Runs do not survive a service restart.
The desktop `HandoffRunsApi` validates every snapshot with `parseRunSnapshot` and
builds its run list from `run` events; there is no run listing route. Starting and
continuing wait for the session approval broker. Continuing sends only the hash of
the output on screen; the service rejects any other. The client never sends an
approval, channel or risk.

The backend assigns response-channel identity. The client never sends a channel,
risk, permission, action modification or model-written authorization. Interaction
cards render the backend request and exact arguments. Pending IDs, expiry and
allowed UI channels gate response controls; backend validation remains authoritative.
HTTP 404/409/410 are stale/unavailable outcomes, never success.

A Harness-originated approval uses the same `approvals/{id}` route and the same
boolean answer, so no client shape changes. Its entry adds `operation`,
`arguments`, `resolved_paths`, `workspace`, `requested_authority` (`allow_once`
only), `risk`, `scopes`, `fingerprint`, plus `runtime_identity`
(`runtime`, `version`, `artifact`), `session_identity` (`acp_session`,
`odessy_session`) and `request_identity` (`request_id`, `method`,
`tool_call_id`, `turn`). The runtime request is bound to the operation the card
shows; an answer that no longer matches that operation is not authorization.

A Harness clarification uses the existing `questions/{id}` route and a string
answer. Its entry carries `prompt`, `choices` and, when the runtime supplied
them, `header` and `detail`; `choices` may be empty for a free-text question. A
choice label answered exactly appears in the model's tool result as `selected`;
any other text appears as `custom`. Multi-select questions are refused by the
runtime side rather than answered partially. A question is information, never
authorization: it cannot resolve an approval, and an approval cannot resolve a
question.

The runtime inventory requires authentication and reports the server instance ID,
registry metadata and whether each process-environment variable is nonempty. It
returns no configuration values, including for non-secret fields, and supports no
mutation. Presence does not establish the active runtime value, validity or file
source. Changing a service or session connection invalidates the old response.

The job-list route requires the bearer and a live session, returns only
that session manager's `job_id`, `participant`, `mode`, `state` and
`remote_state_unknown` fields, and does not submit or refresh jobs. It returns at
most 50 entries in insertion order plus a last-item cursor when more exist. Pages
are not frozen snapshots: newly added jobs can appear on subsequent pages. A cursor
must identify a job in the same manager; invalid parameters/cursors return 400,
an unknown session returns 404, and an unconfigured manager returns 503. Details,
logs and task contents remain accessible only through the existing job-by-ID route.
The desktop submits once and leaves the session approval broker available while
waiting for a response. A lost or unconfirmed submission is never replayed; the
user must inspect activity and explicitly acknowledge the uncertain result before
another submission. This work remains local; project-owner review is deferred at
the user's request.

On SSE loss, the client reloads the existing session snapshot and reconnects using
the latest event sequence. It never resends a turn, approval or tool operation.
Bounded SSE frames (2 MiB) and HTTP JSON bodies (4 MiB) fail explicitly.

The collaboration limit route requires the instance ID and revision read from the
same service. Writes through either settings route advance its revision; a stale
guarded write fails with HTTP 409. This protection is scoped to one service
process: legacy whole-document writes and external file edits are not guarded
against overwriting later data. Desktop live connections refuse to fall back to
unguarded writes on older services. The model profile editor shares that revision:
it reads only model, adapter, provider and endpoint for existing cloud/Ollama
profiles, updates only model and endpoint, and does not expose credentials. The
service validates endpoint URLs. Cloud/Ollama profiles can be created or explicitly
deleted; reserved names and references from collaboration rules/defaults are
protected. Provider catalog entries expose only the expected environment variable
name, never its value. Changes apply to newly created sessions, not the currently
connected session. A cloud provider change requires a different registered
provider, replaces model and endpoint from explicitly submitted fields, clears
profile-specific pricing and refuses profiles with a custom credential reference;
the new provider uses its own default credential environment variable. Pricing
uses explicitly entered per-million-token input, cached input and output rates;
an absent price remains unknown. Guarded updates require one currency across
configured profile and global prices. Price changes require service restart because
the process usage ledger retains pricing for the lifetime of the service. Credential
reference management reads and writes only an environment variable name; it never
returns or stores the secret value. Blank selects the provider default. Custom
names must end in `_API_KEY` or `_ACCESS_TOKEN`, with internal `ODESSY_` names
reserved except `ODESSY_CLOUD_API_KEY`. The secret must already exist in the
service environment, and changing that environment may require a service restart.
Changes apply to new sessions. The
runtime inventory exposes an instance ID,
but session and other settings contracts do not yet use it to guard reconnections
or writes. The backend also lacks settings
revisions and host management. Desktop voice uses the session-scoped authenticated
`voice`, `voice/start`, `voice/heartbeat`, and `voice/stop` routes. Start is
explicit; the service permits one owner and closes its existing audio adapter when
the desktop's 20-second lease expires. Heartbeats run every five seconds while
the conversation page owns voice. Leaving the page requests a stop; reconnection
does not automatically restart it. The adapter still requires compatible local
audio programs and configured voice assets; native Windows microphone support
has not been established. The origin is the connection label; reconnect
to a restarted service may need an explicit new connection. It does not silently
create a replacement session or pretend the old one survived.

## Local setup model catalog (additive)

The fixed-operation setup bridge accepts `operation: model-catalog` with
`parameters: {provider, endpoint?, credential_env?, refresh?}`. Credentials remain
in the helper environment; only a variable reference is passed. `refresh` defaults
to false and returns local provider-default suggestions without contacting a server.
True explicitly requests model metadata, never inference or a model download.

Result: `{status, models: [{name, label}], error?}`. `name` is the exact saved API
identifier; `label` is presentation text. Suggestions are not account availability
claims. Results cover one bounded page, at most 256 entries / 1 MiB, with a 3-second
read budget and no redirects. Errors never include provider response bodies or keys.
Providers without listing support retain manual input. Claude uses its Models API;
OpenAI-compatible providers use `/models`; local providers reuse Ollama `/api/tags`.

`SetupMetadataBackend.createMetadataReader()` optionally supplies an independent
read-only helper; existing backend implementations remain compatible. The model
catalog controller suppresses stale replies after provider changes or disposal.

## Independent local component settings

The local fixed-operation helper accepts `operation: component-settings` and
`parameters: {action, root?, section?, patch?, revision?, confirm?}`. Actions are
`load`, `review`, `save`. Load returns the current full selection, workspace and
opaque revision. Section keys are allowlisted: `llm`, `stt`, `tts`, `voice`, `host`.
Review validates and merges only the selected section and returns a `plan_id`.
Save requires that exact section patch, revision and confirmation. Inputs changing
between review/save or another persisted edit invalidate confirmation.

No HTTP configuration endpoint or remote administration capability is introduced.
Flutter calls typed controllers through the existing local stdio setup bridge.
The existing Python session/settings API retains its behavior. Managed installations
reuse the configuration engine; its approval now also binds the previous active
configuration, preventing a concurrent edit from being silently overwritten.
Source settings use create-only JSON exports and the existing owned desktop pointer
with a writer lock; interrupted source writer locks require inspection, never blind
replay/removal. JSON exports remain schema version 1. No old export is overwritten.

Save returns `saved: true, restart_required: true` and the updated snapshot. Speech
components can be staged with `voice.enabled: false`; this does not activate them.
Authentication references remain names of environment variables, never key values.
A section update cannot include another section's fields. Path checks do not execute
providers. Portable role/platform restrictions and execution-host authority remain
in force. A legacy or ambiguous installation is rejected rather than migrated.

## Durable application modules

The normal production service mounts these modules through `PersistentComposition`.
They are distinct from process-local session discovery and usage telemetry.

| Module | Route family / reference |
| --- | --- |
| Capability discovery | GET `/v1/agent-basics/capabilities` |
| Projects and durable conversations | `/v1/projects`, `/v1/conversations`; [history semantics](conversation-history.md) |
| Session access mode | GET/PUT `/v1/sessions/{sid}/access-mode`; [exact revision contract](access-modes.md) |
| Prepared context | GET `/v1/conversations/{cid}/context`; [memory/retrieval ownership](context-memory-retrieval.md) |
| Interactive local terminal | `/v1/sessions/{sid}/terminals`; [availability and approval](terminal-checkpoints.md) |
| Checkpoints | `/v1/sessions/{sid}/checkpoints`, `/{id}/preview`, `/{id}/restore`; [restore limits](terminal-checkpoints.md) |

Use the actual typed client and route schemas for each request. Service/session
identity and revision conflicts must surface as errors, never optimistic authority
or an automatic mutation retry. Unsupported engine/helper capabilities remain
unavailable. Checkpoint preview adds optional `restore_available` (boolean) and
`restore_unavailable_reason` (null when available, otherwise a nonempty string).
New clients refuse restore when availability is absent or false. Restore works on
Windows through handle-anchored replacement; a service host without the required NT
bindings returns HTTP 501 `unsupported` regardless of UI or access mode, while
checkpoint creation/list/preview remain supported. Source declarations do not
qualify an installed package.

### Execution breakpoints and task undo

Use `GET /v1/conversations/{cid}/breakpoints` to list recorded breakpoints.
`POST /v1/conversations/{cid}/undo` takes `breakpoint_id` and `expected_revision`.
Only the latest task can be undone. Its events stay in history; Custom resume
skips them.

Pass the conversation's idle `session_id` to request file restoration from the
task baseline. The service requires checkpoint approval. It returns HTTP 409 if
a new turn arrives before restore can write. Omit `session_id` to change resume
history only. If the baseline has been pruned, `file_rollback.status` is
`snapshot_expired` and files stay unchanged.

Undo restores eligible text files from the snapshot. It cannot undo external
effects or delete files created after the snapshot. The desktop has no
breakpoint or undo controls yet.

## Typed hardware access from Devices

`POST /v1/ssh/connect` also accepts `display_name` for a temporary connection.
`POST /v1/ssh/hardware` takes `{host_id, confirmed: true}` for the current verified
SSH login. A read-only capability probe runs on the fixed controller path. The
response and `GET /v1/ssh/hardware` return `{devices: [...]}` with stable `id`,
`host_id`, `alias`, and a `capabilities` list of supported tool names.
`PATCH /v1/ssh/hardware/{device_id}` takes `{alias}` and retains the device ID.
`DELETE` on that path revokes only typed hardware access. Both return the updated
inventory. No call enables SSH shell access.

Only Custom sessions list active hardware. `device.lookup` must resolve the alias
in the current turn before a hardware action can be approved. Unknown or ambiguous
lookup, unavailable capabilities, changed identity, or revoked access cannot
produce a dispatch. `devices_changed` tells clients to refresh the session snapshot.
See [the supervised voice workflow](../devices/voice-control.md).

## SSH devices in one Custom chat

A Custom session with fleet support includes `ssh_command_targets` in every
snapshot, including an empty list before connection. Each entry has `target`,
`alias`, `name`, `connection_id`, `port`, `fingerprint` and `execution`.
Absence means the older single-target protocol; clients keep its reconnect flow.
The legacy `ssh_command_target` and execution-status `execution` fields remain
for compatibility. Fleet clients use the full `connections` list and `multi_host`
flag from GET/POST/DELETE `/v1/ssh/execution`.

Adding or revoking a grant refreshes the current session. It does not create or
delete a chat. `ssh.run` accepts `{target, command, timeout?}`; `target` is the exact
listed identifier. A single device permits the older omitted-target call. Direct
addresses include the port in the identifier so forwarded hosts remain distinct.
Typed and transcribed voice requests use the same tool and approval path. Every
SSH command requires approval bound to its connection identity and exact arguments;
a disconnected device never falls back to local execution. High-risk approvals
still require the keyboard or authenticated UI.

Monitoring continues to describe the latest selected monitoring target. It does
not enumerate all command grants and is not evidence of their execution status.

## Third-party plugin marketplace

The authenticated local transport exposes read-only `GET /v1/plugins`,
`GET /v1/plugins/catalog?q=...`, and
`GET /v1/plugins/details?name=...&version=...`. Catalog responses contain `items`,
`source`, `source_label`, and the pinned `runtime`. Detail metadata includes
`installable`, `compatibility`, `required_runtime`, and `license`. Catalog and
index version selection alone never imply runtime compatibility.

`POST /v1/plugins` takes exactly `name`, `version`, and `action` (`install`,
`enable`, or `disable`). Only an explicit confirmed controller command calls this
route. Installation is not retried automatically. The returned inventory is the
active profile projection, including each managed bundle's enabled state.
Changes affect newly opened Harness sessions; running sessions retain their
loaded bundles. Missing capability remains visibly unavailable in demo/offline
mode. See [Plugins](../plugins.md) for the current supported bundle and limits.


## Opt-in simulated device job lifecycle

When an explicitly composed `device_jobs` service is supplied to `create_app`,
GET `/v1/sessions/{sid}/device-jobs/{job_id}` returns its persisted identity,
state, dispatch/cancellation flags, reason, result and optional artifact reference.
POST the same path plus `/cancel` to request cancellation for that exact job and
session. Repeated requests are safe; only original-device confirmation establishes
post-dispatch cancellation. A loss of contact reports `unconfirmed`, never an
invented stop or automatic retry.

The reference contains `artifact_id`, `job_id`, `media_type` and `byte_size`.
GET the job path plus `/artifacts/{artifact_id}` to retrieve its bounded PNG bytes.
The existing bearer middleware and live session ownership apply to every route;
wrong-session reads/cancels return 404. There is no device submit, approval,
transport-report or image-upload HTTP endpoint. The routes are absent by default.
See [the lifecycle contract](../devices/job-lifecycle.md) for state transitions,
simulator commands and limits. The chat read paths are described below.


### Chat inventory and saved device evidence

Session snapshots include `chat_devices`: immutable inventory rows with `id`,
`name`, `connected`, `kind` and `simulated`. Inventory reads do not change
execution grants. Unsupported/older services show missing inventory rather than
inventing connected devices.

With the optional device-job service registered:

- GET `/v1/sessions/{sid}/device-jobs` lists that live session's recorded jobs.
- GET `/v1/conversations/{cid}/device-jobs` lists a saved conversation's jobs,
  including those whose original live session has closed.
- GET `/v1/conversations/{cid}/device-jobs/{job_id}/artifacts/{artifact_id}`
  reads the recorded PNG for that conversation and job.

All routes require the existing bearer authentication. Conversation reads require
an existing conversation and matching recorded `conversation_id`; they preserve
`session_id` on every job and artifact. A resumed session cannot use its own
session-job route to read the prior owner's job. No mutation, approval, dispatch,
image upload or replay route is added. The Dart client refuses redirects and
foreign owner rows, and checks the PNG reference, size and signature before use.

## Inline approval voice

GET `/v1/sessions/{sid}/voice` adds optional `approval_voice_supported` and
`output_active` booleans; absence means approval voice is unavailable. POST the
same path with `action: "speak_approval"` and `expected_interaction_id` to request
a bounded prompt for that exact pending approval. Capture and completion retain
the existing voice actions and capture IDs. The service enforces allowed channels
and the complete approval binding; the client cannot supply a different action
summary as authority.

In wake mode, the service owns prompt playback and automatic recording. The
`voice_approval` session event identifies `interaction_id`; subsequent
`voice_transcript` events for approval speech carry the same ID. These transcripts
belong on the card, not in ordinary dictation. `voice_state` supplies speaking,
recording and transcribing status. Buttons retain the authenticated approval
endpoint and the broker's first-valid-decision semantics. See
[inline approval verification](../verification/inline-chat-approval.md) for
supported actions, audio failure behavior and native preview reproduction.
