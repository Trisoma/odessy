# Desktop foundation boundaries

Widgets call controllers, which use the typed Dart client to talk to the authenticated Python API. Python owns policy and agent execution, Rust owns host identity and paired transport, and the Node host runs MCP tools. When a screen lacks an operation, request a typed API instead of calling a provider, editing host state or inventing success in the UI.

Run `python scripts/check_dart_boundaries.py` from the repository root to check Dart feature and client imports. The [desktop CI workflow](../../.github/workflows/desktop-preview.yml) runs the full client and Flutter checks. Neither check authorizes changes to the [protected foundation](../../apps/desktop/AGENTS.md).
