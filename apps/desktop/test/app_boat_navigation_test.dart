import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:odessy_desktop/app/theme.dart';
import 'package:odessy_desktop/features/shell/presentation/app_icon_rail.dart';
import 'package:odessy_desktop/features/shell/presentation/device_sidebar.dart';
import 'package:odessy_desktop/widgets/pixel_boat.dart';

void main() {
  for (final name in ['Odyssey', 'Trojan', 'Marble']) {
    testWidgets('$name Chat uses the app boat and inherits navigation ink',
        (tester) async {
      final theme = odessyTheme(
          name == 'Marble' ? Brightness.light : Brightness.dark,
          trojan: name == 'Trojan');
      var taps = 0;
      for (final selected in [true, false]) {
        await tester.pumpWidget(MaterialApp(
            theme: theme,
            home: Scaffold(
                body: AppIconRail(
                    showBrand: false,
                    onSettings: () {},
                    destinations: [
                  SidebarDestination(
                      label: 'Assistant',
                      icon: Icons.sailing_outlined,
                      selected: selected,
                      onTap: () => taps++),
                ]))));
        await tester.pumpAndSettle();
        final button = find.byKey(const ValueKey('nav-Assistant'));
        final boat =
            find.descendant(of: button, matching: find.byType(PixelBoat));
        expect(boat, findsOneWidget);
        expect(find.byIcon(Icons.sailing_outlined), findsNothing);
        expect(find.byTooltip('Chat'), findsOneWidget);
        final ink = IconTheme.of(tester.element(boat)).color;
        expect(tester.widget<PixelBoat>(boat).color, ink);
        expect(ink, isNotNull);
        if (selected) {
          expect(ink, theme.extension<VoyageActions>()!.ink);
        }
        await tester.tap(button);
      }
      expect(taps, 2);
    });
  }
}
