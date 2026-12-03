import 'package:flutter/material.dart';

ThemeData odessyTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final scheme = ColorScheme.fromSeed(
          seedColor: const Color(0xff9ce4c3), brightness: brightness)
      .copyWith(
    primary: dark ? const Color(0xff9ce4c3) : const Color(0xff23684d),
    onPrimary: dark ? const Color(0xff111d25) : Colors.white,
    tertiary: dark ? const Color(0xffffd18a) : const Color(0xff785018),
    tertiaryContainer: dark ? const Color(0xff544322) : const Color(0xffffe5b5),
    secondary: dark ? const Color(0xff9bcff5) : const Color(0xff245e87),
    surface: dark ? const Color(0xff111d25) : const Color(0xfff5f8f9),
    onSurface: dark ? const Color(0xffedf5f4) : const Color(0xff172b35),
    onSurfaceVariant: dark ? const Color(0xffb0c5cc) : const Color(0xff48616c),
    surfaceContainerLow:
        dark ? const Color(0xff15252e) : const Color(0xffedf3f5),
    surfaceContainer: dark ? const Color(0xff1c303a) : Colors.white,
    surfaceContainerHighest:
        dark ? const Color(0xff243e49) : const Color(0xffdce9ee),
    secondaryContainer:
        dark ? const Color(0xff243e49) : const Color(0xffdce9ee),
    onSecondaryContainer:
        dark ? const Color(0xffedf5f4) : const Color(0xff172b35),
    outlineVariant: dark ? const Color(0xff36515e) : const Color(0xffc2d3da),
  );
  final base = ThemeData(brightness: brightness).textTheme;
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    brightness: brightness,
    scaffoldBackgroundColor: scheme.surface,
    fontFamily: 'OdessySans',
    // Every style carries the bundled family; an undefined style would fall back
    // to a font this application does not ship.
    //
    // One ramp for the whole desktop app. Weight and size carry hierarchy, so
    // no screen needs to set fontSize itself. Titles track tighter as they grow
    // and small labels track wider, which is what makes a UI font read calm at
    // both ends of the scale.
    textTheme: base
        .copyWith(
            bodyLarge: base.bodyLarge?.copyWith(fontSize: 15, height: 1.5),
            bodyMedium: base.bodyMedium?.copyWith(fontSize: 14, height: 1.5),
            bodySmall: base.bodySmall?.copyWith(fontSize: 12, height: 1.45),
            titleLarge: base.titleLarge?.copyWith(
                fontSize: 28, fontWeight: FontWeight.w600, letterSpacing: -.6),
            headlineSmall: base.headlineSmall?.copyWith(
                fontSize: 20,
                fontWeight: FontWeight.w600,
                letterSpacing: -.2,
                height: 1.3),
            titleMedium: base.titleMedium?.copyWith(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                letterSpacing: -.1,
                height: 1.35),
            titleSmall: base.titleSmall
                ?.copyWith(fontSize: 14, fontWeight: FontWeight.w600),
            labelLarge: base.labelLarge?.copyWith(fontSize: 13),
            labelMedium: base.labelMedium?.copyWith(fontSize: 12),
            labelSmall: base.labelSmall?.copyWith(
                fontSize: 11, fontWeight: FontWeight.w500, letterSpacing: .2))
        .apply(
            fontFamily: 'OdessySans', fontFamilyFallback: const ['OdessySans']),
    dividerColor: scheme.outlineVariant,
    // A filled field with no edge disappears on a white card in light mode, and
    // several of these fields are keyboard targets. Light mode therefore uses a
    // tinted fill instead of an outline, and focus adds a 2 px primary edge so
    // the state never depends on color alone.
    inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: dark ? scheme.surfaceContainer : scheme.surfaceContainerLow,
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
        border: InputBorder.none,
        enabledBorder: InputBorder.none,
        focusedBorder: _inputBorder(scheme.primary, 2),
        errorBorder: _inputBorder(scheme.error, 1),
        focusedErrorBorder: _inputBorder(scheme.error, 2)),
    filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
            shape: RoundedRectangleBorder(
                borderRadius:
                    BorderRadius.circular(OdessyTokens.radiusSmall)))),
    textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
            foregroundColor: scheme.onSurfaceVariant,
            shape: RoundedRectangleBorder(
                borderRadius:
                    BorderRadius.circular(OdessyTokens.radiusXSmall)))),
    iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(
            foregroundColor: scheme.onSurfaceVariant,
            minimumSize: const Size.square(OdessyTokens.tapTarget))),
    listTileTheme: ListTileThemeData(
        iconColor: scheme.onSurfaceVariant,
        selectedColor: scheme.primary,
        selectedTileColor: scheme.secondaryContainer,
        titleTextStyle: TextStyle(
            fontFamily: 'OdessySans', fontSize: 13, color: scheme.onSurface)),
    cardTheme: CardThemeData(
        elevation: 0,
        margin: EdgeInsets.zero,
        color: dark ? scheme.surfaceContainer : Colors.white,
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(OdessyTokens.radiusMedium),
            side: BorderSide(color: scheme.outlineVariant))),
  );
}

OutlineInputBorder _inputBorder(Color color, double width) =>
    OutlineInputBorder(
        borderRadius: BorderRadius.circular(OdessyTokens.radiusSmall),
        borderSide: BorderSide(color: color, width: width));

/// Shared desktop geometry; nested radii subtract their inset.
///
/// One scale, used by the theme and by screens: chips and badges sit on
/// [radiusXSmall], controls on [radiusSmall], cards on [radiusMedium] and
/// floating surfaces on [radiusLarge].
abstract final class OdessyTokens {
  static const spaceSmall = 4.0;
  static const spaceCompact = 8.0;
  static const spaceMedium = 12.0;
  static const spaceRegular = 16.0;
  static const spaceLarge = 24.0;
  static const spaceSection = 32.0;
  static const radiusXSmall = 6.0;
  static const radiusSmall = 10.0;
  static const radiusMedium = 14.0;
  static const radiusLarge = 20.0;

  /// Comfortable pointer region. Apple's macOS minimum is 20x20 pt and its
  /// default is 28x28 pt; 40 leaves room for dense toolbars without shrinking
  /// the hit area below what a mouse or trackpad expects.
  static const tapTarget = 40.0;
  static const tapTargetMinimum = 28.0;

  /// Brief and cancellable. Motion is never the only carrier of meaning, and
  /// every animated path must also answer [MediaQuery.disableAnimationsOf].
  static const motionFast = Duration(milliseconds: 120);
  static const motionStandard = Duration(milliseconds: 180);
  static const motionSlow = Duration(milliseconds: 260);

  /// One slow cycle for the ambient mark (the boat while a turn runs). Long
  /// enough to read as breathing, short enough to stop mattering.
  static const motionAmbient = Duration(milliseconds: 1400);
  static const curveStandard = Curves.easeOut;

  static const accent = Color(0xff537d67);

  /// Line height for anything meant to be read as prose (a reply, a tool
  /// record). Slightly looser than the 1.5 used for interface labels, and the
  /// same in every entry so a first and a fifth turn read alike.
  static const readingHeight = 1.6;
}
