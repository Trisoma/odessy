import 'package:flutter/material.dart';

import '../controllers/device_monitoring_controller.dart';
import 'device_monitor_inventory.dart';
import 'monitoring_details.dart';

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
  final Map<String, DeviceMonitorConnection> connections;
  final bool connectionBusy;
  final String? connectionError;
  final void Function(String, bool)? onConnectionChange;
  final VoidCallback? onRefreshConnections;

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
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(children: [
      Padding(
          padding: const EdgeInsetsDirectional.only(
              start: 20, top: 3, end: 12, bottom: 3),
          child: Row(children: [
            const Icon(Icons.devices_outlined, size: 18),
            const SizedBox(width: 8),
            Expanded(
                child: Text('Devices',
                    style: theme.textTheme.titleSmall?.copyWith(
                        fontFamily: 'OdessyJakarta',
                        fontWeight: FontWeight.w700))),
            Text('Simulated fleet', style: theme.textTheme.labelMedium),
            const SizedBox(width: 8),
            themeControl,
          ])),
      const Divider(height: 1),
      Expanded(
        child: DeviceMonitorInventory.preview(
          monitor: monitor,
          connections: connections,
          connectionBusy: connectionBusy,
          connectionError: connectionError,
          onConnectionChange: onConnectionChange,
          onRefreshConnections: onRefreshConnections,
          onInspect: (host) => _inspect(context, host.id),
        ),
      ),
    ]);
  }
}
