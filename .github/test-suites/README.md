# Fast PR regression trial

From the repository root, install the test dependencies and run the selected
suite. Neither suite needs Node, a model key, or connected devices.

```text
python -m pip install -e ".[test,ui]" "pytest>=8.2"
python -m pytest "@.github/test-suites/fast-pr-linux.txt" -q --tb=short --durations=10
```

On Windows, use `fast-pr-windows.txt` in place of `fast-pr-linux.txt`. The
[trial workflow](../workflows/fast-pr-regression.yml) also imports the CLI and
executor entry points and runs `python -m odessy --help` on both platforms.

| Suite | What it checks |
| --- | --- |
| Linux, Python 3.10 | CLI/API input and configuration handling; authorization and approval boundaries; agent and device routing, session lifecycle, and speech cancellation with scripted models and stubbed adapters. |
| Windows, Python 3.12 | CLI and API smoke, timing configuration bounds, executor packaging fixtures, and regressions for Windows command cleanup and audio device identifiers. |

Add a case when it represents a different outcome or crosses a boundary. For
a new orchestration path, run the real controller or agent against fake model
and device adapters; check both the result and whether a call reached its
target. Include a whole test file only if it is consistently fast and isolated.

## Decide whether to promote the trial

The trial does not replace `CI gate`. Compare both results on the same PR
revision or merge group. Record the time each check finishes relative to the
workflow start, separate runner queue time from execution, and investigate any
failure the trial missed. Use the slowest-test report to find tests whose cost
or flakiness makes them poor candidates for the fast suite. Aim for both trial
jobs to finish in under five minutes of execution without dropping important
regressions.

Do not use a green trial as release evidence. It does not establish native
sandbox enforcement, real paired transport, provider or audio quality,
physical device behavior, or fresh installation and upgrade behavior. Existing
CI, Nightly, and [release verification](../../docs/release-verification.md)
remain unchanged during the trial.
