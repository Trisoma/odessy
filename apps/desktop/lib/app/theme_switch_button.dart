import 'package:flutter/material.dart';

import '../widgets/pixel_boat.dart';
import 'preferences/desktop_preferences.dart';
import 'theme.dart';

class ThemeSwitchButton extends StatelessWidget {
  const ThemeSwitchButton(
      {super.key, required this.theme, required this.onPressed});

  final DesktopTheme theme;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final target = theme.alternateVoyage;
    final ink = Theme.of(context).voyageHighlight;
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    final glyph = VoyageIcon(key: ValueKey(target), theme: target);
    return IconButton(
      key: const Key('workspace-theme-switch'),
      tooltip: 'Use ${target.label}',
      onPressed: onPressed,
      style: ButtonStyle(
        animationDuration:
            reduceMotion ? Duration.zero : const Duration(milliseconds: 140),
        foregroundColor: WidgetStatePropertyAll(ink),
        backgroundColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.pressed)) {
            return ink.withValues(alpha: .24);
          }
          return states.contains(WidgetState.hovered)
              ? ink.withValues(alpha: .14)
              : Colors.transparent;
        }),
        shape: const WidgetStatePropertyAll(RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(8)))),
        side: WidgetStateProperty.resolveWith((states) =>
            states.contains(WidgetState.focused)
                ? BorderSide(color: ink, width: 2)
                : BorderSide.none),
        overlayColor: const WidgetStatePropertyAll(Colors.transparent),
        splashFactory: NoSplash.splashFactory,
      ),
      icon: ExcludeSemantics(
        child: reduceMotion
            ? glyph
            : AnimatedSwitcher(
                duration: const Duration(milliseconds: 160),
                switchInCurve: Curves.easeOutCubic,
                transitionBuilder: (child, animation) => FadeTransition(
                  opacity: animation,
                  child: ScaleTransition(
                    scale: Tween(begin: .9, end: 1.0).animate(animation),
                    child: child,
                  ),
                ),
                child: glyph,
              ),
      ),
    );
  }
}

class VoyageIcon extends StatelessWidget {
  const VoyageIcon({super.key, required this.theme});

  final DesktopTheme theme;

  @override
  Widget build(BuildContext context) {
    if (theme != DesktopTheme.trojan) {
      return PixelBoat(size: 22, color: IconTheme.of(context).color);
    }
    return CustomPaint(
      size: const Size.square(20),
      painter: _HelmetPainter(IconTheme.of(context).color ??
          Theme.of(context).colorScheme.onSurfaceVariant),
    );
  }
}

class _HelmetPainter extends CustomPainter {
  const _HelmetPainter(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final ink = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.4
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    final helmet = Path()
      ..moveTo(4.3, 12.5)
      ..lineTo(4.3, 10.5)
      ..cubicTo(4.3, 6.5, 7.1, 4.7, 10.8, 4.7)
      ..quadraticBezierTo(15.4, 4.7, 16.1, 9.3)
      ..lineTo(11.6, 9.3)
      ..lineTo(10.5, 11.1)
      ..lineTo(14.4, 11.1)
      ..lineTo(13.4, 15.6)
      ..lineTo(11.9, 17.3)
      ..lineTo(8.7, 14.5)
      ..lineTo(7.1, 16.5)
      ..lineTo(4.3, 12.5)
      ..close();
    final crest = Path()
      ..moveTo(3.4, 7.8)
      ..quadraticBezierTo(4.8, 1.5, 13.7, 2.7);
    canvas.drawPath(helmet, ink);
    canvas.drawPath(crest, ink);
  }

  @override
  bool shouldRepaint(_HelmetPainter oldDelegate) => oldDelegate.color != color;
}
