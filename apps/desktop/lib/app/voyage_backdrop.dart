import 'package:flutter/material.dart';

import 'theme.dart';

class VoyageBackdrop extends StatelessWidget {
  const VoyageBackdrop({super.key, required this.child});

  final Widget child;

  static const _grainAssets = [
    (OdessyTexture.sea, 'assets/textures/odyssey-grain.png'),
    (OdessyTexture.stone, 'assets/textures/trojan-grain.png'),
    (OdessyTexture.marble, 'assets/textures/marble-grain.png'),
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final surface = theme.extension<OdessySurfaceStyle>();
    if (surface == null) return child;
    return CustomPaint(
      painter: _VoyageTexturePainter(surface, theme.colorScheme),
      child: Stack(
        fit: StackFit.passthrough,
        children: [
          for (final (texture, asset) in _grainAssets)
            if (surface.weightOf(texture) > 0)
              Positioned.fill(
                child: IgnorePointer(
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      image: DecorationImage(
                        image: AssetImage(asset),
                        repeat: ImageRepeat.repeat,
                        alignment: Alignment.topLeft,
                        opacity: .075 * surface.weightOf(texture),
                      ),
                    ),
                  ),
                ),
              ),
          child,
        ],
      ),
    );
  }
}

class VoyageHeaderTrim extends StatelessWidget {
  const VoyageHeaderTrim({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final surface = theme.extension<OdessySurfaceStyle>();
    if (surface == null || MediaQuery.highContrastOf(context)) {
      return const Divider(height: 7);
    }
    return IgnorePointer(
      child: CustomPaint(
        painter: _HeaderTrimPainter(surface, theme.colorScheme),
        child: const SizedBox(height: 7, width: double.infinity),
      ),
    );
  }
}

class _HeaderTrimPainter extends CustomPainter {
  const _HeaderTrimPainter(this.surface, this.scheme);

  final OdessySurfaceStyle surface;
  final ColorScheme scheme;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final sea = surface.weightOf(OdessyTexture.sea);
    final marble = surface.weightOf(OdessyTexture.marble);
    final stone = surface.weightOf(OdessyTexture.stone);
    if (sea > 0) {
      canvas.drawLine(
        Offset(0, size.height - .5),
        Offset(size.width, size.height - .5),
        Paint()..color = scheme.outlineVariant.withValues(alpha: sea),
      );
      _drawMeander(
          canvas, size, surface.highlight.withValues(alpha: .42 * sea));
    }
    if (marble > 0) {
      final rule = Rect.fromLTWH(0, (size.height - 2) / 2, size.width, 2);
      final blue = const Color(0xff1f6fa8).withValues(alpha: .35 * marble);
      final gold = const Color(0xffc9a24b).withValues(alpha: .55 * marble);
      canvas.drawRect(
        rule,
        Paint()
          ..shader =
              LinearGradient(colors: [blue, gold, blue]).createShader(rule),
      );
    }
    if (stone > 0) {
      canvas.drawRect(Offset.zero & size,
          Paint()..color = const Color(0xff2b2622).withValues(alpha: stone));
      final edge = Paint()
        ..color = const Color(0xff8a7f72).withValues(alpha: .55 * stone);
      for (final y in [.5, size.height - .5]) {
        canvas.drawLine(Offset(0, y), Offset(size.width, y), edge);
      }
    }
  }

  void _drawMeander(Canvas canvas, Size size, Color color) {
    const tile = 36.0;
    final pattern = Path();
    final start = (size.width % tile) / 2;
    for (var x = start; x + tile <= size.width; x += tile) {
      pattern
        ..moveTo(x, 6)
        ..lineTo(x + 15, 6)
        ..lineTo(x + 15, 1)
        ..lineTo(x + 4, 1)
        ..lineTo(x + 4, 4)
        ..lineTo(x + 10, 4)
        ..lineTo(x + 10, 2.5)
        ..lineTo(x + 7, 2.5)
        ..moveTo(x + 18, 1)
        ..lineTo(x + 18, 6)
        ..lineTo(x + 35.5, 6)
        ..lineTo(x + 35.5, 1)
        ..lineTo(x + 21, 1)
        ..lineTo(x + 21, 4.5)
        ..lineTo(x + 30, 4.5)
        ..lineTo(x + 30, 3)
        ..lineTo(x + 25, 3);
    }
    canvas.drawPath(
      pattern,
      Paint()
        ..color = color
        ..strokeWidth = .9
        ..style = PaintingStyle.stroke,
    );
  }

  @override
  bool shouldRepaint(_HeaderTrimPainter oldDelegate) =>
      surface != oldDelegate.surface || scheme != oldDelegate.scheme;
}

class _VoyageTexturePainter extends CustomPainter {
  const _VoyageTexturePainter(this.surface, this.scheme);

  final OdessySurfaceStyle surface;
  final ColorScheme scheme;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final bounds = Offset.zero & size;
    canvas.drawRect(bounds, Paint()..color = scheme.surface);
    canvas.save();
    canvas.clipRect(bounds);
    // At rest only one layer is painted. A switch reuses the palette's animation.
    for (final texture in OdessyTexture.values) {
      final weight = surface.weightOf(texture);
      if (weight > 0) _drawTexture(canvas, bounds, texture, weight);
    }
    canvas.restore();
  }

  void _drawTexture(
      Canvas canvas, Rect bounds, OdessyTexture texture, double weight) {
    if (texture.isRacingGreen) {
      _drawRacingGreen(canvas, bounds, texture, weight);
      return;
    }
    final (primaryGlow, secondaryGlow) = switch (texture) {
      OdessyTexture.sea => (const Color(0x381f6fa8), const Color(0x1f5fb3b3)),
      OdessyTexture.marble => (
          const Color(0x171f6fa8),
          const Color(0x245fb3b3)
        ),
      OdessyTexture.stone => (const Color(0x29b8864b), const Color(0x1ab5533c)),
      OdessyTexture.satinGreen || OdessyTexture.brushedGreen => (
          Colors.transparent,
          Colors.transparent
        ),
    };
    for (final (center, tint) in [
      (const Alignment(-1, -1), primaryGlow),
      (const Alignment(1, -1), secondaryGlow),
    ]) {
      canvas.drawRect(
        bounds,
        Paint()
          ..shader = RadialGradient(
            center: center,
            radius: .7,
            colors: [
              tint.withValues(alpha: tint.a * weight),
              tint.withValues(alpha: 0)
            ],
          ).createShader(bounds),
      );
    }

    switch (texture) {
      case OdessyTexture.sea:
        _drawVeins(canvas, bounds, opacity: .045 * weight, spacing: 48);
      case OdessyTexture.marble:
        _drawMarble(canvas, bounds, weight);
      case OdessyTexture.stone:
        _drawStone(canvas, bounds, weight);
      case OdessyTexture.satinGreen || OdessyTexture.brushedGreen:
        break;
    }
  }

  void _drawRacingGreen(
      Canvas canvas, Rect bounds, OdessyTexture texture, double weight) {
    if (texture == OdessyTexture.satinGreen) {
      canvas.drawRect(
          bounds,
          Paint()
            ..shader = RadialGradient(
              center: const Alignment(-.85, .9),
              radius: 1.05,
              colors: [
                const Color(0xff193328).withValues(alpha: weight),
                const Color(0xff0b100e).withValues(alpha: weight)
              ],
            ).createShader(bounds));
      return;
    }
    canvas.drawRect(
        bounds,
        Paint()
          ..shader = LinearGradient(
            begin: const Alignment(-1, -.8),
            end: const Alignment(.85, .8),
            colors: const [
              Color(0xff2b4036),
              Color(0xff16221d),
              Color(0xff0d1512),
              Color(0xff1a2c23)
            ].map((color) => color.withValues(alpha: weight)).toList(),
            stops: const [0, .30, .69, 1],
          ).createShader(bounds));
    canvas.drawRect(
        bounds,
        Paint()
          ..shader = LinearGradient(
            begin: const Alignment(.9, -1),
            end: const Alignment(-.35, 1),
            colors: [
              Colors.transparent,
              const Color(0xffd4ebdc).withValues(alpha: .065 * weight),
              Colors.transparent
            ],
            stops: const [.16, .44, .73],
          ).createShader(bounds));
    final grain = Paint()..strokeWidth = .7;
    for (var y = 1; y < bounds.height; y++) {
      for (var x = (y * 61) % 103 - 103; x < bounds.width;) {
        final seed = (x * 982451653 ^ y * 961748941) & 0xffff;
        final length = 35 + seed % 143;
        final alpha = ((2 + seed % 7) * weight).round();
        grain.color = (seed & 4) == 0
            ? Color.fromARGB(alpha, 209, 235, 217)
            : Color.fromARGB(alpha, 5, 11, 8);
        canvas.drawLine(Offset(x.toDouble(), y + .5),
            Offset((x + length).toDouble(), y + .5), grain);
        x += length + 7 + seed % 41;
      }
    }
  }

  void _drawVeins(Canvas canvas, Rect bounds,
      {required double opacity, required double spacing}) {
    final start = bounds.width * .32;
    final span = bounds.width - start;
    final ink = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = .8
      ..shader = LinearGradient(colors: [
        scheme.secondary.withValues(alpha: 0),
        scheme.secondary.withValues(alpha: opacity * .55),
        scheme.secondary.withValues(alpha: opacity),
      ]).createShader(Rect.fromLTRB(start, 0, bounds.right, bounds.bottom));
    for (var y = -spacing; y < bounds.height + spacing; y += spacing) {
      final phase = (y / spacing).round().isEven ? 1.0 : -1.0;
      final vein = Path()
        ..moveTo(start, y + 14 * phase)
        ..cubicTo(start + span * .36, y + 65 * phase, start + span * .64,
            y - 64 * phase, bounds.right, y - 18 * phase);
      canvas.drawPath(vein, ink);
    }
  }

  void _drawMarble(Canvas canvas, Rect bounds, double weight) {
    const tileSize = 540.0;
    const veinColor = Color(0xff536b80);
    final pen = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round;
    final veins = Path()
      ..moveTo(0, 110)
      ..cubicTo(135, 76, 225, 148, 365, 96)
      ..cubicTo(458, 62, 490, 128, 540, 102)
      ..moveTo(0, 368)
      ..cubicTo(160, 334, 275, 405, 420, 358)
      ..cubicTo(495, 334, 515, 385, 540, 368);
    final branches = Path()
      ..moveTo(210, 117)
      ..lineTo(195, 153)
      ..lineTo(188, 188)
      ..lineTo(224, 235)
      ..moveTo(334, 372)
      ..lineTo(313, 339)
      ..lineTo(325, 309);
    for (var y = 0.0; y < bounds.height; y += tileSize) {
      for (var x = 0.0; x < bounds.width; x += tileSize) {
        final origin = Offset(x, y);
        canvas.drawPath(
          veins.shift(origin),
          pen
            ..color = veinColor.withValues(alpha: .085 * weight)
            ..strokeWidth = 1,
        );
        canvas.drawPath(
          branches.shift(origin),
          pen
            ..color = veinColor.withValues(alpha: .06 * weight)
            ..strokeWidth = .65,
        );
      }
    }
  }

  void _drawStone(Canvas canvas, Rect bounds, double weight) {
    const tileWidth = 420.0;
    const tileHeight = 320.0;
    final blocks = Path()
      ..addPolygon(const [
        Offset(8, 12),
        Offset(146, 6),
        Offset(162, 92),
        Offset(134, 148),
        Offset(14, 142),
      ], true)
      ..addPolygon(const [
        Offset(156, 10),
        Offset(294, 16),
        Offset(306, 86),
        Offset(276, 144),
        Offset(170, 146),
        Offset(164, 92),
      ], true)
      ..addPolygon(const [
        Offset(304, 14),
        Offset(412, 8),
        Offset(410, 140),
        Offset(286, 144),
        Offset(308, 86),
      ], true)
      ..addPolygon(const [
        Offset(10, 154),
        Offset(118, 150),
        Offset(132, 235),
        Offset(104, 310),
        Offset(12, 306),
      ], true)
      ..addPolygon(const [
        Offset(128, 154),
        Offset(266, 152),
        Offset(284, 228),
        Offset(258, 312),
        Offset(114, 310),
        Offset(134, 235),
      ], true)
      ..addPolygon(const [
        Offset(276, 154),
        Offset(412, 150),
        Offset(412, 308),
        Offset(268, 312),
        Offset(286, 228),
      ], true);
    final seam = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.6
      ..color = const Color(0xff0c0a08).withValues(alpha: .38 * weight);
    final edge = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = .75
      ..color = const Color(0xff8a7f72).withValues(alpha: .09 * weight);
    for (var y = 0.0; y < bounds.height; y += tileHeight) {
      for (var x = 0.0; x < bounds.width; x += tileWidth) {
        final tile = blocks.shift(Offset(x, y));
        canvas.drawPath(tile, seam);
        canvas.drawPath(tile.shift(const Offset(0, -1.5)), edge);
      }
    }
  }

  @override
  bool shouldRepaint(_VoyageTexturePainter oldDelegate) =>
      oldDelegate.scheme.surface != scheme.surface ||
      oldDelegate.scheme.secondary != scheme.secondary ||
      oldDelegate.scheme.primary != scheme.primary ||
      OdessyTexture.values.any((layer) =>
          oldDelegate.surface.weightOf(layer) != surface.weightOf(layer));
}
