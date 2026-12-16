import 'package:flutter/material.dart';

enum RacingGreenFinish { satin, brushed }

ThemeData odessyTheme(
  Brightness brightness, {
  bool trojan = false,
  RacingGreenFinish? racingGreen,
}) {
  final dark = brightness == Brightness.dark;
  final maritime = ColorScheme.fromSeed(
    seedColor: const Color(0xff1f6fa8),
    brightness: brightness,
  ).copyWith(
    primary: dark ? const Color(0xff8dc8ee) : const Color(0xff185a8a),
    onPrimary: dark ? const Color(0xff0b1c2c) : const Color(0xfff7f5ef),
    primaryContainer: dark ? const Color(0xff164770) : const Color(0xffd0e7f5),
    onPrimaryContainer:
        dark ? const Color(0xffe5f4ff) : const Color(0xff10253a),
    secondary: dark ? const Color(0xff5fb3b3) : const Color(0xff24676a),
    onSecondary: dark ? const Color(0xff0b1c2c) : const Color(0xfff7f5ef),
    secondaryContainer:
        dark ? const Color(0xff1b3650) : const Color(0xffd5e3e8),
    onSecondaryContainer:
        dark ? const Color(0xfff2efe8) : const Color(0xff10253a),
    tertiary: dark ? const Color(0xffc9a24b) : const Color(0xff76551c),
    onTertiary: dark ? const Color(0xff0b1c2c) : const Color(0xfff7f5ef),
    tertiaryContainer: dark ? const Color(0xff42371c) : const Color(0xfff5e6bb),
    onTertiaryContainer:
        dark ? const Color(0xfffae9bd) : const Color(0xff443005),
    error: dark ? const Color(0xffffa48d) : const Color(0xffa8462d),
    onError: dark ? const Color(0xff3d150b) : const Color(0xfff7f5ef),
    errorContainer: dark ? const Color(0xff57291f) : const Color(0xfff9ddd3),
    onErrorContainer: dark ? const Color(0xffffdbd1) : const Color(0xff681f0e),
    surface: dark ? const Color(0xff0b1c2c) : const Color(0xfff7f5ef),
    onSurface: dark ? const Color(0xfff2efe8) : const Color(0xff10253a),
    onSurfaceVariant: dark ? const Color(0xff8fa3b5) : const Color(0xff4e6476),
    surfaceContainerLowest:
        dark ? const Color(0xff081623) : const Color(0xfffcfbf7),
    surfaceContainerLow:
        dark ? const Color(0xff102236) : const Color(0xffeef2f1),
    surfaceContainer: dark ? const Color(0xff14293d) : const Color(0xffe3ecef),
    surfaceContainerHigh:
        dark ? const Color(0xff182f47) : const Color(0xffdce8ec),
    surfaceContainerHighest:
        dark ? const Color(0xff1b3650) : const Color(0xffd5e3e8),
    outline: dark ? const Color(0xff7891a7) : const Color(0xff627888),
    outlineVariant: dark ? const Color(0xff354a5d) : const Color(0xffc2d1d9),
  );
  final texture = switch ((dark, racingGreen, trojan)) {
    (false, _, _) => OdessyTexture.marble,
    (true, RacingGreenFinish.satin, _) => OdessyTexture.satinGreen,
    (true, RacingGreenFinish.brushed, _) => OdessyTexture.brushedGreen,
    (true, null, true) => OdessyTexture.stone,
    _ => OdessyTexture.sea,
  };
  final scheme = switch (texture) {
    OdessyTexture.stone => _trojanScheme(maritime),
    OdessyTexture.satinGreen ||
    OdessyTexture.brushedGreen =>
      _racingGreenScheme(maritime),
    _ => maritime,
  };
  final actions = VoyageActions.forTexture(texture);
  final base = ThemeData(brightness: brightness).textTheme.apply(
      fontFamily: 'OdessyJakarta', fontFamilyFallback: const ['OdessySans']);
  TextStyle? display(TextStyle? style) => style?.copyWith(
        color: scheme.onSurface,
        fontFamily: 'OdessyCormorant',
        fontFamilyFallback: const ['OdessySans'],
        fontWeight: FontWeight.w700,
        fontVariations: const [FontVariation.weight(700)],
        letterSpacing: (style.fontSize ?? 24) * .04,
        height: 1.25,
      );
  TextStyle? prose(TextStyle? style, {double? size, bool muted = false}) =>
      style?.copyWith(
        fontSize: size,
        height: 1.625,
        fontWeight: FontWeight.w300,
        fontVariations: const [FontVariation.weight(300)],
        color: muted ? scheme.onSurfaceVariant : scheme.onSurface,
      );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    brightness: brightness,
    extensions: [
      OdessySurfaceStyle(texture,
          highlight: texture == OdessyTexture.stone
              ? const Color(0xffc9a24b)
              : scheme.tertiary),
      actions,
    ],
    scaffoldBackgroundColor: scheme.surface,
    fontFamily: 'OdessyJakarta',
    fontFamilyFallback: const ['OdessySans'],
    textTheme: base.copyWith(
      displayLarge: display(base.displayLarge),
      displayMedium: display(base.displayMedium),
      displaySmall: display(base.displaySmall),
      headlineLarge: display(base.headlineLarge),
      headlineMedium: display(base.headlineMedium),
      headlineSmall: display(base.headlineSmall),
      titleLarge: display(base.titleLarge?.copyWith(fontSize: 28)),
      titleMedium: display(base.titleMedium?.copyWith(fontSize: 17)),
      titleSmall: display(base.titleSmall?.copyWith(fontSize: 15)),
      bodyLarge: prose(base.bodyLarge),
      bodyMedium: prose(base.bodyMedium, size: 14),
      bodySmall: prose(base.bodySmall, size: 12, muted: true),
      labelLarge:
          base.labelLarge?.copyWith(fontSize: 13, color: scheme.onSurface),
      labelMedium: base.labelMedium
          ?.copyWith(fontSize: 12, color: scheme.onSurfaceVariant),
      labelSmall: base.labelSmall?.copyWith(color: scheme.onSurfaceVariant),
    ),
    dividerColor: scheme.outlineVariant,
    inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: scheme.surface,
        border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide.none),
        focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide(color: scheme.primary, width: 2)),
        focusedErrorBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide(color: scheme.error, width: 2)),
        contentPadding:
            const EdgeInsets.symmetric(horizontal: 14, vertical: 14)),
    filledButtonTheme: FilledButtonThemeData(
      style: actions.filled(scheme).copyWith(
            padding: const WidgetStatePropertyAll(
                EdgeInsets.symmetric(horizontal: 18, vertical: 12)),
            shape: const WidgetStatePropertyAll(StadiumBorder()),
          ),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: ButtonStyle(
        backgroundColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.disabled)) return null;
          return states.contains(WidgetState.selected)
              ? actions.fill(states)
              : scheme.surface;
        }),
        foregroundColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.disabled)) return null;
          return states.contains(WidgetState.selected)
              ? actions.ink
              : scheme.onSurfaceVariant;
        }),
        side: WidgetStatePropertyAll(BorderSide(color: scheme.outlineVariant)),
        overlayColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.focused)) {
            final ink = states.contains(WidgetState.selected)
                ? actions.ink
                : scheme.primary;
            return ink.withValues(alpha: .19);
          }
          if (!states.contains(WidgetState.selected) &&
              states.contains(WidgetState.hovered)) {
            return scheme.primary.withValues(alpha: .10);
          }
          return Colors.transparent;
        }),
      ),
    ),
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
        selectedTileColor: scheme.primaryContainer,
        titleTextStyle: TextStyle(
            fontFamily: 'OdessyJakarta',
            fontFamilyFallback: const ['OdessySans'],
            fontSize: 13,
            color: scheme.onSurface)),
    cardTheme: CardThemeData(
        elevation: 2,
        shadowColor: scheme.shadow.withValues(alpha: dark ? .32 : .17),
        surfaceTintColor: Colors.transparent,
        margin: EdgeInsets.zero,
        color: scheme.surfaceContainer,
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(18),
            side: BorderSide(color: scheme.outlineVariant))),
  );
}

ColorScheme _trojanScheme(ColorScheme base) => base.copyWith(
      primary: const Color(0xffe3b477),
      onPrimary: const Color(0xff1a1714),
      primaryContainer: const Color(0xff53351f),
      onPrimaryContainer: const Color(0xffffe0b6),
      secondary: const Color(0xff5fb3b3),
      onSecondary: const Color(0xff35180e),
      secondaryContainer: const Color(0xff4c2e27),
      onSecondaryContainer: const Color(0xfff5ded1),
      tertiary: const Color(0xff80c8c5),
      onTertiary: const Color(0xff102826),
      tertiaryContainer: const Color(0xff23403d),
      onTertiaryContainer: const Color(0xffbeeeeb),
      error: const Color(0xffffa69a),
      onError: const Color(0xff430c07),
      errorContainer: const Color(0xff631d1d),
      onErrorContainer: const Color(0xffffdbd6),
      surface: const Color(0xff1a1714),
      onSurface: const Color(0xffe8dcc4),
      onSurfaceVariant: const Color(0xffa99a89),
      surfaceContainerLowest: const Color(0xff14110f),
      surfaceContainerLow: const Color(0xff221d19),
      surfaceContainer: const Color(0xff2b2622),
      surfaceContainerHigh: const Color(0xff312b26),
      surfaceContainerHighest: const Color(0xff36302b),
      outline: const Color(0xffa38d7a),
      outlineVariant: const Color(0xff594837),
    );

ColorScheme _racingGreenScheme(ColorScheme base) => base.copyWith(
      primary: const Color(0xff79edb6),
      onPrimary: const Color(0xff0b100e),
      primaryContainer: const Color(0xff192e25),
      onPrimaryContainer: const Color(0xfff0ede7),
      secondary: const Color(0xff88d5b4),
      onSecondary: const Color(0xff0b100e),
      secondaryContainer: const Color(0xff29463a),
      onSecondaryContainer: const Color(0xffd3e8da),
      tertiary: const Color(0xffdfc58d),
      onTertiary: const Color(0xff0b100e),
      tertiaryContainer: const Color(0xff42371c),
      onTertiaryContainer: const Color(0xfffae9bd),
      error: const Color(0xfff1aa91),
      surface: const Color(0xff0b100e),
      onSurface: const Color(0xfff0ede7),
      onSurfaceVariant: const Color(0xffb7bbb1),
      surfaceContainerLowest: const Color(0xff0b100e),
      surfaceContainerLow: const Color(0xff151c18),
      surfaceContainer: const Color(0xff1a201c),
      surfaceContainerHigh: const Color(0xff252b29),
      surfaceContainerHighest: const Color(0xff2c3731),
      outline: const Color(0xff66746a),
      outlineVariant: const Color(0xff313c34),
    );

enum OdessyTexture {
  sea,
  marble,
  stone,
  satinGreen,
  brushedGreen;

  bool get isRacingGreen => this == satinGreen || this == brushedGreen;
}

extension VoyageTextColors on ThemeData {
  Color get voyageHighlight =>
      extension<OdessySurfaceStyle>()?.highlight ?? colorScheme.tertiary;
  Color get voyageSuccess => colorScheme.secondary;
  Color get voyageCaution => colorScheme.error;
  Color get voyagePrimaryText => colorScheme.primary;

  TextStyle? get voyageSubtitle => textTheme.titleMedium?.copyWith(
        color: voyageSuccess,
        fontSize: 20,
        letterSpacing: .8,
        fontStyle: FontStyle.italic,
        fontWeight: FontWeight.w600,
        fontVariations: const [FontVariation.weight(600)],
      );

  TextStyle? get voyageEyebrow => textTheme.labelMedium?.copyWith(
        color: voyageHighlight,
        fontWeight: FontWeight.w600,
        fontVariations: const [FontVariation.weight(600)],
        letterSpacing: 2.16,
      );

  TextStyle voyageNumber({Color? color, double? size}) => TextStyle(
        color: color ?? colorScheme.onSurface,
        fontFamily: 'OdessyMono',
        fontSize: size,
        fontWeight: FontWeight.w600,
      );
}

class VoyageActions extends ThemeExtension<VoyageActions> {
  const VoyageActions(this.base, this.hover, this.pressed, this.ink);

  factory VoyageActions.forTexture(OdessyTexture texture) => switch (texture) {
        // The reference hover blue drops below 4.5:1 with marble ink.
        OdessyTexture.sea => const VoyageActions(Color(0xff1f6fa8),
            Color(0xff2771a9), Color(0xff185a8a), Color(0xfff2efe8)),
        OdessyTexture.marble => const VoyageActions(Color(0xff1f6fa8),
            Color(0xff185a8a), Color(0xff12476d), Color(0xfff7f5ef)),
        OdessyTexture.stone => const VoyageActions(Color(0xffb8864b),
            Color(0xffca975a), Color(0xffad7941), Color(0xff1a1714)),
        OdessyTexture.satinGreen ||
        OdessyTexture.brushedGreen =>
          const VoyageActions(Color(0xff79edb6), Color(0xff9affce),
              Color(0xff88d5b4), Color(0xff0b100e)),
      };

  final Color base, hover, pressed, ink;

  Color fill(Set<WidgetState> states) {
    if (states.contains(WidgetState.pressed)) return pressed;
    return states.contains(WidgetState.hovered) ? hover : base;
  }

  ButtonStyle filled(ColorScheme scheme, {bool reduceMotion = false}) =>
      ButtonStyle(
        animationDuration:
            reduceMotion ? Duration.zero : const Duration(milliseconds: 140),
        splashFactory: NoSplash.splashFactory,
        backgroundColor: WidgetStateProperty.resolveWith((states) =>
            states.contains(WidgetState.disabled) ? null : fill(states)),
        foregroundColor: WidgetStateProperty.resolveWith(
            (states) => states.contains(WidgetState.disabled) ? null : ink),
        overlayColor: const WidgetStatePropertyAll(Colors.transparent),
        side: WidgetStateProperty.resolveWith((states) =>
            states.contains(WidgetState.focused)
                ? BorderSide(color: scheme.onSurface, width: 2)
                : BorderSide.none),
      );

  @override
  VoyageActions copyWith(
          {Color? base, Color? hover, Color? pressed, Color? ink}) =>
      VoyageActions(base ?? this.base, hover ?? this.hover,
          pressed ?? this.pressed, ink ?? this.ink);

  @override
  VoyageActions lerp(VoyageActions? other, double t) => other == null
      ? this
      : VoyageActions(
          Color.lerp(base, other.base, t)!,
          Color.lerp(hover, other.hover, t)!,
          Color.lerp(pressed, other.pressed, t)!,
          Color.lerp(ink, other.ink, t)!);
}

class OdessySurfaceStyle extends ThemeExtension<OdessySurfaceStyle> {
  OdessySurfaceStyle(this.texture, {required this.highlight})
      : _sea = texture == OdessyTexture.sea ? 1 : 0,
        _marble = texture == OdessyTexture.marble ? 1 : 0,
        _stone = texture == OdessyTexture.stone ? 1 : 0,
        _satinGreen = texture == OdessyTexture.satinGreen ? 1 : 0,
        _brushedGreen = texture == OdessyTexture.brushedGreen ? 1 : 0;

  const OdessySurfaceStyle._blend(this.texture, this.highlight, this._sea,
      this._marble, this._stone, this._satinGreen, this._brushedGreen);

  final OdessyTexture texture;
  final Color highlight;
  final double _sea, _marble, _stone, _satinGreen, _brushedGreen;

  double weightOf(OdessyTexture layer) => switch (layer) {
        OdessyTexture.sea => _sea,
        OdessyTexture.marble => _marble,
        OdessyTexture.stone => _stone,
        OdessyTexture.satinGreen => _satinGreen,
        OdessyTexture.brushedGreen => _brushedGreen,
      };

  @override
  OdessySurfaceStyle copyWith({OdessyTexture? texture, Color? highlight}) =>
      texture == null || texture == this.texture
          ? OdessySurfaceStyle._blend(this.texture, highlight ?? this.highlight,
              _sea, _marble, _stone, _satinGreen, _brushedGreen)
          : OdessySurfaceStyle(texture, highlight: highlight ?? this.highlight);

  @override
  OdessySurfaceStyle lerp(OdessySurfaceStyle? other, double t) {
    if (other == null || t <= 0) return this;
    if (t >= 1) return other;
    // Keep the current blend as the starting point if the user switches again.
    return OdessySurfaceStyle._blend(
      t < .5 ? texture : other.texture,
      Color.lerp(highlight, other.highlight, t)!,
      _sea + (other._sea - _sea) * t,
      _marble + (other._marble - _marble) * t,
      _stone + (other._stone - _stone) * t,
      _satinGreen + (other._satinGreen - _satinGreen) * t,
      _brushedGreen + (other._brushedGreen - _brushedGreen) * t,
    );
  }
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
