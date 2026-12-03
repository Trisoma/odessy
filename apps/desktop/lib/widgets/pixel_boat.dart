import 'package:flutter/material.dart';

/// Original Odessy pixel boat, matching installer/ui/brand.py; no icon font needed.
///
/// The mark takes its ink from the scheme by default, so it reads as part of the
/// product accent in both appearances instead of carrying a second, unrelated
/// blue. Callers painting it on a tinted or inverted surface can pass a colour.
class PixelBoat extends StatelessWidget {
  const PixelBoat({super.key, this.size = 22, this.color});

  final double size;

  /// Defaults to [ColorScheme.primary]. The sail is the same ink at 72%.
  final Color? color;

  @override
  Widget build(BuildContext context) => Semantics(
      label: 'Odessy pixel boat',
      image: true,
      child: SizedBox.square(
          dimension: size,
          child: CustomPaint(
              painter: _BoatPainter(
                  color ?? Theme.of(context).colorScheme.primary))));
}

class _BoatPainter extends CustomPainter {
  _BoatPainter(this.ink);

  final Color ink;

  static const rows = [
    '................',
    '.......M........',
    '.......MS.......',
    '.......MSS......',
    '.......MSSS.....',
    '.......MSSSS....',
    '.......MSSSSS...',
    '.......MSSSSSS..',
    '.......MSSSSS...',
    '.......MSSSS....',
    '.......MSSS.....',
    '.......MSS......',
    '.......M........',
    '..HHHHHHHHHHHH..',
    '...HHHHHHHHHH...',
    '.....HHHHHH.....'
  ];
  @override
  void paint(Canvas canvas, Size size) {
    final unit = size.shortestSide / 16;
    final paint = Paint()..isAntiAlias = false;
    final sail = ink.withValues(alpha: .72);
    for (var y = 0; y < rows.length; y++) {
      for (var x = 0; x < 16; x++) {
        final p = rows[y][x];
        if (p == '.') continue;
        paint.color = p == 'S' ? sail : ink;
        canvas.drawRect(Rect.fromLTWH(x * unit, y * unit, unit, unit), paint);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _BoatPainter oldDelegate) =>
      oldDelegate.ink != ink;
}
