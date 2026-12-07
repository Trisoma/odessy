# Changelog

User-visible changes are recorded here, starting with the next release.

## Unreleased — v0.5.0-alpha (Developer Preview)

- Show the connected-device count above the chat composer and keep device approvals, progress and saved results in the conversation. Add a standalone Devices monitor preview with simulated connection controls and Go telemetry.

- Add opt-in simulated device-job cancellation, monotonic deadlines, persisted unconfirmed outcomes, and session-bound PNG artifact references. Real hardware and chat wiring remain separate qualification steps.

- Record execution breakpoints and let API clients undo the latest task. Undo preserves the original history and checks the conversation revision again after file restore approval. Desktop controls are not included.
- Capture and deduplicate automatic text snapshots without evicting manual checkpoints. Checkpoint capture also works before the first Git commit.
- Enable checkpoint restore on Windows when handle-based replacement is available. Check the opened workspace identity, reject junctions and symlinks, and keep restore unavailable when the native bindings cannot be used.
- Keep the prepared conversation prefix byte-identical between turns so a provider's prompt cache can read it, including on Claude where the cache breakpoint that covers earlier replies was missing. Older turns are summarised at checkpoints instead of on every turn, and a request replays 3 to 5 recent turns instead of exactly 3.
- Make document retrieval match a question instead of a keyword list: drop function words, split identifiers such as `AgentLoop`, fall back from an all-term match to any-term and then to a full-project substring search served by a trigram index, and query Chinese as bigrams so a sentence can match mid-line. Words in Cyrillic, Arabic and other scripts stay searchable, and a Chinese match is no longer lost when the document falls past the scanned chunks. Recall@5 on a 15-question corpus rises from 3 to 15.
- Split indexed documents at their structure: Python files at class and function definitions, Markdown at headings, modules without either at overlapping line boundaries. Each citation now names the symbol or heading it came from. The extension schema moves to version 2 and an existing database upgrades in place.
- Add an optional embedding back end for document retrieval, fused with the keyword ranking so a document that uses different words can still be found. No back end ships: without one, retrieval and every citation score are exactly as before.
- Estimate Chinese, Japanese and Korean text at up to 1.5 characters per token in the optional cloud input guard. The guard also honors stricter user settings.
- Add project memory candidates: a proposed fact stays invisible to the prompt until someone approves it, near-duplicates are flagged instead of duplicated, and an approved fact is stored with `source=extracted`. Facts injected into a request are now the ones relevant to the question instead of the newest 100.
- Let a summarizer rewrite a conversation checkpoint into the four slots a later prompt can reuse (goal, verified facts, decisions, open questions), after the turn rather than during context assembly. Without a summarizer the summary stays extractive and nothing changes.

- Update the pinned OpenTelemetry API to 1.45.2 and Node HTTP adapter to 2.1.6 for denial-of-service and request-path security fixes.
- Keep backend exception text out of desktop audio errors while preserving device-selection guidance.
- Make fake Harness protocol tests independent of runner sandbox capabilities; required production isolation still refuses unsupported boundaries.
- Consolidate the production desktop with project/recent navigation, preserved Activity & usage, Jobs/Handoffs, inspector panels and local appearance preferences.
- Add durable conversation/project history, search/export and bounded Custom restart continuation; Harness restart history remains read-only.
- Add service-owned Custom access modes, explicit project memory and opt-in lexical document retrieval.
- Add conditional local Windows PTY integration and Git text checkpoints.
- Disable checkpoint restoration on Windows at the service/write boundary pending directory-handle safety; retain creation/list/preview and show the restriction in the desktop.
- Refresh user/developer documentation and distinguish current capabilities from historical release/qualification evidence.

- Add temporary SSH connections, read-only monitoring and separately selected, policy-gated Custom SSH commands; remote workspaces and remote PTY remain unavailable.
- Offer Piper or Kokoro during Windows setup; verify the installed runtime/model before automatic Piper activation and rebind managed Piper safely during repair/upgrade.
- Fix deeply nested Windows installer extraction and retain system/profile launch variables required by OpenSSH.
- Update the illustrated manual and essential English, Chinese and Spanish guides for the draft installer.
- Keep Harness available after repair and upgrade, and reject incomplete Windows installers.
- Prevent repeated streamed voice replies and reset timing correctly for follow-up recordings.
- Preserve unsaved API keys on status refresh and wait for credential saves before leaving setup.
