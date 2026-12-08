import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

/// Reports the service inventory without choosing a target or granting access.
class ChatDeviceStatus extends StatelessWidget {
  const ChatDeviceStatus(
      {super.key, required this.devices, required this.connected});
  final List<ChatDevice> devices;
  final bool connected;

  @override
  Widget build(BuildContext context) {
    final count = devices.where((device) => device.connected).length;
    final label = !connected || devices.isEmpty
        ? 'Device status unavailable'
        : '$count ${count == 1 ? 'device' : 'devices'} connected';
    return Semantics(
      key: const Key('chat-device-status'),
      container: true,
      label: label,
      child: ExcludeSemantics(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(Icons.wifi_tethering,
                size: 14,
                color: Theme.of(context).colorScheme.onSurfaceVariant),
            const SizedBox(width: 6),
            Flexible(
                child: Text(label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.bodySmall)),
          ]),
        ),
      ),
    );
  }
}
