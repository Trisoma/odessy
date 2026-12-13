# Runtime environment variables

This reference covers the public settings declared in the [CLI schema](../src/odessy/config/schema.py), plus the model credentials and feature-specific inputs used by the desktop workflows. Installer-owned variables in the schema are set by the installer or launch code. Set values in the process or use the [configuration loader](repository-reference.md#environment-variables). The defaults below describe the runtime or, where stated, the values in [`config/odessy.env`](../config/odessy.env).

## Deployment and monitoring

Sources: [deployment](../src/odessy/config/deployment.py), [execution configuration](../src/odessy/config/sandbox.py), [model selection](../src/odessy/cli.py) and [monitor settings](../src/odessy/monitoring/settings.py).

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `ODESSY_DEPLOYMENT` | No | `single`; `split` when a remote tool URL or paired host is configured | Choose single-host or split execution. |
| `ODESSY_LOCAL_OS` | No | OS detected by Python | Override local command OS hints. |
| `ODESSY_LAPTOP_OS` | No | Unset | Set the remote laptop OS hint in split deployment. |
| `ODESSY_TOOL_SERVER_URL` | For a URL-based split deployment without a paired host | Unset | Set the remote MCP tool-server URL. |
| `ODESSY_TOOL_SERVER_TOKEN` | If the selected tool server requires a bearer token | Unset | Authenticate the MCP connection. |
| `ODESSY_MCP_SERVER_URLS` | No | Unset | Supply a comma-separated list of remote MCP URLs. |
| `ODESSY_PAIRED_HOST` | Only when selecting a paired host | Unset | Select the configured paired execution host in split mode. |
| `ODESSY_ISOLATION` | No | Target or global sandbox policy; otherwise `auto` | Override the execution isolation requirement. |
| `ODESSY_SANDBOX_FILE` | No | `~/.config/odessy/sandbox.toml` | Read sandbox settings from a different file. |
| `ODESSY_MONITORING` | No | `off`; configured SSH monitoring can also enable monitoring | Enable optional monitoring. |
| `ODESSY_MONITOR_LOCAL` | No | `off` | Allow local telemetry. |
| `ODESSY_MONITOR_HOSTS` | No | Empty list | Select enrolled host IDs for monitoring. |
| `ODESSY_MONITOR_PRESET` | No | `default` | Select `default` or `low-power` sampling. |
| `ODESSY_MONITOR_BIN` | Only if automatic discovery cannot locate the monitor | `PATH` and known build or payload paths | Override the Go monitor executable. |
| `ODESSY_MONITOR_STATE_DIR` | No | `~/.odessy/monitoring`; managed preview uses its own state directory | Store monitoring state. |

## Models, context and spending limits

Sources: [CLI](../src/odessy/cli.py), [local model defaults](../src/odessy/models/__init__.py), [Ollama](../src/odessy/models/ollama_model.py), [automatic routing](../src/odessy/models/routed_model.py), [cloud adapter](../src/odessy/models/cloud_model.py), [provider presets](../src/odessy/model_providers.py), [credential resolution](../src/odessy/credentials.py), [failover](../src/odessy/models/failover.py), [usage and budgets](../src/odessy/models/usage.py), [context budget](../src/odessy/context_budget/registry.py) and [retrieval composition](../src/odessy/application/context/composition.py).

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `ODESSY_MODEL_BACKEND` | No | `lfm` when the CLI receives no explicit backend | Select a backend. |
| `ODESSY_MODEL_NAME` | No | `lfm2.5-thinking:1.2b-q8_0` in the committed config | Set the local chat model. |
| `ODESSY_MODEL_ENDPOINT` | No | `http://127.0.0.1:11434` | Set the local chat endpoint. |
| `ODESSY_MODEL_PROGRESS_TIMEOUT` | No | `120` seconds | Limit silence between streamed Ollama chunks. |
| `ODESSY_MODEL_NUM_PREDICT` | No | `1024` | Cap generated tokens per Ollama call. |
| `ODESSY_MODEL_NUM_CTX` | No | `8192` | Set the context window requested from Ollama. |
| `ODESSY_MODEL_CALL_TIMEOUT` | No | `300` seconds | Limit Ollama stream time after response headers, checked between lines. |
| `ODESSY_OLLAMA_URL` | No | `http://127.0.0.1:11434` | Override the Ollama adapter endpoint. |
| `ODESSY_OLLAMA_MODEL` | No | `lfm2.5-thinking:1.2b-q8_0` in committed config; fast-model fallback `gemma3:1b` | Set the Ollama model. |
| `ODESSY_MAX_MODEL_CALLS` | No | `4` local, `8` spoken cloud, `20` typed cloud for CLI/session composition | Limit model calls per turn. |
| `ODESSY_TOOL_CONCURRENCY` | No | `1` | Limit overlapping tool calls; range `1`–`8`. |
| `ODESSY_AUTO_FAST_MODEL` | No | `gemma3:1b` | Select the fast model for automatic routing. |
| `ODESSY_AUTO_CAPABLE_BACKEND` | No | `lfm` | Select the capable backend for automatic routing. |
| `ODESSY_AUTO_CAPABLE_MODEL` | No | `lfm2.5-thinking:1.2b-q8_0` | Select the capable model for automatic routing. |
| `ODESSY_AUTO_CLOUD_FALLBACK` | No | `off` | Allow automatic routing to fall back to the cloud. |
| `ODESSY_AUTO_CLOUD_BACKEND` | If automatic cloud fallback is enabled | Unset | Choose the cloud backend for automatic fallback. |
| `ODESSY_CLOUD_MODEL` | For `custom` without a configured model | Provider preset | Override the selected cloud model. |
| `ODESSY_CLOUD_BASE_URL` | For `custom` without a configured endpoint | Provider preset | Override the selected cloud endpoint. |
| `ODESSY_CLOUD_API_KEY` | A key is required for cloud requests; the selected profile or provider-specific variable can supply it | Unset | Supply a cloud credential from the environment. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `DASHSCOPE_API_KEY`, `MOONSHOT_API_KEY` | Only for their provider if no other credential is configured | Unset | Environment credentials for Claude, OpenAI, DeepSeek, Qwen and Kimi, respectively. |
| `ODESSY_CLOUD_TIMEOUT` | No | `120` seconds | Set cloud request timeout. |
| `ODESSY_CLOUD_MAX_TOKENS` | No | `16000` | Cap Claude output tokens. |
| `ODESSY_CLOUD_OPENAI_MAX_TOKENS` | No | `4096` | Cap OpenAI-compatible output tokens. |
| `ODESSY_CLOUD_EFFORT` | No | Unset | Override Claude effort. |
| `ODESSY_CLOUD_FALLBACKS` | No | `on` | Enable Claude server-side refusal fallback. |
| `ODESSY_CLOUD_PROMPT_CACHE` | No | `on` | Enable Claude prompt-cache hints. |
| `ODESSY_CLOUD_RETRIES` | No | `2` | Retry transient cloud failures. |
| `ODESSY_CLOUD_MAX_RESULT_CHARS` | No | `16000` | Cap characters retained from each cloud tool result. |
| `ODESSY_CLOUD_CONTEXT_CHARS` | No | `24000`; `0` disables this limit | Set the character budget for resending cloud tool results. |
| `ODESSY_CLOUD_KEEP_RECENT_RESULTS` | No | `2` | Exempt that many recent tool results from the history budget. |
| `ODESSY_CONTEXT_BUDGET_GUARD` | No | Off | Enable the estimated input-window guard. |
| `ODESSY_CONTEXT_WINDOW_TOKENS` | For the enabled guard to reject oversized requests | `0`, which disables rejection | Set the estimated input-window limit. |
| `ODESSY_CONTEXT_CHARS_PER_TOKEN` | No | `3` | Set the character-to-token estimation ratio. |
| `ODESSY_CLOUD_FAILOVER` | No | Empty list | Order the backends to try after a cloud failure. |
| `ODESSY_CLOUD_FAILOVER_COOLDOWN` | No | `60` seconds | Skip a failed backend for this interval. |
| `ODESSY_CLOUD_CLAUDE_MODEL`, `ODESSY_CLOUD_OPENAI_MODEL`, `ODESSY_CLOUD_DEEPSEEK_MODEL`, `ODESSY_CLOUD_QWEN_MODEL`, `ODESSY_CLOUD_KIMI_MODEL`, `ODESSY_CLOUD_CUSTOM_MODEL` | No | No per-backend override | Choose a model for the named failover backend. |
| `ODESSY_CLOUD_PRICE_INPUT`, `ODESSY_CLOUD_PRICE_OUTPUT` | Both required when configuring price estimates or a cost ceiling | Unset | Set the input and output prices per million tokens. |
| `ODESSY_CLOUD_PRICE_CACHED_INPUT` | No | Configured input price, if pricing is enabled | Set the cached input price per million tokens. |
| `ODESSY_CLOUD_PRICE_CURRENCY` | No | `USD` | Label configured prices. |
| `ODESSY_CLOUD_BUDGET_TOKENS` | No | Unset | Set the per-run token ceiling. |
| `ODESSY_CLOUD_BUDGET_COST` | No | Unset | Set the per-run cost ceiling; requires configured input and output prices. |
| `ODESSY_LOCAL_RETRIEVAL_MODEL_DIR` | Only for local hybrid retrieval | Empty; keyword retrieval remains available | Select the directory with the pinned local encoder files. |

## Interaction and files

Sources: [interaction broker](../src/odessy/interaction/broker.py), [config loader](../src/odessy/config/config_file.py), [manual HTTP server](../src/odessy/application/serve.py), [MCP configuration](../src/odessy/tools/external_tools.py), [approved-command configuration](../src/odessy/config/commands.py), [collaboration configuration](../src/odessy/collaboration/config.py), [audit log](../src/odessy/authority/audit.py) and [egress log](../src/odessy/authority/egress.py).

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `ODESSY_INTERACTION_MAX_QUESTIONS` | No | `3` | Limit clarification questions per turn. |
| `ODESSY_INTERACTION_RESPONSE_TIMEOUT` | No | `30` seconds | Limit the response window for a question. |
| `ODESSY_INTERACTION_STRONG_RESPONSE_TIMEOUT` | No | `120` seconds | Limit the response window for a strong approval. |
| `ODESSY_INTERACTION_PROMPT_TIMEOUT` | No | `30` seconds | Limit how long a pending prompt can wait before it is presented. |
| `ODESSY_CONFIG_FILE` | No | `~/.config/odessy/odessy.env`, then `config/odessy.env` | Replace both normal CLI config files with one file. |
| `ODESSY_SERVERS_FILE` | No | `~/.config/odessy/servers.toml` | Select third-party MCP configuration. |
| `ODESSY_COMMANDS_FILE` | No | `~/.config/odessy/commands.toml` | Select approved-command configuration. |
| `ODESSY_COLLABORATION_FILE` | No | `~/.config/odessy/collaboration.toml`; source preview supplies its own file | Select collaboration configuration. |
| `ODESSY_AUDIT_FILE` | No | `~/.local/state/odessy/external-audit.jsonl` | Write the external-call audit log; an empty value disables it. |
| `ODESSY_EGRESS_FILE` | No | `~/.local/state/odessy/egress.jsonl` | Write the cloud egress log; an empty value disables it. |
| `ODESSY_API_TOKEN` | Yes for the manual HTTP server | Unset for `serve`; managed startup supplies it | Authenticate local HTTP requests. |
| `ODESSY_DEBUG_HTTP` | No | Unset | Set to `1` to retain HTTP transport logging in the CLI. |
| `ODESSY_DEBUG_MODEL_REPAIR` | No | Unset | Set to `1` to trace Ollama tool-call repairs. |

## Voice

Sources: [voice environment loader](../src/odessy/voice/config.py), [provider selection](../src/odessy/voice/providers.py), [wake assets](../src/odessy/voice/assets.py), [native audio](../src/odessy/voice/native_audio.py), [committed defaults](../config/odessy.env) and [multilingual tests](../tests/test_multilingual_voice.py). Desktop audio paths can also come from the saved voice configuration. CLI paths must resolve when the selected provider uses them.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `ODESSY_STT_PROVIDER` | No | `whisper.cpp` | Select a speech input provider. |
| `ODESSY_TTS_PROVIDER` | No | `kokoro` in the CLI environment loader | Select a speech output provider. |
| `ODESSY_STT_EXECUTABLE`, `ODESSY_STT_MODEL` | When the chosen input provider uses that executable or model | Empty | Set the input provider's executable or model. |
| `ODESSY_TTS_EXECUTABLE`, `ODESSY_TTS_MODEL` | When the chosen output provider uses that executable or model | Empty | Set the output provider's executable or model. |
| `ODESSY_WHISPER_BIN` | A valid executable is needed for Whisper.cpp | Committed `$HOME/whisper.cpp/build/bin/whisper-cli`; loader fallback `whisper-cli` | Select the executable. |
| `ODESSY_WHISPER_MODEL` | A valid model file is needed for Whisper.cpp | Committed `$HOME/whisper.cpp/models/ggml-tiny.en.bin`; loader fallback `models/ggml-base.bin` | Select the model. |
| `ODESSY_KOKORO_MODEL` | A valid model file is needed for Kokoro ONNX | Committed `$HOME/odessy-voice-test/kokoro-v1.0.int8.onnx`; loader fallback `kokoro-v1.0.int8.onnx` | Select the synthesis model. |
| `ODESSY_KOKORO_VOICES` | A valid voices file is needed for Kokoro ONNX | Committed `$HOME/odessy-voice-test/voices-v1.0.bin`; loader fallback `voices-v1.0.bin` | Select the voices file. |
| `ODESSY_KOKORO_PYTORCH_MODEL_DIR` | No | `$HOME/models/Kokoro-82M` in the committed config | Declared PyTorch model directory setting; the CLI voice loader does not use it for Kokoro ONNX. |
| `ODESSY_PIPER_EN_MODEL` | Only for a separate English voice | Empty; English falls back to the primary configured Piper model | Select the English ONNX voice. |
| `ODESSY_PIPER_ZH_MODEL` | For Mandarin Piper output in the preview | Empty | Select the Mandarin ONNX voice. |
| `ODESSY_PIPER_ES_MODEL` | For Spanish Piper output in the preview | Empty | Select the Spanish ONNX voice. |
| `ODESSY_WAKE_MODEL` | A valid model is needed for wake listening | `~/.local/share/odessy/wake/hey_jarvis_v0.1.onnx` | Override the wake model file. |
| `ODESSY_WAKE_THRESHOLD` | No | `0.5` | Set the wake score threshold. |
| `ODESSY_VOICE_INTERACTION` | No | `wake` | Select `wake` or `conversation`. |
| `ODESSY_VOICE_SECONDS` | No | `5` seconds | Set the bounded recording duration. |
| `ODESSY_VOICE_BLANK_RETRIES` | No | `2` | Retry blank transcripts. |
| `ODESSY_VOICE_SETTLING_MS` | No | `300` milliseconds | Set the silence interval used to settle a recording. |
| `ODESSY_VOICE_FOLLOWUP_SECONDS` | No | `10` seconds | Set the follow-up window. |
| `ODESSY_VOICE_MAX_UTTERANCE_SECONDS` | No | `20` seconds | Cap one utterance. |
| `ODESSY_VOICE_STREAM_SPEECH` | No | `on` | Stream speech during the reply. |
| `ODESSY_VOICE_TMPDIR` | No | `odessy-voice` under the OS temporary directory | Select the recording directory. |
| `ODESSY_ONNX_PROVIDER` | No | `auto` | Select the ONNX execution provider. |
| `ODESSY_ONNX_CACHE_DIR` | No | Unset in the loader | Set the ONNX cache directory. |
| `ODESSY_AUDIO_BACKEND` | No | `auto` | Select automatic, native or command-based audio. |
| `ODESSY_AUDIO_RECORDER` | No | `arecord` | Set the command recorder. |
| `ODESSY_AUDIO_PLAYER` | No | `windows-native` on Windows; `aplay` elsewhere | Set the playback backend or command. |
| `ODESSY_AUDIO_INPUT_DEVICE`, `ODESSY_AUDIO_OUTPUT_DEVICE` | No | Unset | Override the selected recorder or playback device. |
| `ODESSY_MULTILINGUAL_TEST_ASSETS` | To run the offline fixture using actual speech runtimes | Unset; fixture skips | Select the offline test asset directory. |
