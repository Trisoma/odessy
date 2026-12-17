# Monitoring API

Use `LocalApi.createMonitoringClient()` from the desktop app so monitoring shares
the application origin and bearer. The checked-in route inventory is
`contracts/monitoring/openapi.yaml`. Monitoring is read-only; seeing telemetry
never grants execution access or changes the active execution target.

Finish loading the paginated host snapshot before subscribing to events. Resume
with the last event ID. If the service sends `resync_required`, discard that
position and reload the snapshot. A failed subscription is not a reason to
repeat command or model work.

Show trust, connectivity, telemetry access, collector quality, and service
readiness separately. Label old samples as stale and show units and timestamps.
An unsupported reading is not zero. If history storage degrades, show that
state instead of an apparently successful empty chart.

## Persisted history

See `services/monitoring/internal/protocol/types.go` for retention and query
limits and `services/monitoring/internal/history/sqlite.go` for tier selection.
The first point may represent a whole bucket starting before the requested
range. Gaps mean no observations, not zero activity.
