import 'package:flutter/material.dart';

class SidebarToggleIcon extends StatelessWidget {
  const SidebarToggleIcon({super.key});

  @override
  Widget build(BuildContext context) => CustomPaint(
        size: const Size.square(18),
        painter: _SidebarPainter(IconTheme.of(context).color ??
            Theme.of(context).colorScheme.onSurfaceVariant),
      );
}

class _SidebarPainter extends CustomPainter {
  const _SidebarPainter(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final ink = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.25
      ..strokeCap = StrokeCap.round;
    canvas.drawRRect(
      RRect.fromRectAndRadius(const Rect.fromLTRB(1.5, 2.75, 16.5, 15.25),
          const Radius.circular(2.25)),
      ink,
    );
    canvas.drawLine(const Offset(6.75, 2.75), const Offset(6.75, 15.25), ink);
    canvas.drawLine(const Offset(3.5, 6), const Offset(4.75, 6), ink);
  }

  @override
  bool shouldRepaint(_SidebarPainter oldDelegate) => oldDelegate.color != color;
}
