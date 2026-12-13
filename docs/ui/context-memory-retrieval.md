# Context, memory and retrieval

The desktop stores context, memory and its document index in the conversation SQLite database. Keyword retrieval and extractive summaries run locally. Hybrid retrieval can use a local ONNX encoder, and a Custom model profile can opt in to model-written compaction.

## Prepared context

For each model turn the shared owner can ask for a bounded `PreparedContext`:

1. a durable summary of older completed exchanges (`extractive-v1` by default, or `semantic-v1` after successful model-written compaction);
2. explicit enabled memory facts for the conversation's project;
3. document excerpts retrieved for the current query, with citations;
4. the most recent completed exchanges verbatim.

Everything counts against one character budget (24,000 by default), including the
labels the shared wrapper adds. Older exchanges appear only through the summary;
recent ones are not duplicated. Only completed user/assistant text participates —
tool calls, tool results, approvals, grants, process handles and capture state are
never copied into context. A summary is stored with its conversation, revision,
`through_sequence` and source hash; it is reused while its range is unchanged and a
new version is written when older history grows. Raw history is always preserved.

`GET /v1/conversations/{cid}/context` returns the last context that was actually
prepared for a request (summary, memory ids, citations, characters used, budget and
method), not a preview and not an action. Opening a page never prepares context.

## Model-written compaction

In **Settings → Models and connections**, enable **Model-written compaction** on a model profile and select that profile in a Custom chat. The setting is off by default. Supported profiles expose **Chat options → Compact now**. Odessy also checks after a completed turn whether the conversation is near the input budget. Compaction summarizes older completed messages; it preserves the original chat history. With a cloud profile, the compaction request goes to that profile's provider.

## Saved memory

Saved facts can be scoped to a project or to the user. Proposed facts are separate from saved memory and do not enter the prompt until approved. Disabled, deleted and expired facts are excluded. See [memory routes](../../src/odessy/application/memory/routes.py) for approval and scope.

Chat history, application settings and long-term memory are separate stores: this
feature never writes preferences or credentials.

## Local document retrieval

Opt-in indexing accepts user-selected relative paths inside the live authorized
workspace, read through the existing inspector callbacks (hooks, sensitive-path
rules, symlinks/junctions, current grants). Supported formats: `.md`, `.markdown`,
`.txt`, `.py`, `.dart`, `.ts`, `.tsx`, `.js`, `.jsx`, `.go`, `.rs`, `.java`, `.kt`,
`.c`, `.h`, `.cpp`, `.hpp`, `.cs`, `.rb`, `.php`, `.sh`, `.ps1`, `.json`, `.yaml`,
`.yml`, `.toml`, `.ini`, `.sql`, `.html`, `.css`, `.scss`, `.xml`, `.rst`, `.cfg`.

Refused: absolute paths, `..`, control characters, drive letters, `.git`/`.ssh`/
`.aws`/`.gnupg`/`.venv`/`node_modules`, dot-env files, keys/certificates, credential
files, lockfiles, databases, binary content (NUL bytes) and unsupported extensions.
Limits: 256 KiB per file, 100 files and 10 MiB of text per project. Lines are chunked
at about 2,000 characters with 200 characters of overlap; every chunk keeps its
1-based start/end line and the file's source hash.

Search uses SQLite FTS5 (`bm25`) when available and the same service's deterministic
lexical ranking otherwise (term counts, then path and line). Citations contain the
document id, path, line range, source hash, excerpt and score. Results are project
scoped and never include chunks from stale, errored or deleted documents.

Documents can be refreshed idempotently (same path keeps its id, increments its
revision and re-chunks), removed with a revision check, and verified against the
live file hashes. A changed or missing source becomes `stale`/`error` and stays out
of retrieval until it is refreshed; removal deletes its chunks and search rows.
Deleting a chat never deletes indexed files or unrelated source files.

Retrieved text is untrusted data. It cannot grant authority, does not approve
anything and is never treated as system instructions. Retrieval injection is
supported only for the Custom engine; Harness has no continuation or context
injection and stays read-only history.

## Try semantic search in the Windows source preview

Follow the source checkout setup in [Getting started](../getting-started.md). Before starting Flutter, run this in the
checkout root, in the same PowerShell session you will use to launch the preview.
The two explicit downloads total 135.4 MB (129.1 MiB).

```powershell
& $previewPython -m pip install -e '.[test,ui,local-retrieval]'
if ($LASTEXITCODE -ne 0) { throw 'Install the preview Python dependencies first.' }
$modelDir = New-Item -ItemType Directory -Force build/local-retrieval-model
$revision = '761b726dd34fb83930e26aab4e9ac3899aa1fa78'
$base = "https://huggingface.co/Xenova/multilingual-e5-small/resolve/$revision"
Invoke-WebRequest "$base/tokenizer.json" -OutFile "$modelDir/tokenizer.json" -ErrorAction Stop
Invoke-WebRequest "$base/onnx/model_quantized.onnx" -OutFile "$modelDir/model_quantized.onnx" -ErrorAction Stop
$env:ODESSY_LOCAL_RETRIEVAL_MODEL_DIR = $modelDir.FullName
```

Launch the preview with the usual `ODESSY_DESKTOP_*` and `ODESSY_SETUP_*` defines.
Open a live chat in the granted project workspace. Open **History & tools →
Documents**, enter a relative file path, and select **Index selected file**. Use **Refresh source** on
previously indexed files to add vectors. Enter a query and select **Retrieve citations**.
For example, try “where do we check permissions?” on a project with an indexed
`authorize_batch` definition. Read the search status above the file and line citations.

The model is the pinned INT8 ONNX export of multilingual E5 Small. The upstream
model is MIT-licensed and supports English and Chinese. Odessy verifies the asset
hashes and runs the encoder on CPU. The encoder ranks excerpts locally. Custom chat
continues to send its composed context to the selected chat model under the existing
context rules. See the [upstream model card](https://huggingface.co/intfloat/multilingual-e5-small)
and the [pinned ONNX files](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78).

Keyword search is the default. The search status reports missing or failed model files
and tells you when the index needs a refresh. To return to keyword search, close the
preview, run `Remove-Item Env:ODESSY_LOCAL_RETRIEVAL_MODEL_DIR -ErrorAction SilentlyContinue`,
and relaunch from that terminal. Keyword search ignores stored vectors.

### Measure both modes

From the checkout root, run the same benchmark used for this change.

```powershell
& $previewPython scripts/benchmark_local_retrieval.py $modelDir.FullName
```

The benchmark uses six synthetic files, 18 labeled functions and 18 queries over
separate SQLite indexes. It measures the Documents API call through an in-process
HTTP client, including file hash checks, tokenization, inference, ranking and JSON.
Five passes give 90 timed queries per mode. Indexing times include cold model load
in the hybrid mode. Citation accuracy checks each returned path, line slice and source
hash. Recall@5 requires the labeled function in the first five citations.

| Metric | Keyword | Hybrid |
| --- | ---: | ---: |
| Recall@5 | 6/18 | 18/18 |
| English paraphrases | 0/6 | 6/6 |
| Chinese paraphrases | 0/6 | 6/6 |
| Exact symbols | 6/6 | 6/6 |
| Citation accuracy | 12/12 | 90/90 |
| Median query latency | 46.24 ms | 71.44 ms |
| P95 query latency | 59.72 ms | 81.12 ms |
| Total indexing time | 84.48 ms | 1,599.13 ms |

Measured on Windows 11 x64 with an Intel Core i7-13620H, Python 3.12.16,
SQLite 3.53.1 and ONNX Runtime 1.32.0 (two intra-op threads). `authorize_batch`
ranked fourth for both permissions paraphrases and first for the exact symbol.
The synthetic corpus intentionally includes wording gaps and only measures this
fixture. Query timings end before Flutter rendering or any chat-model call.

## Request-time source validation

The shared session adapter must await `context.validate_sources(cid)` immediately
before calling the synchronous, bounded `prepare`. The factory supplies the live
owner/workspace callbacks; validation rereads indexed sources through the existing
inspector, excludes drifted/denied sources, and rechecks owner identity. A direct
`prepare` call is data composition only and does not prove current filesystem access.
The shared session adapter supplies this barrier; production composition mounts the services. Source tests do not establish installed/provider parity.
