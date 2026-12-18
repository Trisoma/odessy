# Odessy desktop screenshots

## Current source preview

These views render the production Flutter widgets at `079b9d8` with fixture data. They show the interface used in the [camera and mount walkthrough](../devices/voice-control.md); no model request, SSH login, camera capture, or servo movement was performed for these images.

| Screen | Screenshot |
| --- | --- |
| New chat, Odyssey (dark) | [![New chat in Odyssey dark theme](current/chat-odyssey.png)](current/chat-odyssey.png) |
| New chat, Marble (light) | [![New chat in Marble light theme](current/chat-marble.png)](current/chat-marble.png) |
| New chat, Trojan | [![New chat in Trojan theme](current/chat-trojan.png)](current/chat-trojan.png) |
| Inline approval | [Dark](current/approval-dark.png) · [Trojan](current/approval-light.png) · [Narrow](current/approval-narrow.png) |
| Devices monitor | [Odyssey](current/devices-odyssey.png) · [Marble](current/devices-marble.png) · [SSH fixture overview](current/ssh-overview.png) · [SSH fixture details](current/ssh-details.png) |
| Camera and mount capabilities | [Shelf Camera fixture](current/camera-and-mount.png); calibrated motion unavailable |
| Settings | [Models and connections](current/models-and-connections.png) · [Piper speech output](current/text-to-speech.png) |

The [capture manifest](current/manifest.json) identifies the test, dimensions and SHA-256 of each current image. The earlier [device simulation](chat-device-controls/README.md) and [saved-chat/SSH fixture captures](ssh-history-inspector/README.md) document separate snapshots.

## v0.5.0-alpha archive

[Odessy main conversation in dark mode](conversation/main-dark.png)

## Conversation and history

| | |
|---|---|
| **Main conversation - light**<br>[![Main conversation - light](conversation/main-light.png)](conversation/main-light.png) | **Projects, nested chats and selection**<br>[![Projects, nested chats and selection](conversation/projects-and-recent.png)](conversation/projects-and-recent.png) |
| **Saved history and search**<br>[![Saved history and search](conversation/history.png)](conversation/history.png) | **Narrow conversation - dark**<br>[![Narrow conversation - dark](conversation/narrow-dark.png)](conversation/narrow-dark.png) |
| **Narrow conversation - light**<br>[![Narrow conversation - light](conversation/narrow-light.png)](conversation/narrow-light.png) |  |

## Navigation pages

| | |
|---|---|
| **Activity and usage**<br>[![Activity and usage](navigation/activity-and-usage.png)](navigation/activity-and-usage.png) | **Devices**<br>[![Devices](navigation/devices.png)](navigation/devices.png) |
| **Workspace configuration**<br>[![Workspace configuration](navigation/workspaces.png)](navigation/workspaces.png) | **Jobs**<br>[![Jobs](navigation/jobs.png)](navigation/jobs.png) |
| **Handoffs (retired; historical archive)**<br>[![Handoffs](navigation/handoffs.png)](navigation/handoffs.png) |  |

## Settings

| | |
|---|---|
| **General and appearance**<br>[![General and appearance](settings/general.png)](settings/general.png) | **Models and connections**<br>[![Models and connections](settings/models-and-connections.png)](settings/models-and-connections.png) |
| **Speech to text**<br>[![Speech to text](settings/speech-to-text.png)](settings/speech-to-text.png) | **Text to speech**<br>[![Text to speech](settings/text-to-speech.png)](settings/text-to-speech.png) |
| **Voice**<br>[![Voice](settings/voice.png)](settings/voice.png) | **Devices and tool access**<br>[![Devices and tool access](settings/devices-and-tool-access.png)](settings/devices-and-tool-access.png) |
| **Advanced**<br>[![Advanced](settings/advanced.png)](settings/advanced.png) | **Installation**<br>[![Installation](settings/installation.png)](settings/installation.png) |

Additional states: [local pairing controls](settings/local-pairing.png) and the [native Windows window](settings/native-window.png).

## Workspace and agent panels

| | |
|---|---|
| **Workspace inspector**<br>[![Workspace inspector](workspace/inspector.png)](workspace/inspector.png) | **Used context**<br>[![Used context](workspace/context.png)](workspace/context.png) |
| **Project memory**<br>[![Project memory](workspace/memory.png)](workspace/memory.png) | **Documents and citations**<br>[![Documents and citations](workspace/documents.png)](workspace/documents.png) |
| **Local terminal**<br>[![Local terminal](workspace/terminal.png)](workspace/terminal.png) | **Pending terminal approval**<br>[![Pending terminal approval](workspace/terminal-approval.png)](workspace/terminal-approval.png) |
| **Checkpoints - dark**<br>[![Checkpoints - dark](workspace/checkpoints-dark.png)](workspace/checkpoints-dark.png) | **Checkpoints - light**<br>[![Checkpoints - light](workspace/checkpoints-light.png)](workspace/checkpoints-light.png) |
| **Narrow tools layout**<br>[![Narrow tools layout](workspace/narrow-tools.png)](workspace/narrow-tools.png) |  |

## Archive provenance

These are actual rendered production screens, not generated mockups. Connected captures use the real authenticated local Python service with explicitly deterministic model replies and an isolated laptop workspace. No paid provider, microphone or remote device is required. Unavailable/empty states are shown honestly; screenshots do not claim live hardware, real-provider or human acceptance. The separately labeled native window capture is disconnected.

The main entry point is `apps/desktop/lib/main.dart` / `OdessyApp`. The standalone UI demo is not used. Tools/installation are in Settings; Activity & usage remains a navigation page, while detailed activity diagnostics belong in inspector Output.

See [the source/artifact/screenshot manifest](verification/manifest.json) and [capture instructions](verification/README.md). The recorded gallery capture regression passed on its captured snapshot. The manifest predates later merge/review fixes; these images are a design reference, not proof of final merged-source or package qualification. This folder keeps the screen-organized set.
