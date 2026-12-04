import 'package:flutter/material.dart';

class PixelBoat extends StatelessWidget {
  const PixelBoat({super.key, this.size = 22, this.color});
  final double size;
  final Color? color;

  @override
  Widget build(BuildContext context) => Semantics(
      label: 'Odessy ship',
      image: true,
      child: SizedBox.square(
          dimension: size,
          child: CustomPaint(
              painter: _BoatPainter(
                  color ?? Theme.of(context).colorScheme.primary))));
}

class _BoatPainter extends CustomPainter {
  _BoatPainter(this.color);
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final unit = size.shortestSide / 1024;
    canvas.save();
    canvas.scale(unit, unit);
    final paint = Paint()..color = color;
    void polygon(List<Offset> points) =>
        canvas.drawPath(Path()..addPolygon(points, true), paint);
    canvas.drawRect(const Rect.fromLTRB(486, 153, 533, 237), paint);
    canvas.drawRect(const Rect.fromLTRB(486, 489, 533, 652), paint);
    canvas.drawRect(const Rect.fromLTRB(286, 206, 736, 244), paint);
    polygon(const [
      Offset(313, 236),
      Offset(708, 236),
      Offset(689, 461),
      Offset(627, 489),
      Offset(386, 489),
      Offset(333, 461)
    ]);
    polygon(const [
      Offset(65, 520),
      Offset(142, 610),
      Offset(245, 647),
      Offset(754, 647),
      Offset(842, 608),
      Offset(905, 495),
      Offset(940, 472),
      Offset(933, 568),
      Offset(883, 678),
      Offset(794, 743),
      Offset(246, 743),
      Offset(149, 703),
      Offset(91, 636)
    ]);
    paint.strokeWidth = 40;
    for (var x = 300.0; x <= 740; x += 110) {
      canvas.drawLine(Offset(x, 710), Offset(x - 55, 846), paint);
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _BoatPainter oldDelegate) =>
      oldDelegate.color != color;
}
