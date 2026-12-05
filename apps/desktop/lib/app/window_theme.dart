import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'voyage_backdrop.dart';

class WindowTheme extends StatefulWidget {
  const WindowTheme({
    super.key,
    this.opaqueSurfaces = false,
    required this.child,
  });
  final Widget child;
  final bool opaqueSurfaces;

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
        'setDark',
        brightness == Brightness.dark,
      );
    } on MissingPluginException {
      // Widget tests and older runners have no native theme channel.
    }
  }

  @override
  Widget build(BuildContext context) {
    var theme = Theme.of(context);
    if (MediaQuery.disableAnimationsOf(context)) {
      theme = theme.copyWith(
        filledButtonTheme: FilledButtonThemeData(
          style: theme.filledButtonTheme.style?.copyWith(
            animationDuration: Duration.zero,
          ),
        ),
        segmentedButtonTheme: SegmentedButtonThemeData(
          style: theme.segmentedButtonTheme.style?.copyWith(
            animationDuration: Duration.zero,
          ),
          selectedIcon: theme.segmentedButtonTheme.selectedIcon,
        ),
      );
    }
    if (widget.opaqueSurfaces || MediaQuery.highContrastOf(context)) {
      return Theme(data: theme, child: widget.child);
    }
    return VoyageBackdrop(
      child: Theme(
        data: theme.copyWith(scaffoldBackgroundColor: Colors.transparent),
        child: widget.child,
      ),
    );
  }
}

class WindowCaption extends StatelessWidget implements PreferredSizeWidget {
  const WindowCaption({
    super.key,
    required this.sidebarButton,
    required this.menu,
    required this.nativeControls,
  });

  static const _channel = MethodChannel('odessy/window_theme');
  final Widget? sidebarButton;
  final Widget menu;
  final bool nativeControls;

  static Future<bool> enable() async {
    try {
      return await _channel.invokeMethod<bool>('enableCaption') == true;
    } on MissingPluginException {
      return false;
    }
  }

  static void _command(String action) => _channel.invokeMethod<void>(action);

  @override
  Size get preferredSize => const Size.fromHeight(38);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    Widget control(String tooltip, IconData icon, String action) => SizedBox(
          width: 46,
          height: 38,
          child: IconButton(
            tooltip: tooltip,
            iconSize: 15,
            onPressed: () => _command(action),
            icon: Icon(icon),
          ),
        );
    return Material(
      color: scheme.surfaceContainerLow,
      child: Row(
        children: [
          SizedBox(width: 52, child: Center(child: sidebarButton)),
          ConstrainedBox(
            constraints: BoxConstraints(
              maxWidth: (MediaQuery.sizeOf(context).width -
                      (nativeControls ? 206 : 52))
                  .clamp(0.0, double.infinity),
            ),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: menu,
            ),
          ),
          if (nativeControls) ...[
            Expanded(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                excludeFromSemantics: true,
                onPanStart: (_) => _command('dragCaption'),
                onDoubleTap: () => _command('maximizeCaption'),
                child: const SizedBox(height: 38),
              ),
            ),
            control('Minimize', Icons.remove, 'minimizeCaption'),
            control(
              'Maximize or restore',
              Icons.crop_square,
              'maximizeCaption',
            ),
            control('Close window', Icons.close, 'closeCaption'),
          ],
        ],
      ),
    );
  }
}
