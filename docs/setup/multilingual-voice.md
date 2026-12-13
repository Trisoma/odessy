# Try experimental multilingual voice from source

**Experimental voice preview.** The interface stays in English. These setup steps apply to a source checkout.

Start with the [managed Windows desktop preview](../getting-started.md). In the
source profile, set **Speech input** to Whisper.cpp with the multilingual
`ggml-base.bin` and **Text to speech** to Piper 1.3.0.
The [speech component manifest](../../src/odessy/setup/voice-artifacts.json) pins
Whisper.cpp v1.8.2 and the model. Keep the wake model you already use.

From the repository root, run the following in PowerShell to download and verify
the three voice packs and set their paths. Start the preview from the **same**
PowerShell session so the coordinator sees the environment variables.

```powershell
$root = (New-Item -ItemType Directory -Force build/multilingual-voice).FullName
$pins = Get-Content -Raw docs/setup/multilingual-piper-assets.json | ConvertFrom-Json
foreach ($code in 'en', 'zh', 'es') {
    $model = Join-Path $root $pins.$code[0].file
    foreach ($pin in $pins.$code) {
        $path = Join-Path $root $pin.file
        if (-not (Test-Path -LiteralPath $path)) {
            Invoke-WebRequest -Uri $pin.url -OutFile $path -ErrorAction Stop
        }
        if ((Get-Item -LiteralPath $path).Length -ne $pin.size_bytes -or
            (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $pin.sha256) {
            throw "Voice asset did not match its pin: $path"
        }
    }
    Set-Item -Path "Env:ODESSY_PIPER_$($code.ToUpper())_MODEL" -Value $model
}
```

![Piper text-to-speech settings](../view/current/text-to-speech.png)

The preview does not download these voices automatically. This source preview does not bundle or
redistribute them. The Mandarin Huayan model card does not identify a dataset
license; do not treat the preview as distribution approval.

In one chat, record an English, Mandarin, and Spanish question. The UI stays
English; the transcript and reply should follow the language of the question.
Try typing `Please answer in Spanish.` A brief `OK` uses the last confidently
identified input language in that chat. A missing matching voice leaves the
text answer in chat and reports which voice is unavailable. Approval prompts
and the exact phrases used to approve or reject remain unchanged.

Piper starts reading before the reply is finished. It picks one voice from the
first phrase it can read and keeps that voice for the whole reply. For example,
if a reply starts in English and then switches to Spanish, the Spanish part may
still be read with an English voice. If the first phrase is unclear, Piper uses
the requested or input language. Typed language detection may also be unsure
about short or mixed-language messages.

## Offline verification

`python -m pytest tests/test_multilingual_voice.py -q` runs the adapter fixtures.
On Windows, also set `ODESSY_MULTILINGUAL_TEST_ASSETS` to a directory containing
all assets above, `whisper/Release/whisper-cli.exe` with its DLLs,
`piper-env/Scripts/python.exe` with `piper-tts==1.3.0` and `onnxruntime==1.23.2`,
and optionally `en-probe.wav`, `zh-probe.wav`, and `es-probe.wav`. If the WAVs
are absent, the test records synthetic samples with Piper before starting any
turns. It runs real Whisper and Piper with a fake model and playback. It runs
offline and requires no microphone, speaker, API key, or live provider.
