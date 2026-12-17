# Repository reference

## Layout

| Path | Responsibility |
| --- | --- |
| [`apps/desktop/`](../apps/desktop/) | Flutter desktop. [`lib/main.dart`](../apps/desktop/lib/main.dart) selects the launch mode. |
| [`packages/odessy_client/`](../packages/odessy_client/) | Dart client for the loopback service and its event stream. |
| [`src/odessy/application/`](../src/odessy/application/) | HTTP application, sessions, conversation storage, approvals, voice and SSH connections. |
| [`src/odessy/runtime/`](../src/odessy/runtime/) and [`runtime_backends/`](../src/odessy/runtime_backends/) | Agent loop and runtime adapters. |
| [`src/odessy/authority/`](../src/odessy/authority/) and [`execution/`](../src/odessy/execution/) | Tool policy, approval binding and execution providers. |
| [`src/odessy/devices/`](../src/odessy/devices/), [`ssh/`](../src/odessy/ssh/) and [`voice/`](../src/odessy/voice/) | Device tools and jobs, SSH support, and speech input/output. |
| [`models/`](../src/odessy/models/) and [`tools/`](../src/odessy/tools/) | Model adapters, schemas and guarded tool clients. |
| [`collaboration/`](../src/odessy/collaboration/), [`config/`](../src/odessy/config/) and [`setup/`](../src/odessy/setup/) | Collaboration jobs, CLI configuration, and installation and maintenance. |
| [`services/tool-server/`](../services/tool-server/) | Node MCP tools. |
| [`services/monitoring/`](../services/monitoring/) | Go monitoring service. |
| [`native/odessy-link/`](../native/odessy-link/) | Rust peer identity and transport. |
| [`config/`](../config/) and [`contracts/`](../contracts/) | Committed configuration defaults and interface contracts. |
| [`tests/`](../tests/), [`apps/desktop/test/`](../apps/desktop/test/) and [`scripts/`](../scripts/) | Python tests, Flutter tests and repository checks. |

## Source setup and tests

Follow the [Windows source setup](getting-started.md) to run the desktop with its managed service. For supported versions, use the [Python manifest](../pyproject.toml), [Dart manifest](../apps/desktop/pubspec.yaml), [Go module](../services/monitoring/go.mod), and [Python](../.github/workflows/ci.yml) and [desktop](../.github/workflows/desktop-preview.yml) CI workflows.

Run the following from the checkout root after installing the source dependencies:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_voice_device_control.py tests/test_multilingual_voice.py
& .\.venv\Scripts\python.exe scripts/check_desktop_contracts.py --check
Push-Location apps/desktop
flutter pub get
flutter test test/ssh_connected_device_test.dart test/chat_device_controls_test.dart
Pop-Location
```

The service opens and migrates the conversation database during startup; the context, memory and retrieval extensions initialize when their services are composed. See the [conversation store](../src/odessy/application/conversations/store.py) and [context composition](../src/odessy/application/context/composition.py). For the optional coding-agent worker over stdio, follow the separate [worker setup](coding-agent-worker.md).

For a separate loopback API with deterministic model replies, follow the [fake-model service check](../CONTRIBUTING.md#advanced-component-and-api-checks). `python -m odessy serve --fake-model` defaults to `127.0.0.1:8765`; it rejects non-loopback addresses and requires `ODESSY_API_TOKEN`. The desktop-managed launch uses its own service credentials and does not require you to set this variable.

## Environment variables

Use the [runtime environment reference](runtime-environment.md) for individual settings. The [CLI config loader](../src/odessy/config/config_file.py) preserves existing process values and then reads `~/.config/odessy/odessy.env` before `config/odessy.env`. `ODESSY_CONFIG_FILE` replaces both files. The managed source launcher supplies its own `build/local-desktop/state/odessy.env`.

The source launch passes five **Dart defines**, not process environment variables. `ODESSY_LOCAL_DESKTOP` defaults to `false`. The source launch sets `ODESSY_DESKTOP_ROOT` and `ODESSY_DESKTOP_PYTHON` for the coordinator and `ODESSY_SETUP_ROOT` and `ODESSY_SETUP_PYTHON` for setup; all four string defines default to empty. See [desktop entry](../apps/desktop/lib/main.dart), [local desktop application](../apps/desktop/lib/app/setup/local_desktop_application.dart), and [setup backend](../apps/desktop/lib/app/setup/local_setup_backend.dart).

## Core interfaces

Use the [desktop API contract](ui/api-contract.md) for authenticated routes, hardware access and device-job ownership. The unauthenticated `GET /` is a diagnostic page, not the coordinator API.
