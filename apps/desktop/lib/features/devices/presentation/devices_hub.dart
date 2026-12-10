import 'dart:async';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';
import '../../../app/session_controller.dart';
import '../../../app/ssh_connection_controller.dart';
import '../../monitoring/controllers/monitor_controller.dart';
import '../../monitoring/presentation/monitor_page.dart';
import '../controllers/device_monitoring_controller.dart';
import 'device_monitor_inventory.dart';
import 'devices.dart';
import 'monitoring_details.dart';
import 'monitoring_history.dart';
import 'ssh_device_controls.dart';

/// Groups existing device inspection, monitoring and native connection tools.
///
/// In live mode it drives exactly one monitoring owner: when [devices] is
/// supplied it is the only poller, so the legacy [monitoring] controller is not
/// started next to it. Demo mode keeps the fixture path.
class DevicesHub extends StatefulWidget {
  const DevicesHub(
      {super.key,
      required this.session,
      required this.monitoring,
      required this.onConnect,
      this.devices,
      this.ssh,
      this.onManagePairing,
      this.initialPerformance = false});
  final DesktopSession session;
  final MonitorController monitoring;
  final VoidCallback? onConnect;

  /// Verified inventory/monitoring owner. Null keeps the demo and legacy paths.
  final DeviceMonitoringController? devices;
  final SshConnectionController? ssh;
  final VoidCallback? onManagePairing;
  final bool initialPerformance;
  @override
  State<DevicesHub> createState() => _DevicesHubState();
}

class _DevicesHubState extends State<DevicesHub> {
  late bool performance;
  bool details = false;
  String device = 'This computer';
  String? connectionMessage;
  bool disconnecting = false;

  @override
  void initState() {
    super.initState();
    performance = widget.initialPerformance;
    final devices = widget.devices;
    if (devices != null) {
      // One owner for inventory, metrics and events; bind is idempotent.
      devices.bind(widget.session.api);
    } else if (!widget.session.api.isDemo) {
      widget.monitoring.bind(widget.session.api);
    }
  }

  void _select(MonitoringHost host) {
    widget.devices?.select(host.id);
    setState(() => details = true);
  }

  @override
  Widget build(BuildContext context) {
    final devices = widget.devices;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(
          padding: const EdgeInsets.all(24),
          child: Wrap(
              spacing: 12,
              runSpacing: 12,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                ChoiceChip(
                    label: const Text('Overview'),
                    selected: !performance,
                    onSelected: (_) => setState(() {
                          performance = false;
                          details = false;
                        })),
                ChoiceChip(
                    label: const Text('Performance'),
                    selected: performance,
                    onSelected: (_) {
                      if (devices == null) {
                        widget.monitoring.bind(widget.session.api);
                      }
                      setState(() => performance = true);
                    }),
                if (devices == null || performance || details)
                  OutlinedButton.icon(
                      onPressed: widget.onConnect,
                      icon: const Icon(Icons.add, size: 18),
                      label: const Text('Connect a device')),
                if (details && !performance)
                  TextButton.icon(
                      onPressed: () => setState(() => details = false),
                      icon: const Icon(Icons.arrow_back, size: 18),
                      label: const Text('All computers')),
                if (widget.session.api.isDemo &&
                    !performance &&
                    devices == null)
                  DropdownButton<String>(
                      value: device,
                      items: [
                        for (final value in [
                          'This computer',
                          'Jetson',
                          'Laptop host'
                        ])
                          DropdownMenuItem(value: value, child: Text(value))
                      ],
                      onChanged: (value) => setState(() => device = value!)),
                if (devices != null && details && !performance)
                  TextButton.icon(
                      onPressed: devices.loadingInventory
                          ? null
                          : () => unawaited(devices.refresh()),
                      icon: const Icon(Icons.refresh, size: 18),
                      label: const Text('Refresh inventory')),
              ])),
      Expanded(
          child: performance
              ? (devices != null
                  ? _livePerformance(context, devices)
                  : MonitorPage(controller: widget.monitoring))
              : devices != null
                  ? (details
                      ? _liveDetails(context, devices)
                      : _overview(devices))
                  : widget.session.api.isDemo
                      ? DevicePage(
                          device: device,
                          controller: widget.session,
                          onPair: widget.onConnect)
                      : _legacyInventory(context)),
    ]);
  }

  Widget _overview(DeviceMonitoringController devices) {
    final ssh = widget.ssh;
    Widget inventory() => DeviceMonitorInventory.desktop(
          monitor: devices,
          onInspect: _select,
          onConnect: widget.onConnect,
          connectionBusy: disconnecting || ssh?.busy == true,
          actionMessage: connectionMessage,
          onDisconnect: ssh != null && ssh.api is SshDeviceTargetApi
              ? (host) => unawaited(_disconnect(devices, ssh, host))
              : null,
        );
    return ssh == null
        ? inventory()
        : ListenableBuilder(listenable: ssh, builder: (_, __) => inventory());
  }

  Future<void> _disconnect(DeviceMonitoringController devices,
      SshConnectionController ssh, MonitoringHost host) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Disconnect ${host.name}?'),
        content: const Text(
            'Odessy will stop monitoring this SSH device and remove its camera, mount, and command access. Your SSH keys will not change.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Disconnect'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true || !identical(ssh, widget.ssh)) return;
    if (ssh.busy) {
      setState(() => connectionMessage =
          'Wait for the current SSH operation to finish, then try again.');
      return;
    }
    setState(() {
      disconnecting = true;
      connectionMessage = 'Disconnecting ${host.name}…';
    });
    await ssh.remove(expectedHostId: host.id);
    if (!mounted || !identical(ssh, widget.ssh)) return;
    await Future.wait([devices.refresh(), widget.session.refresh()]);
    if (!mounted) return;
    setState(() {
      disconnecting = false;
      connectionMessage = ssh.error.isNotEmpty ? ssh.error : ssh.message;
    });
  }

  Widget _liveDetails(BuildContext context, DeviceMonitoringController c) =>
      DevicePage(
          key: ValueKey('device-details-${c.selectedId}'),
          device: c.inspectedHost?.name ?? c.selectedHost?.name ?? '',
          host: c.inspectedHost,
          controller: widget.session,
          onManagePairing: widget.onManagePairing,
          deviceControls: switch ((
            c.inspectedHost ?? c.selectedHost,
            widget.ssh
          )) {
            (final host?, final ssh?) when host.connectionMethod == 'ssh' =>
              SshDeviceControls(
                  controller: ssh, host: host, onRename: c.refresh),
            _ => null,
          },
          monitoringOverview: MonitoringDetails(
              showHeader: true,
              host: c.inspectedHost,
              report: c.metrics,
              loading: c.loadingMetrics || c.loadingInventory,
              retained: c.metricsRetained,
              error: c.metricsError ?? c.inventoryError,
              demo: c.demo,
              onRefresh: () => unawaited(c.refreshSelected())),
          monitoringHistory:
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            DropdownButton<HistoryWindow>(
                key: const Key('monitoring-history-window'),
                isExpanded: true,
                value: c.window,
                items: [
                  for (final item in HistoryWindow.values)
                    DropdownMenuItem(value: item, child: Text(item.label))
                ],
                onChanged: (value) {
                  if (value != null) c.setWindow(value);
                }),
            MonitoringHistory(
                host: c.inspectedHost,
                report: c.history,
                loading: c.loadingHistory,
                retained: c.historyRetained,
                error: c.historyError,
                degradation: c.degradation,
                demo: c.demo,
                onRefresh: () => unawaited(c.refreshHistory())),
          ]));

  Widget _livePerformance(BuildContext context, DeviceMonitoringController c) =>
      ListenableBuilder(
          listenable: c,
          builder: (context, _) =>
              ListView(padding: const EdgeInsets.all(24), children: [
                Row(children: [
                  Expanded(
                      child: Text('Monitoring performance',
                          style: Theme.of(context).textTheme.titleLarge)),
                  IconButton(
                      tooltip: 'Refresh monitoring',
                      onPressed: c.loadingInventory
                          ? null
                          : () => unawaited(c.refresh()),
                      icon: const Icon(Icons.refresh)),
                ]),
                const Text(
                    'Only fields the collector reported are shown. Unknown, denied and stale readings are labelled, never replaced by zero.'),
                const SizedBox(height: 12),
                if (c.hosts.isEmpty && c.loadingInventory)
                  const LinearProgressIndicator()
                else if (c.hosts.isEmpty && c.inventoryError != null)
                  Text(c.inventoryError!)
                else if (c.hosts.isEmpty)
                  const Card(
                      child: ListTile(
                          leading: Icon(Icons.devices_other_outlined),
                          title: Text('No verified computers yet'),
                          subtitle: Text(
                              'Performance appears after a computer reports monitoring data.'))),
                if (c.hosts.isNotEmpty)
                  Wrap(spacing: 8, runSpacing: 8, children: [
                    for (final h in c.hosts)
                      ChoiceChip(
                          label: Text('${h.name} · ${h.connectivity}'),
                          selected: h.id == c.selectedId,
                          onSelected: (_) => c.select(h.id))
                  ]),
                const SizedBox(height: 12),
                if (c.selectedId != null)
                  MonitoringDetails(
                      host: c.inspectedHost,
                      report: c.metrics,
                      loading: c.loadingMetrics || c.loadingInventory,
                      retained: c.metricsRetained,
                      error: c.metricsError ?? c.inventoryError,
                      demo: c.demo,
                      showHeader: false,
                      onRefresh: () => unawaited(c.refreshSelected())),
                if (c.selectedId != null) ...[
                  const SizedBox(height: 8),
                  Text('CPU history · ${c.window.label}',
                      style: Theme.of(context).textTheme.titleMedium),
                  MonitoringHistory(
                      host: c.inspectedHost,
                      report: c.history,
                      loading: c.loadingHistory,
                      retained: c.historyRetained,
                      error: c.historyError,
                      degradation: c.degradation,
                      demo: c.demo,
                      onRefresh: () => unawaited(c.refreshHistory())),
                ],
              ]));

  Widget _legacyInventory(BuildContext context) => ListenableBuilder(
      listenable: widget.monitoring,
      builder: (context, _) =>
          ListView(padding: const EdgeInsets.all(24), children: [
            Text('Device inventory',
                style: Theme.of(context).textTheme.titleLarge),
            const Text(
                'Inspection only. Online status never grants tool access or changes the coordinator.'),
            if (widget.monitoring.busy) const LinearProgressIndicator(),
            if (widget.monitoring.message.isNotEmpty)
              Text(widget.monitoring.message),
            if (widget.monitoring.hosts.isEmpty)
              const Text(
                  'No verified inventory available. Connect a device through pairing or check monitoring access.'),
            for (final host in widget.monitoring.hosts)
              Card(
                  child: ListTile(
                key: ValueKey('inventory-${host.id}'),
                title: Text(host.name),
                subtitle: SelectableText(
                    'Identity: ${host.id}\nTrust: ${host.trust} · Connection: ${host.connectivity} · Telemetry: ${host.access}'),
                trailing: IconButton(
                    tooltip: 'Inspect performance',
                    icon: const Icon(Icons.monitor_heart_outlined),
                    onPressed: () {
                      widget.monitoring.select(host.id);
                      setState(() => performance = true);
                    }),
              )),
            const SizedBox(height: 16),
            TextButton(
                onPressed:
                    widget.monitoring.busy ? null : widget.monitoring.refresh,
                child: const Text('Refresh inventory')),
          ]));
}
