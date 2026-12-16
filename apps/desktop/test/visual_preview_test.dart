import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_client/odessy_client.dart';
import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/preferences/desktop_preferences.dart';
import 'package:odessy_desktop/app/theme.dart';

import 'component_settings_test.dart' show SavedComponents;

void main() {
  testWidgets('render desktop preview artifacts', (tester) async {
    await tester.runAsync(() async {
      for (final name in ['odyssey', 'trojan', 'marble']) {
        final stream = AssetImage('assets/textures/$name-grain.png')
            .resolve(const ImageConfiguration());
        final decoded = Completer<void>();
        final listener = ImageStreamListener((info, _) {
          info.dispose();
          decoded.complete();
        }, onError: (Object error, StackTrace? stack) {
          decoded.completeError(error, stack);
        });
        stream.addListener(listener);
        try {
          await decoded.future;
        } finally {
          stream.removeListener(listener);
        }
      }
    });
    await (FontLoader('OdessyJakarta')
          ..addFont(rootBundle.load('assets/fonts/plus-jakarta-sans.ttf')))
        .load();
    await (FontLoader('OdessyCormorant')
          ..addFont(rootBundle.load('assets/fonts/cormorant-garamond.ttf'))
          ..addFont(
              rootBundle.load('assets/fonts/cormorant-garamond-italic.ttf')))
        .load();
    await (FontLoader('OdessySans')
          ..addFont(rootBundle.load('assets/fonts/roboto-regular.ttf'))
          ..addFont(rootBundle.load('assets/fonts/roboto-bold.ttf')))
        .load();
    await (FontLoader('OdessyMono')
          ..addFont(rootBundle.load('assets/fonts/roboto-mono.ttf')))
        .load();
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
    tester.view.physicalSize = const Size(1200, 850);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final key = GlobalKey();
    await tester.pumpWidget(RepaintBoundary(
        key: key,
        child: OdessyApp(
            preferencesStore: _CapturePreferences(),
            setupBackend: SavedComponents())));
    // Bounded pumps: screens with ongoing activity (audio/probe state) never
    // settle, so pumpAndSettle would time out and hide real failures.
    Future<void> settle() async {
      for (var i = 0; i < 8; i++) {
        await tester.pump(const Duration(milliseconds: 60));
      }
    }

    await settle();
    Future<void> capture(String name) async {
      final boundary =
          key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      final image = await boundary.toImage(pixelRatio: 1);
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      await Directory('build/preview').create(recursive: true);
      await File('build/preview/$name.png')
          .writeAsBytes(bytes!.buffer.asUint8List());
      image.dispose();
    }

    await tester.runAsync(() => capture('conversation-dark'));
    await tester.tap(find.byKey(const Key('workspace-theme-switch')));
    await settle();
    await tester.runAsync(() => capture('conversation-light'));
    await tester.tap(find.byKey(const ValueKey('nav-Devices')).hitTestable());
    await settle();
    await tester.runAsync(() => capture('device-light'));
    await tester.tap(find.byKey(const ValueKey('nav-Settings')).hitTestable());
    await settle();
    await tester.runAsync(() => capture('settings-light'));
    await tester.tap(find.text('Text to speech (TTS)'));
    await settle();
    await tester.runAsync(() => capture('settings-tts-light'));
    await tester.tap(find.byKey(const Key('workspace-theme-switch')));
    await settle();
    await tester.runAsync(() => capture('settings-tts-dark'));

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(RepaintBoundary(
        key: key,
        child: OdessyApp(
            api: DemoApi(),
            preferencesStore: _CapturePreferences(),
            setupBackend: SavedComponents())));
    await settle();
    final portrait = find.byKey(const Key('welcome-portrait'));
    final image = tester.widget<Image>(portrait).image;
    final imageContext = tester.element(portrait);
    await tester.runAsync(() => precacheImage(image, imageContext));
    await tester.pump();
    Future<void> open(String destination) async {
      await tester.tap(find.byKey(ValueKey('nav-$destination')).hitTestable());
      await settle();
    }

    Future<void> capturePalette(String palette) async {
      await tester.runAsync(() => capture('appearance-$palette-chat'));
      await open('Devices');
      await tester.runAsync(() => capture('appearance-$palette-devices'));
      await open('Settings');
      await tester.runAsync(() => capture('appearance-$palette-settings'));
    }

    await capturePalette('odyssey');
    await open('Assistant');
    await tester.tap(find.byKey(const Key('workspace-theme-switch')));
    await settle();
    final badge = find.ancestor(
        of: find.text('DEMO'),
        matching: find.byWidgetPredicate((widget) =>
            widget is Container &&
            widget.decoration is BoxDecoration &&
            (widget.decoration! as BoxDecoration).gradient is LinearGradient));
    expect(badge, findsOneWidget);
    await capturePalette('trojan');
    await tester.tap(find.byKey(const ValueKey('settings-section-General')));
    await settle();
    await tester.tap(find.text('Greek Marble'));
    await settle();
    final saveAppearance = find.byKey(const Key('ui-preferences-save'));
    await tester.ensureVisible(saveAppearance);
    await tester.tap(saveAppearance);
    await settle();
    await tester.tap(find.byKey(const ValueKey('nav-Assistant')).hitTestable());
    await settle();
    expect(
        Theme.of(tester.element(find.byKey(const Key('composer')))).brightness,
        Brightness.light);
    await capturePalette('marble');
    await open('Assistant');

    await tester.enterText(
        find.byKey(const Key('composer')), 'Preview activity');
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 350));
    expect(
        find.byKey(const Key('conversation-activity-track')), findsOneWidget);
    await tester.runAsync(() => capture('appearance-marble-working'));
    await settle();
    await settle();
    expect(find.byKey(const Key('conversation-activity-track')), findsNothing);
    for (final (label, name, texture) in [
      (
        'British Racing Green',
        'british-racing-green',
        OdessyTexture.satinGreen
      ),
      (
        'British Racing Green Pro Max',
        'british-racing-green-pro-max',
        OdessyTexture.brushedGreen
      ),
    ]) {
      await open('Settings');
      final picker = find.text(label);
      await tester.ensureVisible(picker);
      await tester.tap(picker);
      await settle();
      expect(
          Theme.of(tester.element(picker))
              .extension<OdessySurfaceStyle>()
              ?.texture,
          texture);
      await tester.ensureVisible(saveAppearance);
      await tester.tap(saveAppearance);
      await settle();
      await Scrollable.ensureVisible(
          tester.element(find.byKey(const Key('ui-preferences-theme'))),
          alignment: .26);
      await settle();
      await tester.runAsync(() => capture('appearance-$name-settings'));
      await open('Assistant');
      final tile = tester
          .widget<TextButton>(find.byKey(const ValueKey('nav-Assistant')));
      expect(tile.style?.backgroundColor?.resolve({}), const Color(0xff29463a));
      expect(
          find.descendant(
              of: find.byKey(const Key('project-chat-sidebar')),
              matching: find.byType(BackdropFilter)),
          findsOneWidget);
      await tester.runAsync(() => capture('appearance-$name-chat'));
    }
    await tester.pumpWidget(const SizedBox.shrink());
  });
}

class _CapturePreferences implements DesktopPreferencesStore {
  PreferencesSnapshot value =
      const PreferencesSnapshot(DesktopPreferences(), 0);
  @override
  Future<PreferencesSnapshot> load() async => value;
  @override
  Future<PreferencesSnapshot> save(DesktopPreferences next,
          {required int revision}) async =>
      value = PreferencesSnapshot(next, revision + 1);
}
