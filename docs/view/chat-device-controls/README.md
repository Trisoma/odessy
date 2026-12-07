# Chat connection status

Windows development preview, December 7, 2026. The composer shows the service's
connected-device count, not a menu. The laptop counts when connected; disconnected
devices do not count. The dedicated Devices monitor is available as a separate prototype for review.

| Light | Dark |
| --- | --- |
| ![Light connection status](devices-light.png) | ![Dark connection status](devices-dark.png) |

The native test uses two simulated remote devices and read-only laptop status,
with deterministic model replies and injected text, not a microphone or live model.
Nova's blue image is a single-pixel PNG fixture, labelled **Simulated test image**.
No installed-app, installer or hardware qualification is implied.

## Dedicated monitor preview

The Go monitoring service reads independent telemetry from two fixture hosts.
The Connect and Disconnect buttons change only the selected fixture's connection.
Disconnect hides stale readings immediately. Reconnect waits for a fresh sample.
The main Devices navigation still uses the existing page until the owner approves.

| Both online | Atlas disconnected |
| --- | --- |
| ![Dark monitor](monitor-dark.png) | ![Light monitor after disconnect](monitor-disconnected-light.png) |

See [verification and reproduction](../../verification/chat-device-controls.md).
