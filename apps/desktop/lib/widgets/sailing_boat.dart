import 'package:flutter/material.dart';

import '../app/theme.dart';
import 'pixel_boat.dart';

/// The brand mark in motion: the boat rides a slow swell while a turn runs.
///
/// This is the one animated moment the product keeps. It says "something is
/// happening on your behalf" without a spinner, and it is the only place the
/// boat moves, so it stays a sign of life rather than decoration. When the
/// system asks for reduced motion the boat stays put and only the label
/// reports progress.
class SailingBoat extends StatefulWidget {
  const SailingBoat({super.key, this.size = 18});

  final double size;

  @override
  State<SailingBoat> createState() => _SailingBoatState();
}

class _SailingBoatState extends State<SailingBoat>
    with SingleTickerProviderStateMixin {
  late final AnimationController _swell =
      AnimationController(vsync: this, duration: OdessyTokens.motionAmbient);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context)) {
      _swell
        ..stop()
        ..value = 0;
    } else if (!_swell.isAnimating) {
      _swell.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _swell.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (MediaQuery.disableAnimationsOf(context)) {
      return PixelBoat(size: widget.size);
    }
    return AnimatedBuilder(
        animation: _swell,
        builder: (context, child) => Transform.translate(
            offset: Offset(0, _swell.value * 2 - 1), child: child),
        child: PixelBoat(size: widget.size));
  }
}
