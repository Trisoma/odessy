import 'package:flutter/material.dart';

ThemeData odessyTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final scheme = ColorScheme.fromSeed(
          seedColor: const Color(0xffe3b67b), brightness: brightness)
      .copyWith(
    primary: dark ? const Color(0xffe3b67b) : const Color(0xff794510),
    onPrimary: dark ? const Color(0xff141c20) : Colors.white,
    tertiary: dark ? const Color(0xffffc5a3) : const Color(0xff823e28),
    tertiaryContainer: dark ? const Color(0xff4b2d24) : const Color(0xffffe3d4),
    secondary: dark ? const Color(0xff9dcac0) : const Color(0xff286456),
    surface: dark ? const Color(0xff141c20) : const Color(0xfff8f5ec),
    onSurface: dark ? const Color(0xfff3efe4) : const Color(0xff222c2c),
    onSurfaceVariant: dark ? const Color(0xffc5ccca) : const Color(0xff624f3e),
    surfaceContainerLow:
        dark ? const Color(0xff192327) : const Color(0xfff4ede1),
    surfaceContainer: dark ? const Color(0xff202d31) : Colors.white,
    surfaceContainerHighest:
        dark ? const Color(0xff304145) : const Color(0xffeee1cf),
    surfaceContainerHigh:
        dark ? const Color(0xff28383b) : const Color(0xfff1e7d8),
    secondaryContainer:
        dark ? const Color(0xff304145) : const Color(0xffeee1cf),
    onSecondaryContainer:
        dark ? const Color(0xfff3efe4) : const Color(0xff222c2c),
    outlineVariant: dark ? const Color(0xff526366) : const Color(0xffd2c1ad),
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
    textTheme: base
        .copyWith(
            bodyMedium: base.bodyMedium?.copyWith(fontSize: 14, height: 1.5),
            bodySmall: base.bodySmall?.copyWith(fontSize: 12, height: 1.45),
            titleLarge: base.titleLarge?.copyWith(
                fontSize: 28, fontWeight: FontWeight.w600, letterSpacing: -.6),
            titleMedium: base.titleMedium
                ?.copyWith(fontSize: 15, fontWeight: FontWeight.w700),
            labelLarge: base.labelLarge?.copyWith(fontSize: 13),
            labelMedium: base.labelMedium?.copyWith(fontSize: 12))
        .apply(
            fontFamily: 'OdessySans', fontFamilyFallback: const ['OdessySans']),
    dividerColor: dark ? const Color(0xff526366) : const Color(0xffd2c1ad),
    inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: dark ? const Color(0xff202d31) : Colors.white,
        border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide.none),
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 14, vertical: 14)),
    filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
            shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10)))),
    textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
            foregroundColor: scheme.onSurfaceVariant,
            shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(7)))),
    iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(
            foregroundColor: scheme.onSurfaceVariant,
            minimumSize: const Size(40, 40))),
    listTileTheme: ListTileThemeData(
        iconColor: scheme.onSurfaceVariant,
        selectedColor: scheme.primary,
        selectedTileColor: scheme.secondaryContainer,
        titleTextStyle: TextStyle(
            fontFamily: 'OdessySans', fontSize: 13, color: scheme.onSurface)),
    cardTheme: CardThemeData(
        elevation: 0,
        margin: EdgeInsets.zero,
        color: dark ? const Color(0xff202d31) : Colors.white,
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
            side: BorderSide(
                color:
                    dark ? const Color(0xff526366) : const Color(0xffd2c1ad)))),
  );
}

/// Shared desktop geometry; nested radii subtract their inset.
abstract final class OdessyTokens {
  static const spaceSmall = 4.0;
  static const spaceCompact = 8.0;
  static const spaceMedium = 12.0;
  static const spaceRegular = 16.0;
  static const spaceLarge = 24.0;
  static const radiusSmall = 10.0;
  static const radiusMedium = 14.0;
  static const radiusLarge = 20.0;
  static const accent = Color(0xff516c64);
}
