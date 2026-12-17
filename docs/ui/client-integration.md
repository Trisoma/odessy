# Conversation and workspace client integration

**Developer Preview · v0.5.0-alpha**

The production application exposes saved history and advanced inspector panels
through the existing authenticated service owner. The runtime capability response,
not panel visibility, decides which operations are available.

## Behavior and ownership

The authenticated capability response, not panel visibility, controls operations.
`AgentBasicsClient` parses versioned replies over `LocalApi`, `BasicsController`
owns revisions and service identity, and `BasicsPage` presents that state. See the
[desktop architecture](architecture.md) for presentation boundaries.

- [Conversation history](conversation-history.md) owns saved history, Custom
  continuation, and deletion invalidation. History does not restore grants or replay actions.
- [Context, memory and retrieval](context-memory-retrieval.md) explains what was
  prepared for a turn and how source changes affect citations.
- [Terminal and checkpoints](terminal-checkpoints.md) describes separate grants,
  availability, process shutdown and exact restore approval.
- [Access modes](access-modes.md) affect only the active authorized session;
  changing the view or reconnecting does not grant access.

Project metadata does not replace configured roots, runtime history or permissions.
Conversation deletion does not delete independent project memory or source documents.

## Verification

Use the [contributor checks](../../CONTRIBUTING.md#desktop-and-dart-client).
`agent_basics_client_ux_test.dart` covers revisions, pagination, identity guards,
read-only states and layouts. `agent_basics_connected_preflight_test.dart` uses
the production shell with authenticated loopback Python, an isolated profile and
an explicitly deterministic model. Those are source tests, not real-provider,
native PTY, installed-package, hardware or human acceptance.
