# Combined simulated device workflow

Branch: `feat/device-simulation-integration`. Base: `a4c2c17`.

The chat adapter now admits approved operations into the persistent job service.
Atlas and Nova share that service for status checks, cancellation, timeout,
disconnect outcomes, and fixture PNG results. The preview uses
`device-jobs.sqlite` inside its supplied state directory.

Run the preview with the commands in [the status walkthrough](device-status-workflow.md).
Ask `atlas status` or `nova image`, then approve the exact operation and device.
The preview delays results for two seconds so a running job can be inspected or
cancelled through the existing session-scoped device-job API.

Cancellation is a request until the original simulated device acknowledges it.
Disconnect or deadline expiry after dispatch produces `unconfirmed`; there is no
retry or device fallback. Chat Stop also preserves an unknown dispatched outcome.

Reopen a saved conversation through the existing conversation resume endpoint.
Custom/legacy continuation allocates a new session; the engine's durable-session
restore endpoint remains unsupported. Jobs retain their original session identity.
The new session may read historical job results and PNG bytes only when its
server-owned conversation identity matches the job's recorded conversation.
Historical jobs cannot be cancelled from that new session. Unrelated sessions
and closed sessions receive 404.

The new optional `conversation_id` in stored job JSON is backward compatible:
old rows default to no conversation binding and retain session-only access.
No submission or transport-report endpoint was added.

## Verification

The final focused run passed **101 tests** with no skips; the desktop contract
validator checked **112 settings**. The combined chat test passed: exact approval, Atlas status, cancellation
request and acknowledgement, disconnect and timeout after dispatch, Nova PNG,
saved chat, conversation reopen, identical PNG bytes, cross-session refusal,
and refusal to cancel an old job from the resumed session. It replaces the
optional cross-worktree bridge and requires no external checkout.

A broader run completed with **159 passed, 2 failed**. Failures were
`test_patch_collects_diff_without_touching_original_and_refuses_dirty_repo`
(Git fixture commit failed) and
`test_custom_subprocess_is_cancellable_and_preserves_partial_output`
(Windows subprocess cancellation timed out). Base comparison was not completed;
these results are not a clean-suite claim.

Flutter validation was attempted but did not return a result within the task
budget. No fresh native desktop acceptance, hardware, live provider, installed
application, or installer qualification is claimed. Hosted CI is left to the
maintainer.
