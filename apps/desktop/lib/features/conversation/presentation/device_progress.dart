import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

/// The assistant explains the result; this view keeps its evidence nearby.
class DeviceResultCard extends StatelessWidget {
  const DeviceResultCard({super.key, required this.job, this.image});
  final DeviceJob job;
  final Uint8List? image;

  @override
  Widget build(BuildContext context) {
    final pending = job.state == 'queued' || job.state == 'running';
    final simulatedImage = image != null && job.result?['simulated'] == true;
    return Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (pending)
            Semantics(
                liveRegion: true,
                child: Row(children: [
                  const SizedBox(
                      width: 14,
                      height: 14,
                      child: CircularProgressIndicator(strokeWidth: 2)),
                  const SizedBox(width: 8),
                  Text('Checking ${job.alias}…'),
                ])),
          if (job.state == 'unconfirmed')
            Text('Outcome unknown · ${job.alias}',
                style: Theme.of(context).textTheme.labelLarge),
          if (image != null)
            Semantics(
                label: simulatedImage
                    ? 'Simulated test image from ${job.alias}'
                    : 'Image returned by ${job.alias}',
                child: ConstrainedBox(
                    constraints:
                        const BoxConstraints(maxHeight: 320, maxWidth: 480),
                    child: Image.memory(image!,
                        key: ValueKey('device-image-${job.id}'),
                        width: 240,
                        height: 180,
                        fit: BoxFit.contain,
                        filterQuality: FilterQuality.none,
                        errorBuilder: (_, error, stack) => const Text(
                            'The recorded image could not be displayed.')))),
          if (simulatedImage)
            Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text('Simulated test image',
                    style: Theme.of(context).textTheme.bodySmall)),
          ExpansionTile(
            key: ValueKey('device-details-${job.id}'),
            tilePadding: EdgeInsets.zero,
            childrenPadding: const EdgeInsets.only(bottom: 12),
            title: Text('Details · ${job.alias}',
                style: Theme.of(context).textTheme.bodySmall),
            children: [
              Align(
                  alignment: Alignment.centerLeft,
                  child: SelectableText(
                      const JsonEncoder.withIndent('  ').convert({
                    'device': job.deviceId,
                    'operation': job.operation,
                    'state': job.state,
                    'job': job.id,
                    'session': job.sessionId,
                    'generation': job.generation,
                    'dispatched': job.dispatched,
                    'cancel_requested': job.cancelRequested,
                    if (job.reason != null) 'reason': job.reason,
                    if (job.result != null) 'result': job.result,
                    if (job.artifact != null) 'artifact': job.artifact!.id,
                  })))
            ],
          ),
        ]));
  }
}
