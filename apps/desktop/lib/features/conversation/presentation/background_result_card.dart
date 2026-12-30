import 'package:flutter/material.dart';

class BackgroundResultCard extends StatelessWidget {
  const BackgroundResultCard({
    super.key,
    required this.state,
    required this.text,
    this.historical = false,
  });

  final String? state;
  final String text;
  final bool historical;

  @override
  Widget build(BuildContext context) {
    final status = switch (state) {
      'queued' => historical ? 'Last reported: queued' : 'Queued',
      'running' => historical ? 'Last reported: running' : 'Running',
      'cancelling' => historical ? 'Last reported: cancelling' : 'Cancelling',
      'completed' => 'Completed',
      'cancelled' => 'Cancelled',
      'failed' => 'Failed',
      'needs_attention' => 'Needs attention · outcome unconfirmed',
      _ => 'Status unavailable',
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Background task · $status',
              style: Theme.of(context).textTheme.labelLarge,
            ),
            if (text.isNotEmpty) ...[
              const SizedBox(height: 6),
              SelectableText(text),
            ],
          ],
        ),
      ),
    );
  }
}
