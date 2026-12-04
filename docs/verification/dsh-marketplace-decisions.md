# DSH marketplace implementation decisions

Base: `design/v051-desktop-preview` at `f6692a3d7111779fd53aad856f0c6c468888ea2a`.
Branch: `codex/dsh-plugin-marketplace`. Supplied DSH is a source archive declaring
0.1.6-alpha.1 with no marketplace UI/catalog. apps/cli/src/plugin.ts forwards
installation to pnpm then reconciles dsh.bundle packages into dsh.profile.bundles.
Odessy pins 0.2.1-rc.2. The archive remains untouched.

Declared before implementation:

- Live catalog: public npm search for DSH plugins. MIT dsh-plugin-marketplace
  0.5.11 uses GitHub topic:dsh-plugin search, README details, npm bundle detection,
  explicit installation and restart guidance. Adapt its bundle detection and
  inventory semantics; React/settings-channel code cannot execute in Flutter.
- First milestone installs the reviewed dependency-free calculator bundle only.
  Other plugins remain browsable, not implicitly compatible. Browser services,
  scripts, dependencies and runtime requirements must be qualified separately.
- Download only after Install; verify fixed SHA-512, bound archive size, reject
  links/traversal, retain licenses. Stage without replacing existing packages.
- Check composition with the pinned executable in an isolated home. Commit only
  the profile manifest atomically. Failed installs leave that manifest unchanged.
- Disable only removes the selected managed bundle from the active layer list.
  Keep package files for running sessions. New sessions load the new list.
  Never modify the built-in bridge or the narrow/sandbox overlays.
- Installer is explicitly out of scope. No installed qualification is claimed.

## Current implementation and verification (December 5, 2026)

Discover now reads the published Open Plugin Market format-1 index at
`https://dshopen.org/index.json`, preserving publisher order. Only public-npm
entries are displayed; Git sources and alternate registries are not installed.
Exact npm package lookup remains available, including the reviewed calculator
which is not listed in this particular index. Catalog failure falls back to npm
metadata search. Neither route downloads plugin archives or executes code.
Index titles are publisher metadata, not compatibility endorsements.

The official current DSH marketplace source was also inspected at upstream tree
`841f76d3c51966375ebed9b25512ebce4ac02079`:

- `packages/boot/plugin-market/src/index.ts`: fetch/validate indexes, annotate
  installed state and compatibility, and select version install targets.
- `packages/client/ui-plugin-market/src/client/market-store.ts`: source selection,
  query state, detail requests and refreshing installed state.
- `packages/client/ui-plugin-market/src/client/PluginDetailSection.tsx`: details
  rendering through the DSH frontend service graph.
- `docs/user/guide/plugin-market.md`: DSH ships no default index; sources belong
  to profiles, and installation requires confirmation.

These files clarify the flow; their React/Cordis code is not copied into Flutter.
Odessy's Python format-1 projection and Flutter presentation are adaptations.
The local older source remains the profile-reconciliation reference. MIT notices
for the local DSH reference and community marketplace adaptation are included in
Python package data. No installer files were changed.

The first installable bundle remains `@qqiqiq/dsh-calculator@1.2.0`, fixed to its
reviewed SHA-512 archive. This preview is not a general-purpose dependency
installer. Browser panels, scripts, dependencies, and other runtime versions
remain explicitly unqualified. Details explain the exact unsupported surface.

A runtime integration gap was found during real execution: the calculator
executed successfully, but the Harness adapter rejected its native tool event
when settling the turn. The adapter now accepts only `calculate` from an enabled,
file-verified marketplace record **and** the runtime's observed startup roster.
Unknown tools and unbound permission requests retain the existing refusal path.
A fresh session after disabling has no permitted native calculator tool.

Observed checks:

- 55 marketplace and Harness streaming tests passed, including catalog read-only
  behavior, bridge preservation, archive rejection and installation tampering.
- 8 Plugins widget tests passed, including light/dark themes, 390/760/1280 widths,
  enlarged text and explicit confirmation/cancellation.
- Earlier client suite: 79 passed, 2 integration checks skipped.
- Earlier backend/profile/wheel checks: 65 passed.
- Windows debug preview built successfully; this is not installed-app qualification.
- Real pinned DSH 0.2.1-rc.2 execution through the isolated loopback API produced
  a settled assistant transcript: `137*29 = 3973`. After explicit Disable, a new
  session reported that the native calculate plugin was unavailable. The bridge
  tools remained in the provider roster.

The model in this acceptance setup is a deterministic local OpenAI-compatible
fixture. The plugin archive, calculator execution, DSH executable, application
service and transport are real. No paid provider success is claimed. Connected
Flutter and visible desktop acceptance must be recorded separately; API results
alone do not prove the full desktop acceptance requirement.

Final connected Flutter check passed: the production shell browsed the real
package metadata, confirmed installation, opened a fresh chat, rendered `3973`,
confirmed Disable, and rendered the unavailable-tool response in a distinct
fresh session. It used the isolated loopback fixture described above, not a
paid provider. The widget test cleans up its HTTP client and outstanding timers.
The focused backend run passed 55 tests and desktop contracts validated 112
settings. Visible Windows interaction is still a separate qualification step;
the connected widget test does not substitute for a human desktop walkthrough.

## Final regression receipt — 2026-12-05

- Full desktop suite (`--concurrency=1`): 726 passed, 16 skipped, one failure.
  The failure was the existing instance-guard subprocess test: `dart.exe` was
  missing from PATH. The same test passed when rerun with the cached Dart SDK
  directory on PATH. No instance-guard production or test code was changed.
  This is a full-run failure plus a corrected-environment targeted pass, not a
  claim of a fresh all-green full-suite rerun.
- Final focused marketplace backend run: 16 passed (including staged-runtime
  rejection leaving the existing active manifest byte-identical).
- Flutter static analysis: no issues found. Final Windows debug build succeeded.
- Desktop contracts: 112 settings validated. `git diff --check` passed.
- Read-only demo API rechecked: real Open Plugin Market source, 40 entries.
- The Windows preview and its isolated local service are intentionally left
  running for review. No visible Windows click-through is claimed. This remains
  the explicit acceptance gap; the connected Flutter lifecycle passed as above.
- Final combined backend rerun: **56 passed** (marketplace plus Harness streaming),
  with one dependency deprecation warning, after the final comment-only cleanup.
- Real-metadata Plugins widget captures rendered successfully in light and dark
  themes; these are widget renders, not screenshots proving a Windows walkthrough.
