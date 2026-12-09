import 'dart:async';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../widgets/glass_surface.dart';
import '../../monitoring/presentation/metric_presentation.dart';
import '../controllers/device_monitoring_controller.dart';

class DeviceMonitorConnection {
  const DeviceMonitorConnection({required this.connected, this.connectedAfter});
  final bool connected;
  final DateTime? connectedAfter;

  bool hasCurrentSample(MonitoringHost host) {
    if (!connected) return false;
    if (connectedAfter == null) return true;
    final observed = DateTime.tryParse('${host.sample?['observed_at'] ?? ''}');
    return observed != null && !observed.isBefore(connectedAfter!);
  }
}

class DeviceMonitorInventory extends StatelessWidget {
  const DeviceMonitorInventory.desktop({
    super.key,
    required this.monitor,
    required this.onInspect,
    this.onConnect,
    this.onDisconnect,
    this.connectionBusy = false,
    this.actionMessage,
  })  : inDesktop = true,
        connections = const {},
        connectionError = null,
        onConnectionChange = null,
        onRefreshConnections = null;

  const DeviceMonitorInventory.preview({
    super.key,
    required this.monitor,
    required this.onInspect,
    this.connections = const {},
    this.connectionBusy = false,
    this.connectionError,
    this.onConnectionChange,
    this.onRefreshConnections,
  })  : inDesktop = false,
        onConnect = null,
        onDisconnect = null,
        actionMessage = null;

  final DeviceMonitoringController monitor;
  final ValueChanged<MonitoringHost> onInspect;
  final bool inDesktop;
  final VoidCallback? onConnect;
  final ValueChanged<MonitoringHost>? onDisconnect;
  final String? actionMessage;
  final Map<String, DeviceMonitorConnection> connections;
  final bool connectionBusy;
  final String? connectionError;
  final void Function(String, bool)? onConnectionChange;
  final VoidCallback? onRefreshConnections;

  bool _current(MonitoringHost host) =>
      connections[host.id]?.hasCurrentSample(host) ?? true;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: monitor,
        builder: (context, _) {
          final theme = Theme.of(context);
          final colors = theme.colorScheme;
          final hosts = monitor.hosts;
          final available = connectionError == null &&
              monitor.inventoryError == null &&
              !monitor.inventoryRetained;
          final online = hosts
              .where((h) =>
                  _current(h) &&
                  h.connectivity == 'online' &&
                  h.trust != 'revoked')
              .length;
          final count = '$online ${online == 1 ? 'device' : 'devices'} online';
          final updated = hosts
              .where((h) => available && _current(h) && _freshSample(h))
              .length;
          return LayoutBuilder(builder: (context, layout) {
            final wide = layout.maxWidth >= 760;
            final inlineConnect = layout.maxWidth >= 500;
            final connect = onConnect == null
                ? null
                : OutlinedButton.icon(
                    onPressed: connectionBusy ? null : onConnect,
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('Connect a device'),
                  );
            final cards = [
              for (final host in hosts)
                _HostCard(
                  key: ValueKey(
                      '${inDesktop ? 'host-card' : 'monitor-card'}-${host.id}'),
                  host: host,
                  available: available,
                  connection: connections[host.id],
                  connectionBusy: connectionBusy,
                  onConnectionChange: onConnectionChange == null
                      ? null
                      : (connected) => onConnectionChange!(host.id, connected),
                  onInspect: _current(host) ? () => onInspect(host) : null,
                  onDisconnect: available &&
                          onDisconnect != null &&
                          host.connectionMethod == 'ssh'
                      ? () => onDisconnect!(host)
                      : null,
                  inDesktop: inDesktop,
                )
            ];
            return SingleChildScrollView(
              key: Key(inDesktop
                  ? 'devices-overview-scroll'
                  : 'device-prototype-scroll'),
              padding: EdgeInsets.symmetric(
                  horizontal: wide ? 20 : 14, vertical: 18),
              child: Center(
                  child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1240),
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      _Panel(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 14, vertical: 10),
                          child: Row(children: [
                            const _IconTile(Icons.monitor_heart_outlined),
                            const SizedBox(width: 12),
                            Expanded(
                                child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                  Text('Device monitor',
                                      style: theme.textTheme.headlineSmall),
                                  Text(
                                      !available
                                          ? 'Monitoring unavailable'
                                          : monitor.loadingInventory &&
                                                  hosts.isEmpty
                                              ? 'Reading device inventory…'
                                              : count,
                                      key: const Key('device-fleet-count'),
                                      style: theme.textTheme.bodySmall
                                          ?.copyWith(
                                              color: colors.onSurfaceVariant)),
                                ])),
                            if (inlineConnect && connect != null) connect,
                            IconButton(
                                onPressed: monitor.loadingInventory
                                    ? null
                                    : () {
                                        onRefreshConnections?.call();
                                        unawaited(monitor.refresh());
                                      },
                                tooltip: inDesktop
                                    ? 'Refresh inventory'
                                    : 'Refresh devices',
                                icon: const Icon(Icons.refresh, size: 19)),
                          ])),
                      if (!inlineConnect && connect != null)
                        Padding(
                          padding: const EdgeInsets.only(top: 8),
                          child: Align(
                            alignment: AlignmentDirectional.centerStart,
                            child: connect,
                          ),
                        ),
                      const SizedBox(height: 16),
                      Padding(
                          padding: const EdgeInsetsDirectional.only(
                              start: 1, bottom: 8),
                          child: Row(children: [
                            Expanded(
                                child: Text('DEVICE INVENTORY',
                                    style: theme.textTheme.labelSmall?.copyWith(
                                        color: colors.onSurfaceVariant,
                                        letterSpacing: 1.3,
                                        fontWeight: FontWeight.w700))),
                            if (available && hosts.isNotEmpty)
                              Text('$updated of ${hosts.length} reporting',
                                  style: theme.textTheme.labelMedium?.copyWith(
                                      color: colors.onSurfaceVariant)),
                          ])),
                      if (actionMessage != null) ...[
                        _Panel(
                          child: Semantics(
                            liveRegion: true,
                            child: Text(actionMessage!),
                          ),
                        ),
                        const SizedBox(height: 8),
                      ],
                      if (connectionError != null) ...[
                        _Panel(child: Text(connectionError!)),
                        const SizedBox(height: 8),
                      ],
                      if (monitor.inventoryError != null) ...[
                        _Panel(
                            child: Text(inDesktop
                                ? monitor.inventoryError!
                                : hosts.isEmpty
                                    ? 'No device data. Check that the monitoring service is running.'
                                    : 'The service could not refresh devices. Current readings are hidden.')),
                        if (hosts.isNotEmpty) const SizedBox(height: 8),
                      ] else if (hosts.isEmpty)
                        _Panel(
                            child: Text(monitor.loadingInventory
                                ? 'Waiting for the monitoring service…'
                                : inDesktop
                                    ? 'No monitored devices yet. Choose Connect a device to add a computer.'
                                    : 'No monitored devices found.')),
                      if (wide)
                        for (var i = 0; i < cards.length; i += 2)
                          Padding(
                              padding: EdgeInsets.only(
                                  bottom: i + 2 < cards.length ? 10 : 0),
                              child: IntrinsicHeight(
                                  child: Row(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.stretch,
                                      children: [
                                    Expanded(child: cards[i]),
                                    const SizedBox(width: 12),
                                    Expanded(
                                        child: i + 1 < cards.length
                                            ? cards[i + 1]
                                            : const SizedBox()),
                                  ])))
                      else
                        for (var i = 0; i < cards.length; i++)
                          Padding(
                              padding: EdgeInsets.only(
                                  bottom: i + 1 < cards.length ? 8 : 0),
                              child: cards[i]),
                      if (monitor.degradation != null) ...[
                        const SizedBox(height: 10),
                        _Panel(child: Text(monitor.degradation!)),
                      ],
                    ]),
              )),
            );
          });
        },
      );
}

bool _freshSample(MonitoringHost host) =>
    host.trust != 'revoked' &&
    host.access == 'allowed' &&
    host.connectivity == 'online' &&
    host.staleGroups != null &&
    (_metric(host, 'cpu') != null || _metric(host, 'memory') != null);

double? _metric(MonitoringHost host, String key) {
  final raw = host.sample?[key];
  final value = raw is Map ? raw['utilization_percent'] : null;
  return raw is Map &&
          raw['status'] == 'ok' &&
          host.staleGroups?.contains(key) == false &&
          value is num &&
          value.isFinite &&
          value >= 0 &&
          value <= 100
      ? value.toDouble()
      : null;
}

TextStyle? _title(ThemeData theme) => theme.textTheme.titleSmall
    ?.copyWith(fontFamily: 'OdessyJakarta', fontWeight: FontWeight.w700);

class _HostCard extends StatelessWidget {
  const _HostCard(
      {super.key,
      required this.host,
      required this.available,
      required this.onInspect,
      required this.inDesktop,
      this.onDisconnect,
      this.connection,
      this.connectionBusy = false,
      this.onConnectionChange});
  final MonitoringHost host;
  final bool available;
  final VoidCallback? onInspect;
  final VoidCallback? onDisconnect;
  final bool inDesktop;
  final DeviceMonitorConnection? connection;
  final bool connectionBusy;
  final void Function(bool)? onConnectionChange;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final current = connection?.hasCurrentSample(host) ?? true;
    final connected = current &&
        available &&
        host.trust != 'revoked' &&
        host.connectivity == 'online';
    final readings = current && available && _freshSample(host);
    final seenRaw = host.sample?['observed_at'];
    final seen =
        seenRaw is String ? DateTime.tryParse(seenRaw)?.toLocal() : null;
    final connectionLabel = connection?.connected == false
        ? 'Disconnected'
        : !current
            ? 'Connecting'
            : !available
                ? 'Unknown'
                : host.trust == 'revoked'
                    ? 'Revoked'
                    : switch (host.connectivity) {
                        'online' => 'Online',
                        'offline' => 'Offline',
                        'stale' => 'Stale',
                        _ => 'Unknown',
                      };
    final method = switch (host.connectionMethod) {
      'local' => 'Local',
      'ssh' when inDesktop =>
        connectionMethodLabel(host.trust, method: host.connectionMethod),
      'ssh' => host.connectionAlias ?? 'SSH',
      'odessy-link' => 'Odessy Link',
      _ => 'Unknown connection',
    };
    final freshness = connection?.connected == false
        ? 'Telemetry disconnected'
        : !current
            ? 'Waiting for fresh readings'
            : !available
                ? 'Waiting for a fresh inventory'
                : switch (host.access) {
                    'disabled' => 'Monitoring is disabled',
                    'denied' => 'Monitoring access denied',
                    'unsupported' => 'Telemetry is not supported',
                    _ when !connected => 'Waiting for the device to report',
                    _ when !readings => 'No fresh readings',
                    _ when seen != null =>
                      'Sample at ${MaterialLocalizations.of(context).formatTimeOfDay(TimeOfDay.fromDateTime(seen))}',
                    _ => 'Current readings',
                  };
    return _Panel(
        onTap: inDesktop ? onInspect : null,
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            _IconTile(host.connectionMethod == 'local'
                ? Icons.laptop_outlined
                : Icons.memory_outlined),
            const SizedBox(width: 10),
            Expanded(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                  Text(host.name, style: _title(theme)?.copyWith(fontSize: 16)),
                  Text(method,
                      style: theme.textTheme.labelMedium
                          ?.copyWith(color: colors.onSurfaceVariant)),
                  if (inDesktop &&
                      host.connectionMethod == 'ssh' &&
                      host.connectionAlias != null)
                    Text(host.connectionAlias!,
                        style: theme.textTheme.labelSmall
                            ?.copyWith(color: colors.onSurfaceVariant)),
                ])),
            const SizedBox(width: 8),
            _StatusTag(label: connectionLabel, active: connected),
          ]),
          const SizedBox(height: 18),
          _Meter(
              label: 'CPU',
              value: readings ? _metric(host, 'cpu') : null,
              key: ValueKey('monitor-cpu-${host.id}')),
          const SizedBox(height: 10),
          _Meter(
              label: 'Memory',
              value: readings ? _metric(host, 'memory') : null,
              key: ValueKey('monitor-memory-${host.id}')),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
                child: Text(freshness,
                    style: theme.textTheme.labelMedium
                        ?.copyWith(color: colors.onSurfaceVariant))),
            TextButton(
                onPressed: onInspect,
                child: Text(inDesktop ? 'View details' : 'Details')),
            if (onDisconnect != null)
              OutlinedButton(
                key: ValueKey('disconnect-${host.id}'),
                onPressed: connectionBusy ? null : onDisconnect,
                child: const Text('Disconnect'),
              ),
            if (connection != null && onConnectionChange != null)
              OutlinedButton(
                onPressed: !available || connectionBusy
                    ? null
                    : () => onConnectionChange!(!connection!.connected),
                child: Text(connection!.connected ? 'Disconnect' : 'Connect'),
              ),
          ]),
        ]));
  }
}

class _Meter extends StatelessWidget {
  const _Meter({super.key, required this.label, required this.value});
  final String label;
  final double? value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final formatted =
        value == null ? 'Unavailable' : '${value!.toStringAsFixed(0)}%';
    return Semantics(
        label: '$label: $formatted',
        excludeSemantics: true,
        child: Column(children: [
          Row(children: [
            Expanded(child: Text(label, style: theme.textTheme.bodySmall)),
            Text(formatted, style: theme.textTheme.labelMedium)
          ]),
          const SizedBox(height: 4),
          if (value != null)
            LinearProgressIndicator(
                value: value! / 100,
                minHeight: 5,
                borderRadius: BorderRadius.circular(4),
                backgroundColor: colors.outlineVariant.withValues(alpha: .55)),
        ]));
  }
}

class _StatusTag extends StatelessWidget {
  const _StatusTag({required this.label, required this.active});
  final String label;
  final bool active;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color =
        active ? theme.colorScheme.primary : theme.colorScheme.onSurfaceVariant;
    return DecoratedBox(
        decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(20),
            color: color.withValues(alpha: .09),
            border: Border.all(color: color.withValues(alpha: .35))),
        child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
            child: Text(label,
                style: theme.textTheme.labelSmall
                    ?.copyWith(color: color, fontWeight: FontWeight.w600))));
  }
}

class _Panel extends StatelessWidget {
  const _Panel(
      {required this.child,
      this.padding = const EdgeInsets.all(12),
      this.onTap});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => GlassSurface(
      satin: true,
      radius: 14,
      padding: onTap == null ? padding : EdgeInsets.zero,
      child: onTap == null
          ? child
          : InkWell(
              canRequestFocus: false,
              excludeFromSemantics: true,
              onTap: onTap,
              child: Padding(padding: padding, child: child)));
}

class _IconTile extends StatelessWidget {
  const _IconTile(this.icon);
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return DecoratedBox(
        decoration: BoxDecoration(
            color: colors.primary.withValues(alpha: .08),
            borderRadius: BorderRadius.circular(9),
            border:
                Border.all(color: colors.outlineVariant.withValues(alpha: .7))),
        child: Padding(
            padding: const EdgeInsets.all(7),
            child: Icon(icon, size: 18, color: colors.onSurface)));
  }
}
