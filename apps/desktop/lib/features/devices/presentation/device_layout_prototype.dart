import 'dart:async';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../widgets/glass_surface.dart';
import '../controllers/device_monitoring_controller.dart';
import 'monitoring_details.dart';

class PreviewConnection {
  const PreviewConnection({required this.connected, this.connectedAfter});
  final bool connected;
  final DateTime? connectedAfter;

  bool hasCurrentSample(MonitoringHost host) {
    if (!connected) return false;
    if (connectedAfter == null) return true;
    final observed = DateTime.tryParse('${host.sample?['observed_at'] ?? ''}');
    return observed != null && !observed.isBefore(connectedAfter!);
  }
}

class DeviceLayoutPrototype extends StatelessWidget {
  const DeviceLayoutPrototype(
      {super.key,
      required this.monitor,
      required this.themeControl,
      this.connections = const {},
      this.connectionBusy = false,
      this.connectionError,
      this.onConnectionChange,
      this.onRefreshConnections});

  final DeviceMonitoringController monitor;
  final Widget themeControl;
  final Map<String, PreviewConnection> connections;
  final bool connectionBusy;
  final String? connectionError;
  final void Function(String, bool)? onConnectionChange;
  final VoidCallback? onRefreshConnections;

  bool _current(MonitoringHost host) =>
      connections[host.id]?.hasCurrentSample(host) ?? true;

  void _inspect(BuildContext context, String hostId) {
    monitor.select(hostId);
    showDialog<void>(
        context: context,
        builder: (context) => ListenableBuilder(
              listenable: monitor,
              builder: (context, _) {
                final host = monitor.inspectedHost;
                final verified = host?.id == hostId;
                return AlertDialog(
                  title: Text(verified ? host!.name : 'Device telemetry'),
                  content: SizedBox(
                      width: 560,
                      child: SingleChildScrollView(
                          child: MonitoringDetails(
                        host: verified ? host : null,
                        report: verified ? monitor.metrics : null,
                        retained: monitor.inventoryRetained ||
                            monitor.metricsRetained,
                        loading: monitor.loadingMetrics,
                        error: monitor.metricsError,
                        showHeader: false,
                      ))),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(context),
                        child: const Text('Close'))
                  ],
                );
              },
            ));
  }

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
          return Column(children: [
            Padding(
                padding: const EdgeInsetsDirectional.only(
                    start: 20, top: 3, end: 12, bottom: 3),
                child: Row(children: [
                  const Icon(Icons.devices_outlined, size: 18),
                  const SizedBox(width: 8),
                  Expanded(child: Text('Devices', style: _title(theme))),
                  Text('Simulated fleet', style: theme.textTheme.labelMedium),
                  const SizedBox(width: 8),
                  themeControl,
                ])),
            const Divider(height: 1),
            Expanded(child: LayoutBuilder(builder: (context, layout) {
              final wide = layout.maxWidth >= 760;
              final cards = [
                for (final host in hosts)
                  _HostCard(
                    key: ValueKey('monitor-card-${host.id}'),
                    host: host,
                    available: available,
                    connection: connections[host.id],
                    connectionBusy: connectionBusy,
                    onConnectionChange: onConnectionChange == null
                        ? null
                        : (connected) =>
                            onConnectionChange!(host.id, connected),
                    onInspect: _current(host)
                        ? () => _inspect(context, host.id)
                        : null,
                  )
              ];
              return SingleChildScrollView(
                key: const Key('device-prototype-scroll'),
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
                                                color:
                                                    colors.onSurfaceVariant)),
                                  ])),
                              IconButton(
                                  onPressed: monitor.loadingInventory
                                      ? null
                                      : () {
                                          onRefreshConnections?.call();
                                          unawaited(monitor.refresh());
                                        },
                                  tooltip: 'Refresh devices',
                                  icon: const Icon(Icons.refresh, size: 19)),
                            ])),
                        const SizedBox(height: 16),
                        Padding(
                            padding: const EdgeInsetsDirectional.only(
                                start: 1, bottom: 8),
                            child: Row(children: [
                              Expanded(
                                  child: Text('DEVICE INVENTORY',
                                      style: theme.textTheme.labelSmall
                                          ?.copyWith(
                                              color: colors.onSurfaceVariant,
                                              letterSpacing: 1.3,
                                              fontWeight: FontWeight.w700))),
                              if (available && hosts.isNotEmpty)
                                Text('$updated of ${hosts.length} reporting',
                                    style: theme.textTheme.labelMedium
                                        ?.copyWith(
                                            color: colors.onSurfaceVariant)),
                            ])),
                        if (connectionError != null) ...[
                          _Panel(child: Text(connectionError!)),
                          const SizedBox(height: 8),
                        ],
                        if (monitor.inventoryError != null) ...[
                          _Panel(
                              child: Text(hosts.isEmpty
                                  ? 'No device data. Check that the monitoring service is running.'
                                  : 'The service could not refresh devices. Current readings are hidden.')),
                          if (hosts.isNotEmpty) const SizedBox(height: 8),
                        ] else if (hosts.isEmpty)
                          _Panel(
                              child: Text(monitor.loadingInventory
                                  ? 'Waiting for the monitoring service…'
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
            })),
          ]);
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
      this.connection,
      this.connectionBusy = false,
      this.onConnectionChange});
  final MonitoringHost host;
  final bool available;
  final VoidCallback? onInspect;
  final PreviewConnection? connection;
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
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _IconTile(host.connectionMethod == 'local'
            ? Icons.laptop_outlined
            : Icons.memory_outlined),
        const SizedBox(width: 10),
        Expanded(
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(host.name, style: _title(theme)?.copyWith(fontSize: 16)),
          Text(method,
              style: theme.textTheme.labelMedium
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
        TextButton(onPressed: onInspect, child: const Text('Details')),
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
  const _Panel({required this.child, this.padding = const EdgeInsets.all(12)});
  final Widget child;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) =>
      GlassSurface(satin: true, radius: 14, padding: padding, child: child);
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
