import 'package:flutter/material.dart';

/// Original Odessy pixel boat, matching installer/ui/brand.py; no icon font needed.
///
/// The mark keeps its own two blues rather than borrowing the accent: it is the
/// one element meant to read as the product itself, next to controls that use
/// the scheme. Callers painting it on a tinted or inverted surface can override
/// either tone.
class PixelBoat extends StatelessWidget {
  const PixelBoat({
    super.key,
    this.size = 22,
    this.hull = hullBlue,
    this.sail = sailBlue,
  });

  /// The hull's blue, as drawn by the installer brand asset.
  static const hullBlue = Color(0xff8fb8dc);

  /// The sail's blue, one step deeper so the two shapes stay readable at 16 px.
  static const sailBlue = Color(0xff5b8def);

  final double size;
  final Color hull;
  final Color sail;

  @override
  Widget build(BuildContext context) => Semantics(
      label: 'Odessy pixel boat',
      image: true,
      child: SizedBox.square(
          dimension: size,
          child: CustomPaint(painter: _BoatPainter(hull: hull, sail: sail))));
}

class _BoatPainter extends CustomPainter {
  _BoatPainter({required this.hull, required this.sail});

  final Color hull;
  final Color sail;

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
    for (var y = 0; y < rows.length; y++) {
      for (var x = 0; x < 16; x++) {
        final p = rows[y][x];
        if (p == '.') continue;
        paint.color = p == 'S' ? sail : hull;
        canvas.drawRect(Rect.fromLTWH(x * unit, y * unit, unit, unit), paint);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _BoatPainter oldDelegate) =>
      oldDelegate.hull != hull || oldDelegate.sail != sail;
}
