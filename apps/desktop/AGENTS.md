# Desktop contribution boundaries

Views in `lib/features/*/presentation/` use typed controllers. Treat `lib/app/`, feature controllers and `packages/odessy_client/` as owner-reviewed foundation. Review shared widgets, theme tokens, dependencies, platform runners and public DTOs before screens depend on them.

Keep unavailable features visible as unavailable; never substitute demo data for live failure. Do not store tokens or change trust from presentation. Bind approval to the displayed session/request; clarification is not approval. Apply model selection to the next turn, and never present Stop as rollback.

Use the [desktop guide](../../docs/ui/README.md), [API contract](../../docs/ui/api-contract.md) and [design](../../docs/ui/design.md). For a changed screen, show applicable loading, unavailable, error and success states, include keyboard/focus and accessibility coverage and screenshots, and distinguish source UI checks from native qualification.
