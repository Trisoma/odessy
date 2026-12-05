# Contributing to Odessy

**English** | [简体中文](docs/zh-CN/CONTRIBUTING.md) | [Español](docs/es/CONTRIBUTING.md)

**Developer Preview · v0.5.0-alpha**

Welcome aboard! ⛵ Follow [Getting started](docs/getting-started.md) if you need a running desktop. For a first PR, pick an open issue from the [roadmap](docs/ROADMAP.md), reproduce it, and run the relevant check below. You only need the tools for the part you’re changing.

[Check Python without a model key](#check-python-without-a-model-key) before you build the full desktop.

## Choose where to start

| Change | Start here | Folder | First check |
| --- | --- | --- | --- |
| Recorded Output [#72](https://github.com/Trisoma/odessy/issues/72) | [`workspace_inspector.dart`](apps/desktop/lib/features/workspaces/presentation/workspace_inspector.dart) | `apps/desktop` | `flutter test test/workspace_inspector_test.dart test/saved_chat_navigation_test.dart` |
| SSH connection status [#70](https://github.com/Trisoma/odessy/issues/70) | [Devices views](apps/desktop/lib/features/devices/presentation/) | `apps/desktop` | `flutter test test/ssh_connection_test.dart test/device_page_test.dart` |
| Piper detection [#69](https://github.com/Trisoma/odessy/issues/69) | [`setup/voice_assets.py`](src/odessy/setup/voice_assets.py) | Repo root | `python -m pytest tests/test_piper_provider.py tests/test_doctor.py -q` |
| Python application API | [`application/api.py`](src/odessy/application/api.py) | Repo root | `python -m pytest tests/test_application_api.py -q` |
| MCP tools | [`services/tool-server/src/`](services/tool-server/src/) | `services/tool-server` | `npm run typecheck` · `npm test` |
| Dart client | [`packages/odessy_client/`](packages/odessy_client/) | `packages/odessy_client` | `dart analyze` · `dart test` |
| Monitoring | [`services/monitoring/`](services/monitoring/) | `services/monitoring` | `go test ./... -count=1` |
| Pairing | [`native/odessy-link/`](native/odessy-link/) | `native/odessy-link` | `cargo test --locked` |

For TTS benchmarks, use the [benchmark guide](benchmark/tts/README.md) and [#71](https://github.com/Trisoma/odessy/issues/71).

Follow [development setup](#development-setup) before running the commands. For docs, check local links and images, verify edited commands, and preview Markdown in each affected language.

Small docs, test, CI and behavior-preserving refactor PRs are welcome. Explain what they fix, which behavior or required checks they preserve, and how you verified it. For a larger change, discuss the scope in an issue before writing code. Report vulnerabilities privately. [Security policy](SECURITY.md)

## Path to area ownership

Comment on the issue with your reproduction and scope. Start with one change and its check. After a few reviewed contributions, you can propose looking after an area’s docs, tests and bug triage. Agree on the scope and your availability with the maintainer. Repository access and maintainer roles require a separate decision.

Get maintainer review for policy and dispatch, credentials, host identity and pairing, installation ownership, and restore safety. The desktop and Dart client have local review rules for controllers and shared contracts. [Architecture](docs/ARCHITECTURE.md) · [Desktop instructions](apps/desktop/AGENTS.md) · [Dart client instructions](packages/odessy_client/AGENTS.md)

## Before opening an issue

Search existing issues and pull requests, including closed and merged ones, to
avoid duplicate work. Check the relevant source and [known limitations](LIMITATION.md)
for existing behavior and constraints. If a PR already addresses the problem,
consider helping review or improve it.

Keep each issue focused on one problem. For a bug report, include:

- The version or commit, operating system, architecture, and model backend.
- Steps to reproduce the problem, including the commands you ran.
- Expected and actual behavior, with redacted diagnostics where useful.

For a feature proposal, describe the use case, the desired behavior, and any
alternatives you considered. For larger work, comment on the issue before starting
so contributors can avoid overlapping efforts.

## Prepare a pull request

Target `develop` and keep the change small enough to review. Separate unrelated
fixes, formatting changes, and dependency updates.

Before requesting review:

- Explain the problem and how the change addresses it. Link related issues.
- Add or update tests for behavior changes. Never remove tests or weaken security
  assertions just to make checks pass. Use [LIMITATION.md](LIMITATION.md) to help
  determine whether the implementation or a test expectation needs correcting.
- Update documentation when setup, configuration, or user-visible behavior changes.
- List the exact checks you ran and their results, including failures, skipped
  checks, and any validation you could not perform.
- Remove secrets and private data from code, fixtures, logs, and screenshots.

## Changelog

For user-visible changes, add a short entry under **Unreleased** in
[CHANGELOG.md](CHANGELOG.md). Describe the effect on users; omit internal cleanup
and typo-only edits. Maintainers group entries under a version and release date
when preparing a release. Keep detailed qualification evidence and known
limitations in the release notes under `docs/releases/`.

## AI-assisted contributions

AI-assisted contributions are welcome; our team uses these tools too. Please
state in your PR when you used AI assistance and describe what you reviewed and
verified yourself. You remain responsible for understanding the submitted code,
checking its behavior, and confirming that you have the right to contribute it.

## Secrets and security

Never commit API keys, tokens, private recordings, or machine-specific credentials.
Redact sensitive values and personal information before sharing diagnostics.
If you discover a vulnerability, use the private reporting instructions in
[SECURITY.md](SECURITY.md).

## Development setup

For the full Windows desktop, follow [Getting started](docs/getting-started.md). If you only need a component test, use the relevant setup in this table.

### What the quickstart expects

| Component | Setup |
| --- | --- |
| Python | Python 3.10–3.13 in a virtual environment. From the repo root, run `python -m pip install -e ".[test,ui]"`. |
| MCP tool server | Node 22 (also used by Python integration checks) or 24. From `services/tool-server/`, run `npm ci --no-audit --no-fund` and `npm run build`. |
| Flutter and Dart | Flutter 3.47.7 stable and its Dart SDK. Run `flutter pub get` in `apps/desktop` or `dart pub get` in `packages/odessy_client`. |
| Monitoring | Use the Go version in [go.mod](services/monitoring/go.mod). |
| Pairing | Use stable Rust and Cargo. |

From the repository root, create and activate the Python environment in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux, create the environment with the same first command, then run `source .venv/bin/activate`. For the fake-model and CI-style checks below, point `ODESSY_CONFIG_FILE` at an empty file you create in a disposable checkout so they don’t load your real model settings.

```powershell
$env:ODESSY_CONFIG_FILE = "$PWD/.ci-no-config.env"
$env:PYTHONUTF8 = "1"
```

On Linux, set the same variables with `export ODESSY_CONFIG_FILE="$PWD/.ci-no-config.env"` and `export PYTHONUTF8=1`.

Install `pytest-xdist>=3.6,<4` if you use the parallel Python check below.

## Check Python without a model key

After [setting up Python](#development-setup), run this from the repo root with the development environment active and the empty configuration selected. You should see a reply starting with `The current time is`. This checks the Python CLI with a fake model.

```text
python -m odessy --fake-model "what time is it?"
```

## Run the desktop

Follow [Getting started](docs/getting-started.md) for the managed launch and a real-model walkthrough.

## Advanced component and API checks

The module CLI remains implemented for diagnostics, headless use and integration
tests. These manual-server commands are not required to use the managed desktop.
Everything below needs no paid provider, microphone or remote host. A deterministic
fake model checks component plumbing; it does not validate a real model, live
approval experience, speech or remote execution.

Start the backend (this prints the loopback address; the API needs a token):

```powershell
$env:ODESSY_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m odessy serve --fake-model
```

Start the desktop application in a second terminal:

```powershell
cd apps/desktop
flutter run -d windows
```

On Linux, generate a local token and start the server with:

```sh
export ODESSY_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m odessy serve --fake-model
```

Then run `flutter run -d linux` from `apps/desktop`. Use the generated token
when connecting the desktop app. Display it locally with `$env:ODESSY_API_TOKEN`
in PowerShell or `printf '%s\n' "$ODESSY_API_TOKEN"` on Linux before entering it
in the app. Keep it private. Generate a separate token on each machine.

Click the connection icon, enter the printed loopback address and the token, then
send `what time is it?`. The token stays in application memory; the backend never
prints it. Without `--fake-model`, the same steps use the configured real model
and its existing budget, which is what makes live-provider checks separate work.
Clear the quickstart override first (`unset ODESSY_CONFIG_FILE` on Linux or
`Remove-Item Env:ODESSY_CONFIG_FILE` in PowerShell), or point it at your personal
configuration. Otherwise the live run still uses `.ci-no-config.env`.

## Diagnose this workstation

```sh
python -m odessy doctor
python -m odessy doctor --voice
```

`doctor` names each failed or optional step with one fix next to it, for example a
model endpoint that is not answering, an unbuilt `services/tool-server/` directory, or the
optional speech/wake assets. `piper` gets named checks: a missing engine command,
`.onnx` voice model or `.onnx.json` companion is reported separately, and finding
the files still does not verify synthesis. Custom `module:factory` providers stay
unverified; use their controlled provider tests as well. A `[FAIL]` for the model endpoint is
expected before Ollama (or another endpoint) runs and does not block the fake-model
checks above. It does not download assets or perform a cloud inference, but it can
probe configured endpoints and list third-party tools. It is not a complete replica
of desktop session-only credentials or a physical audio acceptance test. Keep the
visible desktop error and selected configuration alongside its output.

## Run the relevant checks

Run the checks for the components you changed and include the exact commands and
results in your PR. State which checks you could not run and why.

### Python runtime

From the repository root:

```sh
python -m pytest -q -n 2 --dist loadfile --tb=short --durations=10
python -m odessy --help
python -m odessy --fake-model "what time is it?"
python -m odessy --fake-model "list ."
```

CI checks that the fake-model replies start with `The current time is ` and
`Directory entries: ` respectively, and that the directory reply includes
`pyproject.toml`. These are plumbing checks, not real-model acceptance.

### Node tool server

From `services/tool-server/`:

```sh
npm ci --no-audit --no-fund
npm run typecheck
npm test
```

### Rust transport and pairing

From `native/odessy-link/`:

```sh
cargo test --locked
cargo clippy --all-targets -- -D warnings
cargo build --locked
```

For paired integration, build Node and Rust first, set `ODESSY_LINK_E2E=1`
(PowerShell: `$env:ODESSY_LINK_E2E="1"`), then run at root:

```sh
python -m pytest -q tests/test_paired_transport.py tests/test_paired_integration.py tests/test_paired_agent.py tests/test_paired_host.py
```

### Remote computer monitoring (SSH)

Use the [SSH contributor path](src/odessy/ssh/README.md) for an existing alias →
test connection → first timestamped status → disconnect/reconnect. It includes
the one-laptop fixture commands, provider/lifecycle seam and troubleshooting.
Monitoring remains read-only. The separate Custom SSH execution selection exposes
`ssh.run` only after an explicit **Use for agent commands** action; each exact remote
command requires approval in every mode. It runs as the SSH account without a remote
sandbox. Harness SSH execution, remote file editing and remote PTY are unsupported.
See [the SSH command boundary](docs/setup/ssh-computers.md). Existing authenticated
paired hosts remain a separate supported transport.

### Live Linux confinement

These checks require bubblewrap, util-linux and usable
unprivileged user namespaces. See CI for runner-specific AppArmor setup. Set
`ODESSY_SANDBOX_LIVE=1`, then run at root:

```sh
python -m pytest -q tests/test_sandbox_live.py
```

From `services/tool-server/`, run `node --test dist/tests/sandbox-live.test.js`. The CI doctor
check is `python -m odessy doctor | tee doctor.txt; grep -q "read-only: bwrap (full; network cut, credentials hidden)" doctor.txt`
under Bash at root. These checks need a real Linux kernel; Windows is insufficient.

### Desktop and Dart client

From the repository root:

```sh
python scripts/check_desktop_contracts.py
python -m unittest discover -s tests -p test_desktop_settings_inventory.py -v
```

From `packages/odessy_client/`, with Flutter 3.47.7's Dart SDK:

```sh
dart pub get
dart format --output=none --set-exit-if-changed lib test
dart analyze
dart test
```

From `apps/desktop/`:

```sh
flutter pub get
dart format --output=none --set-exit-if-changed lib test
flutter analyze
flutter test
```

Hardware, physical audio, real-network pairing and live-provider checks are
separate acceptance work. State explicitly when they were not run.

## Contribution license

By submitting a contribution, you confirm that you have the right to submit it
and agree to license it under the project's [Apache-2.0 license](LICENSE).
