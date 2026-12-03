import 'package:flutter/material.dart';

import '../app/theme.dart';

/// How a status badge reads: healthy, needs attention, or simply set.
///
/// The tones exist so call sites cannot paste a raw [Color] that fails contrast
/// in one appearance. Each tone resolves to a scheme color, and the tint behind
/// it is blended against [ColorScheme.surface] so the label keeps at least
/// 4.5:1 in light and dark.
enum StatusTone { positive, caution, neutral }

/// Compact status label for window chrome and toolbars.
///
/// The label is real text, not an icon, so the state survives for screen
/// readers and for anyone who cannot tell the tints apart. It is set at 10 px,
/// Apple's minimum for desktop text, rather than the smaller chrome size that
/// reads as decoration.
class OdessyStatusBadge extends StatelessWidget {
  const OdessyStatusBadge(
      {super.key, required this.label, this.tone = StatusTone.neutral});

  final String label;
  final StatusTone tone;

  Color _ink(ColorScheme scheme) => switch (tone) {
        StatusTone.positive => scheme.primary,
        StatusTone.caution => scheme.tertiary,
        StatusTone.neutral => scheme.onSurfaceVariant,
      };

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final ink = _ink(scheme);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(
          color: Color.alphaBlend(ink.withValues(alpha: .12), scheme.surface),
          borderRadius: BorderRadius.circular(OdessyTokens.radiusXSmall)),
      child: Text(label,
          style: TextStyle(
              color: ink,
              fontSize: 10,
              fontWeight: FontWeight.w600,
              letterSpacing: .8,
              height: 1.2)),
    );
  }
}
