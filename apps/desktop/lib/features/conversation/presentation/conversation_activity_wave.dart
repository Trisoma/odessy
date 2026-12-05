import 'package:flutter/material.dart';

class ConversationActivityWave extends StatelessWidget {
  const ConversationActivityWave({super.key});

  @override
  Widget build(BuildContext context) => RepaintBoundary(
        child: MediaQuery.disableAnimationsOf(context)
            ? _waveTrack(context, 0)
            : const _SweepingWave(),
      );
}

class _SweepingWave extends StatefulWidget {
  const _SweepingWave();

  @override
  State<_SweepingWave> createState() => _SweepingWaveState();
}

class _SweepingWaveState extends State<_SweepingWave>
    with SingleTickerProviderStateMixin {
  late final AnimationController _sweep = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2500),
  )..repeat(reverse: true);

  @override
  void dispose() {
    _sweep.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
        animation: _sweep,
        builder: (context, _) => _waveTrack(
          context,
          Curves.easeInOut.transform(_sweep.value) - .5,
        ),
      );
}

Widget _waveTrack(BuildContext context, double offset) {
  final colors = Theme.of(context).colorScheme;
  return SizedBox(
    width: 34,
    height: 7,
    child: DecoratedBox(
      key: const Key('conversation-activity-track'),
      decoration: BoxDecoration(
        borderRadius: const BorderRadius.all(Radius.circular(4)),
        border: Border.all(color: colors.outlineVariant),
        gradient: LinearGradient(
          begin: Alignment(offset - .85, 0),
          end: Alignment(offset + .85, 0),
          colors: [colors.surface, colors.primary, colors.surface],
        ),
      ),
    ),
  );
}
