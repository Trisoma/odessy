# Inline chat approvals

Review the pending card in the conversation, then choose **Reject** or **Allow
once**. The card shows the action, target and exact arguments. **Details** contains
session, request, policy and expiry metadata. Device, SSH and other agent requests
keep the existing `DesktopSession.resolve` and authenticated approval endpoint.

With voice configured and enabled, a new voice-reviewable approval is spoken once.
When wake listening is active, playback and the settling period finish before the
microphone automatically accepts a response; there is no second wake word or
microphone click. Without wake listening, choose **Answer by voice**, then
**Finish voice response**. The card displays what was heard. Say exactly **Allow
once** or **Reject**. An unclear response leaves the request pending; buttons stay
available throughout.

Voice review currently supports complete `device.status` and `device.image`
requests with one device ID and no additional arguments. Shell commands, unknown
arguments, secret-bearing payloads and stronger-permission requests require the
card. The feature is enabled in the service when existing voice is enabled; older
services without the capability leave approval voice unavailable. A constructor
opt-out remains available for controlled deployments and tests.

## Authorization and audio

Both buttons and speech resolve the existing broker request. The service checks
its ID, session, turn, target, operation, arguments, current audio owner, expiry
and single-use state. The model never interprets speech as authorization. The
broker's readiness transition may establish the response deadline; later changes
invalidate the captured decision. A changed action cannot reuse a prompt spoken
before that change.

Prompt generation reads bounded approval fields, never raw logs or arbitrary
command text. Redraw and reopening do not replay the prompt. Playback frames and
pre-cue buffers are excluded from recording. Failed or interrupted playback does
not permit a voice decision. Leaving the conversation releases its wake listener;
a late transcript cannot approve the old request or populate the next chat.
Approval transcripts never populate the ordinary composer.

## Source and license

Branch: `feat/inline-chat-approval`. Starting develop base:
`d2ac4e07b68cc6bd53511411ccdbd0730249ae1f`, verified against GitHub and fetched
on December 7, 2026.

The Flutter card recreates the waiting strip, compact review body and
right-aligned actions from the local DSH
`packages/client/ui-approval/src/client/ApprovalPanel.tsx` and
`ApprovalPanel.module.css`. React and CSS are not runtime dependencies. The MIT
notice is retained in `THIRD-PARTY-LICENSES/deepseek-harness-inline-approval.txt`
and `THIRD-PARTY-NOTICES.md`. DSH source was read only. Audio reuses Odessy's
`DesktopAudio`, `HybridAudioAdapter` and `VoiceSession`.

## Verification on December 8, 2026

The final affected backend run passed **348 tests**. It covers action approvals,
interaction brokers, both runtime seams, device bindings, desktop voice routes,
wake sessions, audio failures and live voice configuration. The full Flutter
suite passed **750 tests**, with **16 existing opt-in skips**. Flutter analysis
was clean. The Dart client passed **90 tests**, with **2 opt-in skips**, and clean
analysis. Desktop contract validation covered **112 runtime settings**.

The native Windows x64 Debug test builds the production ConversationPage against
an authenticated loopback preview service. It verifies inline button allow/reject,
manual speech responses, automatic wake listening, ambiguous speech, exact
Allow/Reject decisions and playback isolation. It leaves the conversation during
a held transcription and verifies that the original request remains pending and
the next conversation stays empty. Fresh light and dark render-tree PNG captures
are in `../view/inline-approval/`, including `wake-approval-light.png` and
`wake-approval-dark.png`.

The preview injects synthetic capture, wake detection, VAD, STT, synthesis and
playback components into the real `HybridAudioAdapter` and `VoiceSession`. The
frames pass through the normal reader, segmenter, recognition and broker path.
The captures show the production conversation view, not the full application
shell or an installed release. I did **not** hear TTS, use a physical microphone,
or access Raspberry Pi hardware. Hardware quality and human visual acceptance
remain separate checks. Synthetic playback isolation does not prove acoustic
isolation on every speaker/microphone combination.

## Conflict-resolution verification on December 8, 2026

Merged develop `6de164de490da1ddd9025d03dff815576fdec158` into the feature
branch. The resolution preserves chat device inventory and saved evidence,
keeps approval target metadata behind Details, and retains both API contracts.

The merged source passed **338 focused backend tests**, **765 Flutter tests**
with **16 existing opt-in skips**, **98 Dart client tests** with **2 opt-in
skips**, and **112 desktop contracts**. Both analyzers were clean. A rebuilt
Windows x64 Debug preview passed the native approval integration test and
refreshed all four light/dark captures. Audio remained synthetic; no physical
microphone, audible TTS or installed application was exercised.

## Inherited CI failure audit on December 8, 2026

The audit covered the most recent 100 develop workflow runs. Three failed runs
were associated with merged changes:

- Merge #94 (`47866614900`): Windows Python 3.12 failed the audio-lease regression
  because it assumed cancellation cleanup completed within 20 ms. The test now
  awaits the actual drain task with a five-second failure bound, checks that the
  competing session is refused before cleanup, and verifies it can capture after
  cleanup. Production authorization and audio ownership are unchanged.
- Merge #135 (`47738449626`): the Harness question fixture's released-port race
  was already corrected by `35e5fc8`. The current fixture reserves its listener
  before runtime startup. Its regression was rerun with the voice tests.
- Merge #139 (`47845818270`): the macOS sandbox runner was never acquired;
  GitHub reported ARM64 pool capacity constraints, and the strict CI gate
  correctly rejected its abandoned result. The same queue delay recurred on
  the PR. The live seatbelt job now pins the standard `macos-26-intel` runner
  instead of the moving `macos-latest` label. Its live enforcement test,
  mandatory status and fail-closed gate are unchanged. Regression checks verify
  that the gate rejects failed, skipped, cancelled, abandoned and missing jobs.

The PR's separate Flutter failure (`47868986132`) was a formatting mismatch in
`conversation_presentation_test.dart`, fixed by `0dee328`. The replacement
Desktop preview run `47870516195` passed. Local formatting and analysis were
clean, and the Flutter run with the service-view opt-in enabled passed **766
tests** with **15 skips**. The combined voice, inline approval and Harness question
regressions passed **81 tests**. Hosted verification for the final PR head must
still be checked separately; earlier green runs do not qualify a later commit.

## Reproduce the native preview

From the repository root, use the existing Python environment with Odessy's
runtime and test dependencies. Start the explicit simulator:

```powershell
$env:ODESSY_API_TOKEN = 'inline-preview-local-only'
python scripts/inline_approval_preview.py --state-dir .verification/inline-preview --port 18879
```

In a second terminal, run the native test from `apps/desktop`:

```powershell
flutter test --no-pub -d windows integration_test/inline_approval_test.dart
```

The test supplies the same loopback fixture token, creates simulated device
requests and writes the theme screenshots. Stop the task-owned simulator after
testing. It never opens hardware. The preview audio controls exist only in this
explicitly launched script; the normal service does not expose them.

From `apps/desktop`, run `dart format --output=none --set-exit-if-changed lib test`,
then `flutter analyze --no-pub` and `flutter test --no-pub`. Run the same format
check, `dart analyze` and `dart test` from `packages/odessy_client`. Formatting
is a separate CI gate; clean analysis and passing tests do not replace it. From
the root, run `python scripts/check_desktop_contracts.py --check` and the affected
Python approval/interaction/audio tests.

The existing checkouts, DSH source and installed `D:\Odessy` were not changed.
No PR merge, installer build or installed-app update was performed. Hosted CI and
human review are reported on the PR separately from the local results above.
