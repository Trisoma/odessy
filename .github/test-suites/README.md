# PR regression tests

From the repository root, install the Python test dependencies. Run the Linux
selection for a quick contract and orchestration check, or use the Windows
selection on Windows to reproduce its required Python job.

```text
python -m pip install -e ".[test,ui]"
python -m pytest "@.github/test-suites/fast-pr-linux.txt" -q --tb=short --durations=10
```

Before running the Windows selection, use Node 22 and run `npm ci --no-audit
--no-fund` and `npm run build` from `services/tool-server`. Return to the root
and use `fast-pr-windows.txt` in the pytest command. The loopback MCP and
Windows confinement tests need the built server; a skip does not verify them.
Neither selection needs a provider key or a connected device.

| Where | What runs |
| --- | --- |
| [Required CI](../workflows/ci.yml), Linux / Python 3.10 | Full Python suite on the minimum supported version. The Linux selection above is for local feedback; CI does not run it a second time. |
| Required CI, Windows / Python 3.12 | CLI/API and config boundaries; authorization, routing, and cancellation; loopback MCP, Windows ACL/Job Object and handle-anchored restore regressions. |
| Required CI, native checks | Real Linux bwrap and Intel macOS Seatbelt; Rust tests and Clippy; paired loopback on Linux and Windows; full Node tests on Node 22 and 24 on Linux and Windows. |
| [Nightly](../workflows/nightly.yml) | Full Python suites on Linux 3.13 and Windows 3.12/3.13, plus the existing Linux all-extras and Windows Flutter jobs. Run Nightly from Actions to check a branch before release. |

Add a case when it represents a different outcome or crosses a boundary. For a
new orchestration path, drive the real controller or agent with fake model and
device adapters. Check both the result and whether a call reached its target.
Use a readiness event or the real completion signal instead of sleeping for the
work to finish. Select individual tests from slow or platform-specific files.

The required `CI gate` fails if any mandatory job fails, is cancelled, or is
skipped. Windows regressions outside the selection and Python 3.13-only issues
may first surface in Nightly. Neither workflow replaces [release verification](../../docs/release-verification.md),
including model and speech quality, physical devices, and fresh install/upgrade.
