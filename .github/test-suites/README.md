# Reproduce the Windows regression check

With Python 3.12 and Node 22, run this from the repository root:

```powershell
python -m pip install -e ".[test,ui]"
npm --prefix services/tool-server ci --no-audit --no-fund
npm --prefix services/tool-server run build
python -m pytest "@.github/test-suites/fast-pr-windows.txt" -q --tb=short -rs --durations=10
```

The loopback MCP and Windows confinement checks need the built server; a skip
is not verification. New orchestration tests should use fake model and device
adapters and wait for readiness or completion rather than sleeping. Run
[Nightly](../workflows/nightly.yml) on the branch for the full Windows suite.
