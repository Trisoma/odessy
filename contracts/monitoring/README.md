# Monitoring contract

Start with `openapi.yaml` for the public route inventory and the JSON schemas in
this directory for worker, runtime, and observation messages. Limits and sampling
intervals are defined in `services/monitoring/internal/protocol/types.go`.

Unsupported readings are null with a quality indicator, not zero. Trust,
connectivity, service health, and collector quality can change independently.
See `docs/monitoring/api.md` for client recovery and presentation guidance.
