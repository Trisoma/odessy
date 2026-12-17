import 'dart:async';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../app/ssh_connection_controller.dart';

/// Shared alias-edit dialog for SSH targets and hardware devices.
Future<String?> showSshRenameDialog(
  BuildContext context, {
  required String initial,
}) async {
  final form = GlobalKey<FormState>();
  var alias = initial;
  return showDialog<String>(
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
}

/// One labelled SSH capability and its reported value.
class SshCapability extends StatelessWidget {
  const SshCapability({super.key, required this.label, required this.value});

  final String label, value;

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style:
                Theme.of(context).textTheme.bodySmall?.copyWith(fontSize: 10),
          ),
          Text(value),
        ],
      );
}

/// Hardware access controls for one SSH device.
class SshHardwareCard extends StatefulWidget {
  const SshHardwareCard({
    super.key,
    required this.controller,
    required this.hostId,
    required this.deviceName,
    this.showAllDevices = false,
  });

  final SshConnectionController controller;
  final String? hostId;
  final String deviceName;
  final bool showAllDevices;

  @override
  State<SshHardwareCard> createState() => _SshHardwareCardState();
}

class _SshHardwareCardState extends State<SshHardwareCard> {
  SshConnectionController get controller => widget.controller;

  Future<void> _enableHardware() async {
    final owner = controller;
    final service = owner.api;
    final hostId = widget.hostId;
    if (hostId == null) return;
    final generation = owner.targetForHost(hostId)?['generation'];
    final name = widget.deviceName;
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
    if (!mounted ||
        confirmed != true ||
        !identical(owner, controller) ||
        !identical(service, owner.api) ||
        widget.hostId != hostId) {
      return;
    }
    final target = owner.targetForHost(hostId);
    if (target != null &&
        target['connected'] != false &&
        target['generation'] == generation) {
      await owner.enableHardware(hostId);
    }
  }

  Future<void> _renameHardware(Json device) async {
    final owner = controller;
    final service = owner.api;
    final hostId = widget.hostId;
    final deviceId = device['id'] as String;
    final updated = await showSshRenameDialog(
      context,
      initial: device['alias'] as String,
    );
    if (!mounted ||
        updated == null ||
        !identical(owner, controller) ||
        !identical(service, owner.api) ||
        widget.hostId != hostId ||
        !owner.hardwareDevices.any((current) =>
            current['id'] == deviceId &&
            current['generation'] == device['generation'])) {
      return;
    }
    await owner.renameHardware(deviceId, updated);
  }

  @override
  Widget build(BuildContext context) {
    final c = controller;
    final target = c.targetForHost(widget.hostId);
    final selected = c.hardwareForHost(widget.hostId);
    final devices = widget.showAllDevices
        ? c.hardwareDevices
        : [if (selected != null) selected];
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
            if (target != null && target['connected'] != false)
              FilledButton.icon(
                key: const Key('ssh-enable-hardware'),
                onPressed: c.busy ? null : _enableHardware,
                icon: const Icon(Icons.videocam_outlined),
                label: Text(
                  selected == null
                      ? 'Enable camera and mount'
                      : 'Recheck capabilities',
                ),
              ),
            for (final device in devices) ...[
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
                    SshCapability(
                      label: label,
                      value: (device['capabilities'] as List?)?.contains(
                                capability,
                              ) ==
                              true
                          ? 'available'
                          : 'unavailable',
                    ),
                ],
              ),
              if ((device['capabilities'] as List?)?.contains('servo.move') !=
                  true)
                const Text(
                  'Motion requires a running PWM service and a supervised mount reference recorded since the Pi last started. Recheck capabilities after setup.',
                ),
              Wrap(
                spacing: 8,
                children: [
                  if (widget.showAllDevices || target?['generation'] is! String)
                    TextButton(
                      onPressed: c.busy ? null : () => _renameHardware(device),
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
}

/// Explicit command-access toggle for one SSH device.
class SshExecutionCard extends StatelessWidget {
  const SshExecutionCard({
    super.key,
    required this.controller,
    required this.hostId,
    this.showError = false,
  });

  final SshConnectionController controller;
  final String? hostId;
  final bool showError;

  @override
  Widget build(BuildContext context) {
    final selected = controller.executionForHost(hostId);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              selected == null
                  ? 'Remote agent commands'
                  : 'SSH command target: ${selected['target']}',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            const Text(
              'Custom engine preview · POSIX shell commands run as the SSH user WITHOUT a remote sandbox. Every exact command needs approval. Stop closes the SSH channel; detached remote processes may survive. No remote file inspector or interactive terminal.',
            ),
            const SizedBox(height: 8),
            FilledButton.icon(
              key: const Key('ssh-execution'),
              onPressed: controller.busy
                  ? null
                  : () => controller.setExecutionForHost(
                        hostId,
                        selected == null,
                      ),
              icon: const Icon(Icons.terminal),
              label: Text(
                selected == null
                    ? 'Use for agent commands'
                    : 'Disconnect agent commands',
              ),
            ),
            if (showError && controller.error.isNotEmpty)
              Semantics(
                liveRegion: true,
                child: Text(
                  controller.error,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class SshDeviceControls extends StatefulWidget {
  const SshDeviceControls({
    super.key,
    required this.controller,
    required this.host,
    this.onRename,
  });
  final SshConnectionController controller;
  final MonitoringHost host;
  final Future<void> Function()? onRename;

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

  Future<void> _renameTarget(
    BuildContext context, {
    required String initial,
  }) async {
    final owner = controller;
    final service = owner.api;
    final hostId = widget.host.id;
    final generation = owner.targetForHost(hostId)?['generation'];
    final updated = await showSshRenameDialog(context, initial: initial);
    if (!mounted ||
        updated == null ||
        !identical(owner, controller) ||
        !identical(service, owner.api) ||
        widget.host.id != hostId ||
        owner.targetForHost(hostId)?['generation'] != generation) {
      return;
    }
    await owner.renameTarget(hostId, updated);
    if (mounted &&
        identical(owner, controller) &&
        identical(service, owner.api) &&
        widget.host.id == hostId &&
        owner.error.isEmpty) {
      await widget.onRename?.call();
    }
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
          final hostId = widget.host.id;
          final target = c.targetForHost(hostId);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (target?['temporary'] == true &&
                  target?['generation'] is String &&
                  c.api is SshManagedDeviceApi)
                OutlinedButton.icon(
                  key: const Key('ssh-rename-device'),
                  onPressed: c.busy
                      ? null
                      : () => _renameTarget(
                            context,
                            initial: target!['display_name'] as String? ??
                                widget.host.name,
                          ),
                  icon: const Icon(Icons.edit_outlined),
                  label: const Text('Rename device'),
                ),
              if (target?['connected'] == false)
                const Text('Reconnect this device to use SSH access.'),
              if (c.hardwareAvailable)
                SshHardwareCard(
                  controller: c,
                  hostId: hostId,
                  deviceName: widget.host.name,
                ),
              if (target != null &&
                  target['connected'] != false &&
                  c.api is SshExecutionApi &&
                  (c.api is SshManagedDeviceApi || c.targetHostId == hostId))
                SshExecutionCard(
                    controller: c, hostId: hostId, showError: true),
            ],
          );
        },
      );
}
