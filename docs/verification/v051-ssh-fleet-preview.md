# Same-chat SSH preview verification

Date: December 4, 2026. Branch: `design/v051-desktop-preview`.
This is source-preview evidence, not installer or release qualification.

## Behavior

One Custom chat exposes all enabled SSH devices to the agent. Typed and
transcribed requests use the same tool and approval path. Each command binds to
the exact device identity, port and connection grant. Disconnecting one device
preserves the chat and other grants; reconnecting invalidates old approvals.
The laptop remains available through its existing local permission rules.

## Checks completed

- Backend: **170 passed, 1 skipped** after the port/identity changes. The skip
  requires a source-matched native password helper; password login is unqualified.
- Dart client: **78 passed, 2 skipped**; analysis clean. The optional broker and
  live API tests were not configured.
- Desktop SSH/voice regression selection: **57 passed**.
- Desktop contracts: **112 runtime settings validated**.
- Two-device fixtures exercised exact approvals in one authenticated session,
  including typed and transcribed input, stale grants, ambiguous targets and
  separate devices sharing an address on different ports.
- One real trusted POSIX host: production API, authority and SSH transport ran
  only `hostname` after approving the exact target and command. Output was
  `localhost\n`, empty stderr, exit code **0**, origin **ssh**. A completed
  `command_output` event carried the actual result.
- Selective revocation returned HTTP 200. The existing session remained; its
  SSH target list became empty and its legacy target became null.
- Piper output test returned HTTP 200 and finished idle without an audio error.
  This verifies synthesis/playback completion, not human audibility.

The initial live run used an explicitly labelled deterministic hostname-only model
in an isolated profile. The follow-up below used the real DeepSeek provider. No remote files, research jobs or
system configuration were changed. Private connection details and local API
credentials are excluded from this receipt.

## Live-model follow-up

DeepSeek `deepseek-flash` ran three approved turns in the same authenticated
Custom session: laptop `terminal.run` hostname (exit 0), connected lab `ssh.run`
hostname (exit 0), then laptop hostname again after selective SSH revocation
(exit 0). The remote approval matched the exact port-qualified connection grant.
Only `hostname` was executed. The local and remote hostnames were distinct.
No provider key was copied or exposed. The saved configuration resolved the
credential through the normal coordinator path.

The first remote attempt safely refused a shortened alias supplied by the model.
The tool description incorrectly said to use an alias. It now instructs the
model to copy the exact listed target, including its port suffix. The complete
live sequence passed after refreshing the isolated coordinator.

Follow-up checks: **56 backend tests passed** (conversation store/service/routes,
production integration and SSH fleet); **20 desktop session/sidebar tests passed**.
The desktop checks used the current shared working tree, including the other
agent's layout changes.

The saved conversation's title matched its normalized first prompt, capped at
80 characters. Naming occurs in the first-user-message transaction and preserves
manual titles. Restart, idempotency, Unicode and redaction checks passed.

The baseline is **laptop plus one SSH device in the same chat**. Additional SSH
devices extend that capability; they are not a prerequisite for the baseline.

## Still needs acceptance

- **Two real hosts in the same chat:** only one real host was available. The
  second device and cross-device routing were fixture checks.
- **Native approval and Output display:** the isolated desktop opened, but
  Computer Use could not target its controls reliably (stale accessibility
  indices and unknown screenshot IDs). The real result was verified through
  the authenticated API and event stream, not visually in the desktop.
- **Live provider interpretation:** passed in the follow-up above for typed input.
  Live spoken-device selection still depends on microphone acceptance.
- **Microphone and wake:** capture returned HTTP 503 because the selected
  microphone was unavailable. Wake startup also returned HTTP 503. Listening
  was disabled afterward. Reconnect/select the intended microphone, then check
  spoken transcription and the wake phrase. Voice core code was not changed.
- Confirm the Piper sample is audible on the intended speaker/headset.

No installer was built or installed. Keep installer qualification for the
complete v0.5.1-alpha candidate.
