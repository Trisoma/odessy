import 'dart:async';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../app/ssh_connection_controller.dart';

class SshDeviceControls extends StatefulWidget {
  const SshDeviceControls(
      {super.key, required this.controller, required this.host});
  final SshConnectionController controller;
  final MonitoringHost host;

  @override
  State<SshDeviceControls> createState() => _SshDeviceControlsState();
}

class _SshDeviceControlsState extends State<SshDeviceControls> {
  SshConnectionController get controller => widget.controller;

  @override
  void initState() {
    super.initState();
    // Load the SSH target and existing grants when entering directly from Devices.
    if (!controller.busy) unawaited(controller.load());
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: controller,
        builder: (context, _) {
          final c = controller;
          if (widget.host.connectionMethod != 'ssh' ||
              widget.host.trust == 'revoked') {
            return const SizedBox.shrink();
          }
          return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (c.hardwareAvailable) _hardwareCard(context, c),
                if (c.targetHostId == widget.host.id &&
                    c.api is SshExecutionApi)
                  Card(
                      child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                    c.selectedExecution == null
                                        ? 'Remote agent commands'
                                        : 'SSH command target: ${c.selectedExecution!['target']}',
                                    style: Theme.of(context)
                                        .textTheme
                                        .titleMedium),
                                const SizedBox(height: 8),
                                const Text(
                                    'Custom engine preview · POSIX shell commands run as the SSH user WITHOUT a remote sandbox. Every exact command needs approval. Stop closes the SSH channel; detached remote processes may survive. No remote file inspector or interactive terminal.'),
                                const SizedBox(height: 8),
                                FilledButton.icon(
                                    key: const Key('ssh-execution'),
                                    onPressed: c.busy
                                        ? null
                                        : () => c.setSelectedExecution(
                                            c.selectedExecution == null),
                                    icon: const Icon(Icons.terminal),
                                    label: Text(c.selectedExecution == null
                                        ? 'Use for agent commands'
                                        : 'Disconnect agent commands')),
                                if (c.error.isNotEmpty)
                                  Semantics(
                                    liveRegion: true,
                                    child: Text(c.error,
                                        style: TextStyle(
                                            color: Theme.of(context)
                                                .colorScheme
                                                .error)),
                                  ),
                              ]))),
              ]);
        },
      );
  Future<void> _enableHardware(BuildContext context, String hostId) async {
    final service = controller.api;
    final name = widget.host.name;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Enable camera and mount for $name?'),
        content: const Text(
          'Odessy will check which controls are available. Each action still needs approval in Chat.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Enable'),
          ),
        ],
      ),
    );
    if (mounted &&
        confirmed == true &&
        identical(service, controller.api) &&
        controller.targetHostId == hostId) {
      await controller.enableHardware(hostId);
    }
  }

  Future<void> _renameHardware(BuildContext context, Json device) async {
    final service = controller.api;
    final form = GlobalKey<FormState>();
    var alias = device['alias'] as String;
    final updated = await showDialog<String>(
      context: context,
      builder: (context) {
        void submit() {
          if (form.currentState?.validate() == true) {
            Navigator.pop(context, alias.trim());
          }
        }

        return AlertDialog(
          title: const Text('Rename device'),
          content: Form(
            key: form,
            child: TextFormField(
              autofocus: true,
              initialValue: alias,
              maxLength: 120,
              decoration: const InputDecoration(labelText: 'Device name'),
              validator: (value) => value == null || value.trim().isEmpty
                  ? 'Enter a device name.'
                  : null,
              onChanged: (value) => alias = value,
              onFieldSubmitted: (_) => submit(),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel'),
            ),
            FilledButton(onPressed: submit, child: const Text('Rename')),
          ],
        );
      },
    );
    if (mounted && updated != null && identical(service, controller.api)) {
      await controller.renameHardware(device['id'] as String, updated);
    }
  }

  Widget _hardwareCard(BuildContext context, SshConnectionController c) {
    final hostId = widget.host.id;
    final selected = c.hardwareForHost(hostId);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Camera and mount',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            const Text(
              'Use an enabled device by name in a Custom chat. Approve each action in Chat.',
            ),
            if (c.hardwareError.isNotEmpty)
              Semantics(
                liveRegion: true,
                child: Text(
                  c.hardwareError,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (c.busyAction == 'hardware') const LinearProgressIndicator(),
            if (hostId == c.targetHostId &&
                c.target?['target']?['connected'] != false)
              FilledButton.icon(
                key: const Key('ssh-enable-hardware'),
                onPressed:
                    c.busy ? null : () => _enableHardware(context, hostId),
                icon: const Icon(Icons.videocam_outlined),
                label: Text(
                  selected == null
                      ? 'Enable camera and mount'
                      : 'Recheck capabilities',
                ),
              ),
            if (selected case final device?) ...[
              const Divider(),
              Text(
                device['alias'] as String,
                style: Theme.of(context).textTheme.titleSmall,
              ),
              Wrap(
                spacing: 18,
                runSpacing: 8,
                children: [
                  for (final (label, capability) in const [
                    ('Status', 'device.status'),
                    ('Photo', 'device.image'),
                    ('Calibrated motion', 'servo.move'),
                  ])
                    _capability(
                      context,
                      label,
                      (device['capabilities'] as List?)?.contains(capability) ==
                              true
                          ? 'available'
                          : 'unavailable',
                    ),
                ],
              ),
              if ((device['capabilities'] as List?)?.contains('servo.move') !=
                  true)
                const Text(
                    'Motion requires a running PWM service and a supervised mount reference recorded since the Pi last started. Recheck capabilities after setup.'),
              Wrap(
                spacing: 8,
                children: [
                  TextButton(
                    onPressed:
                        c.busy ? null : () => _renameHardware(context, device),
                    child: const Text('Rename'),
                  ),
                  TextButton(
                    onPressed: c.busy
                        ? null
                        : () => c.disableHardware(device['id'] as String),
                    child: const Text('Disable camera and mount'),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _capability(BuildContext context, String label, String value) =>
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label,
              style: Theme.of(context)
                  .textTheme
                  .bodySmall
                  ?.copyWith(fontSize: 10)),
          Text(value),
        ],
      );
}
