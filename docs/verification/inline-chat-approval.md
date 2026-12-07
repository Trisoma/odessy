# Inline chat approval preview

Open the pending card in the conversation. Review the action, target and exact
arguments, then choose **Reject** or **Allow once**. **Details** contains session,
request, enrolled identity, policy and expiry metadata. Decisions use the existing
`DesktopSession.resolve` and authenticated service approval endpoint.

Branch: `feat/inline-chat-approval`. Base: `d2ac4e07b68cc6bd53511411ccdbd0730249ae1f`,
verified against GitHub develop and fetched on December 7, 2026. The existing
checkouts and installed `D:\Odessy` were not modified. No installer was built.

## Source and license

The card follows the local DSH `packages/client/ui-approval/src/client/ApprovalPanel.tsx`
and `ApprovalPanel.module.css`: waiting strip, compact review body, right-aligned
Reject / Allow once actions. Flutter reimplements the layout; React/CSS is not a
runtime dependency. The upstream MIT license is retained in
`THIRD-PARTY-LICENSES/deepseek-harness-inline-approval.txt` and the root notices.
The DSH checkout was only read.

## Verification

From `apps/desktop`, run `flutter analyze --no-pub` and `flutter test --no-pub`.
The final recorded full run passed **746 tests**, with **16 existing opt-in skips**;
analysis reported no issues. Pure Dart client: **90 passed, 2 opt-in skips**, clean
analysis. Service authorization/audio regressions: **166 passed**. Desktop contract
validator: **112 settings validated**.

Native Windows x64 Debug acceptance uses `integration_test/inline_approval_test.dart`
and an isolated authenticated loopback service. It exercised composer input, a
pending inline card, button allow/reject, synthetic spoken prompt generation,
synthetic STT rejection of “yes”, and exact Allow once / Reject responses in both
themes. Fresh render-tree PNG captures are in `../view/inline-approval/`.
These are native Flutter screenshots of the production ConversationPage, not
manual OS captures or proof of the installed application.

Backend regressions also cover playback isolation, silence, wake words, ordinary
speech, changed arguments, expiry, cancelled capture and a different session.
Controller regressions cover prompt deduplication, reopening, ordinary dictation
and an older service without approval-voice capability.

## Voice remains disabled in production

The normal service defaults `inline_approval_enabled=False`; the new speech action
returns unavailable and the card retains its buttons. Only the explicit simulator
constructor enables approval voice. This is intentional incomplete-work gating.

The service generates bounded prompts only for complete `device.status` and
`device.image` requests with a single device ID. Shell commands, unknown arguments,
secret-bearing payloads and stronger-permission requests remain card-only. Voice
uses the existing TTS/STT adapter and broker, never an LLM permission decision.

I did **not** hear TTS, use a microphone, access real Raspberry Pi hardware, or
qualify actual desktop chat-switch timing during an in-flight transcription.
The service cancellation and epoch regressions passed, but an end-to-end race
qualification remains before production voice can be enabled. No claim is made
that simulated audio proves physical playback isolation.

To reproduce the opt-in simulation from the repository root, set an ephemeral
`ODESSY_API_TOKEN`, then run `python scripts/inline_approval_preview.py --state-dir
.verification/inline-preview --port 18879`. Use the same loopback-only fixture token
as the native test. The script creates simulated devices and synthetic audio; it
never opens hardware. Stop the task-owned process after testing.

Human visual review and hosted CI remain pending. No merge, installed-app update,
publication or installer work was performed.


## Automatic responses with wake listening (December 7 follow-up)

When wake listening is active and approval voice is explicitly enabled, the service
uses the existing `VoiceSession` interaction path: speak the bounded request,
finish playback, wait for audio settling and the cue, then start recording without
a microphone click or another wake word. The inline card shows the listening and
transcription states and the request-bound transcript. Buttons remain available.
Outside wake mode, the explicit microphone control is unchanged.

Wake approval accepts only normalized exact “Allow once” or “Reject”. The service
checks the current owner, epoch, single pending request, arguments and deadline
before calling the existing broker. The readiness transition alone may update the
deadline; changes after readiness invalidate the voice decision. Playback audio is
excluded by the session admission boundary. Approval transcripts do not populate
the ordinary chat composer. Stronger-channel and non-reviewable actions stay in
the card. The production gate also applies to wake mode; it cannot fall back to
legacy unrestricted approval speech.

Follow-up automated checks: 156 Python approval/wake/audio tests passed; 61 focused
Flutter tests passed and Flutter analysis was clean. The full desktop rerun passed
747 tests with 16 existing opt-in skips (before the additional listening-widget test). These exercise the real wake
session and STT dispatch with synthetic audio, not a physical microphone. The
follow-up automatic wake path has not been exercised in the native desktop preview;
the previous native screenshots and button/manual-voice acceptance remain valid
only for the earlier revision. Production approval voice remains disabled pending
hardware and native chat-switch qualification. The installed app is unchanged.
