import 'dart:ui';

import 'package:flutter/material.dart';

import '../app/theme.dart';

/// Restrained navigation chrome; never use behind long-form content.
/// This is a Flutter frosted material, not native Apple Liquid Glass.
class GlassSurface extends StatelessWidget {
  const GlassSurface({
    super.key,
    required this.child,
    this.padding = EdgeInsets.zero,
    this.radius = OdessyTokens.radiusLarge,
    this.reduceTransparency = false,
    this.satin = false,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final bool reduceTransparency;
  final bool satin;

  @override
  Widget build(BuildContext context) {
    final media = MediaQuery.maybeOf(context);
    final opaque = reduceTransparency ||
        (media?.highContrast ?? false) ||
        (media?.disableAnimations ?? false);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    // Diffuse the brushed canvas grain without making the satin panel opaque.
    final satinBlur = theme.extension<OdessySurfaceStyle>()?.texture ==
            OdessyTexture.brushedGreen
        ? 16.0
        : 3.0;
    final base = scheme.surfaceContainer;
    final panel = DecoratedBox(
      decoration: BoxDecoration(
        color: base.withValues(
            alpha: opaque
                ? 1
                : satin
                    ? .18
                    : .86),
        gradient: satin && !opaque
            ? LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [
                    scheme.onSurface.withValues(alpha: .075),
                    Colors.transparent,
                    scheme.primary.withValues(alpha: .04),
                  ],
                stops: const [
                    0,
                    .45,
                    1
                  ])
            : null,
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(
          color: satin && !opaque
              ? scheme.onSurface.withValues(alpha: .18)
              : scheme.outlineVariant,
        ),
      ),
      child: Material(
          type: MaterialType.transparency,
          child: Padding(padding: padding, child: child)),
    );
    return ClipRRect(
      borderRadius: BorderRadius.circular(radius),
      child: opaque
          ? panel
          : BackdropFilter(
              filter: ImageFilter.blur(
                  sigmaX: satin ? satinBlur : 10,
                  sigmaY: satin ? satinBlur : 10),
              child: panel,
            ),
    );
  }
}
