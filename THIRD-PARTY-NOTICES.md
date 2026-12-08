# Third-Party Notices And Licenses

## Inline approval presentation (December 7, 2026)

The Flutter approval card follows the visual structure of DeepSeek Harness
`packages/client/ui-approval/src/client/ApprovalPanel.tsx` and
`ApprovalPanel.module.css`: amber waiting strip, review body and right-aligned
Reject / Allow once actions. React and CSS were reimplemented using Odessy's
Flutter widgets; no DSH runtime or frontend dependency was added.

DeepSeek Harness is Copyright (c) 2026 DeepSeek, MIT licensed. The complete
upstream license is retained in `THIRD-PARTY-LICENSES/deepseek-harness-inline-approval.txt`.

## Optional Piper setup downloads (November 18, 2026)

The optional speech setup downloads unmodified Piper `piper-tts` 1.3.0 directly
from PyPI after consent. Its metadata declares **GPL-3.0-or-later**; the wheel's
license files remain installed with the package. Piper is executed as a separate
CLI process. Neither this separation nor direct downloading establishes legal
clearance for a combined distribution; publishers must review their obligations.
The installer payload contains the download manifest, not the Piper wheel or
voice weights.

The pinned English `en_US-ljspeech-medium` voice comes from `rhasspy/piper-voices`
at revision `0ca208afc2a2ee102b1e961e72e0a7e4907be3d0`. That repository's root
README declares MIT; the individual model card identifies LJ Speech and
public-domain source audio. Setup retains both metadata files alongside the
ONNX model and JSON. Dataset terms alone do not establish model-weight rights.
Exact upstream URLs, sizes and digests are in
[`voice-artifacts.json`](src/odessy/setup/voice-artifacts.json).

## Secure model credentials (October 29, 2026)

The desktop/UI extra uses Python `keyring>=25.0,<26`; qualification resolved
keyring 25.7.0 (MIT). Native Windows storage also uses pywin32-ctypes; Linux
Secret Service resolves its platform-specific dependencies during packaging.
Keep the exact resolved wheels' license texts and transitive notices in each
distributed runtime. Source/API inspiration from DeepSeek Harness does not make
its plaintext file store an encrypted vault; Odessy's storage uses native OS
credential services instead. No Harness credential implementation was copied.

The verification inventory records wheel versions and SHA-256 hashes; it is not
a redistribution approval for unbuilt Linux/macOS artifacts.

## Windows shipping payload wheels (November 11, 2026)

The Windows setup payload ships a closed wheel set: the pinned CPython 3.12
runtime dependencies, the Odessy wheel and the keyring/keyring-adjacent desktop
closure (42 wheels for the current release). The exact set, with each wheel's
SHA-256, license and the metadata field it came from, is
[`installer/releases/windows-x64-py312/wheel-licenses.json`](installer/releases/windows-x64-py312/wheel-licenses.json).
A release must regenerate that file from the wheelhouse it is about to package.

Resolved metadata gaps: `backports.tarfile` 1.2.0 and `jaraco.classes` 3.4.0
publish only the OSI classifier `License :: OSI Approved :: MIT License` (no SPDX
`License-Expression` or `License` field on PyPI). Both wheels ship the MIT
permission text as `*.dist-info/LICENSE` (1 023 bytes, SHA-256
`86da0f01aeae46348a3c3d465195dc1ceccde79f79e87769a64b8da04b2a4741`) and their
PyPI wheel digests match the packaged files. They are MIT; the audit resolves the
classifier instead of reporting an unknown license.

Required notices are retained by shipping the wheels unmodified: every wheel
carries its own license files in `*.dist-info`, the payload carries the CPython
`LICENSE`, the Harness runtime component carries its `LICENSE` and
`THIRD_PARTY_NOTICES.md`, and the payload root carries this file and the
repository `LICENSE`. Distributing the payload is a publisher decision: the
inventory is factual, and accepting the resulting license set remains the
owner's call.

## Runtime libraries and model assets (October 23, 2026)

See the [third-party license inventory](docs/reference/third-party-licenses.md)
for voice, wake detection, local models, Python/Node/Rust dependencies and external
tools. Code licenses and weight licenses are separate. In particular: openWakeWord
code is Apache-2.0, pretrained Hey Jarvis weights are CC-BY-NC-SA-4.0, Kokoro weights
are Apache-2.0, kokoro-onnx is MIT, and Whisper code/weights and whisper.cpp are MIT.
The default phonemizer/eSpeak NG path includes GPL-3.0-or-later components.
LFM and Gemma use their own model terms, not Odessy's Apache-2.0 license.
This inventory does not replace a release bundle's exact transitive notices.

The following historical adaptation notices remain unchanged.

Odessy includes original code plus selected tool-handler and process-confinement code and implementation patterns adapted from permissively licensed open-source references. Odessy's runtime architecture, authority model, Python policy layer, confirmation boundary, and MCP integration remain project-specific.

Full upstream license texts are included in:

- `THIRD-PARTY-LICENSES/OpenClaw-MIT.txt`
- `THIRD-PARTY-LICENSES/NemoClaw-Apache-2.0.txt`
- `THIRD-PARTY-LICENSES/DeepSeek-Harness-MIT.txt`

## OpenClaw

Source: https://github.com/openclaw/openclaw

License: MIT

Copyright notice retained from upstream:

```text
Copyright (c) 2026 OpenClaw Foundation
```

License text included at:

```text
THIRD-PARTY-LICENSES/OpenClaw-MIT.txt
```

Adapted source files:

- `src/agents/sessions/tools/read.ts`
- `src/agents/sessions/tools/ls.ts`
- `src/agents/sessions/tools/find.ts`
- `src/agents/sessions/tools/grep.ts`
- `src/agents/sessions/tools/path-utils.ts`
- `src/agents/sessions/tools/truncate.ts`
- `src/agents/sessions/tools/tool-contracts.ts`

Changes made for Odessy:

- Adapted selected tool-handler code and implementation patterns for Odessy's local MCP tool server.
- Renamed capabilities to Odessy's MCP tool names.
- Removed UI rendering, media handling, session manager dependencies, and write/edit behavior.
- Routed execution through Odessy's Node MCP tool server and workspace guard.
- Preserved the read-only project-inspection behavior and structured-output style.

## NemoClaw

Source: https://github.com/NVIDIA/NemoClaw

License: Apache-2.0

License text included at:

```text
THIRD-PARTY-LICENSES/NemoClaw-Apache-2.0.txt
```

Adapted source files:

- `tools/advisors/repo-read-only-tools.mts`
- `tools/advisors/git.mts`
- `nemoclaw/src/security/safe-resolve-path.ts`

Changes made for Odessy:

- Adapted selected code and implementation patterns for Odessy's local single-workspace read-only tool server.
- Adapted repo-confined path checks to a local single-workspace MCP server.
- Adapted fixed-argv Git command style for local read-only Git tools.
- Removed NemoClaw sandbox lifecycle, gateway, Docker/OpenShell, and multi-agent assumptions.
- Modified files are documented in `docs/step-6-import-audit.md`.

## Hermes

Source: https://github.com/NousResearch/hermes-agent

License: MIT

Reference files:

- `model_tools.py`
- `agent/tool_executor.py`
- `agent/tool_guardrails.py`
- `agent/file_safety.py`

Use in Odessy:

- Architecture and guardrail patterns only.
- No direct code copied in Step 6.

Because Hermes was used as an architectural reference only, no Hermes license text is required for copied code in Step 6. If future Odessy work copies or closely adapts Hermes code, this notice file must be updated and the relevant license text must be included.

## DeepSeek Harness (dsh)

Source: https://github.com/deepseek-ai/deepseek-harness

Upstream repository: `deepseek-ai/deepseek-harness`

License: MIT

Copyright notice retained from upstream:

```text
Copyright (c) 2026 DeepSeek
```

License text included at:

```text
THIRD-PARTY-LICENSES/DeepSeek-Harness-MIT.txt
```

Adapted source files:

- `packages/sandbox/sandbox/src/roots.ts`
- `packages/sandbox/sandbox/src/diagnostics.ts`
- `packages/sandbox/sandbox/src/escalation.ts`
- `packages/sandbox/sandbox/src/index.ts`
- `packages/sandbox/sandbox-local/src/profiles.ts`
- `packages/sandbox/sandbox-local/src/index.ts`
- `packages/sandbox/sandbox-policy/src/index.ts`
- `packages/sandbox/sandbox-windows-acl/src/acl.ts`
- `packages/sandbox/sandbox-windows-acl/src/ffi.ts`
- `packages/sandbox/sandbox-windows-acl/src/grant.ts`
- `packages/sandbox/sandbox-windows-acl/src/index.ts`
- `packages/sandbox/sandbox-windows-acl/src/path-boundary.ts`
- `packages/sandbox/sandbox-windows-acl/src/runner.ts`
- `packages/sandbox/sandbox-windows-acl/src/spawn.ts`
- `packages/sandbox/sandbox-windows-acl/src/token.ts`
- `packages/sandbox/sandbox-windows-acl/src/win32-abi.ts`
- `packages/sandbox/sandbox-windows-acl/src/workspace-sid.ts`
- `packages/subprocess/win32-process/src/abi.ts`
- `packages/subprocess/win32-process/src/control-stdio.ts`
- `packages/subprocess/win32-process/src/errors.ts`
- `packages/subprocess/win32-process/src/ffi.ts`
- `packages/subprocess/win32-process/src/index.ts`
- `packages/subprocess/win32-process/src/koffi.ts`
- `packages/subprocess/win32-process/src/process.ts`
- `packages/util/lazy-require/src/index.ts`

Changes made for Odessy:

- Moved the same-world process-confinement contract and its backends into Odessy as
  project-owned infrastructure. There is no runtime dependency on dsh or on Cordis.
- Reimplemented the Cordis `Service` base as a Python protocol and a TypeScript interface.
- Replaced dsh's static per-platform runner table with capability-driven runtime discovery.
- Removed dsh session, invariant, and config-schema integration; Odessy has no session model.
- Removed the `dsh-subprocess/control` file-descriptor feature from the Windows runner;
  Odessy owns its own process timeout and termination.
- Removed dsh's `tsx` source-launch fallback for the Windows runner; Odessy ships built output.
- Kept the backend denial dialects, runner-failure rules, and the Windows ACL restricted-token
  implementation behaviourally unchanged.

Per-file verdicts, line counts, and the reasoning for each decision are recorded in
`docs/execution/PORT-MANIFEST.md`.
# Interactive terminal helper

The optional local interactive terminal uses node-pty 1.1.0 (MIT) and
node-addon-api 7.1.1 (MIT). Exact registry integrity and Windows native SHA-256
values are recorded in `tools/src/agent_basics_terminal/dependency-receipt.json`.
Their upstream LICENSE files must accompany the packaged node_modules trees.
The Odessy-owned helper is separate from these dependencies.
