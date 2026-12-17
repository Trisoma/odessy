# Connect an installed Piper engine

**Developer Preview · v0.5.0-alpha**

For a fresh installation, choose **Piper** and enable the optional speech
download in setup. Setup downloads the pinned engine and English voice, installs
the engine in Odessy's active Python runtime, checks model loading, and saves the
paths automatically. Existing files can still be selected manually below.
See [voice components in setup](../setup/voice-components.md) for storage,
verification and license details.

Settings → Text to speech supports the built-in `piper` provider. Set the
provider to `piper`, browse to a trusted Piper CLI executable (or the Python
interpreter in its installed environment), and select its ONNX voice model.
Keep the matching `<model>.onnx.json` beside the ONNX file. Detect existing
components also checks the persistent Odessy Voice directory's `piper` folder.
Detection observes files; it does not run engines or silently save selections.

`python -m odessy doctor` reports which of the three pieces is missing — the engine
command, the `.onnx` model, or its `.onnx.json` companion — instead of calling the
selection a custom provider. It only looks for files, so passing checks do not
mean synthesis works; run the speech-output test for that.

Save, then run the explicit speech-output test. Idle main-panel audio receives
the saved selection through the existing configuration-refresh owner. Active
recording, playback and wake listening retain their protection; stop them before
a deferred change applies. STT and wake settings are separate and are retained.

The connector starts the selected program per synthesis, sends it text on stdin,
and publishes only a valid WAV. It does not install engines or models. See the
[provider contract](../reference/speech-providers.md) for extension and cancellation
behavior. The evaluated laptop took about two seconds per repeat and about 14
seconds on initial startup. These figures include external process startup and
apply to that CPU evaluation. See the [voice performance record](voice-performance.md).

Check redistribution rights for the engine, model and combined installer before
shipping. See the [license review](../../benchmark/tts/license-review.md).
