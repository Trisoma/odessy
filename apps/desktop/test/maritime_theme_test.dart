import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:odessy_desktop/app/app.dart';
import 'package:odessy_desktop/app/preferences/desktop_preferences.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/app/theme_switch_button.dart';
import 'package:odessy_desktop/app/voyage_backdrop.dart';
import 'package:odessy_desktop/app/window_theme.dart';
import 'package:odessy_client/odessy_client.dart';

double contrast(Color a, Color b) {
  final first = a.computeLuminance();
  final second = b.computeLuminance();
  return first > second
      ? (first + .05) / (second + .05)
      : (second + .05) / (first + .05);
}

void main() {
  testWidgets('primary controls react to pointer and keyboard without moving',
      (tester) async {
    var presses = 0;
    final theme = odessyTheme(Brightness.dark);
    final colors = theme.extension<VoyageActions>()!;
    await tester.pumpWidget(MaterialApp(
      theme: theme,
      home: Scaffold(
        body: Center(
          child: FilledButton(
              onPressed: () => presses++, child: const Text('Save')),
        ),
      ),
    ));
    final button = find.widgetWithText(FilledButton, 'Save');
    final rect = tester.getRect(button);
    Material surface() => tester
        .widgetList<Material>(
            find.descendant(of: button, matching: find.byType(Material)))
        .first;
    expect(surface().color, colors.base);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: const Offset(2, 2));
    await mouse.moveTo(rect.center);
    await tester.pumpAndSettle();
    expect(surface().color, colors.hover);
    await mouse.down(rect.center);
    await tester.pumpAndSettle();
    expect(surface().color, colors.pressed);
    expect(tester.getRect(button), rect);
    expect(presses, 0);
    await mouse.up();
    await mouse.moveTo(const Offset(2, 2));
    await tester.pumpAndSettle();
    expect(presses, 1);
    expect(surface().color, colors.base);
    await mouse.removePointer();
    FocusManager.instance.highlightStrategy =
        FocusHighlightStrategy.alwaysTraditional;
    addTearDown(() => FocusManager.instance.highlightStrategy =
        FocusHighlightStrategy.automatic);
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pumpAndSettle();
    expect((surface().shape! as OutlinedBorder).side.width, 2);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    expect(presses, 2);
  });

  testWidgets('reduced motion keeps palette feedback without button animation',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: odessyTheme(Brightness.dark),
      home: MediaQuery(
        data: const MediaQueryData(disableAnimations: true),
        child: WindowTheme(
          child: Scaffold(
            body: Column(children: [
              FilledButton(onPressed: () {}, child: const Text('Save')),
              ThemeSwitchButton(theme: DesktopTheme.dark, onPressed: () {}),
            ]),
          ),
        ),
      ),
    ));
    final button = find.widgetWithText(FilledButton, 'Save');
    final localTheme = Theme.of(tester.element(button));
    expect(
        localTheme.filledButtonTheme.style!.animationDuration, Duration.zero);
    expect(localTheme.segmentedButtonTheme.style!.animationDuration,
        Duration.zero);
    final toggle = tester
        .widget<IconButton>(find.byKey(const Key('workspace-theme-switch')));
    expect(toggle.style!.animationDuration, Duration.zero);
    expect(toggle.style!.backgroundColor!.resolve({WidgetState.hovered}),
        isNot(Colors.transparent));
  });

  test('reference button fills retain contrast across visual states', () {
    for (final texture in OdessyTexture.values) {
      final colors = VoyageActions.forTexture(texture);
      for (final states in <Set<WidgetState>>[
        {},
        {WidgetState.hovered},
        {WidgetState.hovered, WidgetState.pressed},
      ]) {
        expect(contrast(colors.ink, colors.fill(states)),
            greaterThanOrEqualTo(4.5));
      }
    }
  });

  test('maritime theme uses the reference base colors', () {
    final dark = odessyTheme(Brightness.dark);
    final light = odessyTheme(Brightness.light);
    expect(dark.scaffoldBackgroundColor, const Color(0xff0b1c2c));
    expect(light.scaffoldBackgroundColor, const Color(0xfff7f5ef));
    expect(dark.cardTheme.color, const Color(0xff14293d));
    expect(light.cardTheme.color, const Color(0xffe3ecef));
  });

  test('Trojan keeps its distinct palette, texture and saved identity', () {
    final trojan = odessyTheme(Brightness.dark, trojan: true);
    final scheme = trojan.colorScheme;
    expect(scheme.surface, const Color(0xff1a1714));
    expect(scheme.surfaceContainer, const Color(0xff2b2622));
    expect(
        trojan.extension<OdessySurfaceStyle>()!.texture, OdessyTexture.stone);
    expect(
        contrast(scheme.onSurface, scheme.surface), greaterThanOrEqualTo(4.5));
    expect(contrast(scheme.onSurfaceVariant, scheme.surfaceContainerHighest),
        greaterThanOrEqualTo(4.5));
    expect(
        contrast(scheme.onPrimary, scheme.primary), greaterThanOrEqualTo(4.5));
    expect(contrast(scheme.primary, scheme.primaryContainer),
        greaterThanOrEqualTo(4.5));
    const prefs = DesktopPreferences(
        theme: DesktopTheme.trojan, textScale: 1.4, reduceTransparency: true);
    final roundTrip = DesktopPreferences.fromJson(prefs.toJson());
    expect(roundTrip.theme, DesktopTheme.trojan);
    expect(roundTrip.textScale, 1.4);
    expect(roundTrip.reduceTransparency, isTrue);
  });

  test('a third palette picks up from the current texture blend', () {
    final sea = odessyTheme(Brightness.dark).extension<OdessySurfaceStyle>()!;
    final stone = odessyTheme(Brightness.dark, trojan: true)
        .extension<OdessySurfaceStyle>()!;
    final marble =
        odessyTheme(Brightness.light).extension<OdessySurfaceStyle>()!;
    final blend = sea.lerp(stone, .25);
    final redirected = blend.lerp(marble, .5);
    expect(redirected.weightOf(OdessyTexture.sea), .375);
    expect(redirected.weightOf(OdessyTexture.stone), .125);
    expect(redirected.weightOf(OdessyTexture.marble), .5);
    expect(redirected.highlight,
        Color.lerp(blend.highlight, marble.highlight, .5));
    expect(identical(blend.lerp(marble, 0), blend), isTrue);
    expect(identical(blend.lerp(marble, 1), marble), isTrue);
  });

  testWidgets('reduced motion switches palette and texture in one frame',
      (tester) async {
    await tester.pumpWidget(MediaQuery(
      data: const MediaQueryData(disableAnimations: true, size: Size(800, 600)),
      child: OdessyApp(api: DemoApi()),
    ));
    await tester.pumpAndSettle();
    final button = find.byKey(const Key('workspace-theme-switch'));
    await tester.tap(button);
    await tester.pump();
    final theme = Theme.of(tester.element(button));
    expect(theme.colorScheme.surface, const Color(0xff1a1714));
    final surface = theme.extension<OdessySurfaceStyle>()!;
    expect(surface.weightOf(OdessyTexture.stone), 1);
    expect(surface.weightOf(OdessyTexture.sea), 0);
    expect(find.descendant(of: button, matching: find.byType(AnimatedSwitcher)),
        findsNothing);
    expect(
        find.descendant(
            of: button, matching: find.byIcon(Icons.sailing_outlined)),
        findsOneWidget);
  });

  testWidgets('header trim uses the reference finish without moving content',
      (tester) async {
    Future<Finder> mount(ThemeData theme, {bool highContrast = false}) async {
      await tester.pumpWidget(MaterialApp(
        theme: theme,
        home: MediaQuery(
          data: MediaQueryData(highContrast: highContrast),
          child: const Center(
            child: SizedBox(width: 108, child: VoyageHeaderTrim()),
          ),
        ),
      ));
      await tester.pumpAndSettle();
      final trim = find.byType(VoyageHeaderTrim);
      expect(tester.getSize(trim), const Size(108, 7));
      return find.descendant(of: trim, matching: find.byType(CustomPaint));
    }

    final sea = odessyTheme(Brightness.dark);
    final stone = odessyTheme(Brightness.dark, trojan: true);
    final marble = odessyTheme(Brightness.light);
    expect(
        await mount(sea),
        paints
          ..line()
          ..path(style: PaintingStyle.stroke));
    expect(await mount(marble),
        paints..rect(rect: const Rect.fromLTWH(0, 2.5, 108, 2)));
    expect(
        await mount(stone),
        paints
          ..rect(color: const Color(0xff2b2622))
          ..line()
          ..line());
    expect(
        await mount(ThemeData.lerp(sea, marble, .5)),
        paints
          ..path()
          ..rect());
    expect(await mount(stone, highContrast: true), findsNothing);
    expect(
        find.descendant(
            of: find.byType(VoyageHeaderTrim), matching: find.byType(Divider)),
        findsOneWidget);
  });

  testWidgets('theme toggle has no outline at rest in any palette',
      (tester) async {
    for (final (preference, palette) in [
      (DesktopTheme.dark, odessyTheme(Brightness.dark)),
      (DesktopTheme.trojan, odessyTheme(Brightness.dark, trojan: true)),
      (DesktopTheme.light, odessyTheme(Brightness.light)),
    ]) {
      await tester.pumpWidget(MaterialApp(
        theme: palette,
        themeAnimationStyle: AnimationStyle.noAnimation,
        home: Scaffold(
          body: ThemeSwitchButton(theme: preference, onPressed: () {}),
        ),
      ));
      final toggle = find.byKey(const Key('workspace-theme-switch'));
      final style = tester.widget<IconButton>(toggle).style!;
      expect(style.side!.resolve({}), BorderSide.none);
      expect(style.backgroundColor!.resolve({}), Colors.transparent);
      expect(style.shape!.resolve({}), isA<RoundedRectangleBorder>());
      expect(style.side!.resolve({WidgetState.focused}),
          BorderSide(color: palette.voyageHighlight, width: 2));
    }
  });

  testWidgets('workspace button previews both themes and swaps icons',
      (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(OdessyApp(api: DemoApi()));
    await tester.pumpAndSettle();
    final button = find.byKey(const Key('workspace-theme-switch'));
    expect(tester.widget<IconButton>(button).tooltip, 'Use Trojan');
    expect(
        tester
            .widget<VoyageIcon>(
                find.descendant(of: button, matching: find.byType(VoyageIcon)))
            .theme,
        DesktopTheme.trojan);
    final buttonRect = tester.getRect(button);
    await tester.tap(button);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 45));
    final view = tester.element(button);
    final blend = Theme.of(view).extension<OdessySurfaceStyle>()!;
    expect(blend.weightOf(OdessyTexture.sea), inExclusiveRange(0, 1));
    expect(blend.weightOf(OdessyTexture.stone), inExclusiveRange(0, 1));
    expect(blend.weightOf(OdessyTexture.marble), 0);
    expect(tester.getRect(button), buttonRect);
    final boat = find.byKey(const ValueKey(DesktopTheme.dark));
    final helmet = find.byKey(const ValueKey(DesktopTheme.trojan));
    expect(boat, findsOneWidget);
    expect(helmet, findsOneWidget);
    final incoming = tester.widget<FadeTransition>(
        find.ancestor(of: boat, matching: find.byType(FadeTransition)).first);
    expect(incoming.opacity.value, inExclusiveRange(0, 1));
    await tester.pumpAndSettle();
    expect(
        Theme.of(view)
            .extension<OdessySurfaceStyle>()!
            .weightOf(OdessyTexture.stone),
        1);
    expect(tester.widget<IconButton>(button).tooltip, 'Use Odyssey');
    expect(helmet, findsNothing);
    expect(
        find.descendant(
            of: button, matching: find.byIcon(Icons.sailing_outlined)),
        findsOneWidget);
    expect(Theme.of(tester.element(button)).colorScheme.surface,
        const Color(0xff1a1714));
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(Theme.of(tester.element(button)).colorScheme.surface,
        const Color(0xff0b1c2c));
    expect(find.byType(VoyageBackdrop), findsOneWidget);
  });

  testWidgets('material grain is subtle and blends with the palette',
      (tester) async {
    Future<Map<String, double>> inspect(ThemeData theme) async {
      await tester.pumpWidget(MaterialApp(
        theme: theme,
        home: const VoyageBackdrop(child: SizedBox.expand()),
      ));
      await tester.pumpAndSettle();
      final grain = tester.widgetList<DecoratedBox>(find.descendant(
        of: find.byType(VoyageBackdrop),
        matching: find.byType(DecoratedBox),
      ));
      return {
        for (final box in grain)
          if ((box.decoration as BoxDecoration).image case final image?)
            (image.image as AssetImage).assetName: image.opacity,
      };
    }

    final sea = odessyTheme(Brightness.dark);
    final stone = odessyTheme(Brightness.dark, trojan: true);
    final marble = odessyTheme(Brightness.light);
    expect(await inspect(sea), {'assets/textures/odyssey-grain.png': .075});
    expect(await inspect(stone), {'assets/textures/trojan-grain.png': .075});
    expect(await inspect(marble), {'assets/textures/marble-grain.png': .075});
    expect(await inspect(ThemeData.lerp(sea, marble, .5)), {
      'assets/textures/odyssey-grain.png': .0375,
      'assets/textures/marble-grain.png': .0375,
    });
  });

  testWidgets('high contrast and reduced transparency omit the texture',
      (tester) async {
    for (final (highContrast, opaque) in [
      (false, false),
      (true, false),
      (false, true)
    ]) {
      await tester.pumpWidget(MaterialApp(
        theme: odessyTheme(Brightness.dark),
        home: MediaQuery(
          data: MediaQueryData(highContrast: highContrast),
          child: WindowTheme(
              opaqueSurfaces: opaque,
              child: const Scaffold(body: Text('Workspace'))),
        ),
      ));
      expect(find.byType(VoyageBackdrop),
          highContrast || opaque ? findsNothing : findsOneWidget);
    }
  });

  test('all themes share Odyssey typography and keep distinct accent roles',
      () {
    for (final theme in [
      odessyTheme(Brightness.dark),
      odessyTheme(Brightness.dark, trojan: true),
      odessyTheme(Brightness.light),
    ]) {
      expect(theme.textTheme.headlineMedium?.fontFamily, 'OdessyCormorant');
      expect(theme.textTheme.titleLarge?.fontFamily, 'OdessyCormorant');
      expect(theme.textTheme.bodyMedium?.fontFamily, 'OdessyJakarta');
      expect(
          theme.textTheme.headlineMedium?.color, theme.colorScheme.onSurface);
      expect(theme.textTheme.bodyMedium?.color, theme.colorScheme.onSurface);
      expect(
          theme.textTheme.bodySmall?.color, theme.colorScheme.onSurfaceVariant);
      expect(theme.voyageSubtitle?.fontFamily, 'OdessyCormorant');
      expect(theme.voyageSubtitle?.fontStyle, FontStyle.italic);
      expect(theme.voyageSubtitle?.fontWeight, FontWeight.w600);
      expect(theme.textTheme.headlineMedium?.fontWeight, FontWeight.w700);
      expect(theme.textTheme.bodyMedium?.fontWeight, FontWeight.w300);
      expect(theme.textTheme.bodyMedium?.height, 1.625);
      expect(theme.voyageEyebrow?.letterSpacing, 2.16);
      expect(theme.voyageSubtitle?.color, theme.voyageSuccess);
      expect(theme.voyageEyebrow?.color, theme.voyageHighlight);
      expect(theme.voyageNumber().fontFamily, 'OdessyMono');
      expect({theme.voyageHighlight, theme.voyageSuccess, theme.voyageCaution},
          hasLength(3));
      for (final ink in [
        theme.voyageHighlight,
        theme.voyageSuccess,
        theme.voyageCaution
      ]) {
        expect(contrast(ink, theme.colorScheme.surface),
            greaterThanOrEqualTo(4.5));
      }
    }
  });

  for (final brightness in Brightness.values) {
    test('$brightness text roles maintain 4.5:1 contrast', () {
      final scheme = odessyTheme(brightness).colorScheme;
      for (final (label, foreground, background) in [
        ('canvas', scheme.onSurface, scheme.surface),
        ('panel', scheme.onSurface, scheme.surfaceContainer),
        (
          'muted panel',
          scheme.onSurfaceVariant,
          scheme.surfaceContainerHighest
        ),
        ('primary action', scheme.onPrimary, scheme.primary),
        ('selected list item', scheme.primary, scheme.secondaryContainer),
        ('secondary action', scheme.onSecondary, scheme.secondary),
        ('highlight', scheme.onTertiary, scheme.tertiary),
        ('error card', scheme.onErrorContainer, scheme.errorContainer),
      ]) {
        expect(contrast(foreground, background), greaterThanOrEqualTo(4.5),
            reason: label);
      }
    });
  }
}
