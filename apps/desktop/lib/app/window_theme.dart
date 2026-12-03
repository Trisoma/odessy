import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

class WindowTheme extends StatefulWidget {
  const WindowTheme({super.key, required this.child});
  final Widget child;

  @override
  State<WindowTheme> createState() => _WindowThemeState();
}

class _WindowThemeState extends State<WindowTheme> {
  static const _channel = MethodChannel('odessy/window_theme');
  Brightness? _brightness;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final brightness = Theme.of(context).brightness;
    if (defaultTargetPlatform != TargetPlatform.windows ||
        brightness == _brightness) {
      return;
    }
    _brightness = brightness;
    _apply(brightness);
  }

  Future<void> _apply(Brightness brightness) async {
    try {
      await _channel.invokeMethod<void>(
          'setDark', brightness == Brightness.dark);
    } on MissingPluginException {
      // Widget tests and older runners have no native theme channel.
    }
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
