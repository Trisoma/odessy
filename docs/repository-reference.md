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
| [`services/tool-server/`](../services/tool-server/) | Node MCP tools. |
| [`services/monitoring/`](../services/monitoring/) | Go monitoring service. |
| [`native/odessy-link/`](../native/odessy-link/) | Rust peer identity and transport. |
| [`config/`](../config/) and [`contracts/`](../contracts/) | Committed configuration defaults and interface contracts. |
| [`tests/`](../tests/), [`apps/desktop/test/`](../apps/desktop/test/) and [`scripts/`](../scripts/) | Python tests, Flutter tests and repository checks. |

## Source setup and tests

Follow the [Windows source setup](getting-started.md) to install dependencies and run the desktop with its managed service. The Python package requires **3.10 or later** ([manifest](../pyproject.toml)). Windows Python CI covers **3.12 and 3.13** with **Node.js 22** ([workflow](../.github/workflows/ci.yml)); desktop CI uses **Flutter 3.47.7 stable** and **Python 3.12** ([workflow](../.github/workflows/desktop-preview.yml)). The desktop package declares **Dart 3.4 or later, below 4.0** ([manifest](../apps/desktop/pubspec.yaml)). The optional monitoring service declares **Go 1.25** ([manifest](../services/monitoring/go.mod)).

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

These variables are used in the desktop and API walkthroughs. The [runtime environment reference](runtime-environment.md) lists the public CLI settings and feature-specific inputs. The CLI config loader preserves existing process values; it then reads `~/.config/odessy/odessy.env` and `config/odessy.env`, in that order. An explicit `ODESSY_CONFIG_FILE` replaces those two files. The managed desktop supplies its own source profile. See the [loader](../src/odessy/config/config_file.py), [runtime setting declarations](../src/odessy/config/schema.py) and [committed defaults](../config/odessy.env).

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `ODESSY_CONFIG_FILE` | No | User config, then committed config; managed source launch sets `build/local-desktop/state/odessy.env` | Load one explicit environment file instead of the usual pair. |
| `ODESSY_API_TOKEN` | Yes for manual `serve`; supplied by the owner for managed startup | Unset for manual `serve` | Bearer token for local HTTP calls. |
| `ODESSY_MONITOR_BIN` | Only when the SSH monitor cannot be found automatically | Checks `odessy-monitor` on `PATH`, then known build or payload paths | Select the SSH monitoring executable. |
| `ODESSY_PIPER_EN_MODEL` | Only to configure a separate English Piper model | Empty; Piper can use its primary configured model | Path to the English ONNX voice. |
| `ODESSY_PIPER_ZH_MODEL` | To speak Mandarin Chinese with Piper in this preview | Empty | Path to the Mandarin ONNX voice. |
| `ODESSY_PIPER_ES_MODEL` | To speak Spanish with Piper in this preview | Empty | Path to the Spanish ONNX voice. |
| `ODESSY_MULTILINGUAL_TEST_ASSETS` | Only for the real-runtime multilingual fixture | Unset; the fixture is skipped | Directory containing the speech binaries and models used by that test. |

The source launch passes five **Dart defines**, not process environment variables. `ODESSY_LOCAL_DESKTOP` defaults to `false`. The source launch sets `ODESSY_DESKTOP_ROOT` and `ODESSY_DESKTOP_PYTHON` for the coordinator and `ODESSY_SETUP_ROOT` and `ODESSY_SETUP_PYTHON` for setup; all four string defines default to empty. See [desktop entry](../apps/desktop/lib/main.dart), [local desktop application](../apps/desktop/lib/app/setup/local_desktop_application.dart), and [setup backend](../apps/desktop/lib/app/setup/local_setup_backend.dart).

## Core interfaces

The Python service checks a bearer token before dispatching any route below. The unauthenticated `GET /` is the diagnostic page. Device jobs are scoped to their owning session or saved conversation; a mismatched ID does not return a different device's results.

| Method | Path | Auth | Request → response |
| --- | --- | --- | --- |
| `GET` | `/v1/ssh/hardware` | Bearer | No body → `devices` array. Each enabled device includes `id`, `host_id`, `alias`, `capabilities` and `motion_ready`. |
| `POST` | `/v1/ssh/hardware` | Bearer | JSON `host_id` and `confirmed: true` → updated device inventory. |
| `PATCH` | `/v1/ssh/hardware/{device_id}` | Bearer | JSON `alias` → updated device inventory. |
| `DELETE` | `/v1/ssh/hardware/{device_id}` | Bearer | No body → updated inventory after revocation. |
| `GET` | `/v1/sessions/{sid}/device-jobs` | Bearer | No body → `jobs` array for the live session. |
| `GET` | `/v1/sessions/{sid}/device-jobs/{job_id}` | Bearer | No body → one job. |
| `POST` | `/v1/sessions/{sid}/device-jobs/{job_id}/cancel` | Bearer | No body → job record, including its current `state` and `cancel_requested`. |
| `GET` | `/v1/sessions/{sid}/device-jobs/{job_id}/artifacts/{artifact_id}` | Bearer | No body → image bytes with their recorded media type. |
| `GET` | `/v1/conversations/{cid}/device-jobs` | Bearer | No body → `jobs` array for the saved conversation. |
| `GET` | `/v1/conversations/{cid}/device-jobs/{job_id}/artifacts/{artifact_id}` | Bearer | No body → saved image bytes with their recorded media type. |

The image response sets `Cache-Control: no-store`. The nested `artifact` object includes `artifact_id`, `job_id`, `media_type`, and `byte_size`.

A job includes `id`, `session_id`, `device_id`, `alias`, `generation`, `operation`, `state`, `result`, `cancel_requested`, `dispatched`, `reason`, `artifact`, `conversation_id`, and `turn_id`. The API returns `queued`, `running`, `completed`, `failed`, `cancelled`, or `unconfirmed`. An `unconfirmed` result means Odessy cannot establish the outcome after dispatch. Check the device before sending another request.

Sources: [authentication](../src/odessy/application/api.py), [SSH hardware routes](../src/odessy/application/ssh_connections.py), [hardware inventory](../src/odessy/devices/hardware.py), [job routes](../src/odessy/devices/job_routes.py), and [job model](../src/odessy/devices/jobs.py). See the [desktop contract](ui/api-contract.md) for the conversation and approval routes.
