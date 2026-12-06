import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

/// Device progress stays in the chat rather than only in the inspector.
class DeviceProgress extends StatelessWidget {
  const DeviceProgress({super.key, required this.events});
  final List<SessionEvent> events;

  @override
  Widget build(BuildContext context) {
    final messages = events
        .where((e) => e.type == 'progress')
        .map((e) => e.data['message'])
        .whereType<String>()
        .where((s) =>
            s.startsWith('device.status ') || s.startsWith('device.image '))
        .toList();
    if (messages.isEmpty) return const SizedBox.shrink();
    return Semantics(
      liveRegion: true,
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(12),
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Simulated device jobs',
                style: Theme.of(context).textTheme.titleSmall),
            for (final message in messages) SelectableText(message),
          ]),
        ),
      ),
    );
  }
}
